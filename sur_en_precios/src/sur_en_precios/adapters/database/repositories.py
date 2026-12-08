"""SQLAlchemy 2.0 repository implementations for catalog, prices, and users."""

from __future__ import annotations

import logging
import re
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, case, delete, distinct, func, literal, or_, select, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, aliased, joinedload, noload, selectinload

from sur_en_precios.domain.cleaner.text_utils import (
    slugify,
    strip_accents,
)
from sur_en_precios.domain.models import (
    ArticlePriceStats,
    ArticlePriceSummary,
    ArticleSearchCriteria,
    ArticleSearchFacets,
    ArticleSearchHit,
    ArticleSearchPage,
    PriceWindow,
    SearchFacetValue,
    StorePriceDetail,
)
from sur_en_precios.domain.models_public import (
    Article,
    Brand,
    Category,
    DailyPrice,
    DailyProductMetric,
    PointOfSale,
    Tag,
)
from sur_en_precios.domain.models_user import (
    Basket,
    BasketItem,
    User,
)
from sur_en_precios.domain.ports import (
    CatalogRepositoryPort,
    PriceRepositoryPort,
    UserRepositoryPort,
)
from sur_en_precios.domain.services import (
    PriceMetricsCalculator,
    fuzzy_similarity_ratio,
)

logger = logging.getLogger("sur_en_precios.repositories")

CHUNK_SIZE = 500

_SEARCH_STOPWORDS = frozenset(
    {
        "a",
        "al",
        "con",
        "de",
        "del",
        "el",
        "en",
        "la",
        "las",
        "lo",
        "los",
        "o",
        "para",
        "por",
        "sin",
        "u",
        "un",
        "una",
        "unas",
        "unos",
        "x",
        "y",
    }
)

_UMBRELLA_CATEGORY_QUERY_SLUGS: Dict[str, Tuple[str, ...]] = {
    "fruta": ("frutas-frescas",),
    "verdura": ("verduras-y-hortalizas", "verduleria-general"),
    "hortaliza": ("verduras-y-hortalizas",),
    "carne": (
        "carnes-vacuna",
        "carnes-cerdo",
        "carnes-pollo-y-granja",
        "carnes-general",
    ),
    "pescado": ("carnes-pescados-y-mariscos",),
    "marisco": ("carnes-pescados-y-mariscos",),
    "lacteo": (
        "lacteos-leches",
        "lacteos-yogures",
        "lacteos-quesos",
        "lacteos-mantecas-y-cremas",
    ),
    "fiambre": ("lacteos-fiambres-y-embutidos",),
    "embutido": ("lacteos-fiambres-y-embutidos",),
    "infusion": ("bebidas-infusiones",),
    "golosina": ("almacen-chocolates-y-golosinas",),
    "bebida": ("bebidas",),
    "limpieza": ("limpieza",),
    "perfumeria": ("perfumeria-y-cuidado-personal",),
    "mascota": ("mascotas",),
    "panaderia": ("panaderia-panificados", "panaderia-facturas-budines-y-tortas"),
    "congelado": (
        "congelados-comidas-y-rebozados",
        "congelados-verduras",
        "congelados-helados-y-postres",
        "congelados-general",
    ),
}

_ES_PLURAL_ES_CONSONANTS = frozenset({"l", "r", "n", "d", "j"})


def _spanish_stem(token: str) -> str:
    """Lightweight Spanish singular stemmer for retail search queries."""
    t = strip_accents(token.strip().lower())
    if len(t) < 4:
        return t
    if t.endswith("ces") and len(t) >= 5:
        return t[:-3] + "z"
    if t.endswith("es") and len(t) >= 5 and t[-3] in _ES_PLURAL_ES_CONSONANTS:
        return t[:-2]
    if t.endswith("s") and not t.endswith(("ss", "is", "us")):
        return t[:-1]
    return t


def _sql_unaccent_lower(col: Any) -> Any:
    """SQLite expression normalizing Spanish accented characters and ñ to lowercase ASCII."""
    expr: Any = func.lower(func.coalesce(col, ""))
    for src, dst in (
        ("á", "a"),
        ("é", "e"),
        ("í", "i"),
        ("ó", "o"),
        ("ú", "u"),
        ("Á", "a"),
        ("É", "e"),
        ("Í", "i"),
        ("Ó", "o"),
        ("Ú", "u"),
        ("ü", "u"),
        ("Ü", "u"),
        ("ñ", "n"),
        ("Ñ", "n"),
    ):
        expr = func.replace(expr, src, dst)
    return expr


def _normalize_city_filter(city: Optional[str]) -> Optional[str]:
    """Normalizes optional city filter string; empty or 'all' disables city filtering."""
    if not city:
        return None
    cleaned = city.strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    return cleaned


def _fast_fuzzy_ratio(q_norm: str, target_norm: str, min_ratio: float = 0.0) -> float:
    """Computes fuzzy_similarity_ratio with an O(1) length-ratio upper-bound short-circuit."""
    if not q_norm or not target_norm:
        return 0.0
    if q_norm == target_norm:
        return 1.0
    if q_norm in target_norm:
        return max(0.7, len(q_norm) / len(target_norm))
    max_len = max(len(q_norm), len(target_norm))
    min_len = min(len(q_norm), len(target_norm))
    if min_ratio > 0.0 and (min_len / max_len) < min_ratio:
        return 0.0
    return fuzzy_similarity_ratio(q_norm, target_norm)


def _get_brand_str(item: Any) -> Optional[str]:
    b = getattr(item, "brand_name", None) or getattr(item, "brand", None)
    if b is not None and hasattr(b, "brand"):
        return str(b.brand)
    if b is not None and hasattr(b, "name"):
        return str(b.name)
    return str(b) if b is not None else None


def _get_category_str(item: Any) -> Optional[str]:
    c = getattr(item, "category", None)
    if c is not None and hasattr(c, "content"):
        return str(c.content)
    if c is not None and hasattr(c, "name"):
        return str(c.name)
    if c is not None and hasattr(c, "category"):
        return str(c.category)
    return str(c) if c is not None else None


def _get_description_str(item: Any) -> str:
    if hasattr(item, "clean_description") and item.clean_description:
        return str(item.clean_description)
    d = getattr(item, "description", None)
    if d is not None and hasattr(d, "content"):
        return str(d.content)
    if d is not None and hasattr(d, "description"):
        return str(d.description)
    if hasattr(item, "name") and item.name:
        return str(item.name)
    return str(d) if d is not None else ""


def _get_ean_str(item: Any) -> str:
    if hasattr(item, "ean") and item.ean:
        return str(item.ean)
    an = getattr(item, "article_number", None)
    if an is not None and hasattr(an, "ean"):
        return str(an.ean)
    c = getattr(item, "code", None)
    if c is not None and hasattr(c, "ean"):
        return str(c.ean)
    return str(item) if item is not None else ""


def _get_store_code(s: Any) -> str:
    if hasattr(s, "code") and s.code:
        return str(s.code)
    if hasattr(s, "id") and s.id:
        return str(s.id)
    return str(s)


def _get_chain_name(s: Any) -> str:
    if hasattr(s, "brand_name") and s.brand_name:
        return str(s.brand_name)
    if hasattr(s, "chain_name") and s.chain_name:
        return str(s.chain_name)
    if hasattr(s, "flag") and s.flag:
        return str(s.flag.flag if hasattr(s.flag, "flag") else s.flag)
    return ""


def _get_store_name(s: Any) -> str:
    if hasattr(s, "branch_name") and s.branch_name:
        return str(s.branch_name)
    if hasattr(s, "store_name") and s.store_name:
        return str(s.store_name)
    if hasattr(s, "branch") and s.branch:
        return str(s.branch.branch if hasattr(s.branch, "branch") else s.branch)
    return ""


def _get_city_name(s: Any) -> str:
    if hasattr(s, "city") and s.city:
        c = s.city
        if hasattr(c, "name"):
            return str(c.name)
        return str(c)
    if hasattr(s, "place") and s.place and hasattr(s.place, "city") and s.place.city:
        city_obj = s.place.city
        return str(getattr(city_obj, "name", city_obj))
    return "General"


class SqlAlchemyCatalogRepository(CatalogRepositoryPort):
    """SQLAlchemy 2.0 repository implementation for article and store catalog."""

    def __init__(self, session: Session):
        self._session = session

    def save_articles(self, articles: List[Any], batch_size: int = 10_000) -> None:
        if not articles:
            return

        # 1. Ensure Brands exist and resolve brand_map
        brand_names = {
            b.strip() for a in articles if (b := _get_brand_str(a)) and b.strip()
        }
        brand_map: Dict[str, Optional[int]] = {}
        brand_canonical_name: Dict[str, str] = {}
        if brand_names:
            existing_brands = self._session.execute(select(Brand)).scalars().all()
            name_to_brand: Dict[str, Brand] = {b.name: b for b in existing_brands}
            slug_to_brand: Dict[str, Brand] = {b.slug: b for b in existing_brands}

            for b_name in sorted(brand_names):
                if b_name in name_to_brand:
                    continue
                b_slug = slugify(b_name)
                if not b_slug:
                    continue
                if b_slug in slug_to_brand:
                    name_to_brand[b_name] = slug_to_brand[b_slug]
                    continue

                # Brand is genuinely new
                nb = Brand(name=b_name, slug=b_slug)
                self._session.add(nb)
                name_to_brand[b_name] = nb
                slug_to_brand[b_slug] = nb

            self._session.flush()

            for b_name in brand_names:
                brand_obj = name_to_brand.get(b_name)
                if not brand_obj:
                    b_slug = slugify(b_name)
                    brand_obj = slug_to_brand.get(b_slug)
                if brand_obj and brand_obj.id:
                    brand_map[b_name] = brand_obj.id
                    brand_canonical_name[b_name] = brand_obj.name

        # 2. Upsert Articles
        rows = []
        for a in articles:
            ean = _get_ean_str(a)
            if not ean:
                continue
            desc = _get_description_str(a)
            name = getattr(a, "name", None) or desc
            raw_brand_name = _get_brand_str(a)
            brand_name = (
                brand_canonical_name.get(raw_brand_name, raw_brand_name)
                if raw_brand_name
                else None
            )
            b_id = (
                brand_map.get(raw_brand_name)
                if raw_brand_name
                else getattr(a, "brand_id", None)
            )
            pkg = getattr(a, "package", None)
            pkg_amt = getattr(a, "package_amount", None)
            pkg_unit = getattr(a, "package_unit", None)
            cat_id = getattr(a, "category_id", None)

            rows.append(
                {
                    "ean": ean,
                    "name": name,
                    "clean_description": desc,
                    "raw_description": getattr(a, "raw_description", desc),
                    "brand_id": b_id,
                    "brand_name": brand_name,
                    "package": pkg,
                    "package_amount": pkg_amt,
                    "package_unit": pkg_unit,
                    "category_id": cat_id,
                    "is_reviewed": True
                    if getattr(a, "is_reviewed", None) is None
                    else bool(getattr(a, "is_reviewed")),
                }
            )

        for i in range(0, len(rows), CHUNK_SIZE):
            chunk = rows[i : i + CHUNK_SIZE]
            stmt = sqlite_insert(Article).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["ean"],
                set_={
                    "name": stmt.excluded.name,
                    "clean_description": stmt.excluded.clean_description,
                    "brand_name": stmt.excluded.brand_name,
                    "brand_id": stmt.excluded.brand_id,
                    "package": stmt.excluded.package,
                    "package_amount": stmt.excluded.package_amount,
                    "package_unit": stmt.excluded.package_unit,
                    "category_id": stmt.excluded.category_id,
                },
            )
            self._session.execute(stmt)

        self._session.commit()

    def save_stores(self, stores: List[Any], batch_size: int = 10_000) -> None:
        if not stores:
            return

        rows = []
        for s in stores:
            code = _get_store_code(s)
            if not code:
                continue

            place_ref = getattr(s, "place", None)
            addr = (
                getattr(place_ref, "address", None)
                if place_ref
                else getattr(s, "address", None)
            )
            lat = (
                getattr(place_ref, "latitude", None)
                if place_ref
                else getattr(s, "latitude", None)
            )
            lon = (
                getattr(place_ref, "longitude", None)
                if place_ref
                else getattr(s, "longitude", None)
            )

            rows.append(
                {
                    "code": code,
                    "sepa_id": getattr(s, "sepa_id", None),
                    "comercio_id": getattr(s, "comercio_id", None),
                    "bandera_id": getattr(s, "bandera_id", None),
                    "sucursal_id": getattr(s, "sucursal_id", None),
                    "business_name": getattr(s, "business_name", None)
                    or _get_chain_name(s),
                    "holding_group": getattr(s, "holding_group", None),
                    "brand_name": _get_chain_name(s),
                    "store_format": getattr(s, "store_format", None),
                    "branch_name": _get_store_name(s),
                    "address": str(addr) if addr is not None else None,
                    "city": _get_city_name(s),
                    "province": getattr(s, "province", "Chubut"),
                    "province_code": getattr(s, "province_code", "AR-U"),
                    "latitude": float(lat) if lat is not None else None,
                    "longitude": float(lon) if lon is not None else None,
                }
            )

        for i in range(0, len(rows), CHUNK_SIZE):
            chunk = rows[i : i + CHUNK_SIZE]
            stmt = (
                sqlite_insert(PointOfSale)
                .values(chunk)
                .on_conflict_do_nothing(index_elements=["code"])
            )
            self._session.execute(stmt)

        self._session.commit()

    def delete_stores_without_prices(self) -> int:
        """Removes PointOfSale rows that have no active DailyPrice observations."""
        active_codes_subq = select(DailyPrice.store_code).distinct()
        stmt = delete(PointOfSale).where(~PointOfSale.code.in_(active_codes_subq))
        res = self._session.execute(stmt)
        self._session.commit()
        return int(getattr(res, "rowcount", 0) or 0)

    def _resolve_store_codes(
        self, price_window: PriceWindow
    ) -> Tuple[Optional[List[str]], bool]:
        """Resolves matching PointOfSale codes for optional city and chain filters.

        Returns ``(store_codes_or_none, is_impossible)``.
        """
        city_clean = _normalize_city_filter(price_window.city)
        norm_chains = [
            strip_accents(c.strip().lower())
            for c in price_window.chains
            if c and c.strip()
        ]
        if not city_clean and not norm_chains:
            return None, False

        stmt = select(PointOfSale.code)
        if city_clean:
            city_norm = strip_accents(city_clean.lower())
            stmt = stmt.where(_sql_unaccent_lower(PointOfSale.city) == city_norm)
        if norm_chains:
            stmt = stmt.where(
                _sql_unaccent_lower(PointOfSale.brand_name).in_(norm_chains)
            )
        codes = list(self._session.execute(stmt).scalars().all())
        if not codes:
            return [], True
        return codes, False

    def _build_price_window_predicates(
        self,
        price_window: PriceWindow,
        store_codes: Optional[List[str]],
    ) -> Tuple[List[Any], bool]:
        """Builds DailyPrice filter predicates for the given PriceWindow."""
        conds: List[Any] = [DailyPrice.price > 0]
        needs_pos_join = False

        if store_codes is not None:
            if len(store_codes) <= CHUNK_SIZE:
                conds.append(DailyPrice.store_code.in_(store_codes))
            else:
                needs_pos_join = True
                city_clean = _normalize_city_filter(price_window.city)
                if city_clean:
                    conds.append(
                        _sql_unaccent_lower(PointOfSale.city)
                        == strip_accents(city_clean.lower())
                    )
                norm_chains = [
                    strip_accents(c.strip().lower())
                    for c in price_window.chains
                    if c and c.strip()
                ]
                if norm_chains:
                    conds.append(
                        _sql_unaccent_lower(PointOfSale.brand_name).in_(norm_chains)
                    )

        if price_window.date_from is not None:
            conds.append(DailyPrice.date >= price_window.date_from)
        if price_window.date_to is not None:
            conds.append(DailyPrice.date <= price_window.date_to)
        if price_window.min_price is not None:
            conds.append(DailyPrice.price >= price_window.min_price)
        if price_window.max_price is not None:
            conds.append(DailyPrice.price <= price_window.max_price)

        return conds, needs_pos_join

    def _build_price_window_exists(
        self,
        price_window: PriceWindow,
        store_codes: Optional[List[str]],
    ) -> Any:
        """Builds a correlated EXISTS clause matching articles with prices in price_window."""
        if not price_window.requires_price_match:
            return None

        dp_conds, needs_pos_join = self._build_price_window_predicates(
            price_window, store_codes
        )
        subq = select(1).select_from(DailyPrice)
        if needs_pos_join:
            subq = subq.join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
        subq = subq.where(DailyPrice.ean == Article.ean, *dp_conds)
        return subq.exists()

    def _build_brand_clause(self, brands: Tuple[str, ...]) -> Tuple[Any, bool]:
        """Builds an exact accent- and case-insensitive OR filter for requested brands."""
        if not brands:
            return None, False

        norm_names = {
            strip_accents(b.strip().lower()) for b in brands if b and b.strip()
        }
        brand_slugs = {slugify(b) for b in brands if b and slugify(b)}
        if not norm_names and not brand_slugs:
            return None, False

        brand_conds: List[Any] = []
        if brand_slugs:
            brand_conds.append(Brand.slug.in_(brand_slugs))
        if norm_names:
            brand_conds.append(_sql_unaccent_lower(Brand.name).in_(norm_names))

        matched_brand_ids = list(
            self._session.execute(select(Brand.id).where(or_(*brand_conds)))
            .scalars()
            .all()
        )

        # Check quickly via ix_articles_brand_id whether any unlinked brand_name rows exist
        has_unlinked_brands = (
            self._session.execute(
                select(Article.id)
                .where(Article.brand_id.is_(None), Article.brand_name.isnot(None))
                .limit(1)
            ).scalar()
            is not None
        )

        if matched_brand_ids and not has_unlinked_brands:
            return Article.brand_id.in_(matched_brand_ids), False
        if matched_brand_ids and has_unlinked_brands:
            return (
                or_(
                    Article.brand_id.in_(matched_brand_ids),
                    and_(
                        Article.brand_id.is_(None),
                        _sql_unaccent_lower(Article.brand_name).in_(norm_names),
                    ),
                ),
                False,
            )
        if has_unlinked_brands:
            return (
                and_(
                    Article.brand_id.is_(None),
                    _sql_unaccent_lower(Article.brand_name).in_(norm_names),
                ),
                False,
            )
        return None, True

    def _build_taxonomy_clause(
        self,
        department_slug: Optional[str],
        category_slugs: Tuple[str, ...],
    ) -> Tuple[Any, bool]:
        """Builds a Category.id IN (...) clause from optional department and subcategory slugs."""
        dept_clean = (department_slug or "").strip().lower()
        sub_slugs = [s.strip().lower() for s in category_slugs if s and s.strip()]
        if not dept_clean and not sub_slugs:
            return None, False

        dept_cat_ids: Optional[set[int]] = None
        if dept_clean:
            dept_id = self._session.execute(
                select(Category.id).where(
                    func.lower(Category.slug) == dept_clean, Category.level == 1
                )
            ).scalar()
            if dept_id is None:
                return None, True
            child_ids = set(
                self._session.execute(
                    select(Category.id).where(Category.parent_id == dept_id)
                )
                .scalars()
                .all()
            )
            dept_cat_ids = child_ids | {int(dept_id)}

        sub_cat_ids: Optional[set[int]] = None
        if sub_slugs:
            cat_rows = self._session.execute(
                select(Category.id, Category.level).where(
                    func.lower(Category.slug).in_(sub_slugs)
                )
            ).all()
            if not cat_rows:
                return None, True
            resolved: set[int] = set()
            l1_ids: List[int] = []
            for cid, clevel in cat_rows:
                resolved.add(int(cid))
                if clevel == 1:
                    l1_ids.append(int(cid))
            if l1_ids:
                child_ids = set(
                    self._session.execute(
                        select(Category.id).where(Category.parent_id.in_(l1_ids))
                    )
                    .scalars()
                    .all()
                )
                resolved |= child_ids
            sub_cat_ids = resolved

        if dept_cat_ids is not None and sub_cat_ids is not None:
            final_ids = dept_cat_ids & sub_cat_ids
        elif sub_cat_ids is not None:
            final_ids = sub_cat_ids
        else:
            final_ids = dept_cat_ids or set()

        if not final_ids:
            return None, True
        return Article.category_id.in_(sorted(final_ids)), False

    def _build_extra_attribute_clauses(
        self, criteria: ArticleSearchCriteria
    ) -> List[Any]:
        """Builds SQLAlchemy clauses for package units, tags, and excluded terms."""
        clauses: List[Any] = []

        norm_units = {
            u.strip().lower() for u in criteria.package_units if u and u.strip()
        }
        if norm_units:
            clauses.append(
                func.lower(func.coalesce(Article.package_unit, "")).in_(norm_units)
            )

        if criteria.tags:
            norm_tags = {
                strip_accents(t.strip().lower())
                for t in criteria.tags
                if t and t.strip()
            }
            tag_slugs = {slugify(t) for t in criteria.tags if t and slugify(t)}
            tag_conds: List[Any] = []
            if tag_slugs:
                tag_conds.append(Tag.slug.in_(tag_slugs))
            if norm_tags:
                tag_conds.append(_sql_unaccent_lower(Tag.name).in_(norm_tags))
            if tag_conds:
                clauses.append(Article.tags.any(or_(*tag_conds)))

        for term in criteria.exclude_terms:
            t_norm = strip_accents(term.strip().lower())
            if not t_norm:
                continue
            pat = f"%{t_norm}%"
            clauses.append(~_sql_unaccent_lower(Article.name).like(pat))
            clauses.append(~_sql_unaccent_lower(Article.clean_description).like(pat))

        return clauses

    def _hydrate_price_summaries(
        self,
        eans: Sequence[str],
        price_window: PriceWindow,
        store_codes: Optional[List[str]],
    ) -> Dict[str, ArticlePriceSummary]:
        """Computes window-scoped min/max/reference prices and store counts for a page of EANs."""
        if not eans:
            return {}

        dp_conds, needs_pos_join = self._build_price_window_predicates(
            price_window, store_codes
        )

        # Deduplicate to latest observation per (ean, store_code) within the window
        per_ean_store: Dict[str, Dict[str, Tuple[date, int]]] = defaultdict(dict)
        ean_list = list(dict.fromkeys(eans))

        for i in range(0, len(ean_list), CHUNK_SIZE):
            chunk = ean_list[i : i + CHUNK_SIZE]
            stmt = select(
                DailyPrice.ean,
                DailyPrice.store_code,
                DailyPrice.price,
                DailyPrice.date,
            )
            if needs_pos_join:
                stmt = stmt.join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
            stmt = stmt.where(DailyPrice.ean.in_(chunk), *dp_conds)
            for row_ean, row_store, row_price, row_date in self._session.execute(
                stmt
            ).all():
                parsed_date = (
                    date.fromisoformat(row_date)
                    if isinstance(row_date, str)
                    else row_date
                )
                prev = per_ean_store[row_ean].get(row_store)
                if prev is None or parsed_date > prev[0]:
                    per_ean_store[row_ean][row_store] = (parsed_date, int(row_price))

        summaries: Dict[str, ArticlePriceSummary] = {}
        for ean_val, store_obs in per_ean_store.items():
            prices = [p for _, p in store_obs.values() if p > 0]
            dates = [d for d, _ in store_obs.values() if d is not None]
            if not prices:
                continue
            summaries[ean_val] = ArticlePriceSummary(
                min_price=min(prices),
                max_price=max(prices),
                reference_price=PriceMetricsCalculator.calculate_reference_price(
                    prices
                ),
                stores_count=len(store_obs),
                latest_date=max(dates) if dates else None,
            )
        return summaries

    def _fetch_sort_metrics_for_eans(
        self,
        eans: Sequence[str],
        price_window: PriceWindow,
        store_codes: Optional[List[str]],
    ) -> Dict[str, Tuple[int, int, int]]:
        """Fetches (min_price, max_price, stores_count) per EAN for global candidate sorting."""
        if not eans:
            return {}

        dp_conds, needs_pos_join = self._build_price_window_predicates(
            price_window, store_codes
        )
        metrics: Dict[str, Tuple[int, int, int]] = {}
        ean_list = list(dict.fromkeys(eans))

        for i in range(0, len(ean_list), CHUNK_SIZE):
            chunk = ean_list[i : i + CHUNK_SIZE]
            stmt = select(
                DailyPrice.ean,
                func.min(DailyPrice.price),
                func.max(DailyPrice.price),
                func.count(distinct(DailyPrice.store_code)),
            )
            if needs_pos_join:
                stmt = stmt.join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
            stmt = stmt.where(DailyPrice.ean.in_(chunk), *dp_conds).group_by(
                DailyPrice.ean
            )
            for row_ean, min_p, max_p, store_cnt in self._session.execute(stmt).all():
                if min_p is not None and max_p is not None:
                    metrics[row_ean] = (int(min_p), int(max_p), int(store_cnt or 0))
        return metrics

    def _collect_fuzzy_scored_candidates(
        self,
        q: str,
        hard_filters: List[Any],
        include_brand_in_text: bool,
    ) -> List[Tuple[float, str, str, str, int, Optional[str], Optional[str]]]:
        """Collects and scores fuzzy text candidates with hard SQL filters applied first.

        Returns tuples of:
        ``(score, art_name, art_brand, art_ean, art_id, cat_slug, cat_name)``.
        """
        q_lower = q.lower()
        q_norm = strip_accents(q_lower)

        # Candidate tuple layout:
        # (id, ean, name, clean_description, brand_name, category_slug, category_name)
        candidates_map: Dict[
            str, Tuple[int, str, str, str, str, Optional[str], str]
        ] = {}

        cand_base = select(
            Article.id,
            Article.ean,
            Article.name,
            Article.clean_description,
            Article.brand_name,
            Category.slug,
            Category.name,
        ).outerjoin(Category, Article.category_id == Category.id)
        for filt in hard_filters:
            cand_base = cand_base.where(filt)

        def _collect_candidates(
            where_cond: Any, limit_rows: Optional[int] = None
        ) -> None:
            c_stmt = cand_base.where(where_cond)
            if limit_rows is not None:
                c_stmt = c_stmt.limit(limit_rows)
            for row in self._session.execute(c_stmt).all():
                candidates_map[row[1]] = (
                    row[0],
                    row[1],
                    row[2] or "",
                    row[3] or "",
                    row[4] or "",
                    row[5],
                    row[6] or "",
                )

        # Exact EAN check
        _collect_candidates(Article.ean == q)

        if include_brand_in_text:
            searchable_col = _sql_unaccent_lower(
                func.coalesce(Article.name, "")
                + " "
                + func.coalesce(Article.clean_description, "")
                + " "
                + func.coalesce(Article.brand_name, "")
            )
        else:
            searchable_col = _sql_unaccent_lower(
                func.coalesce(Article.name, "")
                + " "
                + func.coalesce(Article.clean_description, "")
            )
        padded_searchable = literal(" ") + searchable_col + literal(" ")

        raw_tokens = [t.lower() for t in q.split() if t]
        norm_tokens = [strip_accents(t) for t in raw_tokens if strip_accents(t)]
        significant_tokens = [
            t for t in norm_tokens if t not in _SEARCH_STOPWORDS and len(t) >= 3
        ]
        stemmed_sig_tokens = [_spanish_stem(t) for t in significant_tokens]

        def _sql_token_cond(tok: str, stem: str) -> Any:
            if len(stem) <= 3:
                return or_(
                    padded_searchable.like(f"% {stem} %"),
                    padded_searchable.like(f"% {stem}s %"),
                    padded_searchable.like(f"% {stem}es %"),
                )
            if stem != tok:
                return or_(
                    padded_searchable.like(f"% {stem}%"),
                    padded_searchable.like(f"% {tok}%"),
                )
            return padded_searchable.like(f"% {stem}%")

        # Expand umbrella collective-noun queries (e.g. "fruta", "verdura", "carne")
        # to their corresponding taxonomy categories so fresh items without the umbrella
        # word in their title still surface.
        matched_cat_slugs: set[str] = set()
        if len(significant_tokens) == 1:
            q_stem_single = stemmed_sig_tokens[0]
            umbrella_slugs = _UMBRELLA_CATEGORY_QUERY_SLUGS.get(q_stem_single, ())
            if umbrella_slugs:
                cat_rows = self._session.execute(
                    select(Category.id, Category.slug, Category.level).where(
                        Category.slug.in_(umbrella_slugs)
                    )
                ).all()
                matched_cat_ids: set[int] = set()
                l1_ids: List[int] = []
                for cid, cslug, clevel in cat_rows:
                    matched_cat_ids.add(int(cid))
                    if cslug:
                        matched_cat_slugs.add(str(cslug))
                    if clevel == 1:
                        l1_ids.append(int(cid))
                if l1_ids:
                    child_rows = self._session.execute(
                        select(Category.id, Category.slug).where(
                            Category.parent_id.in_(l1_ids)
                        )
                    ).all()
                    for cid, cslug in child_rows:
                        matched_cat_ids.add(int(cid))
                        if cslug:
                            matched_cat_slugs.add(str(cslug))
                if matched_cat_ids:
                    _collect_candidates(
                        Article.category_id.in_(sorted(matched_cat_ids)),
                        limit_rows=1500,
                    )

        if len(significant_tokens) > 1:
            # Strict word-boundary / word-start AND match first
            _collect_candidates(
                and_(
                    *[
                        _sql_token_cond(tok, stem)
                        for tok, stem in zip(significant_tokens, stemmed_sig_tokens)
                    ]
                ),
                limit_rows=3000,
            )
            # Substring AND fallback (handles slash/hyphenated tokens like "c/hueso")
            if not candidates_map:
                _collect_candidates(
                    and_(
                        *[
                            searchable_col.like(f"%{stem}%")
                            for stem in stemmed_sig_tokens
                        ]
                    ),
                    limit_rows=1500,
                )
            # Only fall back to OR when strict AND found zero matches
            if not candidates_map:
                _collect_candidates(
                    or_(
                        *[
                            _sql_token_cond(tok, stem)
                            for tok, stem in zip(significant_tokens, stemmed_sig_tokens)
                        ]
                    ),
                    limit_rows=1000,
                )
        elif len(significant_tokens) == 1:
            _collect_candidates(
                _sql_token_cond(significant_tokens[0], stemmed_sig_tokens[0]),
                limit_rows=3000,
            )
            if not candidates_map:
                _collect_candidates(
                    searchable_col.like(f"%{stemmed_sig_tokens[0]}%"),
                    limit_rows=1500,
                )
        elif q_norm:
            short_conds: List[Any] = [
                padded_searchable.like(f"% {q_norm} %"),
                padded_searchable.like(f"% {q_norm}s %"),
                searchable_col.like(f"{q_norm}%"),
            ]
            if include_brand_in_text:
                short_conds.append(
                    _sql_unaccent_lower(Article.brand_name).like(f"%{q_norm}%")
                )
            _collect_candidates(or_(*short_conds), limit_rows=1000)

        eval_tokens = significant_tokens if significant_tokens else norm_tokens
        eval_stems = [_spanish_stem(t) for t in eval_tokens]

        # Fallback if few candidates: check brands with accent-normalized similarity
        # Only when the user has NOT explicitly constrained brands and NOT a multi-token AND hit.
        if (
            include_brand_in_text
            and len(candidates_map) < 20
            and not matched_cat_slugs
            and eval_tokens
        ):
            all_brand_names = self._session.execute(select(Brand.name)).scalars().all()
            matched_brand_names: List[str] = []
            for b_name in all_brand_names:
                b_norm = strip_accents(b_name).lower()
                if not b_norm:
                    continue
                if _fast_fuzzy_ratio(q_norm, b_norm, 0.78) >= 0.78:
                    matched_brand_names.append(b_name)
                    continue
                if len(eval_tokens) == 1:
                    b_words = [w for w in b_norm.split() if len(w) >= 3]
                    tok = eval_tokens[0]
                    if _fast_fuzzy_ratio(tok, b_norm, 0.80) >= 0.80 or any(
                        _fast_fuzzy_ratio(tok, bw, 0.80) >= 0.80 for bw in b_words
                    ):
                        matched_brand_names.append(b_name)

            if matched_brand_names:
                _collect_candidates(
                    Article.brand_name.in_(matched_brand_names),
                    limit_rows=1500,
                )

        # Bounded typo-stem SQL fallback: only trigger when direct token matching
        # yielded zero candidates (e.g. genuine typos like "leceh" -> "leche"),
        # avoiding false positives like "aceto" when searching filtered "aceite".
        if not candidates_map:
            stem_conds = []
            for tok in significant_tokens:
                if len(tok) >= 4:
                    p3 = tok[:3]
                    s3 = tok[-3:]
                    stem_conds.extend(
                        [
                            searchable_col.like(f"{p3}%"),
                            searchable_col.like(f"% {p3}%"),
                            searchable_col.like(f"%{s3} %"),
                            searchable_col.like(f"%{s3}"),
                        ]
                    )
            if stem_conds:
                _collect_candidates(or_(*stem_conds), limit_rows=1200)

            if not candidates_map:
                short_stem_conds = [
                    or_(
                        searchable_col.like(f"{tok[:2]}%"),
                        searchable_col.like(f"% {tok[:2]}%"),
                    )
                    for tok in significant_tokens
                    if 4 <= len(tok) <= 8
                ]
                if short_stem_conds:
                    _collect_candidates(or_(*short_stem_conds), limit_rows=800)

        q_stem_phrase = (
            " ".join(_spanish_stem(t) for t in norm_tokens) if norm_tokens else q_norm
        )
        word_q_re = re.compile(
            r"\b(?:"
            + re.escape(q_norm)
            + r"|"
            + re.escape(q_stem_phrase)
            + r"(?:s|es)?)\b"
        )
        token_word_res = [
            re.compile(
                rf"\b(?:{re.escape(tok)}|{re.escape(stem)}(?:s|es)?)\b"
                if len(stem) <= 3
                else rf"\b(?:{re.escape(tok)}|{re.escape(stem)}[a-z]*)\b"
            )
            for tok, stem in zip(eval_tokens, eval_stems)
        ]
        deriv_q_re = re.compile(
            r"\b(de|con|sabor|a base de)\s+(?:"
            + re.escape(q_norm)
            + r"|"
            + re.escape(q_stem_phrase)
            + r"(?:s|es)?)\b"
        )
        deriv_prefix_re = re.compile(
            r"^(tostadas?|galletit?as?|alfajor(es)?|oblea|snack|fideos?|harina|cerveza|copos|cereal(es)?|barra|condimento|alimento\s+para|pouch\s+para|saborizador|aderezo|sopa\s+|caldo\s+)\b"
        )
        vinagre_prefix_re = re.compile(r"^(v\s+|vinagre\s+)")
        std_pkg_re = re.compile(
            r"\b(1\s*kg|500\s*g|1000\s*g|1\s*l|900\s*ml|1\.5\s*l|200\s*g|6\s*u|12\s*u|30\s*u)\b"
        )
        dirty_unit_re = re.compile(r"\b(para\s+1\s*u)\b")

        scored: List[
            Tuple[float, str, str, str, int, Optional[str], Optional[str]]
        ] = []

        for (
            art_id,
            art_ean,
            art_name,
            art_clean_desc,
            art_brand,
            cat_slug,
            art_cat,
        ) in candidates_map.values():
            if art_ean == q:
                scored.append(
                    (1000.0, art_name, art_brand, art_ean, art_id, cat_slug, art_cat)
                )
                continue

            desc_str = (art_name or art_clean_desc).lower()
            desc_norm = strip_accents(desc_str)
            b_norm = strip_accents(art_brand.lower())
            cat_norm = strip_accents(art_cat.lower())
            in_matched_cat = bool(cat_slug and cat_slug in matched_cat_slugs)

            if desc_norm == q_norm or desc_norm == q_stem_phrase:
                scored.append(
                    (500.0, art_name, art_brand, art_ean, art_id, cat_slug, art_cat)
                )
                continue

            score = 0.0

            if (
                desc_norm.startswith(q_norm + " ")
                or desc_norm.startswith(q_stem_phrase + " ")
                or desc_norm.startswith(q_stem_phrase + "s ")
                or desc_norm.startswith(q_stem_phrase + "es ")
            ):
                score += 100.0
            elif word_q_re.search(desc_norm):
                score += 45.0
            elif len(q_norm) >= 4 and (
                q_norm in desc_norm or q_stem_phrase in desc_norm
            ):
                score += 20.0

            # Multi-token alignment: strongly prefer items matching ALL requested tokens
            if len(eval_tokens) > 1:
                search_target = (
                    f"{desc_norm} {b_norm}" if include_brand_in_text else desc_norm
                )
                matched_toks = sum(
                    1 for rx in token_word_res if rx.search(search_target)
                )
                if matched_toks == len(eval_tokens):
                    score += 65.0
                elif matched_toks > 0:
                    score += 15.0 * (matched_toks / len(eval_tokens))
                    score -= 40.0

            # Brand boost (suppressed when query matches a broad taxonomy category like
            # "leche" -> "La Lechera" or "fruta" -> "Pura Fruta")
            if include_brand_in_text and b_norm:
                if b_norm == q_norm:
                    score += 45.0
                elif (
                    len(q_norm) >= 3
                    and q_norm in b_norm
                    and not matched_cat_slugs
                    and q_stem_phrase not in cat_norm
                ):
                    score += 25.0

            if word_q_re.search(desc_norm):
                score += 20.0

            if in_matched_cat:
                score += 125.0
                if desc_norm.startswith(q_norm + " ") or desc_norm.startswith(
                    q_stem_phrase + " "
                ):
                    score += 15.0
            elif q_norm in cat_norm or q_stem_phrase in cat_norm:
                score += 15.0
                if desc_norm.startswith(q_norm + " "):
                    score += 15.0

            # Prevent "Pañ" (La Anónima abbreviation for Pañales) from outranking bread on "pan"
            if q_norm == "pan" and (
                (cat_slug and "panal" in cat_slug) or "panal" in cat_norm
            ):
                score -= 130.0

            if deriv_q_re.search(desc_norm):
                score -= 50.0
            if "con leche" in desc_norm or "con salsa" in desc_norm:
                score -= 50.0
            if deriv_prefix_re.match(desc_norm) and not any(
                deriv_prefix_re.match(tok) for tok in eval_tokens
            ):
                score -= 60.0
            if vinagre_prefix_re.match(desc_norm) and q_stem_phrase != "vinagre":
                score -= 60.0

            if score < 30.0 and eval_tokens:
                words_source = (
                    f"{desc_norm} {b_norm}" if include_brand_in_text else desc_norm
                )
                words = words_source.split()
                words_set = set(words)
                tok_scores = []
                for tok, stem in zip(eval_tokens, eval_stems):
                    if tok in words_set or stem in words_set:
                        tok_scores.append(1.0)
                        continue
                    best_tok = 0.0
                    for word in words:
                        sim = _fast_fuzzy_ratio(tok, word, max(0.50, best_tok))
                        if sim > best_tok:
                            best_tok = sim
                    tok_scores.append(best_tok)
                avg_tok = sum(tok_scores) / len(tok_scores)
                fuzzy_candidates = [_fast_fuzzy_ratio(q_norm, desc_norm, 0.55), avg_tok]
                if include_brand_in_text and not matched_cat_slugs:
                    fuzzy_candidates.append(_fast_fuzzy_ratio(q_norm, b_norm, 0.55))
                fuzzy_score = max(fuzzy_candidates)
                if fuzzy_score >= 0.55:
                    score = max(score, fuzzy_score * 30.0)

            if score > 0:
                if b_norm:
                    score += 5.0
                if std_pkg_re.search(desc_norm):
                    score += 5.0

            if dirty_unit_re.search(desc_norm):
                score -= 40.0

            if score >= 3.5:
                scored.append(
                    (score, art_name, art_brand, art_ean, art_id, cat_slug, art_cat)
                )

        return scored

    def _build_exact_text_clause(self, q: str, include_brand_in_text: bool) -> Any:
        """Builds an exact accent- and case-insensitive substring clause for text search."""
        q_norm = strip_accents(q.lower())
        norm_pattern = f"%{q_norm}%"
        conds: List[Any] = [
            _sql_unaccent_lower(Article.name).like(norm_pattern),
            _sql_unaccent_lower(Article.clean_description).like(norm_pattern),
            Article.ean == q,
        ]
        if include_brand_in_text:
            conds.append(_sql_unaccent_lower(Article.brand_name).like(norm_pattern))
        return or_(*conds)

    def _compute_sql_facets(
        self,
        brand_filters: List[Any],
        category_filters: List[Any],
        brand_limit: int = 30,
        category_limit: int = 20,
    ) -> ArticleSearchFacets:
        """Computes disjunctive brand and category facets directly in SQL."""
        brand_stmt = select(
            Article.brand_name, func.count(Article.id).label("cnt")
        ).where(Article.brand_name.isnot(None), Article.brand_name != "")
        for filt in brand_filters:
            brand_stmt = brand_stmt.where(filt)
        brand_stmt = (
            brand_stmt.group_by(Article.brand_name)
            .order_by(func.count(Article.id).desc(), Article.brand_name.asc())
            .limit(brand_limit)
        )
        brand_facets = tuple(
            SearchFacetValue(value=str(b_name), label=str(b_name), count=int(cnt))
            for b_name, cnt in self._session.execute(brand_stmt).all()
            if b_name
        )

        cat_stmt = select(
            Category.slug, Category.name, func.count(Article.id).label("cnt")
        ).join(Category, Article.category_id == Category.id)
        for filt in category_filters:
            cat_stmt = cat_stmt.where(filt)
        cat_stmt = (
            cat_stmt.group_by(Category.id)
            .order_by(func.count(Article.id).desc(), Category.name.asc())
            .limit(category_limit)
        )
        cat_facets = tuple(
            SearchFacetValue(value=str(c_slug), label=str(c_name), count=int(cnt))
            for c_slug, c_name, cnt in self._session.execute(cat_stmt).all()
            if c_slug and c_name
        )
        return ArticleSearchFacets(brands=brand_facets, categories=cat_facets)

    def _facets_from_scored(
        self,
        brand_scored: Sequence[
            Tuple[float, str, str, str, int, Optional[str], Optional[str]]
        ],
        cat_scored: Sequence[
            Tuple[float, str, str, str, int, Optional[str], Optional[str]]
        ],
        brand_limit: int = 30,
        category_limit: int = 20,
    ) -> ArticleSearchFacets:
        """Computes brand and category facet buckets from scored fuzzy candidate tuples."""
        brand_counter: Counter[str] = Counter()
        for _, _, art_brand, _, _, _, _ in brand_scored:
            if art_brand:
                brand_counter[art_brand] += 1
        brand_facets = tuple(
            SearchFacetValue(value=name, label=name, count=cnt)
            for name, cnt in sorted(
                brand_counter.items(), key=lambda kv: (-kv[1], kv[0].lower())
            )[:brand_limit]
        )

        cat_counter: Counter[Tuple[str, str]] = Counter()
        for _, _, _, _, _, cat_slug, cat_name in cat_scored:
            if cat_slug and cat_name:
                cat_counter[(cat_slug, cat_name)] += 1
        cat_facets = tuple(
            SearchFacetValue(value=slug, label=name, count=cnt)
            for (slug, name), cnt in sorted(
                cat_counter.items(), key=lambda kv: (-kv[1], kv[0][1].lower())
            )[:category_limit]
        )
        return ArticleSearchFacets(brands=brand_facets, categories=cat_facets)

    def search_articles_by_criteria(
        self, criteria: ArticleSearchCriteria
    ) -> ArticleSearchPage:
        """Executes composable multi-criteria and price-window article search."""
        try:
            q = (criteria.query or "").strip()
            page = max(1, criteria.page)
            per_page = max(1, criteria.per_page)
            price_window = criteria.price_window
            sort_by = criteria.sort_by

            # 1. Resolve store codes & price window EXISTS predicate
            store_codes, store_impossible = self._resolve_store_codes(price_window)
            if store_impossible:
                return ArticleSearchPage(
                    hits=(),
                    total=0,
                    page=page,
                    per_page=per_page,
                    effective_date_from=price_window.date_from,
                    effective_date_to=price_window.date_to,
                )

            price_exists_clause = self._build_price_window_exists(
                price_window, store_codes
            )

            # 2. Build independent attribute clauses (kept separate for disjunctive facets)
            brand_clause, brand_impossible = self._build_brand_clause(criteria.brands)
            taxonomy_clause, taxonomy_impossible = self._build_taxonomy_clause(
                criteria.department_slug, criteria.category_slugs
            )
            extra_clauses = self._build_extra_attribute_clauses(criteria)

            shared_base_filters: List[Any] = []
            if price_exists_clause is not None:
                shared_base_filters.append(price_exists_clause)
            shared_base_filters.extend(extra_clauses)

            # Disjunctive filter sets (still compute sibling facets if only brand/category failed)
            def _compute_empty_facets() -> ArticleSearchFacets:
                if not criteria.include_facets:
                    return ArticleSearchFacets()
                b_filts = list(shared_base_filters)
                if taxonomy_clause is not None and not taxonomy_impossible:
                    b_filts.append(taxonomy_clause)
                c_filts = list(shared_base_filters)
                if brand_clause is not None and not brand_impossible:
                    c_filts.append(brand_clause)
                if q:
                    exact_text = self._build_exact_text_clause(
                        q, include_brand_in_text=not bool(criteria.brands)
                    )
                    b_filts.append(exact_text)
                    c_filts.append(exact_text)
                return self._compute_sql_facets(
                    brand_filters=b_filts
                    if not taxonomy_impossible
                    else [Article.id < 0],
                    category_filters=c_filts
                    if not brand_impossible
                    else [Article.id < 0],
                )

            if brand_impossible or taxonomy_impossible:
                return ArticleSearchPage(
                    hits=(),
                    total=0,
                    page=page,
                    per_page=per_page,
                    facets=_compute_empty_facets(),
                    effective_date_from=price_window.date_from,
                    effective_date_to=price_window.date_to,
                )

            hard_filters: List[Any] = list(shared_base_filters)
            if brand_clause is not None:
                hard_filters.append(brand_clause)
            if taxonomy_clause is not None:
                hard_filters.append(taxonomy_clause)

            base_stmt = select(Article).options(
                joinedload(Article.brand),
                joinedload(Article.category),
                selectinload(Article.tags),
            )

            include_brand_in_text = not bool(criteria.brands)

            def _hydrate_hits_from_articles(
                articles: Sequence[Article],
                score_map: Optional[Dict[int, float]] = None,
            ) -> Tuple[ArticleSearchHit, ...]:
                if not articles:
                    return ()
                eans = [a.ean for a in articles]
                summaries = self._hydrate_price_summaries(
                    eans, price_window, store_codes
                )
                return tuple(
                    ArticleSearchHit(
                        article=art,
                        price_summary=summaries.get(art.ean),
                        score=(score_map.get(art.id, 0.0) if score_map else 0.0),
                    )
                    for art in articles
                )

            # 3. Direct exact EAN search if numeric query (>= 6 digits)
            if q and q.isdigit() and len(q) >= 6:
                ean_stmt = base_stmt.where(Article.ean == q, *hard_filters)
                ean_res = list(self._session.execute(ean_stmt).scalars().unique().all())
                if ean_res:
                    total = len(ean_res)
                    start = (page - 1) * per_page
                    page_articles = ean_res[start : start + per_page]
                    hits = _hydrate_hits_from_articles(
                        page_articles,
                        score_map={a.id: 1000.0 for a in page_articles},
                    )
                    facets = (
                        self._compute_sql_facets(
                            brand_filters=[Article.ean == q, *shared_base_filters]
                            + (
                                [taxonomy_clause] if taxonomy_clause is not None else []
                            ),
                            category_filters=[Article.ean == q, *shared_base_filters]
                            + ([brand_clause] if brand_clause is not None else []),
                        )
                        if criteria.include_facets
                        else ArticleSearchFacets()
                    )
                    return ArticleSearchPage(
                        hits=hits,
                        total=total,
                        page=page,
                        per_page=per_page,
                        facets=facets,
                        effective_date_from=price_window.date_from,
                        effective_date_to=price_window.date_to,
                    )

            # 4. SQL-native path: Filter-only (no text query) OR Exact text mode
            if not q or criteria.mode == "exact":
                sql_filters = list(hard_filters)
                text_clause: Any = None
                if q:
                    text_clause = self._build_exact_text_clause(
                        q, include_brand_in_text=include_brand_in_text
                    )
                    sql_filters.append(text_clause)

                count_stmt = select(func.count(Article.id))
                if sql_filters:
                    count_stmt = count_stmt.where(*sql_filters)
                total = int(self._session.execute(count_stmt).scalar() or 0)

                offset = (page - 1) * per_page
                if total == 0:
                    page_articles = []
                elif sort_by in ("price_asc", "price_desc", "stores_desc"):
                    dp_conds, needs_pos_join = self._build_price_window_predicates(
                        price_window, store_codes
                    )
                    agg_subq = select(
                        DailyPrice.ean.label("dp_ean"),
                        func.min(DailyPrice.price).label("min_p"),
                        func.max(DailyPrice.price).label("max_p"),
                        func.count(distinct(DailyPrice.store_code)).label("store_cnt"),
                    )
                    if needs_pos_join:
                        agg_subq = agg_subq.join(
                            PointOfSale, DailyPrice.store_code == PointOfSale.code
                        )
                    agg_subq = agg_subq.where(*dp_conds).group_by(DailyPrice.ean)
                    price_agg = agg_subq.subquery()

                    id_stmt = select(Article.id).outerjoin(
                        price_agg, Article.ean == price_agg.c.dp_ean
                    )
                    if sql_filters:
                        id_stmt = id_stmt.where(*sql_filters)

                    if sort_by == "price_asc":
                        order_cols: List[Any] = [
                            case((price_agg.c.min_p.is_(None), 1), else_=0),
                            price_agg.c.min_p.asc(),
                            Article.name.asc(),
                        ]
                    elif sort_by == "price_desc":
                        order_cols = [
                            case((price_agg.c.max_p.is_(None), 1), else_=0),
                            price_agg.c.max_p.desc(),
                            Article.name.asc(),
                        ]
                    else:  # stores_desc
                        order_cols = [
                            case((price_agg.c.store_cnt.is_(None), 1), else_=0),
                            price_agg.c.store_cnt.desc(),
                            Article.name.asc(),
                        ]

                    page_ids = list(
                        self._session.execute(
                            id_stmt.order_by(*order_cols).offset(offset).limit(per_page)
                        )
                        .scalars()
                        .all()
                    )
                    if page_ids:
                        loaded = (
                            self._session.execute(
                                base_stmt.where(Article.id.in_(page_ids))
                            )
                            .scalars()
                            .unique()
                            .all()
                        )
                        by_id = {a.id: a for a in loaded}
                        page_articles = [by_id[aid] for aid in page_ids if aid in by_id]
                    else:
                        page_articles = []
                else:
                    stmt = base_stmt
                    if sql_filters:
                        stmt = stmt.where(*sql_filters)
                    if sort_by == "brand_asc":
                        stmt = stmt.order_by(
                            case((Article.brand_name.is_(None), 1), else_=0),
                            func.lower(func.coalesce(Article.brand_name, "")).asc(),
                            Article.name.asc(),
                        )
                    else:
                        stmt = stmt.order_by(Article.name.asc())
                    page_articles = list(
                        self._session.execute(stmt.offset(offset).limit(per_page))
                        .scalars()
                        .unique()
                        .all()
                    )

                hits = _hydrate_hits_from_articles(page_articles)

                if criteria.include_facets:
                    brand_facet_filters = list(shared_base_filters)
                    if taxonomy_clause is not None:
                        brand_facet_filters.append(taxonomy_clause)
                    if text_clause is not None:
                        brand_facet_filters.append(text_clause)

                    cat_facet_filters = list(shared_base_filters)
                    if brand_clause is not None:
                        cat_facet_filters.append(brand_clause)
                    if text_clause is not None:
                        cat_facet_filters.append(text_clause)

                    facets = self._compute_sql_facets(
                        brand_filters=brand_facet_filters,
                        category_filters=cat_facet_filters,
                    )
                else:
                    facets = ArticleSearchFacets()

                return ArticleSearchPage(
                    hits=hits,
                    total=total,
                    page=page,
                    per_page=per_page,
                    facets=facets,
                    effective_date_from=price_window.date_from,
                    effective_date_to=price_window.date_to,
                )

            # 5. Fuzzy text mode with hard SQL filters applied first
            scored = self._collect_fuzzy_scored_candidates(
                q=q,
                hard_filters=hard_filters,
                include_brand_in_text=include_brand_in_text,
            )

            # Apply requested global sorting
            if sort_by == "name_asc":
                scored.sort(key=lambda item: (item[1].lower(), item[4]))
            elif sort_by == "brand_asc":
                scored.sort(
                    key=lambda item: (
                        0 if item[2] else 1,
                        item[2].lower(),
                        item[1].lower(),
                    )
                )
            elif sort_by in ("price_asc", "price_desc", "stores_desc"):
                cand_eans = [item[3] for item in scored]
                sort_metrics = self._fetch_sort_metrics_for_eans(
                    cand_eans, price_window, store_codes
                )
                if sort_by == "price_asc":
                    scored.sort(
                        key=lambda item: (
                            0 if item[3] in sort_metrics else 1,
                            sort_metrics[item[3]][0] if item[3] in sort_metrics else 0,
                            -item[0],
                            item[1].lower(),
                        )
                    )
                elif sort_by == "price_desc":
                    scored.sort(
                        key=lambda item: (
                            0 if item[3] in sort_metrics else 1,
                            -sort_metrics[item[3]][1] if item[3] in sort_metrics else 0,
                            -item[0],
                            item[1].lower(),
                        )
                    )
                else:  # stores_desc
                    scored.sort(
                        key=lambda item: (
                            0 if item[3] in sort_metrics else 1,
                            -sort_metrics[item[3]][2] if item[3] in sort_metrics else 0,
                            -item[0],
                            item[1].lower(),
                        )
                    )
            else:  # relevance — break ties by store availability before alphabetical order
                cand_eans = [item[3] for item in scored]
                sort_metrics = self._fetch_sort_metrics_for_eans(
                    cand_eans, price_window, store_codes
                )
                scored.sort(
                    key=lambda item: (
                        -round(item[0], 1),
                        -(sort_metrics[item[3]][2] if item[3] in sort_metrics else 0),
                        item[1].lower(),
                    )
                )

            total = len(scored)
            start = (page - 1) * per_page
            page_slice = scored[start : start + per_page]

            if page_slice:
                page_ids = [item[4] for item in page_slice]
                score_map = {item[4]: item[0] for item in page_slice}
                loaded_articles = (
                    self._session.execute(base_stmt.where(Article.id.in_(page_ids)))
                    .scalars()
                    .unique()
                    .all()
                )
                articles_by_id = {a.id: a for a in loaded_articles}
                ordered_articles = [
                    articles_by_id[art_id]
                    for art_id in page_ids
                    if art_id in articles_by_id
                ]
                hits = _hydrate_hits_from_articles(
                    ordered_articles, score_map=score_map
                )
            else:
                hits = ()

            if criteria.include_facets:
                if brand_clause is not None:
                    b_hard = list(shared_base_filters)
                    if taxonomy_clause is not None:
                        b_hard.append(taxonomy_clause)
                    brand_scored = self._collect_fuzzy_scored_candidates(
                        q=q,
                        hard_filters=b_hard,
                        include_brand_in_text=False,
                    )
                else:
                    brand_scored = scored

                if taxonomy_clause is not None:
                    c_hard = list(shared_base_filters)
                    if brand_clause is not None:
                        c_hard.append(brand_clause)
                    cat_scored = self._collect_fuzzy_scored_candidates(
                        q=q,
                        hard_filters=c_hard,
                        include_brand_in_text=include_brand_in_text,
                    )
                else:
                    cat_scored = scored

                facets = self._facets_from_scored(brand_scored, cat_scored)
            else:
                facets = ArticleSearchFacets()

            return ArticleSearchPage(
                hits=hits,
                total=total,
                page=page,
                per_page=per_page,
                facets=facets,
                effective_date_from=price_window.date_from,
                effective_date_to=price_window.date_to,
            )
        except Exception as exc:
            logger.exception(
                "Error executing search_articles_by_criteria (query=%r, brands=%r, mode=%s, city=%r, page=%s): %s",
                criteria.query,
                criteria.brands,
                criteria.mode,
                criteria.price_window.city,
                criteria.page,
                exc,
            )
            raise

    def suggest_brands(
        self,
        prefix: str = "",
        limit: int = 20,
        price_window: Optional[PriceWindow] = None,
    ) -> List[Tuple[str, int]]:
        """Returns matching (brand_name, article_count) pairs for brand autocomplete."""
        clean_prefix = strip_accents((prefix or "").strip().lower())
        clamped_limit = max(1, min(100, limit))

        stmt = select(Article.brand_name, func.count(Article.id).label("cnt")).where(
            Article.brand_name.isnot(None), Article.brand_name != ""
        )

        if clean_prefix:
            stmt = stmt.where(
                _sql_unaccent_lower(Article.brand_name).like(f"%{clean_prefix}%")
            )

        if price_window is not None and price_window.requires_price_match:
            store_codes, impossible = self._resolve_store_codes(price_window)
            if impossible:
                return []
            exists_clause = self._build_price_window_exists(price_window, store_codes)
            if exists_clause is not None:
                stmt = stmt.where(exists_clause)

        stmt = stmt.group_by(Article.brand_name)
        if clean_prefix:
            stmt = stmt.order_by(
                case(
                    (
                        _sql_unaccent_lower(Article.brand_name).like(
                            f"{clean_prefix}%"
                        ),
                        0,
                    ),
                    else_=1,
                ),
                func.count(Article.id).desc(),
                Article.brand_name.asc(),
            )
        else:
            stmt = stmt.order_by(
                func.count(Article.id).desc(), Article.brand_name.asc()
            )

        rows = self._session.execute(stmt.limit(clamped_limit)).all()
        return [(str(name), int(cnt)) for name, cnt in rows if name]

    def get_available_chains(self, city: Optional[str] = None) -> List[str]:
        """Returns distinct supermarket chain names with active prices."""
        city_clean = _normalize_city_filter(city)
        stmt = (
            select(PointOfSale.brand_name)
            .join(DailyPrice, DailyPrice.store_code == PointOfSale.code)
            .where(PointOfSale.brand_name.isnot(None), PointOfSale.brand_name != "")
        )
        if city_clean:
            stmt = stmt.where(
                _sql_unaccent_lower(PointOfSale.city)
                == strip_accents(city_clean.lower())
            )
        stmt = stmt.distinct().order_by(PointOfSale.brand_name.asc())
        return [str(c) for c in self._session.execute(stmt).scalars().all() if c]

    def get_available_package_units(self) -> List[str]:
        """Returns distinct standardized package units ordered by frequency."""
        stmt = (
            select(Article.package_unit, func.count(Article.id).label("cnt"))
            .where(Article.package_unit.isnot(None), Article.package_unit != "")
            .group_by(Article.package_unit)
            .order_by(func.count(Article.id).desc(), Article.package_unit.asc())
            .limit(25)
        )
        return [str(u) for u, _ in self._session.execute(stmt).all() if u]

    def search_articles_paginated(
        self,
        query: str,
        page: int = 1,
        per_page: int = 20,
        mode: str = "fuzzy",
        city: Optional[str] = None,
    ) -> Tuple[List[Article], int]:
        q = (query or "").strip()
        if not q:
            return [], 0

        city_clean = _normalize_city_filter(city)
        criteria = ArticleSearchCriteria(
            query=q,
            mode="exact" if mode == "exact" else "fuzzy",
            price_window=PriceWindow(
                priced_only=False,
                city=city_clean,
            ),
            page=max(1, page),
            per_page=max(1, per_page),
            include_facets=False,
        )
        result = self.search_articles_by_criteria(criteria)
        return result.articles, result.total

    def search_articles(
        self,
        query: str,
        limit: Optional[int] = None,
        mode: str = "fuzzy",
        city: Optional[str] = None,
    ) -> List[Article]:
        per_page = limit if limit is not None and limit > 0 else 1000000
        items, _ = self.search_articles_paginated(
            query=query, page=1, per_page=per_page, mode=mode, city=city
        )
        return items

    def get_article_by_ean(self, ean: str) -> Optional[Article]:
        stmt = (
            select(Article)
            .options(
                joinedload(Article.brand),
                joinedload(Article.category),
                selectinload(Article.tags),
            )
            .where(Article.ean == str(ean).strip())
        )
        return self._session.execute(stmt).scalars().unique().first()

    def get_stores_by_city(self, city: str) -> List[PointOfSale]:
        stmt = (
            select(PointOfSale)
            .where(func.lower(PointOfSale.city) == func.lower(city.strip()))
            .order_by(PointOfSale.brand_name, PointOfSale.branch_name)
        )
        return list(self._session.execute(stmt).scalars().all())

    def get_cities_for_region(self, region: str) -> List[str]:
        valid_city_filters = (
            PointOfSale.city.isnot(None),
            PointOfSale.city != "",
            or_(
                PointOfSale.province.is_(None),
                PointOfSale.city != PointOfSale.province,
            ),
        )
        reg_clean = (region or "").strip().upper()

        # 1. Prefer cities in the configured region that have stores with active prices
        if reg_clean and reg_clean != "ALL":
            stmt_with_prices = (
                select(PointOfSale.city)
                .join(DailyPrice, DailyPrice.store_code == PointOfSale.code)
                .where(
                    func.upper(PointOfSale.province_code) == reg_clean,
                    *valid_city_filters,
                )
                .distinct()
                .order_by(PointOfSale.city)
            )
            cities = [
                c for c in self._session.execute(stmt_with_prices).scalars().all() if c
            ]
            if cities:
                return cities

        # 2. Fallback to any cities with active DailyPrice observations in this catalog DB
        stmt_any_priced = (
            select(PointOfSale.city)
            .join(DailyPrice, DailyPrice.store_code == PointOfSale.code)
            .where(*valid_city_filters)
            .distinct()
            .order_by(PointOfSale.city)
        )
        cities = [
            c for c in self._session.execute(stmt_any_priced).scalars().all() if c
        ]
        if cities:
            return cities

        # 3. Fallback to unpriced points of sale in the configured region
        if reg_clean and reg_clean != "ALL":
            stmt_pos = (
                select(PointOfSale.city)
                .where(
                    func.upper(PointOfSale.province_code) == reg_clean,
                    *valid_city_filters,
                )
                .distinct()
                .order_by(PointOfSale.city)
            )
            cities = [c for c in self._session.execute(stmt_pos).scalars().all() if c]
            if cities:
                return cities

        # 4. Final fallback: all distinct cities in points_of_sale
        stmt_all = (
            select(PointOfSale.city)
            .where(*valid_city_filters)
            .distinct()
            .order_by(PointOfSale.city)
        )
        return [c for c in self._session.execute(stmt_all).scalars().all() if c]

    # Taxonomy navigation methods
    def get_departments(self) -> List[Category]:
        stmt = (
            select(Category)
            .where(Category.level == 1)
            .order_by(Category.name)
            .options(joinedload(Category.children), noload(Category.articles))
        )
        return list(self._session.execute(stmt).scalars().unique().all())

    def get_subcategories(self, department_slug: str) -> List[Category]:
        parent_cat = aliased(Category)
        stmt = (
            select(Category)
            .join(parent_cat, Category.parent_id == parent_cat.id)
            .where(parent_cat.slug == department_slug)
            .order_by(Category.name)
        )
        return list(self._session.execute(stmt).scalars().all())

    def get_articles_by_subcategory_paginated(
        self, subcategory_slug: str, page: int = 1, per_page: int = 50
    ) -> Tuple[List[Article], int]:
        page = max(1, page)
        per_page = max(1, per_page)
        filter_cond = Category.slug == subcategory_slug

        count_stmt = (
            select(func.count(Article.id))
            .join(Category, Article.category_id == Category.id)
            .where(filter_cond)
        )
        total = self._session.execute(count_stmt).scalar() or 0

        offset = (page - 1) * per_page
        stmt = (
            select(Article)
            .join(Category, Article.category_id == Category.id)
            .where(filter_cond)
            .options(
                joinedload(Article.brand),
                joinedload(Article.category),
                selectinload(Article.tags),
            )
            .order_by(Article.name)
            .offset(offset)
            .limit(per_page)
        )
        items = list(self._session.execute(stmt).scalars().unique().all())
        return items, total

    def get_articles_by_subcategory(
        self, subcategory_slug: str, limit: int = 50
    ) -> List[Article]:
        items, _ = self.get_articles_by_subcategory_paginated(
            subcategory_slug, page=1, per_page=limit
        )
        return items

    def get_articles_by_tag_paginated(
        self, tag_name: str, page: int = 1, per_page: int = 50
    ) -> Tuple[List[Article], int]:
        page = max(1, page)
        per_page = max(1, per_page)
        filter_cond = Tag.name == tag_name

        count_stmt = (
            select(func.count(Article.id)).join(Article.tags).where(filter_cond)
        )
        total = self._session.execute(count_stmt).scalar() or 0

        offset = (page - 1) * per_page
        stmt = (
            select(Article)
            .join(Article.tags)
            .where(filter_cond)
            .options(
                joinedload(Article.brand),
                joinedload(Article.category),
                selectinload(Article.tags),
            )
            .order_by(Article.name)
            .offset(offset)
            .limit(per_page)
        )
        items = list(self._session.execute(stmt).scalars().unique().all())
        return items, total

    def get_articles_by_tag(self, tag_name: str, limit: int = 50) -> List[Article]:
        items, _ = self.get_articles_by_tag_paginated(tag_name, page=1, per_page=limit)
        return items


class SqlAlchemyPriceRepository(PriceRepositoryPort):
    """SQLAlchemy 2.0 repository implementation for prices and metrics."""

    def __init__(self, session: Session):
        self._session = session

    def save_prices(self, prices: List[Any], batch_size: int = 10_000) -> None:
        if not prices:
            return

        rows = []
        for p in prices:
            raw_d = getattr(p, "date", None) or getattr(p, "price_date", None)
            if not raw_d and hasattr(p, "timestamp") and p.timestamp is not None:
                ts_val = getattr(p.timestamp, "value", p.timestamp)
                if isinstance(ts_val, datetime):
                    raw_d = ts_val.date()
                elif isinstance(ts_val, date):
                    raw_d = ts_val
            elif isinstance(raw_d, datetime):
                raw_d = raw_d.date()

            ean = _get_ean_str(p)
            st_ref = getattr(p, "store", None)
            store_code = (
                _get_store_code(st_ref)
                if st_ref is not None
                else (getattr(p, "store_code", None) or getattr(p, "store_id", None))
            )
            amt = getattr(p, "amount", None)
            if amt is None:
                amt = getattr(p, "price", 0)

            if raw_d and ean and store_code:
                rows.append(
                    {
                        "date": raw_d,
                        "ean": str(ean),
                        "store_code": str(store_code),
                        "price": int(amt) if amt is not None else 0,
                        "unit_price": getattr(p, "unit_price", None),
                    }
                )

        for i in range(0, len(rows), CHUNK_SIZE):
            chunk = rows[i : i + CHUNK_SIZE]
            stmt = sqlite_insert(DailyPrice).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["date", "ean", "store_code"],
                set_={
                    "price": stmt.excluded.price,
                    "unit_price": stmt.excluded.unit_price,
                },
            )
            self._session.execute(stmt)

        self._session.commit()

    def save_metrics(self, metrics: List[Any], batch_size: int = 10_000) -> None:
        if not metrics:
            return

        rows = []
        for m in metrics:
            m_date_val = getattr(m, "date", None)
            if (
                m_date_val is None
                and hasattr(m, "timestamp")
                and m.timestamp is not None
            ):
                ts_inner = getattr(m.timestamp, "value", m.timestamp)
                if isinstance(ts_inner, datetime):
                    m_date_val = ts_inner.date()
                elif isinstance(ts_inner, date):
                    m_date_val = ts_inner
            elif isinstance(m_date_val, datetime):
                m_date_val = m_date_val.date()

            ean = _get_ean_str(m)
            city_name = getattr(m, "city_name", None) or (
                m.city.name
                if hasattr(m, "city") and hasattr(m.city, "name")
                else getattr(m, "city", "General")
            )

            ref_p = getattr(m, "reference_price", None)
            med_p = getattr(m, "median_price", None) or ref_p

            if m_date_val and ean and city_name:
                rows.append(
                    {
                        "date": m_date_val,
                        "ean": str(ean),
                        "city": str(city_name),
                        "min_price": getattr(m, "min_price", None),
                        "max_price": getattr(m, "max_price", None),
                        "median_price": int(med_p) if med_p is not None else None,
                        "geo_mean_price": getattr(m, "geo_mean_price", None),
                        "price_dispersion": getattr(m, "price_dispersion", None),
                        "pct_change_7d": getattr(m, "pct_change_7d", None),
                        "pct_change_30d": getattr(m, "pct_change_30d", None),
                        "pct_change_90d": getattr(m, "pct_change_90d", None),
                    }
                )

        for i in range(0, len(rows), CHUNK_SIZE):
            chunk = rows[i : i + CHUNK_SIZE]
            stmt = sqlite_insert(DailyProductMetric).values(chunk)
            stmt = stmt.on_conflict_do_update(
                index_elements=["date", "ean", "city"],
                set_={
                    "min_price": stmt.excluded.min_price,
                    "max_price": stmt.excluded.max_price,
                    "median_price": stmt.excluded.median_price,
                    "geo_mean_price": stmt.excluded.geo_mean_price,
                    "price_dispersion": stmt.excluded.price_dispersion,
                },
            )
            self._session.execute(stmt)

        self._session.commit()

    def delete_prices_for_date(self, price_date: date) -> int:
        stmt = delete(DailyPrice).where(DailyPrice.date == price_date)
        result = self._session.execute(stmt)
        self._session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    def delete_metrics_for_date(self, metric_date: date) -> int:
        stmt = delete(DailyProductMetric).where(DailyProductMetric.date == metric_date)
        result = self._session.execute(stmt)
        self._session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    def delete_prices_before_date(self, cutoff_date: date) -> int:
        """Deletes prices older than cutoff_date for rolling window pruning."""
        stmt = delete(DailyPrice).where(DailyPrice.date < cutoff_date)
        result = self._session.execute(stmt)
        self._session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    def delete_metrics_before_date(self, cutoff_date: date) -> int:
        """Deletes metrics older than cutoff_date for rolling window pruning."""
        stmt = delete(DailyProductMetric).where(DailyProductMetric.date < cutoff_date)
        result = self._session.execute(stmt)
        self._session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    def deduplicate_prices_keep_latest(self) -> int:
        """Retains only the latest price observation for each (ean, store_code), removing older duplicates."""
        count_before = (
            self._session.scalar(select(func.count()).select_from(DailyPrice)) or 0
        )
        self._session.execute(
            text(
                """
                DELETE FROM daily_prices
                WHERE rowid NOT IN (
                    SELECT rowid
                    FROM (
                        SELECT rowid, ROW_NUMBER() OVER (
                            PARTITION BY ean, store_code 
                            ORDER BY date DESC
                        ) as rn
                        FROM daily_prices
                    )
                    WHERE rn = 1
                )
                """
            )
        )
        self._session.commit()
        count_after = (
            self._session.scalar(select(func.count()).select_from(DailyPrice)) or 0
        )
        return max(0, count_before - count_after)

    def get_active_city_prices(self) -> Dict[Tuple[str, str], List[int]]:
        """Groups active prices in daily_prices by (ean, city) for reference metrics calculation."""
        stmt = select(DailyPrice.ean, PointOfSale.city, DailyPrice.price).join(
            PointOfSale, DailyPrice.store_code == PointOfSale.code
        )
        city_prices: Dict[Tuple[str, str], List[int]] = defaultdict(list)
        for ean, city, price in self._session.execute(stmt).all():
            city_prices[(ean, city or "General")].append(price)
        return city_prices

    def get_prices_for_basket(
        self, city: str, price_date: date, eans: List[str]
    ) -> List[DailyPrice]:
        results: List[DailyPrice] = []
        for i in range(0, len(eans), CHUNK_SIZE):
            chunk_eans = eans[i : i + CHUNK_SIZE]
            stmt = (
                select(DailyPrice)
                .join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
                .join(Article, DailyPrice.ean == Article.ean)
                .options(
                    joinedload(DailyPrice.point_of_sale),
                    joinedload(DailyPrice.article),
                )
                .where(
                    func.lower(PointOfSale.city) == func.lower(city.strip()),
                    DailyPrice.date <= price_date,
                    DailyPrice.price > 0,
                    DailyPrice.ean.in_(chunk_eans),
                )
                .order_by(DailyPrice.date.desc())
            )
            results.extend(self._session.execute(stmt).scalars().all())

        # Retain only the latest observed price per (ean, store_code)
        deduped: Dict[Tuple[str, str], DailyPrice] = {}
        for dp in results:
            key = (dp.ean, dp.store_code)
            if key not in deduped or dp.date > deduped[key].date:
                deduped[key] = dp
        return list(deduped.values())

    def get_reference_prices(
        self, city: str, price_date: date, eans: List[str]
    ) -> Dict[str, int]:
        ref_dict: Dict[str, int] = {}
        for i in range(0, len(eans), CHUNK_SIZE):
            chunk_eans = eans[i : i + CHUNK_SIZE]
            stmt = (
                select(
                    DailyProductMetric.ean,
                    DailyProductMetric.median_price,
                    DailyProductMetric.date,
                )
                .where(
                    func.lower(DailyProductMetric.city) == func.lower(city.strip()),
                    DailyProductMetric.date <= price_date,
                    DailyProductMetric.ean.in_(chunk_eans),
                )
                .order_by(DailyProductMetric.date.desc())
            )
            for ean_val, med_p, _ in self._session.execute(stmt).all():
                if med_p is not None and ean_val not in ref_dict:
                    ref_dict[ean_val] = int(med_p)
        return ref_dict

    def get_latest_price_date(self) -> Optional[date]:
        stmt = select(func.max(DailyPrice.date))
        res = self._session.execute(stmt).scalar()
        if res:
            if isinstance(res, str):
                return date.fromisoformat(res)
            return res
        return None

    def get_price_date_bounds(self) -> Tuple[Optional[date], Optional[date]]:
        stmt = select(func.min(DailyPrice.date), func.max(DailyPrice.date))
        row = self._session.execute(stmt).first()
        if not row:
            return None, None
        min_d, max_d = row[0], row[1]
        parsed_min = date.fromisoformat(min_d) if isinstance(min_d, str) else min_d
        parsed_max = date.fromisoformat(max_d) if isinstance(max_d, str) else max_d
        return parsed_min, parsed_max

    def get_article_price_stats(
        self, ean: str, city: Optional[str] = None, price_date: Optional[date] = None
    ) -> Optional[ArticlePriceStats]:
        clean_ean = str(ean).strip()
        article_stmt = (
            select(Article)
            .options(joinedload(Article.brand), joinedload(Article.category))
            .where(Article.ean == clean_ean)
        )
        article = self._session.execute(article_stmt).scalars().first()
        if not article:
            return None

        # Determine target date
        target_date = price_date
        if not target_date:
            target_date = self.get_latest_price_date()

        if isinstance(target_date, str):
            target_date = date.fromisoformat(target_date)

        # Observed store prices on or before target_date (within 7-day window)
        city_clean = _normalize_city_filter(city)
        city_norm_lower = strip_accents(city_clean.lower()) if city_clean else None

        price_stmt = (
            select(DailyPrice, PointOfSale)
            .join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
            .where(DailyPrice.ean == clean_ean, DailyPrice.price > 0)
        )
        if target_date:
            price_stmt = price_stmt.where(DailyPrice.date <= target_date)
        if city_norm_lower:
            price_stmt = price_stmt.where(
                _sql_unaccent_lower(PointOfSale.city) == city_norm_lower
            )

        price_stmt = price_stmt.order_by(DailyPrice.date.desc(), DailyPrice.price.asc())
        price_rows = self._session.execute(price_stmt).all()

        # Deduplicate to latest observation per store
        store_map: Dict[str, Tuple[DailyPrice, PointOfSale]] = {}
        for dp, pos in price_rows:
            if pos.code not in store_map or dp.date > store_map[pos.code][0].date:
                store_map[pos.code] = (dp, pos)

        sorted_stores = sorted(store_map.values(), key=lambda x: x[0].price)
        store_details: List[StorePriceDetail] = []
        observed_prices: List[int] = []

        for dp, pos in sorted_stores:
            observed_prices.append(dp.price)
            store_details.append(
                StorePriceDetail(
                    chain_name=pos.chain_name or pos.brand_name or "Comercio",
                    branch_name=pos.branch_name or "",
                    city=pos.city or "",
                    price=dp.price,
                    unit_price=dp.unit_price,
                    unit=article.package_unit or None,
                    date=dp.date,
                )
            )

        # Precomputed metrics on or before target_date
        metric_stmt = select(DailyProductMetric).where(
            DailyProductMetric.ean == clean_ean
        )
        if target_date:
            metric_stmt = metric_stmt.where(DailyProductMetric.date <= target_date)
        if city_norm_lower:
            metric_stmt = metric_stmt.where(
                _sql_unaccent_lower(DailyProductMetric.city) == city_norm_lower
            )
        metric_stmt = metric_stmt.order_by(DailyProductMetric.date.desc())

        metrics = self._session.execute(metric_stmt).scalars().all()

        min_p: Optional[int] = None
        max_p: Optional[int] = None
        ref_p: Optional[int] = None
        dispersion: Optional[float] = None

        if observed_prices and not city_norm_lower and len(metrics) > 1:
            # Multi-city regional view: compute store-weighted metrics directly from
            # deduplicated active store prices so get_article_price_stats matches
            # search_articles instead of equally weighting 1-store and 19-store cities.
            min_p = min(observed_prices)
            max_p = max(observed_prices)
            ref_p = PriceMetricsCalculator.calculate_reference_price(observed_prices)
            if len(observed_prices) > 1:
                mean_val = sum(observed_prices) / len(observed_prices)
                if mean_val > 0:
                    import statistics

                    dispersion = round(statistics.stdev(observed_prices) / mean_val, 4)
        else:
            if metrics:
                valid_min = [m.min_price for m in metrics if m.min_price is not None]
                valid_max = [m.max_price for m in metrics if m.max_price is not None]
                valid_ref = [
                    m.median_price for m in metrics if m.median_price is not None
                ]
                valid_disp = [
                    m.price_dispersion
                    for m in metrics
                    if m.price_dispersion is not None
                ]

                if valid_min:
                    min_p = min(valid_min)
                if valid_max:
                    max_p = max(valid_max)
                if valid_ref:
                    ref_p = PriceMetricsCalculator.calculate_reference_price(valid_ref)
                if valid_disp:
                    dispersion = round(sum(valid_disp) / len(valid_disp), 4)

            if observed_prices:
                if min_p is None or min_p > min(observed_prices):
                    min_p = min(observed_prices)
                if max_p is None or max_p < max(observed_prices):
                    max_p = max(observed_prices)
                if ref_p is None:
                    ref_p = PriceMetricsCalculator.calculate_reference_price(
                        observed_prices
                    )
                if dispersion is None and len(observed_prices) > 1:
                    mean_val = sum(observed_prices) / len(observed_prices)
                    if mean_val > 0:
                        import statistics

                        dispersion = round(
                            statistics.stdev(observed_prices) / mean_val, 4
                        )

        cheapest_store = (
            f"{store_details[0].chain_name} ({store_details[0].branch_name})".strip()
            if store_details
            else None
        )
        most_expensive_store = (
            f"{store_details[-1].chain_name} ({store_details[-1].branch_name})".strip()
            if store_details
            else None
        )

        distinct_store_cities = {st.city for st in store_details if st.city}
        if city_clean:
            resolved_city: Optional[str] = (
                store_details[0].city
                if store_details and store_details[0].city
                else (metrics[0].city if metrics and metrics[0].city else city_clean)
            )
        elif len(distinct_store_cities) == 1:
            resolved_city = next(iter(distinct_store_cities))
        elif len(distinct_store_cities) > 1:
            resolved_city = None
        else:
            distinct_metric_cities = {m.city for m in metrics if m.city}
            resolved_city = (
                next(iter(distinct_metric_cities))
                if len(distinct_metric_cities) == 1
                else None
            )

        display_date = (
            max(dp.date for dp, _ in sorted_stores) if sorted_stores else target_date
        )

        return ArticlePriceStats(
            ean=article.ean,
            name=article.name,
            clean_description=article.clean_description,
            brand_name=article.brand_name,
            package=article.package,
            category_name=article.category.name if article.category else None,
            date=display_date,
            city=resolved_city,
            min_price=min_p,
            max_price=max_p,
            reference_price=ref_p,
            price_dispersion=dispersion,
            cheapest_store=cheapest_store,
            most_expensive_store=most_expensive_store,
            stores_count=len(store_details),
            store_prices=store_details,
        )


class SqlAlchemyUserRepository(UserRepositoryPort):
    """SQLAlchemy 2.0 repository implementation for user accounts and baskets."""

    def __init__(self, session: Session):
        self._session = session

    def create_user(
        self,
        username: str = "",
        password_hash: str = "",
        is_admin: bool = False,
        email: Optional[str] = None,
    ) -> User:
        effective_username = (username or email or "").strip().lower()
        if not effective_username:
            raise ValueError("Username cannot be empty")

        if is_admin:
            existing_admins = self.count_admins()
            if existing_admins >= 1:
                raise ValueError(
                    "Solo se permite un único usuario administrador en el sistema."
                )

        try:
            user_entity = User(
                username=effective_username,
                password_hash=password_hash,
                is_admin=is_admin,
            )
            self._session.add(user_entity)
            self._session.commit()
            self._session.refresh(user_entity)
            return user_entity
        except Exception as exc:
            self._session.rollback()
            logger.error(
                "Failed to create user with username %s: %s", effective_username, exc
            )
            raise

    def get_user_by_username(self, username: str) -> Optional[User]:
        try:
            clean_name = username.strip().lower()
            stmt = select(User).where(User.username == clean_name)
            return self._session.execute(stmt).scalar_one_or_none()
        except Exception as exc:
            logger.error("Failed to query user by username %s: %s", username, exc)
            raise

    def get_user_by_email(self, email: str) -> Optional[User]:
        return self.get_user_by_username(email)

    def get_user_by_id(self, user_id: int) -> Optional[User]:
        try:
            stmt = select(User).where(User.id == user_id)
            return self._session.execute(stmt).scalar_one_or_none()
        except Exception as exc:
            logger.error("Failed to query user by id %s: %s", user_id, exc)
            raise

    def get_all_users(self) -> List[User]:
        try:
            stmt = (
                select(User).options(joinedload(User.baskets)).order_by(User.id.asc())
            )
            return list(self._session.execute(stmt).scalars().unique().all())
        except Exception as exc:
            logger.error("Failed to query all users: %s", exc)
            raise

    def delete_user(self, user_id: int) -> bool:
        try:
            stmt = select(User).where(User.id == user_id)
            user = self._session.execute(stmt).scalar_one_or_none()
            if not user:
                return False
            self._session.delete(user)
            self._session.commit()
            return True
        except Exception as exc:
            self._session.rollback()
            logger.error("Failed to delete user %s: %s", user_id, exc)
            raise

    def count_admins(self) -> int:
        try:
            stmt = select(func.count(User.id)).where(User.is_admin.is_(True))
            return int(self._session.execute(stmt).scalar() or 0)
        except Exception as exc:
            logger.error("Failed to count admin users: %s", exc)
            raise

    def save_basket(self, basket: Basket) -> Basket:
        try:
            basket_uuid = getattr(basket, "uuid", None) or str(uuid.uuid4())
            if isinstance(basket, Basket) and basket.id:
                basket_entity = basket
                basket_entity.uuid = basket_uuid
                basket_entity.is_public = bool(getattr(basket, "is_public", False))
            else:
                basket_entity = Basket(
                    id=getattr(basket, "id", None),
                    uuid=basket_uuid,
                    user_id=basket.user_id,
                    name=basket.name,
                    is_public=bool(getattr(basket, "is_public", False)),
                )
                if hasattr(basket, "items") and basket.items:
                    for item in basket.items:
                        basket_entity.items.append(
                            BasketItem(
                                ean=item.ean,
                                quantity=getattr(item, "quantity", 1) or 1,
                                selected=getattr(item, "selected", True) is not False,
                                numerator=getattr(item, "numerator", 1) or 1,
                                denominator=getattr(item, "denominator", 1) or 1,
                            )
                        )

            merged_entity = self._session.merge(basket_entity)
            self._session.commit()
            self._session.refresh(merged_entity)
            return merged_entity
        except Exception as exc:
            self._session.rollback()
            logger.error(
                "Failed to save basket %s: %s",
                getattr(basket, "name", "unknown"),
                exc,
            )
            raise

    def get_user_baskets(self, user_id: int) -> List[Basket]:
        try:
            stmt = (
                select(Basket)
                .options(joinedload(Basket.items))
                .where(Basket.user_id == user_id)
                .order_by(Basket.id.desc())
            )
            results = self._session.execute(stmt).scalars().unique().all()
            return list(results)
        except Exception as exc:
            logger.error(
                "Failed to fetch baskets for user_id %s: %s",
                user_id,
                exc,
            )
            raise

    def get_all_baskets(self) -> List[Basket]:
        try:
            stmt = (
                select(Basket)
                .options(joinedload(Basket.items), joinedload(Basket.user))
                .order_by(Basket.id.desc())
            )
            results = self._session.execute(stmt).scalars().unique().all()
            return list(results)
        except Exception as exc:
            logger.error("Failed to fetch all baskets: %s", exc)
            raise

    def get_basket_by_uuid(self, uuid_str: str) -> Optional[Basket]:
        try:
            stmt = (
                select(Basket)
                .options(joinedload(Basket.items), joinedload(Basket.user))
                .where(Basket.uuid == uuid_str)
            )
            return self._session.execute(stmt).scalars().first()
        except Exception as exc:
            logger.error("Failed to fetch basket by uuid %s: %s", uuid_str, exc)
            raise

    def delete_basket(self, basket_id: int, user_id: int) -> bool:
        try:
            stmt = select(Basket).where(
                Basket.id == basket_id, Basket.user_id == user_id
            )
            b = self._session.execute(stmt).scalar_one_or_none()
            if not b:
                return False
            self._session.delete(b)
            self._session.commit()
            return True
        except Exception as exc:
            self._session.rollback()
            logger.error(
                "Failed to delete basket %s for user %s: %s",
                basket_id,
                user_id,
                exc,
            )
            raise
