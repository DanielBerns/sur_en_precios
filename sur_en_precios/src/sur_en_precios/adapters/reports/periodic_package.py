"""Layer A: Automated Frozen Data Package generator (zero editorial prose).

Reads the immutable Chubut DuckDB/Parquet store (``chubut_history.duckdb``) in
read-only mode, evaluates shopping strategies (S1–S5) across all 11 cities
day-by-day, runs the 3-model intra-month econometric battery (list prices +
reporting-chain SEPA promos), generates deterministic charts and CSV/JSON
tables, and writes a cryptographically checksummed ``manifest.json``.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
import logging
import math
import subprocess
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import duckdb
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from sur_en_precios.domain.data_quality import (  # noqa: E402
    CHUBUT_CITY_METADATA,
    COMMUTER_CORRIDORS,
)
from sur_en_precios.domain.econometrics import (  # noqa: E402
    PAYDAY_BUCKETS,
    FeRegressionResult,
    assess_temporal_power,
    assign_payday_bucket,
    estimate_fe_twoway_clustered,
    friedman_city_buckets,
    holm_bonferroni,
    kruskal_wallis_buckets,
)
from sur_en_precios.domain.product_slots import (  # noqa: E402
    ProductSlotSpec,
    load_slots_yaml,
    match_article_to_slot,
    package_to_base_amount,
)
from sur_en_precios.domain.strategies import (  # noqa: E402
    ArticleSizePrice,
    CommuterDayResult,
    DailyBasketPoint,
    DailyCityStrategyResult,
    SlotOffer,
    StoreInfo,
    TimingStrategyResult,
    evaluate_city_day_strategies,
    evaluate_commuter_day,
    evaluate_monthly_timing,
    evaluate_package_size_pairs,
)

logger = logging.getLogger(__name__)

__all__ = ["DataPackageResult", "generate_data_package"]

_DOW_ES = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")


@dataclasses.dataclass(frozen=True)
class DataPackageResult:
    period_label: str
    package_dir: Path
    manifest_path: Path
    explorer_html_path: Path
    tables_count: int
    charts_count: int
    power_status: str


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(262144):
            h.update(chunk)
    return h.hexdigest()


def _git_sha(cwd: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else "unknown"
    except OSError:
        return "unknown"


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            clean = {
                k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items()
            }
            writer.writerow(clean)


def _fe_to_dict(res: FeRegressionResult) -> Dict[str, Any]:
    return {
        "model_name": res.model_name,
        "n_obs": res.n_obs,
        "n_groups": res.n_groups,
        "n_clusters_date": res.n_clusters_a,
        "n_clusters_item": res.n_clusters_b,
        "df_resid": res.df_resid,
        "r2_within": res.r2_within,
        "joint_test_params": list(res.joint_test_params),
        "joint_wald_f": res.joint_wald_f,
        "joint_wald_p": res.joint_wald_p,
        "coefficients": {k: dataclasses.asdict(v) for k, v in res.coefficients.items()},
    }


def _safe_mean(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None and not math.isnan(v)]
    return round(float(np.mean(clean)), 2) if clean else None


def _safe_median(vals: Sequence[Optional[float]]) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None and not math.isnan(v)]
    return round(float(np.median(clean)), 2) if clean else None


def _build_date_filter_sql(
    since: Optional[date], until: Optional[date], alias: str = ""
) -> str:
    prefix = f"{alias}." if alias else ""
    clauses: List[str] = []
    if since is not None:
        clauses.append(f"{prefix}price_date >= DATE '{since.isoformat()}'")
    if until is not None:
        clauses.append(f"{prefix}price_date <= DATE '{until.isoformat()}'")
    return " AND ".join(clauses) if clauses else "TRUE"


def _run_dom_fe_on_rows(
    *,
    model_name: str,
    rows: Sequence[Tuple[Any, ...]],
    outcome_idx: int = 3,
    is_log_outcome: bool = True,
) -> Optional[FeRegressionResult]:
    """Runs two-way clustered FE regression on ``(price_date, store_code, ean, y)`` tuples."""
    if len(rows) < 50:
        return None

    dates_list = [r[0] for r in rows]
    ym_set = sorted({(d.year, d.month) for d in dates_list})
    ym_idx_map = {ym: idx for idx, ym in enumerate(ym_set)}

    # Regressors: 3 payday buckets (ref: days_01_05) + 6 DOW (ref: Mon=0) + M month-specific linear trends
    x_names = [
        "days_06_15",
        "days_16_25",
        "days_26_31",
        "dow_tue",
        "dow_wed",
        "dow_thu",
        "dow_fri",
        "dow_sat",
        "dow_sun",
        *[f"trend_{y:04d}_{m:02d}" for (y, m) in ym_set],
    ]
    n = len(rows)
    k = len(x_names)

    y_arr = np.empty(n, dtype=np.float64)
    x_mat = np.zeros((n, k), dtype=np.float64)
    fe_map: Dict[Tuple[str, str, int], int] = {}
    date_map: Dict[date, int] = {}
    ean_map: Dict[str, int] = {}
    fe_ids = np.empty(n, dtype=np.int64)
    ca_ids = np.empty(n, dtype=np.int64)
    cb_ids = np.empty(n, dtype=np.int64)

    for i, r in enumerate(rows):
        d: date = r[0]
        sc = str(r[1])
        ean = str(r[2])
        raw_y = float(r[outcome_idx])
        y_arr[i] = math.log(raw_y) if is_log_outcome else raw_y

        bkt = assign_payday_bucket(d)
        if bkt == "days_06_15":
            x_mat[i, 0] = 1.0
        elif bkt == "days_16_25":
            x_mat[i, 1] = 1.0
        elif bkt == "days_26_31":
            x_mat[i, 2] = 1.0

        dow = d.weekday()
        if dow >= 1:
            x_mat[i, 2 + dow] = 1.0

        ym_i = ym_idx_map[(d.year, d.month)]
        x_mat[i, 9 + ym_i] = float(d.day)

        fe_key = (sc, ean, ym_i)
        gid = fe_map.get(fe_key)
        if gid is None:
            gid = len(fe_map)
            fe_map[fe_key] = gid
        fe_ids[i] = gid

        did = date_map.get(d)
        if did is None:
            did = len(date_map)
            date_map[d] = did
        ca_ids[i] = did

        eid = ean_map.get(ean)
        if eid is None:
            eid = len(ean_map)
            ean_map[ean] = eid
        cb_ids[i] = eid

    try:
        return estimate_fe_twoway_clustered(
            model_name=model_name,
            y=y_arr,
            x=x_mat,
            x_names=x_names,
            fe_group_ids=fe_ids,
            cluster_a_ids=ca_ids,
            cluster_b_ids=cb_ids,
            joint_test_params=("days_06_15", "days_16_25", "days_26_31"),
        )
    except ValueError as exc:
        logger.warning("Skipping regression '%s': %s", model_name, exc)
        return None


def _setup_chart_style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "#FFFFFF",
            "axes.facecolor": "#FAFBFD",
            "axes.edgecolor": "#CBD5E1",
            "axes.grid": True,
            "grid.color": "#E2E8F0",
            "grid.linestyle": "--",
            "grid.alpha": 0.7,
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
        }
    )


def _render_charts(
    *,
    charts_dir: Path,
    city_summary_rows: Sequence[Dict[str, Any]],
    daily_strategy_rows: Sequence[Dict[str, Any]],
    dom_profile_rows: Sequence[Dict[str, Any]],
    hazard_dom_rows: Sequence[Dict[str, Any]],
    hazard_dow_rows: Sequence[Dict[str, Any]],
    promo_dow_rows: Sequence[Dict[str, Any]],
    promo_bucket_rows: Sequence[Dict[str, Any]],
    pp_city_rows: Sequence[Dict[str, Any]],
    commuter_summary_rows: Sequence[Dict[str, Any]],
) -> List[Path]:
    charts_dir.mkdir(parents=True, exist_ok=True)
    _setup_chart_style()
    created: List[Path] = []

    # 1. City Strategy Comparison (S1 Brand Tiering across all 11 cities)
    if city_summary_rows:
        ordered = sorted(
            city_summary_rows,
            key=lambda r: float(r.get("mean_leader_fallback_ars") or 0),
        )
        cities = [str(r["city"]) for r in ordered]
        y_pos = np.arange(len(cities))
        h = 0.26
        lead_v = [
            float(r.get("mean_leader_fallback_ars") or 0) / 1000.0 for r in ordered
        ]
        econ_v = [
            float(r.get("mean_economy_fallback_ars") or 0) / 1000.0 for r in ordered
        ]
        ag_v = [float(r.get("mean_agnostic_ref_ars") or 0) / 1000.0 for r in ordered]

        fig, ax = plt.subplots(figsize=(10.5, 6.4))
        ax.barh(
            y_pos + h,
            lead_v,
            height=h,
            label="Canasta A — Marcas Líderes",
            color="#1E3A5F",
        )
        ax.barh(
            y_pos,
            econ_v,
            height=h,
            label="Canasta B — Alternativas Económicas",
            color="#2A9D8F",
        )
        ax.barh(
            y_pos - h,
            ag_v,
            height=h,
            label="Mínimo Agnóstico ($/kg-L)",
            color="#E9C46A",
        )
        ax.set_yticks(y_pos)
        ax.set_yticklabels(cities)
        ax.set_xlabel(
            "Costo promedio diario de canasta (miles de ARS, precios de lista)"
        )
        ax.set_title(
            "Estrategias de Marca (S1) en las 11 localidades de Chubut", pad=26
        )
        ax.legend(
            loc="lower center",
            bbox_to_anchor=(0.5, 1.01),
            ncol=3,
            frameon=False,
            fontsize=9.5,
        )
        fig.tight_layout()
        p = charts_dir / "01_city_strategy_comparison.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    # 2. Daily Basket Evolution (4 Tier 1 hubs + Esquel)
    focus_cities = [
        "Trelew",
        "Puerto Madryn",
        "Comodoro Rivadavia",
        "Rada Tilly",
        "Esquel",
    ]
    by_city: Dict[str, List[Tuple[date, float]]] = defaultdict(list)
    for r in daily_strategy_rows:
        c = str(r["city"])
        val = r.get("leader_fallback_total")
        if c in focus_cities and val is not None:
            d = (
                r["price_date"]
                if isinstance(r["price_date"], date)
                else date.fromisoformat(str(r["price_date"]))
            )
            by_city[c].append((d, float(val) / 1000.0))
    if by_city:
        fig, ax = plt.subplots(figsize=(11, 5.2))
        palette = ["#1E3A5F", "#2A9D8F", "#E76F51", "#F4A261", "#6D597A"]
        for col, c in zip(palette, focus_cities):
            pts = sorted(by_city.get(c, []))
            if pts:
                ax.plot(
                    [p[0] for p in pts],  # type: ignore[arg-type]
                    [p[1] for p in pts],
                    marker="o",
                    markersize=3,
                    linewidth=1.8,
                    label=c,
                    color=col,
                )
        ax.set_ylabel("Canasta A — Marcas Líderes (miles de ARS)")
        ax.set_title(
            "Evolución diaria de la Canasta A en ciudades clave de Chubut (precios frescos)"
        )
        ax.legend(loc="best", frameon=True)
        fig.autofmt_xdate()
        fig.tight_layout()
        p = charts_dir / "02_daily_basket_evolution.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    # 3. Day-of-Month Detrended List-Price Profile (1..31)
    if dom_profile_rows:
        doms = [int(r["day_of_month"]) for r in dom_profile_rows]
        means = [float(r["mean_detrended_pct"]) for r in dom_profile_rows]
        ci_lo = [float(r["ci_low_95_pct"]) for r in dom_profile_rows]
        ci_hi = [float(r["ci_high_95_pct"]) for r in dom_profile_rows]

        fig, ax = plt.subplots(figsize=(11, 4.8))
        ax.axvspan(
            1, 5.5, color="#FEE2E2", alpha=0.45, label="Ventana de cobro (días 1–5)"
        )
        ax.axhline(0.0, color="#334155", linewidth=1.0, linestyle="--")
        ax.fill_between(doms, ci_lo, ci_hi, color="#93C5FD", alpha=0.35, label="IC 95%")
        ax.plot(
            doms,
            means,
            color="#1D4ED8",
            marker="o",
            linewidth=2.0,
            markersize=4.5,
            label="Residuo log-precio detrended (%)",
        )
        ax.set_xticks(range(1, 32, 2))
        ax.set_xlabel("Día del mes")
        ax.set_ylabel("Desvío respecto a la tendencia mensual (%)")
        ax.set_title(
            "Perfil intramensual de precios de lista (días 1–31, detrended y ajustado por día de semana)"
        )
        ax.legend(loc="best", frameon=True)
        fig.tight_layout()
        p = charts_dir / "03_dom_list_price_profile.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    # 4. Price-Reset Hazard by Day-of-Month and Day-of-Week
    if hazard_dom_rows and hazard_dow_rows:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 4.8))
        d_x = [int(r["key_num"]) for r in hazard_dom_rows]
        d_up = [float(r["hike_prob_pct"]) for r in hazard_dom_rows]
        d_dn = [float(r["cut_prob_pct"]) for r in hazard_dom_rows]
        ax1.bar(d_x, d_up, color="#DC2626", alpha=0.8, label="Subas de precio (%)")
        ax1.bar(
            d_x,
            [-v for v in d_dn],
            color="#059669",
            alpha=0.75,
            label="Bajas de precio (%)",
        )
        ax1.axhline(0, color="#1E293B", linewidth=0.8)
        ax1.set_xlabel("Día del mes")
        ax1.set_ylabel("Tasa diaria de cambio de precio (%)")
        ax1.set_title("Frecuencia de remarcación por día del mes")
        ax1.legend(loc="best", fontsize=9)

        w_labels = [str(r["label"]) for r in hazard_dow_rows]
        w_pos = np.arange(len(w_labels))
        w_up = [float(r["hike_prob_pct"]) for r in hazard_dow_rows]
        w_dn = [float(r["cut_prob_pct"]) for r in hazard_dow_rows]
        ax2.bar(
            w_pos - 0.18,
            w_up,
            width=0.35,
            color="#DC2626",
            alpha=0.8,
            label="Subas (%)",
        )
        ax2.bar(
            w_pos + 0.18,
            w_dn,
            width=0.35,
            color="#059669",
            alpha=0.75,
            label="Bajas (%)",
        )
        ax2.set_xticks(w_pos)
        ax2.set_xticklabels(w_labels)
        ax2.set_ylabel("Tasa diaria de cambio de precio (%)")
        ax2.set_title("Frecuencia de remarcación por día de la semana")
        ax2.legend(loc="best", fontsize=9)
        fig.tight_layout()
        p = charts_dir / "04_price_reset_hazard_dom_dow.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    # 5. SEPA Promo Cycles (Reporting Chains Only)
    if promo_bucket_rows and promo_dow_rows:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.6))
        b_lbls = [str(r["bucket_short"]) for r in promo_bucket_rows]
        b_inc = [float(r["promo_incidence_pct"]) for r in promo_bucket_rows]
        b_dep = [float(r["mean_discount_pct"] or 0) for r in promo_bucket_rows]
        x1 = np.arange(len(b_lbls))
        bar_h = ax1.bar(
            x1, b_inc, color="#2563EB", alpha=0.82, label="Incidencia promo1 (%)"
        )
        ax1.set_xticks(x1)
        ax1.set_xticklabels(b_lbls)
        ax1.set_ylabel("Incidencia promo1 (% de observaciones)")
        ax1.set_ylim(0, max(b_inc) * 1.18 if b_inc else 5.0)
        ax1.set_title(
            "Incidencia y profundidad promocional por bloque del mes\n(solo cadenas informantes en SEPA)"
        )
        ax1_t = ax1.twinx()
        line_h = ax1_t.plot(
            x1,
            b_dep,
            color="#D97706",
            marker="s",
            linewidth=2.0,
            label="Descuento medio (%)",
        )
        ax1_t.set_ylabel("Descuento medio sobre lista (%)", color="#D97706")
        ax1_t.grid(False)
        ax1.legend(
            [bar_h, line_h[0]],
            ["Incidencia promo1 (%)", "Descuento medio (%)"],
            loc="lower center",
            bbox_to_anchor=(0.5, -0.22),
            ncol=2,
            frameon=False,
            fontsize=9,
        )

        w_lbls = [str(r["dow_label"]) for r in promo_dow_rows]
        w_inc = [float(r["promo_incidence_pct"]) for r in promo_dow_rows]
        x2 = np.arange(len(w_lbls))
        ax2.bar(x2, w_inc, color="#0D9488", alpha=0.82)
        ax2.set_xticks(x2)
        ax2.set_xticklabels(w_lbls)
        ax2.set_ylabel("Incidencia promo1 (% de observaciones)")
        ax2.set_title(
            "Incidencia de promociones por día de la semana\n(solo cadenas informantes en SEPA)"
        )
        fig.tight_layout()
        p = charts_dir / "05_promo_cycles_reporting_chains.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    # 6. Poverty Penalty & Quantity Surcharges by City
    if pp_city_rows:
        ordered = sorted(
            pp_city_rows, key=lambda r: float(r.get("median_penalty_pct") or 0)
        )
        cities = [str(r["city"]) for r in ordered]
        meds = [float(r.get("median_penalty_pct") or 0) for r in ordered]
        p75s = [float(r.get("p75_penalty_pct") or 0) for r in ordered]
        y_pos = np.arange(len(cities))
        fig, ax = plt.subplots(figsize=(10.2, 5.8))
        ax.barh(
            y_pos - 0.16,
            meds,
            height=0.32,
            color="#B91C1C",
            alpha=0.85,
            label="Mediana recargo envase chico (%)",
        )
        ax.barh(
            y_pos + 0.16,
            p75s,
            height=0.32,
            color="#F59E0B",
            alpha=0.8,
            label="Percentil 75 recargo (%)",
        )
        ax.axvline(0, color="#334155", linewidth=0.9)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(cities)
        ax.set_xlabel("Recargo unitario del envase chico frente al grande (%)")
        ax.set_title(
            "Penalización por tamaño de envase (Poverty Penalty) en las 11 ciudades",
            pad=26,
        )
        ax.legend(
            loc="lower center",
            bbox_to_anchor=(0.5, 1.01),
            ncol=2,
            frameon=False,
            fontsize=9.5,
        )
        fig.tight_layout()
        p = charts_dir / "06_poverty_penalty_distribution.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    # 7. Commuter Arbitrage Gross vs Net Monthly Savings
    arb_rows = [r for r in commuter_summary_rows if r["basket_tier"] == "leader"]
    if arb_rows:
        labels = [f"{r['origin_city']} → {r['hub_city']}" for r in arb_rows]
        gross_m = [
            float(r.get("mean_gross_saving_single_ars") or 0) * 2.0 / 1000.0
            for r in arb_rows
        ]
        net_bus = [
            float(r.get("mean_net_saving_monthly_bus_ars") or 0) / 1000.0
            for r in arb_rows
        ]
        net_fuel = [
            float(r.get("mean_net_saving_monthly_fuel_ars") or 0) / 1000.0
            for r in arb_rows
        ]
        x = np.arange(len(labels))
        w = 0.25
        fig, ax = plt.subplots(figsize=(10.2, 4.8))
        ax.bar(
            x - w,
            gross_m,
            width=w,
            color="#1E3A5F",
            label="Ahorro bruto mensual (2 canastas)",
        )
        ax.bar(
            x,
            net_bus,
            width=w,
            color="#2A9D8F",
            label="Ahorro neto (descontado colectivo)",
        )
        ax.bar(
            x + w,
            net_fuel,
            width=w,
            color="#E76F51",
            label="Ahorro neto (descontado combustible)",
        )
        ax.axhline(0, color="#334155", linewidth=0.9)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=12, ha="right")
        ax.set_ylabel("Miles de ARS por mes (Canasta A)")
        ax.set_title(
            "Arbitraje interurbano (S5): ahorro bruto vs. ahorro neto de transporte"
        )
        ax.legend(loc="best", frameon=True)
        fig.tight_layout()
        p = charts_dir / "07_commuter_arbitrage.png"
        fig.savefig(p, dpi=180)
        plt.close(fig)
        created.append(p)

    return created


def _render_data_explorer_html(
    *,
    output_path: Path,
    period_label: str,
    manifest: Dict[str, Any],
    city_summary_rows: Sequence[Dict[str, Any]],
    pp_city_rows: Sequence[Dict[str, Any]],
    commuter_summary_rows: Sequence[Dict[str, Any]],
    charts: Sequence[Path],
) -> None:
    """Renders a self-contained data-only HTML explorer (zero editorial prose)."""
    power = manifest["power"]

    def _tbl(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
        th = "".join(f"<th>{h}</th>" for h in headers)
        trs = []
        for r in rows:
            tds = "".join(f"<td>{'N/A' if v is None else v}</td>" for v in r)
            trs.append(f"<tr>{tds}</tr>")
        return (
            f"<table><thead><tr>{th}</tr></thead><tbody>{''.join(trs)}</tbody></table>"
        )

    city_tbl = _tbl(
        [
            "Ciudad",
            "Nivel",
            "Días",
            "Canasta A (ARS)",
            "Canasta B (ARS)",
            "Agnóstico $/kg-L (ARS)",
            "Ahorro S1 Marca (%)",
            "Ahorro S2 2-Tiendas A (%)",
            "Ahorro S2 2-Tiendas B (%)",
            "Sustitución A (%)",
        ],
        [
            [
                r["city"],
                r["city_tier"],
                r["days_evaluated"],
                r["mean_leader_fallback_ars"],
                r["mean_economy_fallback_ars"],
                r["mean_agnostic_ref_ars"],
                r["mean_s1_brand_saving_pct"],
                r["mean_s2_leader_two_store_pct"],
                r["mean_s2_economy_two_store_pct"],
                r["mean_leader_sub_rate_pct"],
            ]
            for r in city_summary_rows
        ],
    )

    pp_tbl = _tbl(
        [
            "Ciudad",
            "Pares válidos",
            "Mediana Penalty (%)",
            "P75 Penalty (%)",
            "Incidencia Penalty (%)",
            "Incidencia Quantity Surcharge (%)",
        ],
        [
            [
                r["city"],
                r["pairs_count"],
                r["median_penalty_pct"],
                r["p75_penalty_pct"],
                r["poverty_penalty_share_pct"],
                r["quantity_surcharge_share_pct"],
            ]
            for r in pp_city_rows
        ],
    )

    comm_tbl = _tbl(
        [
            "Corredor",
            "Tipo",
            "Canasta",
            "Ahorro Bruto 1 compra (ARS)",
            "Ahorro Bruto (%)",
            "Punto Equilibrio Bus (ARS)",
            "Neto Mensual Bus (ARS)",
        ],
        [
            [
                f"{r['origin_city']} → {r['hub_city']}",
                r["corridor_type"],
                r["basket_tier"],
                r["mean_gross_saving_single_ars"],
                r["mean_gross_saving_single_pct"],
                r["mean_breakeven_bus_ars"],
                r["mean_net_saving_monthly_bus_ars"],
            ]
            for r in commuter_summary_rows
        ],
    )

    chart_blocks = "".join(
        f'<figure><img src="charts/{c.name}" alt="{c.stem}" /><figcaption>{c.name}</figcaption></figure>'
        for c in charts
    )

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <title>Sur en Precios — Paquete de Datos Congelado ({period_label})</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem auto; max-width: 1200px; color: #0F172A; line-height: 1.5; padding: 0 1rem; }}
    h1, h2 {{ color: #1E3A5F; border-bottom: 1px solid #E2E8F0; padding-bottom: 0.3rem; }}
    .meta {{ background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 8px; padding: 1rem; margin: 1rem 0; font-size: 0.92rem; }}
    table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; font-size: 0.88rem; }}
    th, td {{ border: 1px solid #CBD5E1; padding: 0.45rem 0.6rem; text-align: right; }}
    th {{ background: #F1F5F9; color: #1E293B; }}
    td:first-child, th:first-child, td:nth-child(2), th:nth-child(2) {{ text-align: left; }}
    figure {{ margin: 1.5rem 0; text-align: center; }}
    figure img {{ max-width: 100%; border: 1px solid #E2E8F0; border-radius: 6px; }}
    figcaption {{ font-size: 0.85rem; color: #475569; margin-top: 0.35rem; }}
  </style>
</head>
<body>
  <h1>Capa A — Paquete de Datos Congelado ({period_label})</h1>
  <div class="meta">
    <strong>Naturaleza del artefacto:</strong> Salida empírica 100% determinista (sin prosa interpretativa ni conclusiones).<br />
    <strong>Rango temporal:</strong> {power["first_date"]} a {power["last_date"]} ({power["total_days"]} días activos; {power["distinct_months"]} meses).<br />
    <strong>Estado de potencia estadística:</strong> <code>{power["power_status"]}</code> — {power["power_note_es"]}<br />
    <strong>Generado (UTC):</strong> {manifest["generated_at_utc"]} · <strong>Git SHA:</strong> <code>{manifest["git_sha"]}</code>
  </div>

  <h2>1. Resumen por Ciudad y Estrategias (S1–S2)</h2>
  {city_tbl}

  <h2>2. Penalización por Tamaño de Envase (S3)</h2>
  {pp_tbl}

  <h2>3. Arbitraje Interurbano (S5)</h2>
  {comm_tbl}

  <h2>4. Gráficos Deterministas</h2>
  {chart_blocks}
</body>
</html>
"""
    output_path.write_text(html, encoding="utf-8")


def generate_data_package(
    *,
    history_duckdb_path: Path,
    slots_yaml_path: Path,
    output_package_dir: Path,
    period_label: str,
    since: Optional[date] = None,
    until: Optional[date] = None,
    repo_root: Optional[Path] = None,
) -> DataPackageResult:
    """Executes all empirical computations and writes the frozen Layer A Data Package."""
    db_path = history_duckdb_path.expanduser().resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"DuckDB history database not found: {db_path}")

    slots: List[ProductSlotSpec] = [
        s for s in load_slots_yaml(slots_yaml_path) if s.has_fixed_anchors
    ]
    pkg_dir = output_package_dir.expanduser().resolve()
    tables_dir = pkg_dir / "tables"
    charts_dir = pkg_dir / "charts"
    tables_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(parents=True, exist_ok=True)

    date_where = _build_date_filter_sql(since, until)
    date_where_p = _build_date_filter_sql(since, until, alias="p")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        # 1. Temporal coverage & power assessment
        all_dates = [
            r[0]
            for r in con.execute(
                f"SELECT DISTINCT price_date FROM v_clean_prices WHERE {date_where} ORDER BY price_date"
            ).fetchall()
        ]
        if not all_dates:
            raise ValueError("No clean price observations in the requested date range.")
        power = assess_temporal_power(all_dates)
        latest_date = all_dates[-1]
        latest_month_start = date(latest_date.year, latest_date.month, 1)

        # 2. Load store dimension & identify promo-reporting banners empirically
        stores_map: Dict[str, StoreInfo] = {}
        promo_reporting_chains: List[str] = []
        non_promo_chains: List[str] = []
        chain_promo_totals: Dict[str, int] = defaultdict(int)
        for row in con.execute(
            """
            SELECT store_code, chain_name, branch_name, city, latitude, longitude, promo1_rows
            FROM v_stores
            """
        ).fetchall():
            stores_map[str(row[0])] = StoreInfo(
                store_code=str(row[0]),
                chain_name=str(row[1]),
                branch_name=str(row[2]),
                city=str(row[3]),
                latitude=float(row[4]) if row[4] is not None else None,
                longitude=float(row[5]) if row[5] is not None else None,
            )
            chain_promo_totals[str(row[1])] += int(row[6] or 0)
        for ch, tot in sorted(chain_promo_totals.items()):
            if tot > 0:
                promo_reporting_chains.append(ch)
            else:
                non_promo_chains.append(ch)

        # 3. Map catalog articles to curated homogeneous slots
        compiled_cache: Dict[str, Any] = {}
        ean_to_slot: Dict[str, str] = {}
        ean_pkg_base: Dict[str, Optional[float]] = {}
        for row in con.execute(
            """
            SELECT ean, name, clean_description, brand_name, department, package_amount, package_unit
            FROM v_articles
            """
        ).fetchall():
            ean = str(row[0])
            base_amt, _base_unit = package_to_base_amount(
                float(row[5]) if row[5] is not None else None,
                str(row[6]) if row[6] is not None else None,
            )
            ean_pkg_base[ean] = base_amt
            matched_slot = match_article_to_slot(
                slots,
                ean=ean,
                name=str(row[1] or ""),
                clean_description=str(row[2] or ""),
                brand_name=str(row[3] or ""),
                department=str(row[4] or ""),
                package_amount=float(row[5]) if row[5] is not None else None,
                package_unit=str(row[6]) if row[6] is not None else None,
                compiled_cache=compiled_cache,
            )
            if matched_slot is not None:
                ean_to_slot[ean] = matched_slot.slot_id

        slot_eans_list = sorted(ean_to_slot.keys())
        logger.info(
            "Mapped %d unique EANs into %d product slots",
            len(slot_eans_list),
            len(slots),
        )

        # Register slot mapping in DuckDB temporary table for fast join
        con.execute("CREATE TEMP TABLE tmp_slot_map (ean VARCHAR, slot_id VARCHAR)")
        con.executemany(
            "INSERT INTO tmp_slot_map VALUES (?, ?)", list(ean_to_slot.items())
        )

        # 4. Evaluate S1–S3 day-by-day across all 11 cities
        logger.info("Evaluating S1–S3 daily strategies across all 11 cities...")
        slot_rows = con.execute(
            f"""
            SELECT
                p.price_date,
                p.city,
                m.slot_id,
                p.store_code,
                p.ean,
                p.price_list,
                p.unit_price_list
            FROM v_clean_prices p
            JOIN tmp_slot_map m ON p.ean = m.ean
            WHERE {date_where_p}
            ORDER BY p.price_date, p.city
            """
        ).fetchall()

        offers_by_day_city: Dict[Tuple[date, str], Dict[str, List[SlotOffer]]] = (
            defaultdict(lambda: defaultdict(list))
        )
        for d, city, slot_id, sc, ean, p_list, u_price in slot_rows:
            offers_by_day_city[(d, str(city))][str(slot_id)].append(
                SlotOffer(
                    store_code=str(sc),
                    ean=str(ean),
                    price_list=float(p_list),
                    unit_price=float(u_price) if u_price is not None else None,
                    pkg_base_amount=ean_pkg_base.get(str(ean)),
                )
            )

        daily_results: List[DailyCityStrategyResult] = []
        by_day_city_res: Dict[Tuple[date, str], DailyCityStrategyResult] = {}
        for d, city in sorted(offers_by_day_city.keys()):
            city_stores = {sc: st for sc, st in stores_map.items() if st.city == city}
            res = evaluate_city_day_strategies(
                price_date=d,
                city=city,
                slots=slots,
                stores=city_stores,
                slot_offers=offers_by_day_city[(d, city)],
            )
            daily_results.append(res)
            by_day_city_res[(d, city)] = res

        daily_strategy_rows = [dataclasses.asdict(r) for r in daily_results]

        # 5. Aggregate city summary + Provincial Census Price Index + Store Index + Uniform Pricing
        census_rows = con.execute(
            f"""
            WITH city_ean AS (
                SELECT
                    city,
                    ean,
                    EXP(AVG(LN(price_list))) AS city_geo
                FROM v_clean_prices
                WHERE {date_where}
                  AND price_date >= DATE '{latest_month_start.isoformat()}'
                GROUP BY city, ean
            ),
            prov_ean AS (
                SELECT
                    ean,
                    COUNT(DISTINCT city) AS cities_n,
                    EXP(AVG(LN(city_geo))) AS prov_geo
                FROM city_ean
                GROUP BY ean
                HAVING COUNT(DISTINCT city) >= 4
            )
            SELECT
                c.city,
                COUNT(*) AS comparable_eans,
                ROUND(100.0 * EXP(AVG(LN(c.city_geo / p.prov_geo))), 2) AS census_index_chubut100
            FROM city_ean c
            JOIN prov_ean p ON c.ean = p.ean
            GROUP BY c.city
            ORDER BY census_index_chubut100
            """
        ).fetchall()
        census_by_city = {
            str(r[0]): {"comparable_eans": int(r[1]), "census_index": float(r[2])}
            for r in census_rows
        }

        store_idx_rows_raw = con.execute(
            f"""
            WITH st_ean AS (
                SELECT
                    city,
                    store_code,
                    chain_name,
                    ean,
                    EXP(AVG(LN(price_list))) AS st_geo
                FROM v_clean_prices
                WHERE {date_where}
                  AND price_date >= DATE '{latest_month_start.isoformat()}'
                GROUP BY city, store_code, chain_name, ean
            ),
            city_ean AS (
                SELECT
                    city,
                    ean,
                    COUNT(*) AS stores_n,
                    EXP(AVG(LN(st_geo))) AS city_geo,
                    MIN(st_geo) AS city_min
                FROM st_ean
                GROUP BY city, ean
                HAVING COUNT(*) >= 2
            )
            SELECT
                s.city,
                s.store_code,
                s.chain_name,
                COUNT(*) AS comparable_eans,
                ROUND(100.0 * EXP(AVG(LN(s.st_geo / c.city_geo))), 2) AS store_index_city100,
                ROUND(100.0 * AVG(CASE WHEN s.st_geo <= c.city_min * 1.001 THEN 1.0 ELSE 0.0 END), 1) AS min_price_lead_pct
            FROM st_ean s
            JOIN city_ean c ON s.city = c.city AND s.ean = c.ean
            GROUP BY s.city, s.store_code, s.chain_name
            ORDER BY s.city, store_index_city100
            """
        ).fetchall()

        store_index_rows: List[Dict[str, Any]] = []
        for city, sc, chain, comp_n, idx100, lead_pct in store_idx_rows_raw:
            st = stores_map.get(str(sc))
            store_index_rows.append(
                {
                    "city": str(city),
                    "store_code": str(sc),
                    "chain_name": str(chain),
                    "branch_name": st.branch_name if st else "",
                    "comparable_eans": int(comp_n),
                    "store_index_city100": float(idx100),
                    "min_price_lead_pct": float(lead_pct),
                }
            )

        # Intra-chain uniform pricing check (chains with >=2 stores in same city;
        # each (price_date, store_code, ean) is unique in v_clean_prices so COUNT(*) = branches)
        uniform_rows_raw = con.execute(
            f"""
            WITH multi_chains AS (
                SELECT city, chain_name
                FROM v_stores
                GROUP BY city, chain_name
                HAVING COUNT(*) >= 2
            ),
            st_ean AS (
                SELECT
                    p.price_date,
                    p.city,
                    p.chain_name,
                    p.ean,
                    COUNT(*) AS branches_n,
                    MIN(p.price_list) AS min_p,
                    MAX(p.price_list) AS max_p
                FROM v_clean_prices p
                JOIN multi_chains mc
                  ON p.city = mc.city AND p.chain_name = mc.chain_name
                WHERE {date_where_p}
                GROUP BY p.price_date, p.city, p.chain_name, p.ean
                HAVING COUNT(*) >= 2
            )
            SELECT
                city,
                chain_name,
                MAX(branches_n) AS max_branches,
                COUNT(*) AS ean_day_obs,
                ROUND(100.0 * AVG(CASE WHEN min_p = max_p THEN 1.0 ELSE 0.0 END), 2) AS exact_equality_pct,
                ROUND(AVG(100.0 * (max_p - min_p) / NULLIF(min_p, 0)), 3) AS mean_spread_pct
            FROM st_ean
            GROUP BY city, chain_name
            ORDER BY city, chain_name
            """
        ).fetchall()
        logger.info(
            "Completed census, store index (%d rows), and uniform pricing (%d pairs)",
            len(store_index_rows),
            len(uniform_rows_raw),
        )
        uniform_pricing_rows = [
            {
                "city": str(r[0]),
                "chain_name": str(r[1]),
                "max_branches": int(r[2]),
                "ean_day_obs": int(r[3]),
                "exact_equality_pct": float(r[4]),
                "mean_spread_pct": float(r[5]),
            }
            for r in uniform_rows_raw
        ]

        # City summary aggregation across all evaluated days
        res_by_city: Dict[str, List[DailyCityStrategyResult]] = defaultdict(list)
        for r in daily_results:
            res_by_city[r.city].append(r)

        city_summary_rows: List[Dict[str, Any]] = []
        for city in sorted(res_by_city.keys()):
            c_rows = res_by_city[city]
            meta = CHUBUT_CITY_METADATA.get(city)
            cens = census_by_city.get(city, {})
            # Compute leader & economy total change first->last day (on fallback series)
            lead_pts = [
                (r.price_date, r.leader_fallback_total)
                for r in c_rows
                if r.leader_fallback_total is not None
            ]
            econ_pts = [
                (r.price_date, r.economy_fallback_total)
                for r in c_rows
                if r.economy_fallback_total is not None
            ]
            lead_chg = (
                round(100.0 * (lead_pts[-1][1] - lead_pts[0][1]) / lead_pts[0][1], 2)  # type: ignore[operator]
                if len(lead_pts) >= 2 and lead_pts[0][1]
                else None
            )
            econ_chg = (
                round(100.0 * (econ_pts[-1][1] - econ_pts[0][1]) / econ_pts[0][1], 2)  # type: ignore[operator]
                if len(econ_pts) >= 2 and econ_pts[0][1]
                else None
            )
            city_summary_rows.append(
                {
                    "city": city,
                    "city_tier": meta.tier if meta else "Tier 2c",
                    "zone_es": meta.zone_es if meta else "Chubut",
                    "is_multi_chain": meta.is_multi_chain if meta else False,
                    "days_evaluated": len(c_rows),
                    "max_active_stores": max(r.active_stores for r in c_rows),
                    "max_active_chains": max(r.active_chains for r in c_rows),
                    "census_index_chubut100": cens.get("census_index"),
                    "census_comparable_eans": cens.get("comparable_eans"),
                    "leader_strict_complete_days": sum(
                        1 for r in c_rows if r.leader_complete_strict
                    ),
                    "economy_strict_complete_days": sum(
                        1 for r in c_rows if r.economy_complete_strict
                    ),
                    "mean_leader_fallback_ars": _safe_mean(
                        [r.leader_fallback_total for r in c_rows]
                    ),
                    "mean_economy_fallback_ars": _safe_mean(
                        [r.economy_fallback_total for r in c_rows]
                    ),
                    "mean_agnostic_ref_ars": _safe_mean(
                        [r.agnostic_ref_total for r in c_rows]
                    ),
                    "mean_leader_best_single_ars": _safe_mean(
                        [r.leader_best_single_strict for r in c_rows]
                    ),
                    "mean_leader_two_store_ars": _safe_mean(
                        [r.leader_two_store_opt for r in c_rows]
                    ),
                    "mean_economy_best_single_ars": _safe_mean(
                        [r.economy_best_single_strict for r in c_rows]
                    ),
                    "mean_economy_two_store_ars": _safe_mean(
                        [r.economy_two_store_opt for r in c_rows]
                    ),
                    "mean_s1_brand_saving_pct": _safe_mean(
                        [r.s1_brand_saving_pct for r in c_rows]
                    ),
                    "mean_s1_agnostic_saving_pct": _safe_mean(
                        [r.s1_agnostic_saving_pct for r in c_rows]
                    ),
                    "mean_s2_leader_two_store_pct": _safe_mean(
                        [r.s2_leader_two_store_saving_pct for r in c_rows]
                    ),
                    "mean_s2_leader_multi_pct": _safe_mean(
                        [r.s2_leader_multi_saving_pct for r in c_rows]
                    ),
                    "mean_s2_economy_two_store_pct": _safe_mean(
                        [r.s2_economy_two_store_saving_pct for r in c_rows]
                    ),
                    "mean_s2_economy_multi_pct": _safe_mean(
                        [r.s2_economy_multi_saving_pct for r in c_rows]
                    ),
                    "mean_slot_poverty_penalty_pct": _safe_mean(
                        [r.slot_poverty_penalty_pct for r in c_rows]
                    ),
                    "mean_combined_max_saving_pct": _safe_mean(
                        [r.combined_max_saving_pct for r in c_rows]
                    ),
                    "mean_leader_sub_rate_pct": _safe_mean(
                        [r.leader_substitution_rate_pct for r in c_rows]
                    ),
                    "mean_economy_sub_rate_pct": _safe_mean(
                        [r.economy_substitution_rate_pct for r in c_rows]
                    ),
                    "period_leader_change_pct": lead_chg,
                    "period_economy_change_pct": econ_chg,
                }
            )

        # 6. S3 Automated Same-Brand / Same-Line Package-Size Pairs across all 11 cities (latest month)
        size_rows = con.execute(
            f"""
            WITH city_ean_agg AS (
                SELECT
                    city,
                    ean,
                    EXP(AVG(LN(price_list))) AS geo_price,
                    MIN(price_list) AS min_price,
                    EXP(AVG(LN(unit_price_list))) AS geo_unit_price,
                    MIN(unit_price_list) AS min_unit_price,
                    COUNT(DISTINCT store_code) AS stores_n
                FROM v_clean_prices
                WHERE {date_where}
                  AND price_date >= DATE '{latest_month_start.isoformat()}'
                  AND unit_price_list IS NOT NULL
                  AND unit_price_list > 0
                GROUP BY city, ean
            )
            SELECT
                c.city,
                c.ean,
                a.name,
                a.clean_description,
                a.brand_name,
                a.department,
                a.subcategory,
                a.package_amount,
                a.package_unit,
                c.geo_price,
                c.min_price,
                c.geo_unit_price,
                c.min_unit_price,
                c.stores_n
            FROM city_ean_agg c
            JOIN v_articles a ON c.ean = a.ean
            WHERE a.package_amount IS NOT NULL
              AND a.package_unit IS NOT NULL
            """
        ).fetchall()
        logger.info(
            "Computed S3 package-size aggregates (%d city-EAN rows)", len(size_rows)
        )

        arts_by_city: Dict[str, List[ArticleSizePrice]] = defaultdict(list)
        for row in size_rows:
            base_amt, base_unit = package_to_base_amount(float(row[7]), str(row[8]))
            if base_amt is None or base_unit not in ("kg", "L"):
                continue
            arts_by_city[str(row[0])].append(
                ArticleSizePrice(
                    ean=str(row[1]),
                    name=str(row[2] or ""),
                    clean_description=str(row[3] or ""),
                    brand_name=str(row[4] or ""),
                    department=str(row[5] or ""),
                    subcategory=str(row[6] or ""),
                    pkg_base_amount=base_amt,
                    base_unit=base_unit,
                    geo_mean_price=float(row[9]),
                    min_price=float(row[10]),
                    unit_price_geo=float(row[11]),
                    unit_price_min=float(row[12]),
                    stores_count=int(row[13]),
                )
            )

        pp_pairs_rows: List[Dict[str, Any]] = []
        pp_city_rows: List[Dict[str, Any]] = []
        for city in sorted(arts_by_city.keys()):
            pairs = evaluate_package_size_pairs(arts_by_city[city])
            for pr in pairs:
                pp_pairs_rows.append({"city": city, **dataclasses.asdict(pr)})
            pens = [pr.penalty_ref_pct for pr in pairs]
            n_p = len(pairs)
            pp_city_rows.append(
                {
                    "city": city,
                    "pairs_count": n_p,
                    "median_penalty_pct": round(float(np.median(pens)), 2)
                    if pens
                    else None,
                    "mean_penalty_pct": round(float(np.mean(pens)), 2)
                    if pens
                    else None,
                    "p75_penalty_pct": round(float(np.percentile(pens, 75)), 2)
                    if pens
                    else None,
                    "p90_penalty_pct": round(float(np.percentile(pens, 90)), 2)
                    if pens
                    else None,
                    "poverty_penalty_count": sum(
                        1 for pr in pairs if pr.is_poverty_penalty
                    ),
                    "poverty_penalty_share_pct": round(
                        100.0 * sum(1 for pr in pairs if pr.is_poverty_penalty) / n_p, 1
                    )
                    if n_p
                    else None,
                    "quantity_surcharge_count": sum(
                        1 for pr in pairs if pr.is_quantity_surcharge
                    ),
                    "quantity_surcharge_share_pct": round(
                        100.0
                        * sum(1 for pr in pairs if pr.is_quantity_surcharge)
                        / n_p,
                        1,
                    )
                    if n_p
                    else None,
                }
            )

        # 7. S4 Monthly Timing Strategies (Nominal Storable/Perishable & Detrended)
        timing_results: List[TimingStrategyResult] = []
        months_present = sorted({f"{d.year:04d}-{d.month:02d}" for d in all_dates})
        for city, c_rows in sorted(res_by_city.items()):
            for ym in months_present:
                m_rows = [
                    r
                    for r in c_rows
                    if f"{r.price_date.year:04d}-{r.price_date.month:02d}" == ym
                ]
                if len(m_rows) < 8:
                    continue
                specs_t = [
                    (
                        "leader_fallback",
                        "all",
                        [(r.price_date, r.leader_fallback_total) for r in m_rows],
                    ),
                    (
                        "leader_fallback",
                        "storable",
                        [(r.price_date, r.leader_storable_fallback) for r in m_rows],
                    ),
                    (
                        "leader_fallback",
                        "perishable",
                        [(r.price_date, r.leader_perishable_fallback) for r in m_rows],
                    ),
                    (
                        "economy_fallback",
                        "all",
                        [(r.price_date, r.economy_fallback_total) for r in m_rows],
                    ),
                    (
                        "economy_fallback",
                        "storable",
                        [(r.price_date, r.economy_storable_fallback) for r in m_rows],
                    ),
                    (
                        "economy_fallback",
                        "perishable",
                        [(r.price_date, r.economy_perishable_fallback) for r in m_rows],
                    ),
                    (
                        "agnostic_min",
                        "all",
                        [(r.price_date, r.agnostic_ref_total) for r in m_rows],
                    ),
                    (
                        "agnostic_min",
                        "storable",
                        [(r.price_date, r.agnostic_storable_total) for r in m_rows],
                    ),
                ]
                for b_lbl, sub_b, pts_raw in specs_t:
                    pts = [
                        DailyBasketPoint(d, float(v))
                        for d, v in pts_raw
                        if v is not None
                    ]
                    tr = evaluate_monthly_timing(
                        city=city,
                        year_month=ym,
                        basket_label=b_lbl,
                        sub_basket=sub_b,
                        series=pts,
                    )
                    if tr is not None:
                        timing_results.append(tr)
        timing_rows = [dataclasses.asdict(t) for t in timing_results]

        # 8. S5 Inter-Urban Commuter Arbitrage
        commuter_daily: List[CommuterDayResult] = []
        for corridor in COMMUTER_CORRIDORS:
            for d in all_dates:
                orig = by_day_city_res.get((d, corridor.origin_city))
                hub = by_day_city_res.get((d, corridor.hub_city))
                if orig is None or hub is None:
                    continue
                for tier in ("leader", "economy", "agnostic"):
                    commuter_daily.append(
                        evaluate_commuter_day(
                            corridor=corridor, origin=orig, hub=hub, basket_tier=tier
                        )
                    )
        commuter_daily_rows = [dataclasses.asdict(c) for c in commuter_daily]

        commuter_summary_rows: List[Dict[str, Any]] = []
        for corridor in COMMUTER_CORRIDORS:
            for tier in ("leader", "economy", "agnostic"):
                sub = [
                    c
                    for c in commuter_daily
                    if c.origin_city == corridor.origin_city
                    and c.hub_city == corridor.hub_city
                    and c.basket_tier == tier
                ]
                if not sub:
                    continue
                commuter_summary_rows.append(
                    {
                        "origin_city": corridor.origin_city,
                        "hub_city": corridor.hub_city,
                        "corridor_type": corridor.corridor_type,
                        "one_way_km": corridor.one_way_road_km,
                        "basket_tier": tier,
                        "days_compared": len(sub),
                        "mean_origin_cost_ars": _safe_mean(
                            [c.origin_cost_ars for c in sub]
                        ),
                        "mean_hub_single_ars": _safe_mean(
                            [c.hub_best_single_ars for c in sub]
                        ),
                        "mean_hub_two_store_ars": _safe_mean(
                            [c.hub_two_store_ars for c in sub]
                        ),
                        "mean_gross_saving_single_ars": _safe_mean(
                            [c.gross_saving_single_ars for c in sub]
                        ),
                        "mean_gross_saving_single_pct": _safe_mean(
                            [c.gross_saving_single_pct for c in sub]
                        ),
                        "bus_roundtrip_ars": corridor.default_bus_roundtrip_ars,
                        "fuel_roundtrip_ars": corridor.default_fuel_roundtrip_ars,
                        "mean_breakeven_bus_ars": _safe_mean(
                            [c.breakeven_spend_bus_ars for c in sub]
                        ),
                        "mean_breakeven_fuel_ars": _safe_mean(
                            [c.breakeven_spend_fuel_ars for c in sub]
                        ),
                        "mean_net_saving_biweekly_bus_ars": _safe_mean(
                            [c.net_saving_biweekly_bus_ars for c in sub]
                        ),
                        "mean_net_saving_monthly_bus_ars": _safe_mean(
                            [c.net_saving_monthly_bus_ars for c in sub]
                        ),
                        "mean_net_saving_monthly_fuel_ars": _safe_mean(
                            [c.net_saving_monthly_fuel_ars for c in sub]
                        ),
                        "mean_origin_matched_slots": _safe_mean(
                            [float(c.origin_matched_slots) for c in sub]
                        ),
                        "mean_hub_matched_slots": _safe_mean(
                            [float(c.hub_matched_slots) for c in sub]
                        ),
                    }
                )

        # 9. ECONOMETRIC ENGINE — Models 1, 2, 3 + Non-Parametric Robustness
        # Model 1a: Two-way clustered FE on balanced slot panel (items present >=80% of days in month)
        logger.info("Running Model 1a/1b balanced panel FE regressions...")
        m1_panel_rows = con.execute(
            f"""
            WITH month_days AS (
                SELECT strftime(price_date, '%Y-%m') AS ym, COUNT(DISTINCT price_date) AS m_days
                FROM v_clean_prices
                WHERE {date_where}
                GROUP BY 1
            ),
            slot_obs AS (
                SELECT
                    p.price_date,
                    strftime(p.price_date, '%Y-%m') AS ym,
                    p.city,
                    p.store_code,
                    p.chain_name,
                    p.ean,
                    p.price_list,
                    COALESCE(fc.partial_feed_day, FALSE) AS partial_feed_day
                FROM v_clean_prices p
                JOIN tmp_slot_map m ON p.ean = m.ean
                LEFT JOIN v_feed_completeness fc
                  ON p.price_date = fc.price_date
                 AND p.city = fc.city
                 AND p.chain_name = fc.chain_name
                WHERE {date_where_p}
            ),
            balanced_keys AS (
                SELECT s.ym, s.store_code, s.ean
                FROM slot_obs s
                JOIN month_days md ON s.ym = md.ym
                GROUP BY s.ym, s.store_code, s.ean, md.m_days
                HAVING COUNT(DISTINCT s.price_date) >= 0.80 * md.m_days
            )
            SELECT s.price_date, s.store_code, s.ean, s.price_list, s.city, s.partial_feed_day
            FROM slot_obs s
            JOIN balanced_keys bk
              ON s.ym = bk.ym AND s.store_code = bk.store_code AND s.ean = bk.ean
            """
        ).fetchall()

        m1_prov = _run_dom_fe_on_rows(
            model_name="model1a_provincial_list_logprice",
            rows=[(r[0], r[1], r[2], r[3]) for r in m1_panel_rows],
            is_log_outcome=True,
        )
        m1_prov_no_partial = _run_dom_fe_on_rows(
            model_name="model1a_provincial_no_partial_feeds",
            rows=[(r[0], r[1], r[2], r[3]) for r in m1_panel_rows if not r[5]],
            is_log_outcome=True,
        )

        # Per-city Model 1a with Holm-Bonferroni adjustment across cities
        rows_by_city_m1: Dict[str, List[Tuple[Any, ...]]] = defaultdict(list)
        for m1_row in m1_panel_rows:
            rows_by_city_m1[str(m1_row[4])].append(
                (m1_row[0], m1_row[1], m1_row[2], m1_row[3])
            )
        m1_by_city: Dict[str, Dict[str, Any]] = {}
        city_order_p: List[Tuple[str, float]] = []
        for city, crows in sorted(rows_by_city_m1.items()):
            cres = _run_dom_fe_on_rows(
                model_name=f"model1a_city_{city}",
                rows=crows,
                is_log_outcome=True,
            )
            if cres is not None:
                m1_by_city[city] = _fe_to_dict(cres)
                if cres.joint_wald_p is not None:
                    city_order_p.append((city, cres.joint_wald_p))
        if city_order_p:
            adj = holm_bonferroni([p for _, p in city_order_p])
            for (city, _), padj in zip(city_order_p, adj):
                m1_by_city[city]["joint_wald_p_holm"] = padj

        # Model 1b: Fine Day-of-Month (1..31) Detrended Residual Profile (computed via DuckDB linear detrending)
        dom_profile_raw = con.execute(
            f"""
            WITH slot_obs AS (
                SELECT
                    p.price_date,
                    EXTRACT(DAY FROM p.price_date)::INTEGER AS dom,
                    EXTRACT(ISODOW FROM p.price_date)::INTEGER AS dow,
                    strftime(p.price_date, '%Y-%m') AS ym,
                    p.store_code,
                    p.ean,
                    LN(p.price_list) AS lnp
                FROM v_clean_prices p
                JOIN tmp_slot_map m ON p.ean = m.ean
                WHERE {date_where_p}
            ),
            grp AS (
                SELECT
                    ym, store_code, ean,
                    COUNT(*) AS n_g,
                    AVG(dom) AS mean_d,
                    AVG(lnp) AS mean_y,
                    REGR_SLOPE(lnp, dom) AS slope_g
                FROM slot_obs
                GROUP BY ym, store_code, ean
                HAVING COUNT(*) >= 15
            ),
            resids AS (
                SELECT
                    s.price_date,
                    s.dom,
                    s.dow,
                    100.0 * (s.lnp - (g.mean_y + COALESCE(g.slope_g, 0.0) * (s.dom - g.mean_d))) AS resid_pct
                FROM slot_obs s
                JOIN grp g ON s.ym = g.ym AND s.store_code = g.store_code AND s.ean = g.ean
            ),
            dow_adj AS (
                SELECT dow, AVG(resid_pct) AS dow_mean FROM resids GROUP BY dow
            ),
            daily_means AS (
                SELECT
                    r.price_date,
                    r.dom,
                    AVG(r.resid_pct - da.dow_mean) AS day_mean_pct,
                    COUNT(*) AS n_obs
                FROM resids r
                JOIN dow_adj da ON r.dow = da.dow
                GROUP BY r.price_date, r.dom
            )
            SELECT
                dom,
                COUNT(*) AS date_replications,
                SUM(n_obs) AS total_obs,
                ROUND(AVG(day_mean_pct), 4) AS mean_detrended_pct,
                ROUND(COALESCE(STDDEV_SAMP(day_mean_pct), 0.0), 4) AS sd_across_dates
            FROM daily_means
            GROUP BY dom
            ORDER BY dom
            """
        ).fetchall()

        dom_profile_rows: List[Dict[str, Any]] = []
        for dom, reps, n_obs, mean_pct, sd_d in dom_profile_raw:
            se = (float(sd_d) / math.sqrt(int(reps))) if int(reps) > 1 else 0.0
            dom_profile_rows.append(
                {
                    "day_of_month": int(dom),
                    "date_replications": int(reps),
                    "total_obs": int(n_obs),
                    "mean_detrended_pct": float(mean_pct),
                    "se_pct": round(se, 4),
                    "ci_low_95_pct": round(float(mean_pct) - 1.96 * se, 4),
                    "ci_high_95_pct": round(float(mean_pct) + 1.96 * se, 4),
                }
            )

        # Model 2: Price-Reset Hazard & Conditional Reset Size (materialize single pass in DuckDB!)
        logger.info(
            "Running Model 2 price-reset hazard pass across full clean catalog..."
        )
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE tmp_consec_agg AS
            WITH seq AS (
                SELECT
                    price_date,
                    EXTRACT(DAY FROM price_date)::INTEGER AS dom,
                    EXTRACT(ISODOW FROM price_date)::INTEGER AS dow,
                    CASE
                        WHEN EXTRACT(DAY FROM price_date) <= 5 THEN 'days_01_05'
                        WHEN EXTRACT(DAY FROM price_date) <= 15 THEN 'days_06_15'
                        WHEN EXTRACT(DAY FROM price_date) <= 25 THEN 'days_16_25'
                        ELSE 'days_26_31'
                    END AS payday_bucket,
                    city,
                    chain_name,
                    price_list,
                    LAG(price_date) OVER (PARTITION BY store_code, ean ORDER BY price_date) AS prev_date,
                    LAG(price_list) OVER (PARTITION BY store_code, ean ORDER BY price_date) AS prev_price
                FROM v_clean_prices
                WHERE {date_where}
            ),
            consec AS (
                SELECT
                    price_date, dom, dow, payday_bucket, city, chain_name,
                    CASE WHEN price_list > prev_price * 1.0001 THEN 1 ELSE 0 END AS is_hike,
                    CASE WHEN price_list < prev_price * 0.9999 THEN 1 ELSE 0 END AS is_cut,
                    100.0 * (price_list - prev_price) / prev_price AS pct_chg
                FROM seq
                WHERE prev_price IS NOT NULL
                  AND prev_price > 0
                  AND date_diff('day', prev_date, price_date) = 1
            )
            SELECT
                price_date,
                dom,
                dow,
                payday_bucket,
                city,
                chain_name,
                COUNT(*) AS consec_obs,
                SUM(is_hike) AS hike_cnt,
                SUM(is_cut) AS cut_cnt,
                SUM(CASE WHEN is_hike = 1 THEN pct_chg ELSE 0.0 END) AS hike_pct_sum,
                SUM(CASE WHEN is_cut = 1 THEN pct_chg ELSE 0.0 END) AS cut_pct_sum,
                MEDIAN(CASE WHEN is_hike = 1 THEN pct_chg END) AS med_hike_pct
            FROM consec
            GROUP BY price_date, dom, dow, payday_bucket, city, chain_name
            """
        )

        hazard_bucket_raw = con.execute(
            """
            SELECT
                payday_bucket,
                SUM(consec_obs) AS consec_obs,
                COUNT(DISTINCT price_date) AS dates_n,
                ROUND(100.0 * SUM(hike_cnt) / NULLIF(SUM(consec_obs), 0), 3) AS hike_prob_pct,
                ROUND(100.0 * SUM(cut_cnt) / NULLIF(SUM(consec_obs), 0), 3) AS cut_prob_pct,
                ROUND(SUM(hike_pct_sum) / NULLIF(SUM(hike_cnt), 0), 2) AS mean_hike_size_pct,
                ROUND(MEDIAN(med_hike_pct), 2) AS median_hike_size_pct,
                ROUND(SUM(cut_pct_sum) / NULLIF(SUM(cut_cnt), 0), 2) AS mean_cut_size_pct
            FROM tmp_consec_agg
            GROUP BY payday_bucket
            ORDER BY payday_bucket
            """
        ).fetchall()

        hazard_dom_raw = con.execute(
            """
            SELECT
                dom,
                SUM(consec_obs) AS consec_obs,
                COUNT(DISTINCT price_date) AS dates_n,
                ROUND(100.0 * SUM(hike_cnt) / NULLIF(SUM(consec_obs), 0), 3) AS hike_prob_pct,
                ROUND(100.0 * SUM(cut_cnt) / NULLIF(SUM(consec_obs), 0), 3) AS cut_prob_pct,
                ROUND(SUM(hike_pct_sum) / NULLIF(SUM(hike_cnt), 0), 2) AS mean_hike_size_pct,
                ROUND(SUM(cut_pct_sum) / NULLIF(SUM(cut_cnt), 0), 2) AS mean_cut_size_pct
            FROM tmp_consec_agg
            GROUP BY dom
            ORDER BY dom
            """
        ).fetchall()

        hazard_dow_raw = con.execute(
            """
            SELECT
                dow,
                SUM(consec_obs) AS consec_obs,
                COUNT(DISTINCT price_date) AS dates_n,
                ROUND(100.0 * SUM(hike_cnt) / NULLIF(SUM(consec_obs), 0), 3) AS hike_prob_pct,
                ROUND(100.0 * SUM(cut_cnt) / NULLIF(SUM(consec_obs), 0), 3) AS cut_prob_pct,
                ROUND(SUM(hike_pct_sum) / NULLIF(SUM(hike_cnt), 0), 2) AS mean_hike_size_pct,
                ROUND(SUM(cut_pct_sum) / NULLIF(SUM(cut_cnt), 0), 2) AS mean_cut_size_pct
            FROM tmp_consec_agg
            GROUP BY dow
            ORDER BY dow
            """
        ).fetchall()

        hazard_daily_chain = con.execute(
            """
            SELECT
                price_date,
                chain_name,
                city,
                SUM(hike_cnt)::DOUBLE / NULLIF(SUM(consec_obs), 0) AS hike_rate,
                SUM(cut_cnt)::DOUBLE / NULLIF(SUM(consec_obs), 0) AS cut_rate
            FROM tmp_consec_agg
            GROUP BY price_date, chain_name, city
            """
        ).fetchall()

        m2_hike_fe = _run_dom_fe_on_rows(
            model_name="model2_hike_hazard_fe",
            rows=[(r[0], r[1], r[2], r[3]) for r in hazard_daily_chain],
            is_log_outcome=False,
        )
        m2_cut_fe = _run_dom_fe_on_rows(
            model_name="model2_cut_hazard_fe",
            rows=[(r[0], r[1], r[2], r[4]) for r in hazard_daily_chain],
            is_log_outcome=False,
        )

        hazard_all_rows: List[Dict[str, Any]] = []
        for hb in hazard_bucket_raw:
            hazard_all_rows.append(
                {
                    "dimension": "payday_bucket",
                    "key": str(hb[0]),
                    "key_num": PAYDAY_BUCKETS.index(str(hb[0])) + 1
                    if str(hb[0]) in PAYDAY_BUCKETS
                    else 0,
                    "label": str(hb[0]),
                    "consec_obs": int(hb[1]),
                    "dates_n": int(hb[2]),
                    "hike_prob_pct": float(hb[3]),
                    "cut_prob_pct": float(hb[4]),
                    "mean_hike_size_pct": float(hb[5]) if hb[5] is not None else None,
                    "median_hike_size_pct": float(hb[6]) if hb[6] is not None else None,
                    "mean_cut_size_pct": float(hb[7]) if hb[7] is not None else None,
                }
            )
        hazard_dom_rows = [
            {
                "dimension": "day_of_month",
                "key": f"dom_{int(r[0]):02d}",
                "key_num": int(r[0]),
                "label": str(int(r[0])),
                "consec_obs": int(r[1]),
                "dates_n": int(r[2]),
                "hike_prob_pct": float(r[3]),
                "cut_prob_pct": float(r[4]),
                "mean_hike_size_pct": float(r[5]) if r[5] is not None else None,
                "median_hike_size_pct": None,
                "mean_cut_size_pct": float(r[6]) if r[6] is not None else None,
            }
            for r in hazard_dom_raw
        ]
        hazard_dow_rows = [
            {
                "dimension": "day_of_week",
                "key": f"dow_{int(r[0])}",
                "key_num": int(r[0]),
                "label": _DOW_ES[int(r[0]) - 1],
                "consec_obs": int(r[1]),
                "dates_n": int(r[2]),
                "hike_prob_pct": float(r[3]),
                "cut_prob_pct": float(r[4]),
                "mean_hike_size_pct": float(r[5]) if r[5] is not None else None,
                "median_hike_size_pct": None,
                "mean_cut_size_pct": float(r[6]) if r[6] is not None else None,
            }
            for r in hazard_dow_raw
        ]
        hazard_all_rows.extend(hazard_dom_rows)
        hazard_all_rows.extend(hazard_dow_rows)

        # Model 3: SEPA Promo1 Cycles — STRICTLY RESTRICTED TO REPORTING BANNERS (single materialized pass!)
        logger.info("Running Model 3 SEPA promo1 cycle pass on reporting chains...")
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE tmp_promo_agg AS
            SELECT
                p.price_date,
                EXTRACT(ISODOW FROM p.price_date)::INTEGER AS dow,
                CASE
                    WHEN EXTRACT(DAY FROM p.price_date) <= 5 THEN 'days_01_05'
                    WHEN EXTRACT(DAY FROM p.price_date) <= 15 THEN 'days_06_15'
                    WHEN EXTRACT(DAY FROM p.price_date) <= 25 THEN 'days_16_25'
                    ELSE 'days_26_31'
                END AS payday_bucket,
                p.store_code,
                p.chain_name,
                COUNT(*) AS total_obs,
                SUM(CASE WHEN p.promo1_price IS NOT NULL THEN 1 ELSE 0 END) AS promo_cnt,
                SUM(CASE WHEN p.promo1_type = 'unconditional' THEN 1 ELSE 0 END) AS uncond_cnt,
                SUM(CASE WHEN p.promo1_type = 'multi_unit_conditional' THEN 1 ELSE 0 END) AS multi_cnt,
                SUM(
                    CASE
                        WHEN p.promo1_price IS NOT NULL AND p.price_list > 0
                        THEN 100.0 * (1.0 - p.promo1_price / p.price_list)
                        ELSE 0.0
                    END
                ) AS discount_pct_sum
            FROM v_clean_prices p
            JOIN v_stores s ON p.store_code = s.store_code
            WHERE s.reports_promo1 = TRUE
              AND {date_where_p}
            GROUP BY 1, 2, 3, 4, 5
            """
        )

        promo_bucket_raw = con.execute(
            """
            SELECT
                payday_bucket,
                SUM(total_obs) AS total_obs,
                COUNT(DISTINCT price_date) AS dates_n,
                ROUND(100.0 * SUM(promo_cnt) / NULLIF(SUM(total_obs), 0), 3) AS promo_incidence_pct,
                ROUND(100.0 * SUM(uncond_cnt) / NULLIF(SUM(total_obs), 0), 3) AS uncond_incidence_pct,
                ROUND(100.0 * SUM(multi_cnt) / NULLIF(SUM(total_obs), 0), 3) AS multi_unit_incidence_pct,
                ROUND(SUM(discount_pct_sum) / NULLIF(SUM(promo_cnt), 0), 2) AS mean_discount_pct
            FROM tmp_promo_agg
            GROUP BY payday_bucket
            ORDER BY payday_bucket
            """
        ).fetchall()

        promo_dow_raw = con.execute(
            """
            SELECT
                dow,
                SUM(total_obs) AS total_obs,
                COUNT(DISTINCT price_date) AS dates_n,
                ROUND(100.0 * SUM(promo_cnt) / NULLIF(SUM(total_obs), 0), 3) AS promo_incidence_pct,
                ROUND(100.0 * SUM(uncond_cnt) / NULLIF(SUM(total_obs), 0), 3) AS uncond_incidence_pct,
                ROUND(100.0 * SUM(multi_cnt) / NULLIF(SUM(total_obs), 0), 3) AS multi_unit_incidence_pct,
                ROUND(SUM(discount_pct_sum) / NULLIF(SUM(promo_cnt), 0), 2) AS mean_discount_pct
            FROM tmp_promo_agg
            GROUP BY dow
            ORDER BY dow
            """
        ).fetchall()

        promo_daily_store = con.execute(
            """
            SELECT
                price_date,
                store_code,
                chain_name,
                promo_cnt::DOUBLE / NULLIF(total_obs, 0) AS promo_rate,
                CASE WHEN promo_cnt > 0 THEN discount_pct_sum / promo_cnt ELSE NULL END AS avg_disc
            FROM tmp_promo_agg
            """
        ).fetchall()

        m3_promo_inc_fe = _run_dom_fe_on_rows(
            model_name="model3_promo_incidence_reporting_chains",
            rows=[(r[0], r[1], r[2], r[3]) for r in promo_daily_store],
            is_log_outcome=False,
        )
        m3_promo_depth_fe = _run_dom_fe_on_rows(
            model_name="model3_promo_depth_reporting_chains",
            rows=[
                (r[0], r[1], r[2], r[4]) for r in promo_daily_store if r[4] is not None
            ],
            is_log_outcome=False,
        )

        short_b = {
            "days_01_05": "Días 1–5",
            "days_06_15": "Días 6–15",
            "days_16_25": "Días 16–25",
            "days_26_31": "Días 26–31",
        }
        promo_bucket_rows = [
            {
                "dimension": "payday_bucket",
                "key": str(r[0]),
                "bucket_short": short_b.get(str(r[0]), str(r[0])),
                "dow_label": "",
                "total_obs": int(r[1]),
                "dates_n": int(r[2]),
                "promo_incidence_pct": float(r[3]),
                "uncond_incidence_pct": float(r[4]),
                "multi_unit_incidence_pct": float(r[5]),
                "mean_discount_pct": float(r[6]) if r[6] is not None else None,
            }
            for r in promo_bucket_raw
        ]
        promo_dow_rows = [
            {
                "dimension": "day_of_week",
                "key": f"dow_{int(r[0])}",
                "bucket_short": "",
                "dow_label": _DOW_ES[int(r[0]) - 1],
                "total_obs": int(r[1]),
                "dates_n": int(r[2]),
                "promo_incidence_pct": float(r[3]),
                "uncond_incidence_pct": float(r[4]),
                "multi_unit_incidence_pct": float(r[5]),
                "mean_discount_pct": float(r[6]) if r[6] is not None else None,
            }
            for r in promo_dow_raw
        ]

        # Non-parametric Kruskal-Wallis & Friedman checks on monthly-detrended daily basket totals
        city_bucket_means: Dict[str, Dict[str, float]] = {}
        kw_by_city: Dict[str, Dict[str, Any]] = {}
        for city, c_rows in sorted(res_by_city.items()):
            bkt_vals: Dict[str, List[float]] = defaultdict(list)
            for ym in months_present:
                kw_pts = [
                    (rec.price_date, float(rec.leader_fallback_total))
                    for rec in c_rows
                    if f"{rec.price_date.year:04d}-{rec.price_date.month:02d}" == ym
                    and rec.leader_fallback_total is not None
                ]
                if len(kw_pts) < 8:
                    continue
                d_arr = np.array([p[0].day for p in kw_pts], dtype=np.float64)
                v_arr = np.array([p[1] for p in kw_pts], dtype=np.float64)
                slope, intercept = np.polyfit(d_arr, v_arr, 1)
                fit = intercept + slope * d_arr
                resid = 100.0 * (v_arr - fit) / fit
                for (d_pt, _), r_val in zip(kw_pts, resid):
                    bkt_vals[assign_payday_bucket(d_pt)].append(float(r_val))
            kw_res = kruskal_wallis_buckets(f"leader_detrended_{city}", bkt_vals)
            kw_by_city[city] = dataclasses.asdict(kw_res)
            if all(bkt_vals.get(b) for b in PAYDAY_BUCKETS):
                city_bucket_means[city] = {
                    b: float(np.mean(bkt_vals[b])) for b in PAYDAY_BUCKETS
                }
        friedman_res = friedman_city_buckets(
            "chubut_11_cities_leader", city_bucket_means
        )

        # 10. Data Quality Audit Tables
        dq_summary_raw = con.execute(
            f"""
            SELECT
                reason,
                COUNT(*) AS flagged_rows,
                COUNT(DISTINCT price_date) AS affected_dates,
                COUNT(DISTINCT city) AS affected_cities,
                ROUND(MIN(ratio), 4) AS min_ratio,
                ROUND(MAX(ratio), 4) AS max_ratio
            FROM v_dq_anomalies
            WHERE {date_where}
            GROUP BY reason
            ORDER BY flagged_rows DESC
            """
        ).fetchall()
        dq_summary_rows = [
            {
                "reason": str(r[0]),
                "flagged_rows": int(r[1]),
                "affected_dates": int(r[2]),
                "affected_cities": int(r[3]),
                "min_ratio": float(r[4]),
                "max_ratio": float(r[5]),
            }
            for r in dq_summary_raw
        ]

        corrupt_zips_count = int(
            con.execute(
                f"SELECT COUNT(*) FROM v_ingest_audit WHERE status = 'CORRUPT_ZIP' AND {date_where}"
            ).fetchone()[0]  # type: ignore[index]
        )
        total_raw_rows = int(
            con.execute(
                f"SELECT COUNT(*) FROM v_raw_prices WHERE {date_where}"
            ).fetchone()[0]  # type: ignore[index]
        )
        total_clean_rows = int(
            con.execute(
                f"SELECT COUNT(*) FROM v_clean_prices WHERE {date_where}"
            ).fetchone()[0]  # type: ignore[index]
        )

        feed_summary_raw = con.execute(
            f"""
            SELECT
                city,
                chain_name,
                COUNT(*) AS days_present,
                SUM(CASE WHEN partial_feed_day THEN 1 ELSE 0 END) AS partial_feed_days,
                ROUND(MIN(ean_coverage_ratio), 3) AS min_coverage_ratio,
                ROUND(MEDIAN(eans_reported), 0) AS median_eans
            FROM v_feed_completeness
            WHERE {date_where}
            GROUP BY city, chain_name
            ORDER BY city, chain_name
            """
        ).fetchall()
        feed_summary_rows = [
            {
                "city": str(r[0]),
                "chain_name": str(r[1]),
                "days_present": int(r[2]),
                "partial_feed_days": int(r[3]),
                "min_coverage_ratio": float(r[4]) if r[4] is not None else None,
                "median_eans": int(r[5]) if r[5] is not None else 0,
            }
            for r in feed_summary_raw
        ]

        # Sample of top 200 individual DQ anomalies for human auditability
        dq_sample_raw = con.execute(
            f"""
            SELECT price_date, city, chain_name, store_code, ean, reason,
                   observed_price, baseline_price, ratio
            FROM v_dq_anomalies
            WHERE {date_where}
            ORDER BY ABS(LN(GREATEST(ratio, 0.0001))) DESC
            LIMIT 200
            """
        ).fetchall()
        dq_audit_rows = [
            {
                "price_date": r[0],
                "city": str(r[1]),
                "chain_name": str(r[2]),
                "store_code": str(r[3]),
                "ean": str(r[4]),
                "reason": str(r[5]),
                "observed_price": float(r[6]),
                "baseline_price": float(r[7]),
                "ratio": float(r[8]),
            }
            for r in dq_sample_raw
        ]
    finally:
        con.close()

    # 11. Write all frozen tables
    _write_csv(tables_dir / "city_daily_strategies.csv", daily_strategy_rows)
    _write_csv(tables_dir / "city_monthly_summary.csv", city_summary_rows)
    _write_csv(tables_dir / "store_price_index.csv", store_index_rows)
    _write_csv(tables_dir / "uniform_pricing_check.csv", uniform_pricing_rows)
    _write_csv(tables_dir / "poverty_penalty_pairs.csv", pp_pairs_rows)
    _write_csv(tables_dir / "poverty_penalty_city_summary.csv", pp_city_rows)
    _write_csv(tables_dir / "timing_strategies.csv", timing_rows)
    _write_csv(tables_dir / "commuter_arbitrage.csv", commuter_daily_rows)
    _write_csv(tables_dir / "commuter_summary.csv", commuter_summary_rows)
    _write_csv(tables_dir / "dom_profile_1_31.csv", dom_profile_rows)
    _write_csv(tables_dir / "price_reset_hazard.csv", hazard_all_rows)
    _write_csv(tables_dir / "promo_cycles.csv", promo_bucket_rows + promo_dow_rows)
    _write_csv(tables_dir / "data_quality_summary.csv", dq_summary_rows)
    _write_csv(tables_dir / "data_quality_audit.csv", dq_audit_rows)
    _write_csv(tables_dir / "feed_completeness_summary.csv", feed_summary_rows)

    econometrics_payload: Dict[str, Any] = {
        "power": dataclasses.asdict(power),
        "promo_reporting_chains": promo_reporting_chains,
        "promo_non_reporting_chains": non_promo_chains,
        "model1a_provincial": _fe_to_dict(m1_prov) if m1_prov else None,
        "model1a_provincial_no_partial_feeds": _fe_to_dict(m1_prov_no_partial)
        if m1_prov_no_partial
        else None,
        "model1a_by_city": m1_by_city,
        "model2_hike_hazard_fe": _fe_to_dict(m2_hike_fe) if m2_hike_fe else None,
        "model2_cut_hazard_fe": _fe_to_dict(m2_cut_fe) if m2_cut_fe else None,
        "model3_promo_incidence_fe": _fe_to_dict(m3_promo_inc_fe)
        if m3_promo_inc_fe
        else None,
        "model3_promo_depth_fe": _fe_to_dict(m3_promo_depth_fe)
        if m3_promo_depth_fe
        else None,
        "non_parametric_kruskal_by_city": kw_by_city,
        "non_parametric_friedman_chubut": dataclasses.asdict(friedman_res),
    }
    econ_json_path = tables_dir / "dom_econometrics.json"
    econ_json_path.write_text(
        json.dumps(econometrics_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # 12. Render deterministic charts
    charts = _render_charts(
        charts_dir=charts_dir,
        city_summary_rows=city_summary_rows,
        daily_strategy_rows=daily_strategy_rows,
        dom_profile_rows=dom_profile_rows,
        hazard_dom_rows=hazard_dom_rows,
        hazard_dow_rows=hazard_dow_rows,
        promo_dow_rows=promo_dow_rows,
        promo_bucket_rows=promo_bucket_rows,
        pp_city_rows=pp_city_rows,
        commuter_summary_rows=commuter_summary_rows,
    )

    # 13. Build KPI Registry & Cryptographic Checksums in manifest.json
    table_checksums: Dict[str, str] = {}
    for tf in sorted(tables_dir.glob("*")):
        if tf.is_file():
            rel = tf.relative_to(pkg_dir).as_posix()
            table_checksums[rel] = _sha256_file(tf)

    kpi_registry: Dict[str, Any] = {
        "power.status": power.power_status,
        "power.total_days": power.total_days,
        "power.distinct_months": power.distinct_months,
        "power.complete_months": power.complete_months,
        "power.first_date": power.first_date,
        "power.last_date": power.last_date,
        "dq.total_raw_rows": total_raw_rows,
        "dq.total_clean_rows": total_clean_rows,
        "dq.excluded_rows": total_raw_rows - total_clean_rows,
        "dq.corrupt_zips": corrupt_zips_count,
        "catalog.cities_count": len(city_summary_rows),
        "catalog.stores_count": len(stores_map),
        "catalog.slots_count": len(slots),
        "catalog.slot_eans_mapped": len(slot_eans_list),
        "promo.reporting_chains_count": len(promo_reporting_chains),
        "promo.non_reporting_chains_count": len(non_promo_chains),
        "prov.mean_s1_brand_saving_pct": _safe_mean(
            [r["mean_s1_brand_saving_pct"] for r in city_summary_rows]
        ),
        "prov.mean_s1_agnostic_saving_pct": _safe_mean(
            [r["mean_s1_agnostic_saving_pct"] for r in city_summary_rows]
        ),
        "prov.mean_s2_leader_two_store_pct": _safe_mean(
            [r["mean_s2_leader_two_store_pct"] for r in city_summary_rows]
        ),
        "prov.mean_s2_economy_two_store_pct": _safe_mean(
            [r["mean_s2_economy_two_store_pct"] for r in city_summary_rows]
        ),
        "prov.total_pp_pairs": sum(int(r["pairs_count"]) for r in pp_city_rows),
        "prov.median_pp_penalty_pct": _safe_median(
            [r["median_penalty_pct"] for r in pp_city_rows]
        ),
        "prov.mean_qs_share_pct": _safe_mean(
            [r["quantity_surcharge_share_pct"] for r in pp_city_rows]
        ),
        "econ.m1_n_obs": m1_prov.n_obs if m1_prov else 0,
        "econ.m1_joint_f": m1_prov.joint_wald_f if m1_prov else None,
        "econ.m1_joint_p": m1_prov.joint_wald_p if m1_prov else None,
        "econ.m2_hike_joint_f": m2_hike_fe.joint_wald_f if m2_hike_fe else None,
        "econ.m2_hike_joint_p": m2_hike_fe.joint_wald_p if m2_hike_fe else None,
        "econ.m2_mon_hike_pct": next(
            (r["hike_prob_pct"] for r in hazard_dow_rows if r.get("key_num") == 1),
            None,
        ),
        "econ.m2_thu_cut_pct": next(
            (r["cut_prob_pct"] for r in hazard_dow_rows if r.get("key_num") == 4),
            None,
        ),
        "econ.m3_promo_inc_joint_f": m3_promo_inc_fe.joint_wald_f
        if m3_promo_inc_fe
        else None,
        "econ.m3_promo_inc_joint_p": m3_promo_inc_fe.joint_wald_p
        if m3_promo_inc_fe
        else None,
        "econ.m3_promo_depth_joint_p": m3_promo_depth_fe.joint_wald_p
        if m3_promo_depth_fe
        else None,
        "econ.friedman_stat": friedman_res.statistic,
        "econ.friedman_p": friedman_res.p_value,
    }
    for cs_row in city_summary_rows:
        slug = (
            str(cs_row["city"])
            .lower()
            .replace(" ", "_")
            .replace("ó", "o")
            .replace("í", "i")
        )
        kpi_registry[f"city.{slug}.leader_ars"] = cs_row["mean_leader_fallback_ars"]
        kpi_registry[f"city.{slug}.economy_ars"] = cs_row["mean_economy_fallback_ars"]
        kpi_registry[f"city.{slug}.agnostic_ars"] = cs_row["mean_agnostic_ref_ars"]
        kpi_registry[f"city.{slug}.s1_brand_saving_pct"] = cs_row[
            "mean_s1_brand_saving_pct"
        ]
        kpi_registry[f"city.{slug}.census_index"] = cs_row["census_index_chubut100"]

    for cm_row in commuter_summary_rows:
        if cm_row["basket_tier"] == "leader":
            slug = (
                f"{cm_row['origin_city']}_to_{cm_row['hub_city']}".lower()
                .replace(" ", "_")
                .replace("ó", "o")
            )
            kpi_registry[f"commuter.{slug}.gross_pct"] = cm_row[
                "mean_gross_saving_single_pct"
            ]
            kpi_registry[f"commuter.{slug}.net_monthly_bus_ars"] = cm_row[
                "mean_net_saving_monthly_bus_ars"
            ]

    manifest: Dict[str, Any] = {
        "schema_version": "1.0",
        "layer": "A_DATA_PACKAGE",
        "period_label": period_label,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_sha": _git_sha(repo_root or Path.cwd()),
        "history_duckdb_path": str(db_path),
        "slots_yaml_path": str(slots_yaml_path.expanduser().resolve()),
        "power": dataclasses.asdict(power),
        "table_checksums": table_checksums,
        "charts": [f"charts/{c.name}" for c in charts],
        "kpi_registry": kpi_registry,
    }
    manifest_path = pkg_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    explorer_path = pkg_dir / "data_explorer.html"
    _render_data_explorer_html(
        output_path=explorer_path,
        period_label=period_label,
        manifest=manifest,
        city_summary_rows=city_summary_rows,
        pp_city_rows=pp_city_rows,
        commuter_summary_rows=commuter_summary_rows,
        charts=charts,
    )

    return DataPackageResult(
        period_label=period_label,
        package_dir=pkg_dir,
        manifest_path=manifest_path,
        explorer_html_path=explorer_path,
        tables_count=len(table_checksums),
        charts_count=len(charts),
        power_status=power.power_status,
    )
