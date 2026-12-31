"""Strictly read-only historical price reader over DuckDB/Parquet + optional public.sqlite tail.

Provides fast longitudinal basket evaluation (fixed EANs + homogeneous Product
Slots), per-article daily price histories, and local archive coverage audits.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import duckdb
from sqlalchemy import select
from sqlalchemy.orm import Session

from sur_en_precios.adapters.database.repositories import _sql_unaccent_lower
from sur_en_precios.adapters.history_duckdb import discover_local_raw_dates
from sur_en_precios.adapters.slot_resolver import PublicDbSlotResolver
from sur_en_precios.domain.cleaner.text_utils import strip_accents
from sur_en_precios.domain.evolution import (
    BasketEvolutionEvaluator,
    CityBasketEvaluation,
    EvolutionBasketItem,
    EvolutionBasketSpec,
    EvolutionSummaryRecord,
    ItemInflationDriver,
    StorePriceObservation,
    StoreRankingRow,
    TrendRow,
    build_trend,
    calculate_inflation_drivers,
    geometric_mean,
    rank_best_stores,
)
from sur_en_precios.domain.models_public import DailyPrice, PointOfSale
from sur_en_precios.domain.product_slots import (
    ProductSlotSpec,
    SlotPriceCandidate,
    match_article_to_slot,
    package_to_base_amount,
    resolve_slot_line_observations,
)

logger = logging.getLogger(__name__)

__all__ = [
    "ArticleHistoryDayPoint",
    "HistoryBasketAnalysis",
    "HistoryCoverageStatus",
    "ItemHistoryCoverage",
    "LocalHistoryReader",
    "PartialFeedWarning",
]


@dataclass(frozen=True)
class PartialFeedWarning:
    price_date: date
    city: str
    chain_name: str
    stores_reported: int
    eans_reported: int
    ean_coverage_ratio: Optional[float]


@dataclass(frozen=True)
class HistoryCoverageStatus:
    history_dir: Path
    duckdb_path: Path
    duckdb_available: bool
    earliest_date: Optional[date] = None
    latest_date: Optional[date] = None
    days_count: int = 0
    clean_rows_count: int = 0
    stores_count: int = 0
    articles_count: int = 0
    ingested_dates: Tuple[date, ...] = ()
    pending_local_raw_dates: Tuple[date, ...] = ()
    partial_feed_warnings_count: int = 0
    recent_partial_feeds: Tuple[PartialFeedWarning, ...] = ()


@dataclass(frozen=True)
class ArticleHistoryDayPoint:
    price_date: date
    stores_count: int
    chains_count: int
    min_price: int
    reference_price: int
    max_price: int
    cheapest_store: Optional[str] = None
    promo_stores_count: int = 0
    min_promo_price: Optional[int] = None


@dataclass(frozen=True)
class ItemHistoryCoverage:
    key: str
    item_kind: Literal["ean", "slot"]
    days_present: int
    total_history_days: int
    availability_pct: float
    first_date: Optional[date] = None
    last_date: Optional[date] = None
    avg_stores_per_day: float = 0.0
    avg_chains_per_day: float = 0.0


@dataclass
class HistoryBasketAnalysis:
    basket_key: str
    basket_name: str
    composition_hash: str
    pricing_mode: Literal["list", "promo"]
    city_filter: Optional[str]
    since: Optional[date]
    until: Optional[date]
    dates_evaluated: List[date] = field(default_factory=list)
    daily_evaluations: Dict[Tuple[date, str], CityBasketEvaluation] = field(
        default_factory=dict
    )
    partial_feed_keys: set[Tuple[date, str]] = field(default_factory=set)
    trend_by_city: Dict[str, List[TrendRow]] = field(default_factory=dict)
    store_rankings: List[StoreRankingRow] = field(default_factory=list)
    inflation_drivers: List[ItemInflationDriver] = field(default_factory=list)
    source_notes: List[str] = field(default_factory=list)


def _to_date(val: Any) -> date:
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val))


class LocalHistoryReader:
    """Strictly read-only reader over ``chubut_history.duckdb`` + optional SQLite tail."""

    def __init__(self, history_dir: Path) -> None:
        self._history_dir = Path(history_dir).expanduser().resolve()
        self._duckdb_path = self._history_dir / "chubut_history.duckdb"

    @property
    def history_dir(self) -> Path:
        return self._history_dir

    @property
    def duckdb_path(self) -> Path:
        return self._duckdb_path

    @property
    def is_available(self) -> bool:
        return self._duckdb_path.is_file() and self._duckdb_path.stat().st_size > 0

    def _connect(self) -> duckdb.DuckDBPyConnection:
        if not self.is_available:
            raise FileNotFoundError(
                f"Historical DuckDB store not found at '{self._duckdb_path}'. "
                "Run 'uv run python -m sur_en_precios.tools.extract_chubut_history --source-mode local' to build it."
            )
        return duckdb.connect(str(self._duckdb_path), read_only=True)

    def get_coverage_status(
        self, raw_dir: Optional[Path] = None
    ) -> HistoryCoverageStatus:
        """Reports ingested dates, pending local raw dates, and feed completeness."""
        local_raw_dates = (
            [d for d, _ in discover_local_raw_dates(raw_dir)]
            if (raw_dir is not None and raw_dir.is_dir())
            else []
        )
        if not self.is_available:
            return HistoryCoverageStatus(
                history_dir=self._history_dir,
                duckdb_path=self._duckdb_path,
                duckdb_available=False,
                pending_local_raw_dates=tuple(sorted(set(local_raw_dates))),
            )

        con = self._connect()
        try:
            row = con.execute(
                """
                SELECT
                    MIN(price_date),
                    MAX(price_date),
                    COUNT(DISTINCT price_date),
                    COUNT(*)
                FROM v_clean_prices
                WHERE price_list_int > 0
                """
            ).fetchone()
            earliest = _to_date(row[0]) if row and row[0] is not None else None
            latest = _to_date(row[1]) if row and row[1] is not None else None
            days_cnt = int(row[2] or 0) if row else 0
            clean_cnt = int(row[3] or 0) if row else 0

            stores_cnt = int(
                (con.execute("SELECT COUNT(*) FROM v_stores").fetchone() or (0,))[0]
            )
            articles_cnt = int(
                (con.execute("SELECT COUNT(*) FROM v_articles").fetchone() or (0,))[0]
            )
            ingested = tuple(
                _to_date(r[0])
                for r in con.execute(
                    "SELECT DISTINCT price_date FROM v_clean_prices WHERE price_list_int > 0 ORDER BY price_date"
                ).fetchall()
            )
            ingested_set = set(ingested)
            pending = tuple(
                sorted(d for d in set(local_raw_dates) if d not in ingested_set)
            )

            pf_count = int(
                (
                    con.execute(
                        "SELECT COUNT(*) FROM v_feed_completeness WHERE partial_feed_day = TRUE"
                    ).fetchone()
                    or (0,)
                )[0]
            )
            pf_rows = con.execute(
                """
                SELECT price_date, city, chain_name, stores_reported, eans_reported, ean_coverage_ratio
                FROM v_feed_completeness
                WHERE partial_feed_day = TRUE
                ORDER BY price_date DESC, city, chain_name
                LIMIT 25
                """
            ).fetchall()
            recent_pf = tuple(
                PartialFeedWarning(
                    price_date=_to_date(r[0]),
                    city=str(r[1] or ""),
                    chain_name=str(r[2] or ""),
                    stores_reported=int(r[3] or 0),
                    eans_reported=int(r[4] or 0),
                    ean_coverage_ratio=round(float(r[5]), 3)
                    if r[5] is not None
                    else None,
                )
                for r in pf_rows
            )

            return HistoryCoverageStatus(
                history_dir=self._history_dir,
                duckdb_path=self._duckdb_path,
                duckdb_available=True,
                earliest_date=earliest,
                latest_date=latest,
                days_count=days_cnt,
                clean_rows_count=clean_cnt,
                stores_count=stores_cnt,
                articles_count=articles_cnt,
                ingested_dates=ingested,
                pending_local_raw_dates=pending,
                partial_feed_warnings_count=pf_count,
                recent_partial_feeds=recent_pf,
            )
        finally:
            con.close()

    def _map_duckdb_articles_to_slots(
        self,
        con: duckdb.DuckDBPyConnection,
        slots: Sequence[ProductSlotSpec],
    ) -> Tuple[Dict[str, List[str]], Dict[str, Optional[float]]]:
        """Maps v_articles rows to requested slots.

        Returns ``(slot_id -> [ean, ...], ean -> pkg_base_amount)``.
        """
        if not slots:
            return {}, {}

        compiled_cache: Dict[
            str, Tuple[Tuple[re.Pattern[str], ...], Tuple[re.Pattern[str], ...]]
        ] = {}
        rows = con.execute(
            """
            SELECT ean, name, clean_description, brand_name, department, package_amount, package_unit
            FROM v_articles
            """
        ).fetchall()

        slot_eans: Dict[str, List[str]] = defaultdict(list)
        ean_base_amt: Dict[str, Optional[float]] = {}

        for ean, name, clean_desc, brand, dept, pkg_amt, pkg_unit in rows:
            ean_str = str(ean)
            base_amt: Optional[float] = None
            base_computed = False
            for candidate_slot in slots:
                matched_slot = match_article_to_slot(
                    (candidate_slot,),
                    ean=ean_str,
                    name=str(name or ""),
                    clean_description=str(clean_desc or ""),
                    brand_name=str(brand or ""),
                    department=str(dept or ""),
                    package_amount=float(pkg_amt) if pkg_amt is not None else None,
                    package_unit=str(pkg_unit) if pkg_unit else None,
                    compiled_cache=compiled_cache,
                )
                if matched_slot is None:
                    continue
                if not base_computed:
                    base_amt, _ = package_to_base_amount(
                        float(pkg_amt) if pkg_amt is not None else None,
                        str(pkg_unit) if pkg_unit else None,
                    )
                    base_computed = True
                slot_eans[matched_slot.slot_id].append(ean_str)
                ean_base_amt[ean_str] = base_amt

        return slot_eans, ean_base_amt

    def _resolve_duckdb_cities(
        self,
        con: duckdb.DuckDBPyConnection,
        requested: Sequence[str],
    ) -> List[str]:
        """Resolves requested city names accent-insensitively against DuckDB cities."""
        cleaned = [c.strip() for c in requested if c and c.strip()]
        if not cleaned:
            return []
        known_rows = con.execute(
            "SELECT DISTINCT city FROM v_stores WHERE city IS NOT NULL AND city != ''"
        ).fetchall()
        by_norm: Dict[str, List[str]] = defaultdict(list)
        for (c_name,) in known_rows:
            if c_name:
                by_norm[strip_accents(str(c_name).strip().lower())].append(
                    str(c_name).strip().lower()
                )
        resolved: List[str] = []
        for req in cleaned:
            norm = strip_accents(req.lower())
            matches = by_norm.get(norm)
            if matches:
                resolved.extend(matches)
            else:
                resolved.append(req.lower())
        return sorted(set(resolved))

    def get_article_price_history(
        self,
        ean: str,
        *,
        city: Optional[str] = None,
        since: Optional[date] = None,
        until: Optional[date] = None,
        public_session: Optional[Session] = None,
    ) -> List[ArticleHistoryDayPoint]:
        """Returns daily price history (min/ref/max/promo) for a single EAN."""
        clean_ean = ean.strip()
        if not clean_ean:
            raise ValueError("Parameter 'ean' cannot be empty.")

        by_date: Dict[date, List[Tuple[str, str, int, Optional[int]]]] = defaultdict(
            list
        )
        max_duckdb_date: Optional[date] = None

        if self.is_available:
            con = self._connect()
            try:
                max_row = con.execute(
                    "SELECT MAX(price_date) FROM v_clean_prices WHERE price_list_int > 0"
                ).fetchone()
                if max_row and max_row[0] is not None:
                    max_duckdb_date = _to_date(max_row[0])

                sql = """
                    SELECT
                        p.price_date,
                        p.store_code,
                        p.chain_name,
                        COALESCE(s.branch_name, p.store_code) AS branch_name,
                        p.price_list_int,
                        CAST(ROUND(p.promo1_price) AS INTEGER) AS promo1_int
                    FROM v_clean_prices p
                    LEFT JOIN v_stores s ON s.store_code = p.store_code
                    WHERE p.ean = ?
                      AND p.price_list_int > 0
                """
                params: List[Any] = [clean_ean]
                if city:
                    matched_cities = self._resolve_duckdb_cities(con, [city])
                    c_ph = ",".join(["?"] * len(matched_cities))
                    sql += f" AND LOWER(p.city) IN ({c_ph})"
                    params.extend(matched_cities)
                if since:
                    sql += " AND p.price_date >= ?"
                    params.append(since)
                if until:
                    sql += " AND p.price_date <= ?"
                    params.append(until)
                sql += " ORDER BY p.price_date, p.price_list_int"

                for r_dt, _sc, chain, branch, p_int, pr_int in con.execute(
                    sql, params
                ).fetchall():
                    d = _to_date(r_dt)
                    promo_valid = (
                        int(pr_int)
                        if (pr_int is not None and 0 < int(pr_int) < int(p_int))
                        else None
                    )
                    label = f"{chain or ''} ({branch or ''})".strip()
                    by_date[d].append(
                        (str(chain or ""), label, int(p_int), promo_valid)
                    )
            finally:
                con.close()

        # Merge tail dates from public.sqlite strictly newer than DuckDB
        if public_session is not None:
            stmt = (
                select(
                    DailyPrice.date,
                    PointOfSale.brand_name,
                    PointOfSale.branch_name,
                    DailyPrice.price,
                )
                .join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
                .where(DailyPrice.ean == clean_ean, DailyPrice.price > 0)
            )
            if max_duckdb_date is not None:
                stmt = stmt.where(DailyPrice.date > max_duckdb_date)
            if city:
                stmt = stmt.where(
                    _sql_unaccent_lower(PointOfSale.city)
                    == strip_accents(city.strip().lower())
                )
            if since:
                stmt = stmt.where(DailyPrice.date >= since)
            if until:
                stmt = stmt.where(DailyPrice.date <= until)
            for r_dt, chain, branch, p_val in public_session.execute(stmt).all():
                d = _to_date(r_dt)
                label = f"{chain or ''} ({branch or ''})".strip()
                by_date[d].append((str(chain or ""), label, int(p_val), None))

        points: List[ArticleHistoryDayPoint] = []
        for d in sorted(by_date):
            rows = by_date[d]
            prices = [r[2] for r in rows]
            chains = {r[0] for r in rows if r[0]}
            cheapest_row = min(rows, key=lambda r: (r[2], r[1]))
            promo_prices = [r[3] for r in rows if r[3] is not None]
            ref_p = geometric_mean(prices) or min(prices)
            points.append(
                ArticleHistoryDayPoint(
                    price_date=d,
                    stores_count=len(rows),
                    chains_count=len(chains),
                    min_price=min(prices),
                    reference_price=ref_p,
                    max_price=max(prices),
                    cheapest_store=cheapest_row[1],
                    promo_stores_count=len(promo_prices),
                    min_promo_price=min(promo_prices) if promo_prices else None,
                )
            )
        return points

    def check_items_history_coverage(
        self,
        *,
        eans: Sequence[str],
        slot_items: Sequence[EvolutionBasketItem],
        slots: Sequence[ProductSlotSpec],
        cities: Optional[Sequence[str]] = None,
    ) -> Dict[str, ItemHistoryCoverage]:
        """Checks historical day availability (%) of fixed EANs and slots in DuckDB."""
        if not self.is_available:
            return {}

        slots_by_id = {s.slot_id: s for s in slots}
        req_slots = [
            slots_by_id[it.slot_id]
            for it in slot_items
            if it.slot_id and it.slot_id in slots_by_id
        ]
        con = self._connect()
        try:
            total_days_row = con.execute(
                "SELECT COUNT(DISTINCT price_date) FROM v_clean_prices WHERE price_list_int > 0"
            ).fetchone()
            total_days = int(total_days_row[0] or 0) if total_days_row else 0
            if total_days == 0:
                return {}

            slot_eans_map, _ = self._map_duckdb_articles_to_slots(con, req_slots)
            all_eans = set(e.strip() for e in eans if e.strip())
            for s_eans in slot_eans_map.values():
                all_eans.update(s_eans)
            if not all_eans:
                return {}

            ean_list = sorted(all_eans)
            placeholders = ",".join(["?"] * len(ean_list))
            sql = f"""
                SELECT price_date, ean, store_code, chain_name
                FROM v_clean_prices
                WHERE price_list_int > 0
                  AND ean IN ({placeholders})
            """
            params: List[Any] = list(ean_list)
            if cities:
                norm_cities = self._resolve_duckdb_cities(con, cities)
                if norm_cities:
                    c_ph = ",".join(["?"] * len(norm_cities))
                    sql += f" AND LOWER(city) IN ({c_ph})"
                    params.extend(norm_cities)

            # Reverse map ean -> list of item keys (both fixed EAN and any slot)
            ean_to_keys: Dict[str, List[str]] = defaultdict(list)
            for e in eans:
                if e.strip():
                    ean_to_keys[e.strip()].append(e.strip())
            for sid, s_eans in slot_eans_map.items():
                sk = f"slot:{sid}"
                for se in s_eans:
                    ean_to_keys[se].append(sk)

            per_key_day_stores: Dict[str, Dict[date, set[str]]] = defaultdict(
                lambda: defaultdict(set)
            )
            per_key_day_chains: Dict[str, Dict[date, set[str]]] = defaultdict(
                lambda: defaultdict(set)
            )

            for r_dt, r_ean, r_sc, r_ch in con.execute(sql, params).fetchall():
                d = _to_date(r_dt)
                for key in ean_to_keys.get(str(r_ean), ()):
                    per_key_day_stores[key][d].add(str(r_sc))
                    if r_ch:
                        per_key_day_chains[key][d].add(str(r_ch))

            out: Dict[str, ItemHistoryCoverage] = {}
            all_keys: List[Tuple[str, Literal["ean", "slot"]]] = [
                (e.strip(), "ean") for e in eans if e.strip()
            ] + [(f"slot:{it.slot_id}", "slot") for it in slot_items if it.slot_id]
            for key, kind in all_keys:
                day_map = per_key_day_stores.get(key, {})
                days_present = len(day_map)
                avail_pct = (
                    round(100.0 * days_present / total_days, 1) if total_days else 0.0
                )
                dates_sorted = sorted(day_map.keys())
                avg_stores = (
                    round(sum(len(v) for v in day_map.values()) / days_present, 1)
                    if days_present
                    else 0.0
                )
                ch_map = per_key_day_chains.get(key, {})
                avg_chains = (
                    round(sum(len(v) for v in ch_map.values()) / days_present, 1)
                    if days_present
                    else 0.0
                )
                out[key] = ItemHistoryCoverage(
                    key=key,
                    item_kind=kind,
                    days_present=days_present,
                    total_history_days=total_days,
                    availability_pct=avail_pct,
                    first_date=dates_sorted[0] if dates_sorted else None,
                    last_date=dates_sorted[-1] if dates_sorted else None,
                    avg_stores_per_day=avg_stores,
                    avg_chains_per_day=avg_chains,
                )
            return out
        finally:
            con.close()

    def evaluate_basket_across_history(
        self,
        spec: EvolutionBasketSpec,
        *,
        slots: Sequence[ProductSlotSpec] = (),
        region: str = "AR-U",
        city: Optional[str] = None,
        cities: Optional[Sequence[str]] = None,
        since: Optional[date] = None,
        until: Optional[date] = None,
        pricing_mode: Literal["list", "promo"] = "list",
        public_session: Optional[Session] = None,
        carry_forward_days: int = 0,
        include_unpriced_cities: bool = False,
    ) -> HistoryBasketAnalysis:
        """Evaluates any fixed-EAN or hybrid EAN+slot basket across all local historical dates.

        Outliers are always excluded (``v_clean_prices``). With
        ``carry_forward_days`` > 0, a store that has no clean price for an article
        on a given day uses its latest clean price from up to that many days
        earlier. ``include_unpriced_cities`` also evaluates, on every date, the
        cities where nothing in the basket was priced.
        """
        if carry_forward_days < 0:
            raise ValueError("carry_forward_days cannot be negative")
        requested_cities: List[str] = []
        if cities:
            requested_cities.extend(c.strip() for c in cities if c and c.strip())
        if city and city.strip():
            requested_cities.append(city.strip())
        requested_cities = list(dict.fromkeys(requested_cities))

        slots_by_id = {s.slot_id: s for s in slots}
        req_slots: List[ProductSlotSpec] = []
        for it in spec.slot_items:
            if not it.slot_id or it.slot_id not in slots_by_id:
                raise LookupError(
                    f"Basket '{spec.key}' references unknown slot_id '{it.slot_id}'."
                )
            req_slots.append(slots_by_id[it.slot_id])

        fixed_eans = {it.ean for it in spec.ean_items}
        daily_evals: Dict[Tuple[date, str], CityBasketEvaluation] = {}
        partial_feed_keys: set[Tuple[date, str]] = set()
        source_notes: List[str] = []
        max_duckdb_date: Optional[date] = None
        seen_cities: set[str] = set()

        if self.is_available:
            con = self._connect()
            try:
                max_row = con.execute(
                    "SELECT MAX(price_date) FROM v_clean_prices WHERE price_list_int > 0"
                ).fetchone()
                if max_row and max_row[0] is not None:
                    max_duckdb_date = _to_date(max_row[0])

                slot_eans_map, ean_base_amt = self._map_duckdb_articles_to_slots(
                    con, req_slots
                )
                all_eans = set(fixed_eans)
                ean_to_slots: Dict[str, List[str]] = defaultdict(list)
                for sid, s_eans in slot_eans_map.items():
                    all_eans.update(s_eans)
                    for se in s_eans:
                        ean_to_slots[se].append(sid)

                if all_eans:
                    resolved_duck_cities = (
                        self._resolve_duckdb_cities(con, requested_cities)
                        if requested_cities
                        else []
                    )
                    # Fetch partial feed flags in range
                    pf_sql = "SELECT price_date, city FROM v_feed_completeness WHERE partial_feed_day = TRUE"
                    pf_params: List[Any] = []
                    if resolved_duck_cities:
                        c_ph = ",".join(["?"] * len(resolved_duck_cities))
                        pf_sql += f" AND LOWER(city) IN ({c_ph})"
                        pf_params.extend(resolved_duck_cities)
                    if since:
                        pf_sql += " AND price_date >= ?"
                        pf_params.append(since)
                    if until:
                        pf_sql += " AND price_date <= ?"
                        pf_params.append(until)
                    for pf_dt, pf_city in con.execute(pf_sql, pf_params).fetchall():
                        partial_feed_keys.add((_to_date(pf_dt), str(pf_city)))

                    # Fetch all price observations in one vectorized DuckDB query.
                    # Each price applies from its own date until the store's next price
                    # for the article, and at most ``carry_forward_days`` after it.
                    ean_list = sorted(all_eans)
                    placeholders = ",".join(["?"] * len(ean_list))
                    window_sql = ""
                    window_params: List[Any] = []
                    if since:
                        window_sql += " AND price_date >= ?"
                        window_params.append(since - timedelta(days=carry_forward_days))
                    if until:
                        window_sql += " AND price_date <= ?"
                        window_params.append(until)
                    sql = f"""
                        WITH eval_dates AS (
                            SELECT DISTINCT price_date AS eval_date
                            FROM v_clean_prices
                            WHERE price_list_int > 0{window_sql}
                        ),
                        priced AS (
                            SELECT
                                *,
                                LEAD(price_date) OVER (
                                    PARTITION BY store_code, ean ORDER BY price_date
                                ) AS next_date
                            FROM v_clean_prices
                            WHERE price_list_int > 0
                              AND ean IN ({placeholders}){window_sql}
                        )
                        SELECT
                            d.eval_date,
                            p.price_date,
                            p.city,
                            p.store_code,
                            p.chain_name,
                            COALESCE(s.branch_name, p.store_code) AS branch_name,
                            p.ean,
                            p.price_list_int,
                            CAST(ROUND(p.promo1_price) AS INTEGER) AS promo1_int,
                            p.unit_price_list
                        FROM priced p
                        JOIN eval_dates d
                          ON d.eval_date >= p.price_date
                         AND d.eval_date <= p.price_date + {int(carry_forward_days)}
                         AND (p.next_date IS NULL OR d.eval_date < p.next_date)
                        LEFT JOIN v_stores s ON s.store_code = p.store_code
                        WHERE TRUE
                    """
                    params: List[Any] = [*window_params, *ean_list, *window_params]
                    if resolved_duck_cities:
                        c_ph = ",".join(["?"] * len(resolved_duck_cities))
                        sql += f" AND LOWER(p.city) IN ({c_ph})"
                        params.extend(resolved_duck_cities)
                    if since:
                        sql += " AND d.eval_date >= ?"
                        params.append(since)

                    # Partition rows by (price_date, city)
                    fixed_obs_by_dc: Dict[
                        Tuple[date, str], List[StorePriceObservation]
                    ] = defaultdict(list)
                    slot_cands_by_dcs: Dict[
                        Tuple[date, str, str], List[SlotPriceCandidate]
                    ] = defaultdict(list)
                    dc_keys: set[Tuple[date, str]] = set()

                    for (
                        r_eval_dt,
                        r_dt,
                        r_city,
                        r_sc,
                        r_chain,
                        r_branch,
                        r_ean,
                        p_list_int,
                        promo1_int,
                        uprice_list,
                    ) in con.execute(sql, params).fetchall():
                        d = _to_date(r_eval_dt)
                        observed_on = _to_date(r_dt)
                        city_str = str(r_city)
                        seen_cities.add(city_str)
                        dc_keys.add((d, city_str))
                        ean_str = str(r_ean)
                        eff_price = int(p_list_int)
                        eff_uprice = (
                            float(uprice_list)
                            if (uprice_list is not None and float(uprice_list) > 0)
                            else None
                        )
                        if (
                            pricing_mode == "promo"
                            and promo1_int is not None
                            and 0 < int(promo1_int) < eff_price
                        ):
                            ratio = int(promo1_int) / eff_price
                            eff_price = int(promo1_int)
                            if eff_uprice is not None:
                                eff_uprice = round(eff_uprice * ratio, 2)

                        label = f"{r_chain or ''} {r_branch or ''}".strip() or str(r_sc)
                        if ean_str in fixed_eans:
                            fixed_obs_by_dc[(d, city_str)].append(
                                StorePriceObservation(
                                    ean=ean_str,
                                    store_code=str(r_sc),
                                    store_label=label,
                                    price=eff_price,
                                    price_date=observed_on,
                                )
                            )
                        for sid in ean_to_slots.get(ean_str, ()):
                            slot_cands_by_dcs[(d, city_str, sid)].append(
                                SlotPriceCandidate(
                                    ean=ean_str,
                                    store_code=str(r_sc),
                                    store_label=label,
                                    price=eff_price,
                                    unit_price=eff_uprice,
                                    pkg_base_amount=ean_base_amt.get(ean_str),
                                    price_date=observed_on,
                                )
                            )

                    if include_unpriced_cities:
                        dates_sql = (
                            "SELECT DISTINCT price_date FROM v_clean_prices "
                            "WHERE price_list_int > 0"
                        )
                        dates_params: List[Any] = []
                        if since:
                            dates_sql += " AND price_date >= ?"
                            dates_params.append(since)
                        if until:
                            dates_sql += " AND price_date <= ?"
                            dates_params.append(until)
                        eval_dates = [
                            _to_date(r[0])
                            for r in con.execute(dates_sql, dates_params).fetchall()
                        ]
                        display_names = {
                            str(r[0]).strip().lower(): str(r[0])
                            for r in con.execute(
                                "SELECT DISTINCT city FROM v_stores "
                                "WHERE city IS NOT NULL AND city != ''"
                            ).fetchall()
                        }
                        dc_keys.update(
                            (d, display_names[c])
                            for d in eval_dates
                            for c in (resolved_duck_cities or display_names)
                            if c in display_names
                        )

                    for d, city_str in sorted(dc_keys):
                        obs: List[StorePriceObservation] = list(
                            fixed_obs_by_dc.get((d, city_str), [])
                        )
                        for slot_it in spec.slot_items:
                            if not slot_it.slot_id:
                                continue
                            slot_spec = slots_by_id[slot_it.slot_id]
                            s_obs, _ = resolve_slot_line_observations(
                                slot_spec,
                                slot_cands_by_dcs.get(
                                    (d, city_str, slot_spec.slot_id), []
                                ),
                                target_quantity=slot_it.target_quantity,
                                selection_policy=slot_it.selection_policy,
                            )
                            obs.extend(s_obs)
                        daily_evals[(d, city_str)] = (
                            BasketEvolutionEvaluator.evaluate_city(
                                city=city_str,
                                basket=spec,
                                observations=obs,
                                price_date=d,
                            )
                        )
                    source_notes.append(
                        f"DuckDB history evaluated ({len(dc_keys)} city-days up to {max_duckdb_date})."
                    )
            finally:
                con.close()

        # Optionally merge tail dates from public.sqlite strictly newer than DuckDB
        if public_session is not None:
            pub_dates_stmt = (
                select(DailyPrice.date).where(DailyPrice.price > 0).distinct()
            )
            if max_duckdb_date is not None:
                pub_dates_stmt = pub_dates_stmt.where(DailyPrice.date > max_duckdb_date)
            if since is not None:
                pub_dates_stmt = pub_dates_stmt.where(DailyPrice.date >= since)
            if until is not None:
                pub_dates_stmt = pub_dates_stmt.where(DailyPrice.date <= until)
            tail_dates = sorted(
                _to_date(r)
                for r in public_session.execute(pub_dates_stmt).scalars().all()
            )
            if tail_dates:
                # Only evaluate latest public.sqlite snapshot date (since public.sqlite
                # deduplicates to latest per (ean, store_code) across 7-day rolling window)
                latest_pub_date = tail_dates[-1]
                city_stmt = (
                    select(PointOfSale.city)
                    .where(PointOfSale.city.isnot(None), PointOfSale.city != "")
                    .distinct()
                )
                if requested_cities:
                    norm_req = [strip_accents(c.lower()) for c in requested_cities]
                    city_stmt = city_stmt.where(
                        _sql_unaccent_lower(PointOfSale.city).in_(norm_req)
                    )
                pub_cities = sorted(
                    str(c)
                    for c in public_session.execute(city_stmt).scalars().all()
                    if c
                )

                slot_resolver = (
                    PublicDbSlotResolver(public_session, req_slots)
                    if req_slots
                    else None
                )
                matched_cache = (
                    slot_resolver.match_catalog_articles([s.slot_id for s in req_slots])
                    if slot_resolver is not None
                    else None
                )

                for c_name in pub_cities:
                    obs_tail: List[StorePriceObservation] = []
                    if fixed_eans:
                        dp_stmt = (
                            select(
                                DailyPrice.ean,
                                DailyPrice.store_code,
                                DailyPrice.date,
                                DailyPrice.price,
                                PointOfSale.brand_name,
                                PointOfSale.branch_name,
                            )
                            .join(
                                PointOfSale, DailyPrice.store_code == PointOfSale.code
                            )
                            .where(
                                _sql_unaccent_lower(PointOfSale.city)
                                == strip_accents(c_name.lower()),
                                DailyPrice.date <= latest_pub_date,
                                DailyPrice.price > 0,
                                DailyPrice.ean.in_(sorted(fixed_eans)),
                            )
                            .order_by(DailyPrice.date.desc())
                        )
                        dedup_tail: Dict[Tuple[str, str], Tuple[date, int, str]] = {}
                        for (
                            r_ean,
                            r_sc,
                            r_dt,
                            r_p,
                            r_ch,
                            r_br,
                        ) in public_session.execute(dp_stmt).all():
                            dt_v = _to_date(r_dt)
                            k = (str(r_ean), str(r_sc))
                            if k not in dedup_tail or dt_v > dedup_tail[k][0]:
                                lbl = f"{r_ch or ''} {r_br or ''}".strip() or str(r_sc)
                                dedup_tail[k] = (dt_v, int(r_p), lbl)
                        for (r_ean, r_sc), (dt_v, r_p, lbl) in dedup_tail.items():
                            obs_tail.append(
                                StorePriceObservation(
                                    ean=r_ean,
                                    store_code=r_sc,
                                    store_label=lbl,
                                    price=r_p,
                                    price_date=dt_v,
                                )
                            )
                    if slot_resolver is not None and spec.slot_items:
                        s_obs, _ = slot_resolver.resolve_city_slot_observations(
                            city=c_name,
                            price_date=latest_pub_date,
                            slot_items=spec.slot_items,
                            matched_articles_cache=matched_cache,
                        )
                        obs_tail.extend(s_obs)
                    if obs_tail or include_unpriced_cities:
                        daily_evals[(latest_pub_date, c_name)] = (
                            BasketEvolutionEvaluator.evaluate_city(
                                city=c_name,
                                basket=spec,
                                observations=obs_tail,
                                price_date=latest_pub_date,
                            )
                        )
                source_notes.append(
                    f"Merged latest public.sqlite snapshot ({latest_pub_date.isoformat()})."
                )

        # Build summary records & analytics
        summaries_by_city: Dict[str, List[EvolutionSummaryRecord]] = defaultdict(list)
        all_summaries: List[EvolutionSummaryRecord] = []
        for (d, c_name), ev in sorted(daily_evals.items()):
            rec = EvolutionSummaryRecord(
                price_date=d,
                basket_key=spec.key,
                basket_name=spec.name,
                region=region,
                city=c_name,
                composition_hash=spec.composition_hash,
                requested_items_count=ev.requested_items_count,
                matched_items_count=ev.matched_items_count,
                active_stores_count=ev.active_stores_count,
                complete_stores_count=ev.complete_stores_count,
                total_min_price=ev.total_min_price,
                total_reference_price=ev.total_reference_price,
                total_max_price=ev.total_max_price,
                best_store_code=ev.best_store_code,
                best_store_label=ev.best_store_label,
                best_store_total=ev.best_store_total,
                worst_store_label=ev.worst_store_label,
                worst_store_total=ev.worst_store_total,
                dispersion_pct=ev.dispersion_pct,
                store_dispersion_pct=ev.store_dispersion_pct,
                prices_count=ev.prices_count,
                carried_prices_count=ev.carried_prices_count,
            )
            summaries_by_city[c_name].append(rec)
            all_summaries.append(rec)

        trend_by_city = {
            c_name: build_trend(recs)
            for c_name, recs in sorted(summaries_by_city.items())
        }
        store_rankings = rank_best_stores(all_summaries)

        # Inflation drivers for target city (or primary city with most observations)
        drivers: List[ItemInflationDriver] = []
        target_city_for_drivers: Optional[str] = None
        if city and summaries_by_city:
            target_city_for_drivers = next(iter(summaries_by_city.keys()))
        elif summaries_by_city:
            target_city_for_drivers = max(
                summaries_by_city.keys(),
                key=lambda c: (
                    sum(1 for r in summaries_by_city[c] if r.is_complete),
                    len(summaries_by_city[c]),
                    c,
                ),
            )
        if target_city_for_drivers:
            c_recs = sorted(
                summaries_by_city[target_city_for_drivers], key=lambda r: r.price_date
            )
            complete_recs = [r for r in c_recs if r.is_complete]
            driver_pool = complete_recs if len(complete_recs) >= 2 else c_recs
            if len(driver_pool) >= 2:
                first_rec = driver_pool[0]
                last_rec = driver_pool[-1]
                first_ev = daily_evals[(first_rec.price_date, target_city_for_drivers)]
                last_ev = daily_evals[(last_rec.price_date, target_city_for_drivers)]
                first_items: List[Dict[str, object]] = [
                    {
                        "ean": it.ean,
                        "product_name": it.name or it.ean,
                        "quantity": it.quantity,
                        "numerator": it.numerator,
                        "denominator": it.denominator,
                        "min_price": it.min_price,
                        "reference_price": it.reference_price,
                        "max_price": it.max_price,
                        "cheapest_store_code": it.cheapest_store_code,
                    }
                    for it in first_ev.items
                ]
                last_items: List[Dict[str, object]] = [
                    {
                        "ean": it.ean,
                        "product_name": it.name or it.ean,
                        "quantity": it.quantity,
                        "numerator": it.numerator,
                        "denominator": it.denominator,
                        "min_price": it.min_price,
                        "reference_price": it.reference_price,
                        "max_price": it.max_price,
                        "cheapest_store_code": it.cheapest_store_code,
                    }
                    for it in last_ev.items
                ]
                drivers = calculate_inflation_drivers(
                    initial_items=first_items,
                    latest_items=last_items,
                    initial_basket_total=first_rec.total_reference_price,
                    latest_basket_total=last_rec.total_reference_price,
                )

        dates_evaluated = sorted({d for d, _ in daily_evals.keys()})
        return HistoryBasketAnalysis(
            basket_key=spec.key,
            basket_name=spec.name,
            composition_hash=spec.composition_hash,
            pricing_mode=pricing_mode,
            city_filter=city,
            since=since,
            until=until,
            dates_evaluated=dates_evaluated,
            daily_evaluations=daily_evals,
            partial_feed_keys=partial_feed_keys,
            trend_by_city=trend_by_city,
            store_rankings=store_rankings,
            inflation_drivers=drivers,
            source_notes=source_notes,
        )
