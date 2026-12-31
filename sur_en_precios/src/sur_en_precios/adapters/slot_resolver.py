"""SQLAlchemy adapter that resolves homogeneous ProductSlotSpec offers from public.sqlite."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from sur_en_precios.adapters.database.repositories import _sql_unaccent_lower
from sur_en_precios.domain.cleaner.text_utils import strip_accents
from sur_en_precios.domain.evolution import EvolutionBasketItem, StorePriceObservation
from sur_en_precios.domain.models_public import (
    Article,
    Category,
    DailyPrice,
    PointOfSale,
)
from sur_en_precios.domain.product_slots import (
    ProductSlotSpec,
    SlotPriceCandidate,
    match_article_to_slot,
    package_to_base_amount,
    resolve_slot_line_observations,
)

logger = logging.getLogger(__name__)

__all__ = [
    "MatchedSlotArticle",
    "PublicDbSlotResolver",
]


@dataclass(frozen=True)
class MatchedSlotArticle:
    """An article in public.sqlite matched to a ProductSlotSpec with price stats."""

    ean: str
    name: str
    brand_name: str
    package: str
    pkg_base_amount: Optional[float]
    base_unit: Optional[str]
    department: str
    subcategory: str
    stores_count: int
    chains: Tuple[str, ...]
    min_price: Optional[int]
    max_price: Optional[int]
    min_unit_price: Optional[float]
    max_unit_price: Optional[float]


class PublicDbSlotResolver:
    """Resolves ProductSlotSpec matches and store-level prices from public.sqlite."""

    def __init__(self, session: Session, slots: Sequence[ProductSlotSpec]) -> None:
        self._session = session
        self._slots = list(slots)
        self._slots_by_id: Dict[str, ProductSlotSpec] = {
            s.slot_id: s for s in self._slots
        }
        self._compiled_cache: Dict[
            str, Tuple[Tuple[re.Pattern[str], ...], Tuple[re.Pattern[str], ...]]
        ] = {}

    @property
    def slots_by_id(self) -> Dict[str, ProductSlotSpec]:
        return self._slots_by_id

    def get_slot(self, slot_id: str) -> ProductSlotSpec:
        clean = slot_id.strip()
        if clean not in self._slots_by_id:
            raise LookupError(
                f"Unknown product slot_id '{clean}'. Available slots: {sorted(self._slots_by_id)}"
            )
        return self._slots_by_id[clean]

    def match_catalog_articles(
        self,
        slot_ids: Optional[Sequence[str]] = None,
    ) -> Dict[
        str, List[Tuple[str, str, str, str, Optional[float], Optional[str], str, str]]
    ]:
        """Maps requested slot_ids to matching Article tuples in public.sqlite.

        Tuple layout:
        ``(ean, name, brand_name, package, pkg_base_amount, base_unit, department, subcategory)``.
        """
        target_slots = (
            [self.get_slot(sid) for sid in slot_ids]
            if slot_ids is not None
            else self._slots
        )
        if not target_slots:
            return {}

        parent_cat = aliased(Category)
        stmt = (
            select(
                Article.ean,
                Article.name,
                Article.clean_description,
                Article.brand_name,
                Article.package,
                Article.package_amount,
                Article.package_unit,
                parent_cat.name,
                Category.name,
            )
            .outerjoin(Category, Article.category_id == Category.id)
            .outerjoin(parent_cat, Category.parent_id == parent_cat.id)
        )

        matched: Dict[
            str,
            List[Tuple[str, str, str, str, Optional[float], Optional[str], str, str]],
        ] = defaultdict(list)

        for (
            ean,
            name,
            clean_desc,
            brand_name,
            pkg,
            pkg_amt,
            pkg_unit,
            dept_name,
            subcat_name,
        ) in self._session.execute(stmt).all():
            base_amt, base_unit = package_to_base_amount(pkg_amt, pkg_unit)
            row_tuple = (
                str(ean),
                str(name or ""),
                str(brand_name or ""),
                str(pkg or ""),
                base_amt,
                base_unit,
                str(dept_name or ""),
                str(subcat_name or ""),
            )
            for candidate_slot in target_slots:
                slot = match_article_to_slot(
                    (candidate_slot,),
                    ean=ean,
                    name=name or "",
                    clean_description=clean_desc or "",
                    brand_name=brand_name or "",
                    department=dept_name or "",
                    package_amount=pkg_amt,
                    package_unit=pkg_unit,
                    compiled_cache=self._compiled_cache,
                )
                if slot is not None:
                    matched[slot.slot_id].append(row_tuple)
        return matched

    def resolve_city_slot_observations(
        self,
        *,
        city: str,
        price_date: date,
        slot_items: Sequence[EvolutionBasketItem],
        matched_articles_cache: Optional[
            Dict[
                str,
                List[
                    Tuple[str, str, str, str, Optional[float], Optional[str], str, str]
                ],
            ]
        ] = None,
    ) -> Tuple[List[StorePriceObservation], Dict[str, Dict[str, str]]]:
        """Resolves slot basket items into store-level observations for a city on <= price_date.

        Returns ``(observations, winning_eans_by_slot_id)``.
        """
        if not slot_items:
            return [], {}

        req_slot_ids = [it.slot_id for it in slot_items if it.slot_id]
        matched_map = (
            matched_articles_cache
            if matched_articles_cache is not None
            else self.match_catalog_articles(req_slot_ids)
        )

        all_eans: set[str] = set()
        ean_base_amt: Dict[str, Optional[float]] = {}
        for sid in req_slot_ids:
            for row in matched_map.get(sid, []):
                all_eans.add(row[0])
                ean_base_amt[row[0]] = row[4]

        if not all_eans:
            return [], {}

        city_norm = strip_accents(city.strip().lower())
        ean_list = sorted(all_eans)
        deduped: Dict[Tuple[str, str], Tuple[date, int, Optional[float], str]] = {}
        chunk_size = 500
        for i in range(0, len(ean_list), chunk_size):
            chunk = ean_list[i : i + chunk_size]
            stmt = (
                select(
                    DailyPrice.ean,
                    DailyPrice.store_code,
                    DailyPrice.date,
                    DailyPrice.price,
                    DailyPrice.unit_price,
                    PointOfSale.brand_name,
                    PointOfSale.branch_name,
                )
                .join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
                .where(
                    _sql_unaccent_lower(PointOfSale.city) == city_norm,
                    DailyPrice.date <= price_date,
                    DailyPrice.price > 0,
                    DailyPrice.ean.in_(chunk),
                )
                .order_by(DailyPrice.date.desc())
            )
            for (
                row_ean,
                st_code,
                row_dt,
                row_p,
                row_up,
                chain,
                branch,
            ) in self._session.execute(stmt).all():
                parsed_dt = (
                    date.fromisoformat(row_dt) if isinstance(row_dt, str) else row_dt
                )
                key = (str(row_ean), str(st_code))
                if key not in deduped or parsed_dt > deduped[key][0]:
                    label = f"{chain or ''} {branch or ''}".strip() or str(st_code)
                    deduped[key] = (
                        parsed_dt,
                        int(row_p),
                        float(row_up) if row_up is not None else None,
                        label,
                    )

        by_ean_offers: Dict[str, List[Tuple[str, int, Optional[float], str, date]]] = (
            defaultdict(list)
        )
        for (row_ean, st_code), (obs_dt, price_val, uprice, label) in deduped.items():
            by_ean_offers[row_ean].append((st_code, price_val, uprice, label, obs_dt))

        all_obs: List[StorePriceObservation] = []
        winning_by_slot: Dict[str, Dict[str, str]] = {}

        for item in slot_items:
            if not item.slot_id:
                continue
            slot = self.get_slot(item.slot_id)
            candidates: List[SlotPriceCandidate] = []
            for row in matched_map.get(slot.slot_id, []):
                row_ean = row[0]
                base_amt = row[4]
                for st_code, price_val, uprice, label, obs_dt in by_ean_offers.get(
                    row_ean, []
                ):
                    candidates.append(
                        SlotPriceCandidate(
                            ean=row_ean,
                            store_code=st_code,
                            store_label=label,
                            price=price_val,
                            unit_price=uprice,
                            pkg_base_amount=base_amt,
                            price_date=obs_dt,
                        )
                    )
            obs, winners = resolve_slot_line_observations(
                slot,
                candidates,
                target_quantity=item.target_quantity,
                selection_policy=item.selection_policy,
            )
            all_obs.extend(obs)
            winning_by_slot[slot.slot_id] = winners

        return all_obs, winning_by_slot

    def preview_slot_matches(
        self,
        slot_id: str,
        *,
        city: Optional[str] = None,
        price_date: Optional[date] = None,
        limit: int = 30,
    ) -> Tuple[ProductSlotSpec, List[MatchedSlotArticle]]:
        """Returns priced catalog matches for a single slot with per-SKU stats."""
        slot = self.get_slot(slot_id)
        matched_rows = self.match_catalog_articles([slot.slot_id]).get(slot.slot_id, [])
        if not matched_rows:
            return slot, []

        eans = [r[0] for r in matched_rows]
        city_norm = strip_accents(city.strip().lower()) if city else None

        deduped: Dict[Tuple[str, str], Tuple[date, int, Optional[float], str]] = {}
        chunk_size = 500
        for i in range(0, len(eans), chunk_size):
            chunk = eans[i : i + chunk_size]
            stmt = (
                select(
                    DailyPrice.ean,
                    DailyPrice.store_code,
                    DailyPrice.date,
                    DailyPrice.price,
                    DailyPrice.unit_price,
                    PointOfSale.brand_name,
                )
                .join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
                .where(DailyPrice.price > 0, DailyPrice.ean.in_(chunk))
            )
            if city_norm:
                stmt = stmt.where(_sql_unaccent_lower(PointOfSale.city) == city_norm)
            if price_date is not None:
                stmt = stmt.where(DailyPrice.date <= price_date)
            stmt = stmt.order_by(DailyPrice.date.desc())
            for row_ean, st_code, row_dt, row_p, row_up, chain in self._session.execute(
                stmt
            ).all():
                parsed_dt = (
                    date.fromisoformat(row_dt) if isinstance(row_dt, str) else row_dt
                )
                key = (str(row_ean), str(st_code))
                if key not in deduped or parsed_dt > deduped[key][0]:
                    deduped[key] = (
                        parsed_dt,
                        int(row_p),
                        float(row_up) if row_up is not None else None,
                        str(chain or ""),
                    )

        per_ean: Dict[str, List[Tuple[int, Optional[float], str]]] = defaultdict(list)
        for (row_ean, _), (_, p_val, u_val, chain) in deduped.items():
            per_ean[row_ean].append((p_val, u_val, chain))

        results: List[MatchedSlotArticle] = []
        for ean, name, brand, pkg, base_amt, base_unit, dept, subcat in matched_rows:
            obs = per_ean.get(ean, [])
            if not obs:
                continue
            valid_unit_prices: List[float] = []
            valid_prices: List[int] = []
            chains: set[str] = set()
            for p_val, u_val, chain in obs:
                eff_u = (
                    u_val
                    if (u_val is not None and u_val > 0)
                    else (
                        round(p_val / base_amt, 2)
                        if base_amt and base_amt > 0
                        else None
                    )
                )
                if eff_u is not None and not (
                    slot.min_unit_price_ars <= eff_u <= slot.max_unit_price_ars
                ):
                    continue
                valid_prices.append(p_val)
                if eff_u is not None:
                    valid_unit_prices.append(eff_u)
                if chain:
                    chains.add(chain)
            if not valid_prices:
                continue
            results.append(
                MatchedSlotArticle(
                    ean=ean,
                    name=name,
                    brand_name=brand,
                    package=pkg,
                    pkg_base_amount=base_amt,
                    base_unit=base_unit,
                    department=dept,
                    subcategory=subcat,
                    stores_count=len(valid_prices),
                    chains=tuple(sorted(chains)),
                    min_price=min(valid_prices),
                    max_price=max(valid_prices),
                    min_unit_price=min(valid_unit_prices)
                    if valid_unit_prices
                    else None,
                    max_unit_price=max(valid_unit_prices)
                    if valid_unit_prices
                    else None,
                )
            )

        results.sort(
            key=lambda m: (
                -len(m.chains),
                -m.stores_count,
                m.min_unit_price if m.min_unit_price is not None else float("inf"),
                m.name.lower(),
            )
        )
        return slot, results[: max(1, limit)]
