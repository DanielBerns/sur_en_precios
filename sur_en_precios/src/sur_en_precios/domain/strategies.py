"""Pure domain engine for day-by-day Chubut household shopping strategies (S1–S5).

All strategy comparisons operate strictly on clean list prices to avoid
asymmetric SEPA promo-reporting bias across supermarket banners.
"""

from __future__ import annotations

import logging
import math
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from sur_en_precios.domain.data_quality import (
    CHUBUT_CITY_METADATA,
    CommuterCorridor,
    haversine_km,
)
from sur_en_precios.domain.normalizers import strip_accents
from sur_en_precios.domain.product_slots import ProductSlotSpec

logger = logging.getLogger(__name__)

__all__ = [
    "ArticleSizePrice",
    "CommuterDayResult",
    "DailyBasketPoint",
    "DailyCityStrategyResult",
    "PackageSizePair",
    "SlotOffer",
    "StoreInfo",
    "TimingStrategyResult",
    "evaluate_city_day_strategies",
    "evaluate_commuter_day",
    "evaluate_monthly_timing",
    "evaluate_package_size_pairs",
]

_SIZE_STRIP_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:ml|cc|cm3|lt|ltr|l|kg|kgr|gr|grm|g|u|un|uni|cu)\b|"
    r"\bx\s*\d+(?:[.,]\d+)?\s*(?:ml|cc|cm3|lt|l|kg|gr|g|u|un)?\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class StoreInfo:
    store_code: str
    chain_name: str
    branch_name: str
    city: str
    latitude: Optional[float]
    longitude: Optional[float]


@dataclass(frozen=True)
class SlotOffer:
    store_code: str
    ean: str
    price_list: float
    unit_price: Optional[float]
    pkg_base_amount: Optional[float]


@dataclass(frozen=True)
class DailyCityStrategyResult:
    """Comprehensive day-by-day strategy metrics for one city on one date (list prices)."""

    price_date: date
    city: str
    city_tier: str
    is_multi_chain: bool
    active_stores: int
    active_chains: int
    total_slots: int

    # S1 & S2 — Leader Brand (Canasta A)
    leader_matched_strict: int
    leader_complete_strict: bool
    leader_ref_strict: Optional[float]
    leader_best_single_strict: Optional[float]
    leader_best_single_store: Optional[str]
    leader_worst_single_strict: Optional[float]
    leader_anchor_la_anonima: Optional[float]
    leader_two_store_opt: Optional[float]
    leader_two_store_pair: Optional[str]
    leader_two_store_dist_km: Optional[float]
    leader_multi_opt_strict: Optional[float]
    leader_fallback_total: Optional[float]
    leader_substitution_count: int
    leader_substitution_rate_pct: float
    leader_storable_fallback: Optional[float]
    leader_perishable_fallback: Optional[float]

    # S1 & S2 — Economy Brand (Canasta B)
    economy_matched_strict: int
    economy_complete_strict: bool
    economy_ref_strict: Optional[float]
    economy_best_single_strict: Optional[float]
    economy_best_single_store: Optional[str]
    economy_worst_single_strict: Optional[float]
    economy_anchor_la_anonima: Optional[float]
    economy_two_store_opt: Optional[float]
    economy_two_store_pair: Optional[str]
    economy_two_store_dist_km: Optional[float]
    economy_multi_opt_strict: Optional[float]
    economy_fallback_total: Optional[float]
    economy_substitution_count: int
    economy_substitution_rate_pct: float
    economy_storable_fallback: Optional[float]
    economy_perishable_fallback: Optional[float]

    # S1 — Brand-Agnostic Cheapest $/kg-L per slot
    agnostic_matched_slots: int
    agnostic_ref_total: Optional[float]
    agnostic_best_single: Optional[float]
    agnostic_best_single_store: Optional[str]
    agnostic_two_store_opt: Optional[float]
    agnostic_multi_opt: Optional[float]
    agnostic_storable_total: Optional[float]
    agnostic_perishable_total: Optional[float]

    # S3 — Slot-level Small-Pack vs Bulk-Pack (identical physical quantities)
    small_pack_basket_total: Optional[float]
    bulk_opt_basket_total: Optional[float]
    slot_poverty_penalty_pct: Optional[float]

    # Derived savings (explicitly None where N/A in single-chain towns)
    s1_brand_saving_pct: Optional[float]
    s1_agnostic_saving_pct: Optional[float]
    s2_leader_two_store_saving_pct: Optional[float]
    s2_leader_multi_saving_pct: Optional[float]
    s2_economy_two_store_saving_pct: Optional[float]
    s2_economy_multi_saving_pct: Optional[float]
    combined_max_saving_pct: Optional[float]


def _geo_mean(vals: Sequence[float]) -> Optional[float]:
    pos = [v for v in vals if v > 0]
    if not pos:
        return None
    return math.exp(sum(math.log(v) for v in pos) / len(pos))


def _pair_distance_km(
    s1: Optional[StoreInfo], s2: Optional[StoreInfo]
) -> Optional[float]:
    if (
        s1 is None
        or s2 is None
        or s1.latitude is None
        or s1.longitude is None
        or s2.latitude is None
        or s2.longitude is None
    ):
        return None
    return round(haversine_km(s1.latitude, s1.longitude, s2.latitude, s2.longitude), 2)


def _solve_store_routing(
    slot_store_costs: Mapping[str, Mapping[str, float]],
    slot_ids: Sequence[str],
    stores: Mapping[str, StoreInfo],
    allow_multi_store: bool,
) -> Tuple[
    Optional[float],  # best_single
    Optional[str],  # best_single_label
    Optional[float],  # worst_single
    Optional[float],  # anchor_la_anonima
    Optional[float],  # two_store_opt
    Optional[str],  # two_store_pair
    Optional[float],  # two_store_dist_km
    Optional[float],  # multi_opt
]:
    """Solves single-store, exact 2-store bounded split, and unlimited multi-store routing."""
    if not slot_ids:
        return (None,) * 8

    # Check city-level completeness across all requested slots
    if not all(slot_store_costs.get(sid) for sid in slot_ids):
        return (None,) * 8

    active_store_codes = sorted(
        {sc for costs in slot_store_costs.values() for sc in costs}
    )

    complete_totals: List[Tuple[float, str]] = []
    la_anonima_totals: List[float] = []
    for sc in active_store_codes:
        if all(sc in slot_store_costs[sid] for sid in slot_ids):
            tot = sum(slot_store_costs[sid][sc] for sid in slot_ids)
            complete_totals.append((tot, sc))
            st = stores.get(sc)
            if st and "anonima" in strip_accents(st.chain_name).lower():
                la_anonima_totals.append(tot)

    complete_totals.sort(key=lambda item: (item[0], item[1]))
    best_single = round(complete_totals[0][0], 2) if complete_totals else None
    best_single_label: Optional[str] = None
    if complete_totals:
        st0 = stores.get(complete_totals[0][1])
        best_single_label = (
            f"{st0.chain_name} — {st0.branch_name}" if st0 else complete_totals[0][1]
        )
    worst_single = round(complete_totals[-1][0], 2) if complete_totals else None
    anchor_la = (
        round(statistics.median(la_anonima_totals), 2) if la_anonima_totals else None
    )

    multi_opt = round(sum(min(slot_store_costs[sid].values()) for sid in slot_ids), 2)

    if not allow_multi_store or len(active_store_codes) < 2:
        return (
            best_single,
            best_single_label,
            worst_single,
            anchor_la,
            None,
            None,
            None,
            multi_opt if allow_multi_store else best_single,
        )

    best_pair_cost: Optional[float] = None
    best_pair_codes: Optional[Tuple[str, str]] = None
    best_pair_dist: Optional[float] = None

    for s1, s2 in combinations(active_store_codes, 2):
        total = 0.0
        ok = True
        for sid in slot_ids:
            costs = slot_store_costs[sid]
            c1 = costs.get(s1)
            c2 = costs.get(s2)
            if c1 is None and c2 is None:
                ok = False
                break
            if c1 is None:
                total += c2  # type: ignore[operator]
            elif c2 is None:
                total += c1
            else:
                total += c1 if c1 <= c2 else c2
        if not ok:
            continue
        dist = _pair_distance_km(stores.get(s1), stores.get(s2))
        if best_pair_cost is None or total < best_pair_cost - 1e-6:
            best_pair_cost = total
            best_pair_codes = (s1, s2)
            best_pair_dist = dist
        elif (
            abs(total - best_pair_cost) <= 1e-6
            and dist is not None
            and (best_pair_dist is None or dist < best_pair_dist)
        ):
            best_pair_codes = (s1, s2)
            best_pair_dist = dist

    pair_label: Optional[str] = None
    if best_pair_codes is not None:
        st_a = stores.get(best_pair_codes[0])
        st_b = stores.get(best_pair_codes[1])
        la = f"{st_a.chain_name} ({st_a.branch_name})" if st_a else best_pair_codes[0]
        lb = f"{st_b.chain_name} ({st_b.branch_name})" if st_b else best_pair_codes[1]
        pair_label = f"{la} + {lb}"

    return (
        best_single,
        best_single_label,
        worst_single,
        anchor_la,
        round(best_pair_cost, 2) if best_pair_cost is not None else None,
        pair_label,
        best_pair_dist,
        multi_opt,
    )


def _pct_saving(
    baseline: Optional[float], candidate: Optional[float]
) -> Optional[float]:
    if baseline is None or candidate is None or baseline <= 0:
        return None
    return round(100.0 * (baseline - candidate) / baseline, 2)


@dataclass(frozen=True)
class _TierEval:
    matched_strict: int
    complete_strict: bool
    ref_strict: Optional[float]
    best_single: Optional[float]
    best_single_store: Optional[str]
    worst_single: Optional[float]
    anchor_la: Optional[float]
    two_store_opt: Optional[float]
    two_store_pair: Optional[str]
    two_store_dist: Optional[float]
    multi_opt: Optional[float]
    fallback_total: Optional[float]
    sub_count: int
    sub_rate_pct: float
    storable_fb: Optional[float]
    perishable_fb: Optional[float]


def evaluate_city_day_strategies(
    *,
    price_date: date,
    city: str,
    slots: Sequence[ProductSlotSpec],
    stores: Mapping[str, StoreInfo],
    slot_offers: Mapping[str, Sequence[SlotOffer]],
) -> DailyCityStrategyResult:
    """Evaluates S1, S2, and slot-level S3 shopping strategies for one city-day."""
    meta = CHUBUT_CITY_METADATA.get(city)
    city_tier = meta.tier if meta else "Tier 2c"
    is_multi_chain = (
        meta.is_multi_chain
        if meta
        else (len({s.chain_name for s in stores.values()}) > 1)
    )
    active_store_codes = {
        off.store_code for offers in slot_offers.values() for off in offers
    }
    active_chains = len(
        {stores[sc].chain_name for sc in active_store_codes if sc in stores}
    )
    allow_multi = is_multi_chain and active_chains >= 2

    slot_ids = [s.slot_id for s in slots]
    n_slots = len(slots)

    def _eval_fixed_tier(tier: str) -> _TierEval:
        strict_store_costs: Dict[str, Dict[str, float]] = {}
        fallback_city_costs: Dict[str, float] = {}
        strict_ref_sum = 0.0
        strict_matched = 0
        sub_count = 0
        storable_fb = 0.0
        perishable_fb = 0.0
        storable_matched = 0
        perishable_matched = 0
        storable_total_slots = sum(1 for s in slots if s.is_storable)
        perishable_total_slots = n_slots - storable_total_slots

        for slot in slots:
            target_ean = slot.leader_ean if tier == "leader" else slot.economy_ean
            qty = slot.leader_qty if tier == "leader" else slot.economy_qty
            num = slot.leader_numerator if tier == "leader" else slot.economy_numerator
            den = (
                slot.leader_denominator
                if tier == "leader"
                else slot.economy_denominator
            )
            factor = qty * (num / max(1, den))

            offers = slot_offers.get(slot.slot_id, ())
            exact_costs: Dict[str, float] = {}
            for off in offers:
                if off.ean == target_ean and off.price_list > 0:
                    exact_costs[off.store_code] = off.price_list * factor

            if exact_costs:
                strict_matched += 1
                strict_store_costs[slot.slot_id] = exact_costs
                gm = _geo_mean(list(exact_costs.values()))
                if gm is not None:
                    strict_ref_sum += gm
                    fallback_city_costs[slot.slot_id] = gm
                    if slot.is_storable:
                        storable_fb += gm
                        storable_matched += 1
                    else:
                        perishable_fb += gm
                        perishable_matched += 1
            else:
                valid_unit_costs = [
                    off.unit_price * slot.target_quantity
                    for off in offers
                    if off.unit_price is not None
                    and slot.min_unit_price_ars
                    <= off.unit_price
                    <= slot.max_unit_price_ars
                ]
                if valid_unit_costs:
                    sub_count += 1
                    arr = np.array(valid_unit_costs, dtype=np.float64)
                    fb_val = float(np.percentile(arr, 50 if tier == "leader" else 25))
                    fallback_city_costs[slot.slot_id] = fb_val
                    if slot.is_storable:
                        storable_fb += fb_val
                        storable_matched += 1
                    else:
                        perishable_fb += fb_val
                        perishable_matched += 1

        is_complete = strict_matched == n_slots and n_slots > 0
        routing = _solve_store_routing(
            strict_store_costs, slot_ids, stores, allow_multi_store=allow_multi
        )
        fb_complete = len(fallback_city_costs) == n_slots and n_slots > 0
        return _TierEval(
            matched_strict=strict_matched,
            complete_strict=is_complete,
            ref_strict=round(strict_ref_sum, 2) if is_complete else None,
            best_single=routing[0],
            best_single_store=routing[1],
            worst_single=routing[2],
            anchor_la=routing[3],
            two_store_opt=routing[4],
            two_store_pair=routing[5],
            two_store_dist=routing[6],
            multi_opt=routing[7],
            fallback_total=round(sum(fallback_city_costs.values()), 2)
            if fb_complete
            else None,
            sub_count=sub_count,
            sub_rate_pct=round(100.0 * sub_count / max(1, n_slots), 2),
            storable_fb=round(storable_fb, 2)
            if storable_matched == storable_total_slots and storable_total_slots > 0
            else None,
            perishable_fb=round(perishable_fb, 2)
            if perishable_matched == perishable_total_slots
            and perishable_total_slots > 0
            else None,
        )

    lead = _eval_fixed_tier("leader")
    econ = _eval_fixed_tier("economy")

    # Brand-agnostic cheapest $/kg-L per slot + S3 small-pack vs bulk-pack slot totals
    agnostic_store_costs: Dict[str, Dict[str, float]] = {}
    agnostic_ref_sum = 0.0
    agnostic_matched = 0
    agnostic_storable = 0.0
    agnostic_perishable = 0.0
    ag_storable_n = 0
    ag_perishable_n = 0
    storable_slots_n = sum(1 for s in slots if s.is_storable)
    perishable_slots_n = n_slots - storable_slots_n

    small_pack_sum = 0.0
    bulk_opt_sum = 0.0
    size_comparable_slots = 0

    for slot in slots:
        offers = [
            off
            for off in slot_offers.get(slot.slot_id, ())
            if off.unit_price is not None
            and slot.min_unit_price_ars <= off.unit_price <= slot.max_unit_price_ars
        ]
        if not offers:
            continue
        per_store_min: Dict[str, float] = {}
        for off in offers:
            cost = float(off.unit_price) * slot.target_quantity  # type: ignore[arg-type]
            prev = per_store_min.get(off.store_code)
            if prev is None or cost < prev:
                per_store_min[off.store_code] = cost

        if per_store_min:
            agnostic_matched += 1
            agnostic_store_costs[slot.slot_id] = per_store_min
            gm = _geo_mean(list(per_store_min.values()))
            if gm is not None:
                agnostic_ref_sum += gm
                if slot.is_storable:
                    agnostic_storable += gm
                    ag_storable_n += 1
                else:
                    agnostic_perishable += gm
                    ag_perishable_n += 1

        sized = [
            off
            for off in offers
            if off.pkg_base_amount is not None and off.pkg_base_amount > 0
        ]
        if sized:
            min_pkg = min(off.pkg_base_amount for off in sized if off.pkg_base_amount)
            small_candidates = [
                float(off.unit_price) * slot.target_quantity  # type: ignore[arg-type]
                for off in sized
                if off.pkg_base_amount is not None
                and off.pkg_base_amount <= min_pkg * 1.15
            ]
            bulk_candidates = [
                float(off.unit_price) * slot.target_quantity  # type: ignore[arg-type]
                for off in sized
            ]
            if small_candidates and bulk_candidates:
                size_comparable_slots += 1
                small_pack_sum += statistics.median(small_candidates)
                bulk_opt_sum += min(bulk_candidates)

    ag_complete = agnostic_matched == n_slots and n_slots > 0
    ag_routing = _solve_store_routing(
        agnostic_store_costs, slot_ids, stores, allow_multi_store=allow_multi
    )

    small_tot = (
        round(small_pack_sum, 2)
        if size_comparable_slots == n_slots and n_slots > 0
        else None
    )
    bulk_tot = (
        round(bulk_opt_sum, 2)
        if size_comparable_slots == n_slots and n_slots > 0
        else None
    )
    slot_pp = (
        round(100.0 * (small_tot - bulk_tot) / bulk_tot, 2)
        if (small_tot is not None and bulk_tot is not None and bulk_tot > 0)
        else None
    )

    ag_ref = round(agnostic_ref_sum, 2) if ag_complete else None
    ag_multi = ag_routing[7]

    return DailyCityStrategyResult(
        price_date=price_date,
        city=city,
        city_tier=city_tier,
        is_multi_chain=is_multi_chain,
        active_stores=len(active_store_codes),
        active_chains=active_chains,
        total_slots=n_slots,
        leader_matched_strict=lead.matched_strict,
        leader_complete_strict=lead.complete_strict,
        leader_ref_strict=lead.ref_strict,
        leader_best_single_strict=lead.best_single,
        leader_best_single_store=lead.best_single_store,
        leader_worst_single_strict=lead.worst_single,
        leader_anchor_la_anonima=lead.anchor_la,
        leader_two_store_opt=lead.two_store_opt,
        leader_two_store_pair=lead.two_store_pair,
        leader_two_store_dist_km=lead.two_store_dist,
        leader_multi_opt_strict=lead.multi_opt,
        leader_fallback_total=lead.fallback_total,
        leader_substitution_count=lead.sub_count,
        leader_substitution_rate_pct=lead.sub_rate_pct,
        leader_storable_fallback=lead.storable_fb,
        leader_perishable_fallback=lead.perishable_fb,
        economy_matched_strict=econ.matched_strict,
        economy_complete_strict=econ.complete_strict,
        economy_ref_strict=econ.ref_strict,
        economy_best_single_strict=econ.best_single,
        economy_best_single_store=econ.best_single_store,
        economy_worst_single_strict=econ.worst_single,
        economy_anchor_la_anonima=econ.anchor_la,
        economy_two_store_opt=econ.two_store_opt,
        economy_two_store_pair=econ.two_store_pair,
        economy_two_store_dist_km=econ.two_store_dist,
        economy_multi_opt_strict=econ.multi_opt,
        economy_fallback_total=econ.fallback_total,
        economy_substitution_count=econ.sub_count,
        economy_substitution_rate_pct=econ.sub_rate_pct,
        economy_storable_fallback=econ.storable_fb,
        economy_perishable_fallback=econ.perishable_fb,
        agnostic_matched_slots=agnostic_matched,
        agnostic_ref_total=ag_ref,
        agnostic_best_single=ag_routing[0],
        agnostic_best_single_store=ag_routing[1],
        agnostic_two_store_opt=ag_routing[4],
        agnostic_multi_opt=ag_multi,
        agnostic_storable_total=round(agnostic_storable, 2)
        if ag_storable_n == storable_slots_n and storable_slots_n > 0
        else None,
        agnostic_perishable_total=round(agnostic_perishable, 2)
        if ag_perishable_n == perishable_slots_n and perishable_slots_n > 0
        else None,
        small_pack_basket_total=small_tot,
        bulk_opt_basket_total=bulk_tot,
        slot_poverty_penalty_pct=slot_pp,
        s1_brand_saving_pct=_pct_saving(lead.fallback_total, econ.fallback_total),
        s1_agnostic_saving_pct=_pct_saving(lead.fallback_total, ag_ref),
        s2_leader_two_store_saving_pct=_pct_saving(lead.best_single, lead.two_store_opt)
        if allow_multi
        else None,
        s2_leader_multi_saving_pct=_pct_saving(lead.best_single, lead.multi_opt)
        if allow_multi
        else None,
        s2_economy_two_store_saving_pct=_pct_saving(
            econ.best_single, econ.two_store_opt
        )
        if allow_multi
        else None,
        s2_economy_multi_saving_pct=_pct_saving(econ.best_single, econ.multi_opt)
        if allow_multi
        else None,
        combined_max_saving_pct=_pct_saving(
            lead.worst_single or lead.fallback_total, ag_multi or econ.fallback_total
        ),
    )


# ---------------------------------------------------------------------------
# S3 — Automated Same-Brand / Same-Line Package-Size Pair Detector
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArticleSizePrice:
    ean: str
    name: str
    clean_description: str
    brand_name: str
    department: str
    subcategory: str
    pkg_base_amount: float
    base_unit: str
    geo_mean_price: float
    min_price: float
    unit_price_geo: float
    unit_price_min: float
    stores_count: int


@dataclass(frozen=True)
class PackageSizePair:
    brand_name: str
    product_stem: str
    department: str
    subcategory: str
    base_unit: str
    small_ean: str
    small_name: str
    small_amount: float
    small_price_ref: float
    small_unit_price_ref: float
    large_ean: str
    large_name: str
    large_amount: float
    large_price_ref: float
    large_unit_price_ref: float
    size_ratio: float
    outlay_ratio: float
    penalty_ref_pct: float
    penalty_min_pct: float
    is_poverty_penalty: bool
    is_quantity_surcharge: bool


def _product_stem(brand: str, clean_desc: str) -> str:
    txt = strip_accents(clean_desc).lower()
    b_norm = strip_accents(brand).lower().strip()
    if b_norm:
        txt = re.sub(rf"\b{re.escape(b_norm)}\b", " ", txt)
    txt = _SIZE_STRIP_RE.sub(" ", txt)
    txt = _NON_ALNUM_RE.sub(" ", txt).strip()
    # Keep informative words (>=2 chars) in canonical order
    tokens = [w for w in txt.split() if len(w) >= 2 and not w.isdigit()]
    return " ".join(tokens)


def evaluate_package_size_pairs(
    articles: Sequence[ArticleSizePrice],
    *,
    min_size_ratio: float = 1.4,
    max_size_ratio: float = 6.0,
) -> List[PackageSizePair]:
    """Automatically detects same-brand, same-line multi-size pairs for poverty penalty analysis."""
    grouped: Dict[Tuple[str, str, str, str], List[ArticleSizePrice]] = defaultdict(list)
    for art in articles:
        b = strip_accents(art.brand_name or "").strip().lower()
        if not b or b in ("sin marca", "generico", "no informa"):
            continue
        if art.base_unit not in ("kg", "L") or art.pkg_base_amount <= 0:
            continue
        stem = _product_stem(art.brand_name, art.clean_description or art.name)
        if len(stem) < 4:
            continue
        grouped[(b, art.subcategory, art.base_unit, stem)].append(art)

    pairs: List[PackageSizePair] = []
    for (_b, _sub, _unit, stem), items in grouped.items():
        if len(items) < 2:
            continue
        ordered = sorted(items, key=lambda x: x.pkg_base_amount)
        # Take smallest vs largest clean pair within ratio guardrails
        small = ordered[0]
        candidates = [
            it
            for it in ordered[1:]
            if min_size_ratio
            <= (it.pkg_base_amount / small.pkg_base_amount)
            <= max_size_ratio
        ]
        if not candidates:
            continue
        large = candidates[-1]
        if large.unit_price_geo <= 0 or small.geo_mean_price <= 0:
            continue
        penalty_ref = (
            100.0 * (small.unit_price_geo - large.unit_price_geo) / large.unit_price_geo
        )
        penalty_min = (
            100.0 * (small.unit_price_min - large.unit_price_min) / large.unit_price_min
            if large.unit_price_min > 0
            else penalty_ref
        )
        # Guard against mismatched product variants producing implausible >250% or <-75% spreads
        if penalty_ref > 250.0 or penalty_ref < -75.0:
            continue
        pairs.append(
            PackageSizePair(
                brand_name=small.brand_name,
                product_stem=stem,
                department=small.department,
                subcategory=small.subcategory,
                base_unit=small.base_unit,
                small_ean=small.ean,
                small_name=small.name,
                small_amount=round(small.pkg_base_amount, 4),
                small_price_ref=round(small.geo_mean_price, 2),
                small_unit_price_ref=round(small.unit_price_geo, 2),
                large_ean=large.ean,
                large_name=large.name,
                large_amount=round(large.pkg_base_amount, 4),
                large_price_ref=round(large.geo_mean_price, 2),
                large_unit_price_ref=round(large.unit_price_geo, 2),
                size_ratio=round(large.pkg_base_amount / small.pkg_base_amount, 2),
                outlay_ratio=round(large.geo_mean_price / small.geo_mean_price, 2),
                penalty_ref_pct=round(penalty_ref, 2),
                penalty_min_pct=round(penalty_min, 2),
                is_poverty_penalty=penalty_ref > 1.0,
                is_quantity_surcharge=penalty_ref < -1.0,
            )
        )

    pairs.sort(key=lambda p: -p.penalty_ref_pct)
    return pairs


# ---------------------------------------------------------------------------
# S4 — Monthly Timing & Cash-Flow Strategies (Nominal + Detrended)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DailyBasketPoint:
    price_date: date
    cost_ars: float


@dataclass(frozen=True)
class TimingStrategyResult:
    city: str
    year_month: str
    basket_label: str
    sub_basket: str  # "all" | "storable" | "perishable"
    days_observed: int
    monthly_drift_pct: Optional[float]
    # Realized nominal ARS
    payday_1_5_ars: Optional[float]
    midmonth_12_16_ars: Optional[float]
    endmonth_25_31_ars: Optional[float]
    weekly_4buy_ars: Optional[float]
    expost_min_ars: Optional[float]
    expost_min_date: Optional[str]
    best_dow_name: Optional[str]
    best_dow_ars: Optional[float]
    nominal_weekly_vs_payday_pct: Optional[float]
    nominal_end_vs_payday_pct: Optional[float]
    # Inflation-detrended residual (%)
    detrended_payday_pct: Optional[float]
    detrended_midmonth_pct: Optional[float]
    detrended_endmonth_pct: Optional[float]
    detrended_weekly_pct: Optional[float]


_DOW_NAMES_ES = (
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo",
)


def evaluate_monthly_timing(
    *,
    city: str,
    year_month: str,
    basket_label: str,
    sub_basket: str,
    series: Sequence[DailyBasketPoint],
) -> Optional[TimingStrategyResult]:
    """Separates nominal inflation front-loading from detrended intra-month timing cycles."""
    pts = sorted((p for p in series if p.cost_ars > 0), key=lambda p: p.price_date)
    if len(pts) < 8:
        return None

    days = np.array([p.price_date.day for p in pts], dtype=np.float64)
    vals = np.array([p.cost_ars for p in pts], dtype=np.float64)

    # Linear within-month trend y = a + b * day
    slope, intercept = np.polyfit(days, vals, 1)
    fitted = intercept + slope * days
    drift_pct = (
        round(float(100.0 * (slope * 28.0) / intercept), 3) if intercept > 0 else None
    )
    detrended_pct = np.where(fitted > 0, 100.0 * (vals - fitted) / fitted, 0.0)

    def _bucket_mean(arr: np.ndarray, lo: int, hi: int) -> Optional[float]:
        mask = (days >= lo) & (days <= hi)
        if not np.any(mask):
            return None
        return round(float(np.mean(arr[mask])), 2)

    payday_nom = _bucket_mean(vals, 1, 5)
    mid_nom = _bucket_mean(vals, 12, 16)
    end_nom = _bucket_mean(vals, 25, 31)

    # 4 weekly checkpoints closest to calendar days 2, 9, 16, 23 (within +/-3 days)
    weekly_vals: List[float] = []
    weekly_det: List[float] = []
    for target_d in (2, 9, 16, 23):
        diffs = np.abs(days - target_d)
        idx = int(np.argmin(diffs))
        if diffs[idx] <= 3:
            weekly_vals.append(float(vals[idx]))
            weekly_det.append(float(detrended_pct[idx]))
    weekly_nom = (
        round(float(np.mean(weekly_vals)), 2) if len(weekly_vals) >= 3 else None
    )
    weekly_det_val = (
        round(float(np.mean(weekly_det)), 3) if len(weekly_det) >= 3 else None
    )

    min_idx = int(np.argmin(vals))
    expost_min_ars = round(float(vals[min_idx]), 2)
    expost_min_date = pts[min_idx].price_date.isoformat()

    dow_buckets: Dict[int, List[float]] = defaultdict(list)
    for p in pts:
        dow_buckets[p.price_date.weekday()].append(p.cost_ars)
    best_dow_idx = min(dow_buckets, key=lambda w: float(np.mean(dow_buckets[w])))
    best_dow_name = _DOW_NAMES_ES[best_dow_idx]
    best_dow_ars = round(float(np.mean(dow_buckets[best_dow_idx])), 2)

    nom_wk_vs_pay = (
        round(100.0 * (weekly_nom - payday_nom) / payday_nom, 3)
        if (weekly_nom is not None and payday_nom is not None and payday_nom > 0)
        else None
    )
    nom_end_vs_pay = (
        round(100.0 * (end_nom - payday_nom) / payday_nom, 3)
        if (end_nom is not None and payday_nom is not None and payday_nom > 0)
        else None
    )

    return TimingStrategyResult(
        city=city,
        year_month=year_month,
        basket_label=basket_label,
        sub_basket=sub_basket,
        days_observed=len(pts),
        monthly_drift_pct=drift_pct,
        payday_1_5_ars=payday_nom,
        midmonth_12_16_ars=mid_nom,
        endmonth_25_31_ars=end_nom,
        weekly_4buy_ars=weekly_nom,
        expost_min_ars=expost_min_ars,
        expost_min_date=expost_min_date,
        best_dow_name=best_dow_name,
        best_dow_ars=best_dow_ars,
        nominal_weekly_vs_payday_pct=nom_wk_vs_pay,
        nominal_end_vs_payday_pct=nom_end_vs_pay,
        detrended_payday_pct=_bucket_mean(detrended_pct, 1, 5),
        detrended_midmonth_pct=_bucket_mean(detrended_pct, 12, 16),
        detrended_endmonth_pct=_bucket_mean(detrended_pct, 25, 31),
        detrended_weekly_pct=weekly_det_val,
    )


# ---------------------------------------------------------------------------
# S5 — Inter-Urban Commuter Arbitrage
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CommuterDayResult:
    price_date: date
    origin_city: str
    hub_city: str
    corridor_type: str
    basket_tier: str  # "leader" | "economy" | "agnostic"
    origin_cost_ars: Optional[float]
    hub_best_single_ars: Optional[float]
    hub_two_store_ars: Optional[float]
    gross_saving_single_ars: Optional[float]
    gross_saving_single_pct: Optional[float]
    bus_roundtrip_ars: int
    fuel_roundtrip_ars: int
    breakeven_spend_bus_ars: Optional[float]
    breakeven_spend_fuel_ars: Optional[float]
    net_saving_biweekly_bus_ars: Optional[float]
    net_saving_monthly_bus_ars: Optional[float]
    net_saving_monthly_fuel_ars: Optional[float]
    origin_matched_slots: int
    hub_matched_slots: int


def evaluate_commuter_day(
    *,
    corridor: CommuterCorridor,
    origin: DailyCityStrategyResult,
    hub: DailyCityStrategyResult,
    basket_tier: str,
) -> CommuterDayResult:
    """Evaluates daily gross/net arbitrage savings and transport breakeven spend."""
    if basket_tier == "leader":
        o_cost = origin.leader_best_single_strict or origin.leader_fallback_total
        h_single = hub.leader_best_single_strict or hub.leader_fallback_total
        h_two = hub.leader_two_store_opt
        o_m, h_m = origin.leader_matched_strict, hub.leader_matched_strict
    elif basket_tier == "economy":
        o_cost = origin.economy_best_single_strict or origin.economy_fallback_total
        h_single = hub.economy_best_single_strict or hub.economy_fallback_total
        h_two = hub.economy_two_store_opt
        o_m, h_m = origin.economy_matched_strict, hub.economy_matched_strict
    else:
        o_cost = origin.agnostic_best_single or origin.agnostic_ref_total
        h_single = hub.agnostic_best_single or hub.agnostic_ref_total
        h_two = hub.agnostic_two_store_opt
        o_m, h_m = origin.agnostic_matched_slots, hub.agnostic_matched_slots

    gross_ars: Optional[float] = None
    gross_pct: Optional[float] = None
    be_bus: Optional[float] = None
    be_fuel: Optional[float] = None
    net_bi_bus: Optional[float] = None
    net_mo_bus: Optional[float] = None
    net_mo_fuel: Optional[float] = None

    if o_cost is not None and h_single is not None and o_cost > 0:
        gross_ars = round(o_cost - h_single, 2)
        gross_pct = round(100.0 * gross_ars / o_cost, 2)
        if gross_pct > 0.05:
            be_bus = round(corridor.default_bus_roundtrip_ars / (gross_pct / 100.0), 0)
            be_fuel = round(
                corridor.default_fuel_roundtrip_ars / (gross_pct / 100.0), 0
            )
        net_bi_bus = round(gross_ars - corridor.default_bus_roundtrip_ars, 2)
        net_mo_bus = round(2.0 * gross_ars - corridor.default_bus_roundtrip_ars, 2)
        net_mo_fuel = round(2.0 * gross_ars - corridor.default_fuel_roundtrip_ars, 2)

    return CommuterDayResult(
        price_date=origin.price_date,
        origin_city=corridor.origin_city,
        hub_city=corridor.hub_city,
        corridor_type=corridor.corridor_type,
        basket_tier=basket_tier,
        origin_cost_ars=o_cost,
        hub_best_single_ars=h_single,
        hub_two_store_ars=h_two,
        gross_saving_single_ars=gross_ars,
        gross_saving_single_pct=gross_pct,
        bus_roundtrip_ars=corridor.default_bus_roundtrip_ars,
        fuel_roundtrip_ars=corridor.default_fuel_roundtrip_ars,
        breakeven_spend_bus_ars=be_bus,
        breakeven_spend_fuel_ars=be_fuel,
        net_saving_biweekly_bus_ars=net_bi_bus,
        net_saving_monthly_bus_ars=net_mo_bus,
        net_saving_monthly_fuel_ars=net_mo_fuel,
        origin_matched_slots=o_m,
        hub_matched_slots=h_m,
    )
