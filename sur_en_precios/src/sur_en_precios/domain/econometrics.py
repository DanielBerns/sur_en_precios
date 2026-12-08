"""Pure econometric and statistical engines for intra-month (day-of-month) price dynamics.

Implements:
- Statistical power gate for calendar-month replications.
- Two-way clustered fixed-effects OLS (Cameron, Gelbach & Miller, 2011) via exact
  within-group demeaning (Frisch-Waugh-Lovell).
- Joint Wald F-tests and Holm-Bonferroni multiple-testing adjustments.
- Non-parametric Kruskal-Wallis and Friedman robustness tests across payday buckets.
"""

from __future__ import annotations

import logging
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from numpy.typing import NDArray
from scipy import stats

logger = logging.getLogger(__name__)

__all__ = [
    "PAYDAY_BUCKETS",
    "PAYDAY_BUCKET_LABELS_ES",
    "CoefficientResult",
    "FeRegressionResult",
    "NonParametricResult",
    "PowerAssessment",
    "assess_temporal_power",
    "assign_payday_bucket",
    "estimate_fe_twoway_clustered",
    "friedman_city_buckets",
    "holm_bonferroni",
    "kruskal_wallis_buckets",
]

PAYDAY_BUCKETS: Tuple[str, ...] = (
    "days_01_05",
    "days_06_15",
    "days_16_25",
    "days_26_31",
)

PAYDAY_BUCKET_LABELS_ES: Dict[str, str] = {
    "days_01_05": "Días 1–5 (cobro salarial / haberes)",
    "days_06_15": "Días 6–15 (primera quincena post-cobro)",
    "days_16_25": "Días 16–25 (segunda quincena)",
    "days_26_31": "Días 26–31 (fin de mes / restricción de liquidez)",
}


def assign_payday_bucket(d: date) -> str:
    """Maps a calendar date into one of four intra-month liquidity buckets."""
    dom = d.day
    if dom <= 5:
        return "days_01_05"
    if dom <= 15:
        return "days_06_15"
    if dom <= 25:
        return "days_16_25"
    return "days_26_31"


@dataclass(frozen=True)
class PowerAssessment:
    """Audit of calendar-month replications governing confirmatory vs. exploratory status."""

    total_days: int
    first_date: str
    last_date: str
    distinct_months: int
    complete_months: int
    partial_months: int
    days_per_month: Dict[str, int]
    dom_replications: Dict[int, int]
    bucket_day_counts: Dict[str, int]
    power_status: str  # "CONFIRMATORY" or "EXPLORATORY"
    power_note_es: str


def assess_temporal_power(
    dates: Sequence[date],
    *,
    min_days_complete_month: int = 26,
    min_complete_months_confirmatory: int = 3,
) -> PowerAssessment:
    """Assesses whether accumulated daily history supports confirmatory day-of-month inference."""
    unique_dates = sorted(set(dates))
    if not unique_dates:
        raise ValueError("Cannot assess temporal power on an empty date sequence.")

    by_month: Dict[str, int] = Counter(
        f"{d.year:04d}-{d.month:02d}" for d in unique_dates
    )
    complete = sum(1 for cnt in by_month.values() if cnt >= min_days_complete_month)
    partial = len(by_month) - complete
    dom_reps = {k: sum(1 for d in unique_dates if d.day == k) for k in range(1, 32)}
    bucket_counts = {
        b: sum(1 for d in unique_dates if assign_payday_bucket(d) == b)
        for b in PAYDAY_BUCKETS
    }

    if complete >= min_complete_months_confirmatory:
        status = "CONFIRMATORY"
        note = (
            f"Serie con {complete} meses completos ({len(unique_dates)} días): "
            "potencia suficiente para inferencia confirmatoria de ciclos intramensuales."
        )
    else:
        status = "EXPLORATORY"
        min_rep = min(dom_reps.values())
        max_rep = max(dom_reps.values())
        note = (
            f"EXPLORATORIO: {len(unique_dates)} fechas activas en {len(by_month)} meses "
            f"({complete} meses completos ≥{min_days_complete_month} días, {partial} parciales; "
            f"entre {min_rep} y {max_rep} réplicas por día del mes). "
            f"Se requieren ≥{min_complete_months_confirmatory} meses completos para inferencia confirmatoria."
        )

    return PowerAssessment(
        total_days=len(unique_dates),
        first_date=unique_dates[0].isoformat(),
        last_date=unique_dates[-1].isoformat(),
        distinct_months=len(by_month),
        complete_months=complete,
        partial_months=partial,
        days_per_month=dict(sorted(by_month.items())),
        dom_replications=dom_reps,
        bucket_day_counts=bucket_counts,
        power_status=status,
        power_note_es=note,
    )


def holm_bonferroni(p_values: Sequence[float]) -> List[float]:
    """Applies Holm-Bonferroni step-down family-wise error correction."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda pair: pair[1])
    adjusted = [1.0] * m
    running_max = 0.0
    for rank, (orig_idx, p_val) in enumerate(indexed):
        val = min(1.0, max(running_max, p_val * (m - rank)))
        running_max = val
        adjusted[orig_idx] = round(val, 6)
    return adjusted


@dataclass(frozen=True)
class CoefficientResult:
    name: str
    coef: float
    std_err: float
    t_stat: float
    p_value: float
    ci_low_95: float
    ci_high_95: float


@dataclass(frozen=True)
class FeRegressionResult:
    model_name: str
    n_obs: int
    n_groups: int
    n_clusters_a: int
    n_clusters_b: int
    df_resid: int
    r2_within: float
    coefficients: Dict[str, CoefficientResult]
    joint_test_params: Tuple[str, ...]
    joint_wald_f: Optional[float]
    joint_wald_p: Optional[float]


def _cluster_meat(
    scores: NDArray[np.float64], cluster_ids: NDArray[np.int64]
) -> Tuple[NDArray[np.float64], int]:
    """Computes $\\sum_g (\\sum_{i \\in g} S_i)(\\sum_{i \\in g} S_i)^T$ fast via column-wise bincount."""
    _, inv = np.unique(cluster_ids, return_inverse=True)
    n_clusters = int(inv.max()) + 1 if len(inv) > 0 else 0
    k = scores.shape[1]
    grouped = np.empty((n_clusters, k), dtype=np.float64)
    for col_idx in range(k):
        grouped[:, col_idx] = np.bincount(
            inv, weights=scores[:, col_idx], minlength=n_clusters
        )
    return grouped.T @ grouped, n_clusters


def _psd_project(mat: NDArray[np.float64]) -> NDArray[np.float64]:
    """Projects a symmetric matrix onto the positive semi-definite cone (Cameron et al., 2011)."""
    sym = 0.5 * (mat + mat.T)
    eigvals, eigvecs = np.linalg.eigh(sym)
    eigvals_clipped = np.maximum(eigvals, 0.0)
    return (eigvecs * eigvals_clipped) @ eigvecs.T


def estimate_fe_twoway_clustered(
    *,
    model_name: str,
    y: NDArray[np.float64],
    x: NDArray[np.float64],
    x_names: Sequence[str],
    fe_group_ids: Optional[NDArray[np.int64]],
    cluster_a_ids: NDArray[np.int64],
    cluster_b_ids: Optional[NDArray[np.int64]] = None,
    joint_test_params: Sequence[str] = (),
) -> FeRegressionResult:
    """Estimates exact within-FE OLS with one-way or two-way clustered sandwich SEs.

    Args:
        model_name: Identifier for reporting.
        y: Outcome vector of shape ``(N,)``.
        x: Design matrix of shape ``(N, K)`` (exclude constant if ``fe_group_ids`` is given).
        x_names: Column names corresponding to ``x``.
        fe_group_ids: Optional integer group codes for absorbed fixed effects.
        cluster_a_ids: First clustering dimension (e.g. calendar date ID).
        cluster_b_ids: Optional second clustering dimension (e.g. EAN or store ID).
        joint_test_params: Subset of ``x_names`` to test jointly ($H_0: \\beta_S = 0$).
    """
    n = int(y.shape[0])
    k = int(x.shape[1])
    if n <= k + 2:
        raise ValueError(f"Insufficient observations (N={n}) for K={k} regressors.")

    y_work = y.astype(np.float64, copy=True)
    x_work = x.astype(np.float64, copy=True)

    n_groups = 1
    if fe_group_ids is not None:
        _, g_inv = np.unique(fe_group_ids, return_inverse=True)
        n_groups = int(g_inv.max()) + 1
        counts = np.bincount(g_inv).astype(np.float64)
        # Drop singleton FE groups which contribute zero within variation
        valid_mask = counts[g_inv] >= 2
        if not np.all(valid_mask):
            y_work = y_work[valid_mask]
            x_work = x_work[valid_mask]
            cluster_a_ids = cluster_a_ids[valid_mask]
            if cluster_b_ids is not None:
                cluster_b_ids = cluster_b_ids[valid_mask]
            _, g_inv = np.unique(fe_group_ids[valid_mask], return_inverse=True)
            n_groups = int(g_inv.max()) + 1
            counts = np.bincount(g_inv).astype(np.float64)
            n = int(y_work.shape[0])
            if n <= k + 2:
                raise ValueError(
                    f"Insufficient non-singleton observations (N={n}) for K={k}."
                )

        y_sum = np.bincount(g_inv, weights=y_work)
        y_mean = y_sum / counts
        y_work = y_work - y_mean[g_inv]

        x_sum = np.empty((n_groups, k), dtype=np.float64)
        for col_idx in range(k):
            x_sum[:, col_idx] = np.bincount(
                g_inv, weights=x_work[:, col_idx], minlength=n_groups
            )
        x_mean = x_sum / counts[:, None]
        x_work = x_work - x_mean[g_inv]
    else:
        y_work = y_work - np.mean(y_work)
        x_work = x_work - np.mean(x_work, axis=0)

    # Identify non-degenerate columns (protect against rank deficiency when a dummy is absent)
    col_norms = np.linalg.norm(x_work, axis=0)
    active_cols = [i for i in range(k) if col_norms[i] > 1e-10]
    if not active_cols:
        raise ValueError(f"All regressors in '{model_name}' are collinear with FE.")

    x_act = x_work[:, active_cols]
    act_names = [x_names[i] for i in active_cols]
    k_act = len(active_cols)

    xtx = x_act.T @ x_act
    xty = x_act.T @ y_work
    xtx_inv = np.linalg.pinv(xtx)
    beta = xtx_inv @ xty
    resid = y_work - x_act @ beta

    tss = float(np.dot(y_work, y_work))
    rss = float(np.dot(resid, resid))
    r2_within = max(0.0, 1.0 - (rss / tss)) if tss > 1e-15 else 0.0

    scores = x_act * resid[:, None]

    # One-way or Two-way clustered covariance (Cameron-Gelbach-Miller 2011)
    meat_a, g_a = _cluster_meat(scores, cluster_a_ids)
    dof_a = (g_a / max(1, g_a - 1)) * ((n - 1) / max(1, n - k_act))
    cov_a = dof_a * (xtx_inv @ meat_a @ xtx_inv)

    g_b = 0
    if cluster_b_ids is not None:
        meat_b, g_b = _cluster_meat(scores, cluster_b_ids)
        dof_b = (g_b / max(1, g_b - 1)) * ((n - 1) / max(1, n - k_act))
        cov_b = dof_b * (xtx_inv @ meat_b @ xtx_inv)

        # Pair cluster (a, b) using unique integer pairing
        _, inv_a = np.unique(cluster_a_ids, return_inverse=True)
        _, inv_b = np.unique(cluster_b_ids, return_inverse=True)
        pair_ids = inv_a.astype(np.int64) * (int(inv_b.max()) + 1) + inv_b.astype(
            np.int64
        )
        meat_ab, g_ab = _cluster_meat(scores, pair_ids)
        dof_ab = (g_ab / max(1, g_ab - 1)) * ((n - 1) / max(1, n - k_act))
        cov_ab = dof_ab * (xtx_inv @ meat_ab @ xtx_inv)

        cov = _psd_project(cov_a + cov_b - cov_ab)
        df_clust = max(1, min(g_a, g_b) - 1)
    else:
        cov = _psd_project(cov_a)
        df_clust = max(1, g_a - 1)

    t_crit = float(stats.t.ppf(0.975, df=df_clust))
    coeffs: Dict[str, CoefficientResult] = {}
    for idx, name in enumerate(act_names):
        b_val = float(beta[idx])
        se_val = float(math.sqrt(max(0.0, float(cov[idx, idx]))))
        if se_val > 1e-14:
            t_val = b_val / se_val
            p_val = float(2.0 * stats.t.sf(abs(t_val), df=df_clust))
        else:
            t_val = 0.0
            p_val = 1.0
        coeffs[name] = CoefficientResult(
            name=name,
            coef=round(b_val, 6),
            std_err=round(se_val, 6),
            t_stat=round(t_val, 4),
            p_value=round(p_val, 6),
            ci_low_95=round(b_val - t_crit * se_val, 6),
            ci_high_95=round(b_val + t_crit * se_val, 6),
        )

    # Joint Wald F-test on requested subset of active parameters
    joint_indices = [i for i, nm in enumerate(act_names) if nm in joint_test_params]
    joint_f: Optional[float] = None
    joint_p: Optional[float] = None
    if joint_indices:
        b_sub = beta[joint_indices]
        cov_sub = cov[np.ix_(joint_indices, joint_indices)]
        q = len(joint_indices)
        try:
            cov_sub_inv = np.linalg.pinv(cov_sub)
            wald_stat = float(b_sub.T @ cov_sub_inv @ b_sub)
            joint_f = round(max(0.0, wald_stat / q), 4)
            joint_p = round(float(stats.f.sf(joint_f, dfn=q, dfd=df_clust)), 6)
        except np.linalg.LinAlgError:
            joint_f = None
            joint_p = None

    return FeRegressionResult(
        model_name=model_name,
        n_obs=n,
        n_groups=n_groups,
        n_clusters_a=g_a,
        n_clusters_b=g_b,
        df_resid=df_clust,
        r2_within=round(r2_within, 6),
        coefficients=coeffs,
        joint_test_params=tuple(act_names[i] for i in joint_indices),
        joint_wald_f=joint_f,
        joint_wald_p=joint_p,
    )


@dataclass(frozen=True)
class NonParametricResult:
    test_name: str
    scope: str
    statistic: Optional[float]
    p_value: Optional[float]
    group_medians: Dict[str, Optional[float]]
    group_counts: Dict[str, int]


def kruskal_wallis_buckets(
    scope: str,
    values_by_bucket: Mapping[str, Sequence[float]],
) -> NonParametricResult:
    """Runs Kruskal-Wallis H-test across non-empty payday buckets."""
    groups: List[List[float]] = []
    medians: Dict[str, Optional[float]] = {}
    counts: Dict[str, int] = {}
    for b in PAYDAY_BUCKETS:
        vals = [float(v) for v in values_by_bucket.get(b, ()) if not math.isnan(v)]
        counts[b] = len(vals)
        medians[b] = round(float(np.median(vals)), 6) if vals else None
        if len(vals) >= 2:
            groups.append(vals)

    stat_val: Optional[float] = None
    p_val: Optional[float] = None
    if len(groups) >= 2:
        try:
            res = stats.kruskal(*groups)
            if not math.isnan(res.statistic) and not math.isnan(res.pvalue):
                stat_val = round(float(res.statistic), 4)
                p_val = round(float(res.pvalue), 6)
        except ValueError:
            pass

    return NonParametricResult(
        test_name="kruskal_wallis",
        scope=scope,
        statistic=stat_val,
        p_value=p_val,
        group_medians=medians,
        group_counts=counts,
    )


def friedman_city_buckets(
    scope: str,
    city_bucket_means: Mapping[str, Mapping[str, float]],
) -> NonParametricResult:
    """Runs Friedman repeated-measures test across cities × 4 payday buckets."""
    rows: List[List[float]] = []
    by_bucket: Dict[str, List[float]] = defaultdict(list)
    for _city, bmap in sorted(city_bucket_means.items()):
        if all(b in bmap and not math.isnan(bmap[b]) for b in PAYDAY_BUCKETS):
            row = [float(bmap[b]) for b in PAYDAY_BUCKETS]
            rows.append(row)
            for b, val in zip(PAYDAY_BUCKETS, row):
                by_bucket[b].append(val)

    counts = {b: len(by_bucket[b]) for b in PAYDAY_BUCKETS}
    medians = {
        b: (round(float(np.median(by_bucket[b])), 6) if by_bucket[b] else None)
        for b in PAYDAY_BUCKETS
    }
    stat_val: Optional[float] = None
    p_val: Optional[float] = None
    if len(rows) >= 3:
        cols = [by_bucket[b] for b in PAYDAY_BUCKETS]
        try:
            res = stats.friedmanchisquare(*cols)
            if not math.isnan(res.statistic) and not math.isnan(res.pvalue):
                stat_val = round(float(res.statistic), 4)
                p_val = round(float(res.pvalue), 6)
        except ValueError:
            pass

    return NonParametricResult(
        test_name="friedman_chi2",
        scope=scope,
        statistic=stat_val,
        p_value=p_val,
        group_medians=medians,
        group_counts=counts,
    )
