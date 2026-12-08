"""Transport-agnostic service backing the Sur en Precios MCP server.

All methods delegate to the hexagonal use cases, domain services, DuckDB history
reader, and SQLAlchemy 2.0 repositories without depending on Flask or MCP
transport details. Database sessions remain strictly read-only; the sole write
operation is ``save_benchmark_basket``, which atomically writes a validated YAML
file inside ``<workdir>/data/baskets/``.
"""

from __future__ import annotations

import difflib
import logging
import math
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

from sqlalchemy import select

from sur_en_precios.adapters.basket_files import load_baskets_from_directory
from sur_en_precios.adapters.database.repositories import (
    SqlAlchemyCatalogRepository,
    SqlAlchemyPriceRepository,
    SqlAlchemyUserRepository,
    _sql_unaccent_lower,
)
from sur_en_precios.adapters.database.repositories_evolution import (
    SqlAlchemyEvolutionRepository,
)
from sur_en_precios.adapters.slot_resolver import PublicDbSlotResolver
from sur_en_precios.domain.cleaner.text_utils import strip_accents
from sur_en_precios.domain.evolution import (
    BasketEvolutionEvaluator,
    EvolutionBasketItem,
    EvolutionBasketSpec,
    StorePriceObservation,
    geometric_mean,
)
from sur_en_precios.domain.models import (
    ArticleSearchCriteria,
    ArticleSearchHit,
    PriceWindow,
    SearchMode,
    SearchSortOption,
)
from sur_en_precios.domain.models_public import (
    Article,
    ArticleCard,
    ArticleDescription,
    ArticleNumber,
    Category,
    DailyPrice,
    PointOfSale,
)
from sur_en_precios.domain.models_user import Basket, BasketItem
from sur_en_precios.domain.product_slots import ProductSlotSpec
from sur_en_precios.domain.services import (
    BasketOptimizerService,
    BasketPriceReportService,
    BasketYamlService,
    ParsedBasketItem,
)
from sur_en_precios.mcp.context import McpDataContext
from sur_en_precios.mcp.schemas import (
    AdhocBasketCitySeriesResult,
    AdhocBasketHistoryResult,
    AdhocBasketTrendPointResult,
    ArticleHistoryDayPointResult,
    ArticleHitResult,
    ArticlePriceHistoryResult,
    ArticlePriceStatsResult,
    ArticleSearchResult,
    BasketDetailItemResult,
    BasketDetailResult,
    BasketItemInput,
    BasketOptimizationReportResult,
    BasketSaveResult,
    BasketsListResult,
    BasketSlotInput,
    BasketSummaryResult,
    BasketTrendPointResult,
    BasketTrendResult,
    BasketValidationCitySummaryResult,
    BasketValidationItemResult,
    BasketValidationResult,
    BasketYamlBuildResult,
    BrandSuggestionResult,
    BrandSuggestionsResult,
    CatalogStatusResult,
    CategoryNodeResult,
    CityComparisonItemResult,
    CityComparisonResult,
    DepartmentResult,
    DepartmentsResult,
    EffectiveWindowResult,
    FacetItemResult,
    HistoryCoverageStatusResult,
    InflationDriverItemResult,
    InflationDriversResult,
    PartialFeedWarningResult,
    ProductSlotsListResult,
    ProductSlotSummaryResult,
    ReportArticleItem,
    ReportBasketInfo,
    ReportCompleteStore,
    ReportParameters,
    ReportPartialStore,
    ReportSummary,
    ReportUnpricedArticle,
    SearchFacetsResult,
    SlotMatchesPreviewResult,
    SlotMatchItemResult,
    StorePriceDetailResult,
    StoreRankingItemResult,
    StoreRankingResult,
    StoreResult,
    StoresListResult,
    TrackedBasketResult,
    TrackedBasketsListResult,
)
from sur_en_precios.use_cases.analyze_basket_evolution import (
    AnalyzeBasketEvolutionUseCase,
)
from sur_en_precios.use_cases.search_articles import SearchArticlesUseCase

logger = logging.getLogger(__name__)

__all__ = ["SurEnPreciosMcpService"]

_MAX_PER_PAGE = 100
_MAX_BASKET_ITEMS = 200
_VALID_SORT_OPTIONS = frozenset(
    {"relevance", "price_asc", "price_desc", "name_asc", "brand_asc", "stores_desc"}
)
_SAFE_BASKET_FILENAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}\.(yaml|yml)$")
_VARIABLE_WEIGHT_EAN_RE = re.compile(r"^2\d{11,12}$")


def _parse_optional_iso_date(value: str | None, field_name: str) -> date | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Invalid ISO date for '{field_name}': '{value}'. Expected YYYY-MM-DD."
        ) from exc


def _resolve_canonical_city(
    cat_repo: SqlAlchemyCatalogRepository,
    region: str,
    requested_city: str | None,
    *,
    strict: bool = True,
) -> str | None:
    """Resolves a city string case- and accent-insensitively against known region cities.

    When ``strict=True`` and ``requested_city`` does not match any active city in the
    catalog, raises ``ValueError`` with close-match suggestions and the canonical list.
    """
    if not requested_city:
        return None
    cleaned = requested_city.strip()
    if not cleaned or cleaned.lower() == "all":
        return None

    cities = cat_repo.get_cities_for_region(region)
    req_lower = cleaned.lower()
    for city in cities:
        if city.lower() == req_lower:
            return city

    req_unaccent = strip_accents(req_lower)
    for city in cities:
        if strip_accents(city.lower()) == req_unaccent:
            return city

    if strict and cities:
        unaccent_to_city = {strip_accents(c.lower()): c for c in cities}
        substr_matches = [
            c
            for norm, c in unaccent_to_city.items()
            if req_unaccent in norm or norm in req_unaccent
        ]
        fuzzy_norms = difflib.get_close_matches(
            req_unaccent, list(unaccent_to_city.keys()), n=3, cutoff=0.45
        )
        suggestions = list(
            dict.fromkeys(substr_matches + [unaccent_to_city[m] for m in fuzzy_norms])
        )
        hint = (
            f" Did you mean: {', '.join(repr(s) for s in suggestions)}?"
            if suggestions
            else ""
        )
        raise ValueError(
            f"Unknown city '{cleaned}' for region '{region}'.{hint} "
            f"Available cities: {', '.join(cities)}."
        )

    return cleaned


def _serialize_hit(hit: ArticleSearchHit) -> ArticleHitResult:
    art = hit.article
    ps = hit.price_summary
    return ArticleHitResult(
        ean=art.ean,
        name=art.name,
        brand=getattr(art, "brand_name", None) or "",
        category=getattr(art, "category_name", None) or "",
        package=getattr(art, "package", None) or "",
        min_price=ps.min_price if ps else None,
        max_price=ps.max_price if ps else None,
        reference_price=ps.reference_price if ps else None,
        stores_count=ps.stores_count if ps else 0,
        latest_price_date=(
            ps.latest_date.isoformat() if ps and ps.latest_date else None
        ),
    )


def _format_target_qty(qty: float, unit: str) -> str:
    if qty == int(qty):
        return f"{int(qty)} {unit}"
    return f"{qty:g} {unit}"


def _slot_category(slot: ProductSlotSpec) -> str:
    return slot.allowed_departments[0] if slot.allowed_departments else slot.slot_group


class SurEnPreciosMcpService:
    """Facade exposing Sur en Precios use cases for MCP tools and resources."""

    def __init__(self, context: McpDataContext) -> None:
        self._ctx = context

    @property
    def context(self) -> McpDataContext:
        return self._ctx

    def _resolve_city_if_public_available(self, city: str | None) -> str | None:
        if not city or not city.strip() or city.strip().lower() == "all":
            return None
        if not self._ctx.has_public_db:
            return city.strip()
        with self._ctx.public_session() as pub_session:
            cat_repo = SqlAlchemyCatalogRepository(pub_session)
            return _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )

    def _get_slots_map(self) -> dict[str, ProductSlotSpec]:
        return {s.slot_id: s for s in self._ctx.load_slots()}

    def _build_adhoc_evolution_spec(
        self,
        *,
        name: str,
        items: Sequence[BasketItemInput] | None,
        slots: Sequence[BasketSlotInput] | None,
        basket_key: str = "adhoc-basket",
    ) -> tuple[EvolutionBasketSpec, list[ProductSlotSpec]]:
        ean_list = list(items or ())
        slot_list = list(slots or ())
        if not ean_list and not slot_list:
            raise ValueError(
                "Provide at least one item in 'items' or one Product Slot in 'slots'."
            )
        if len(ean_list) + len(slot_list) > _MAX_BASKET_ITEMS:
            raise ValueError(
                f"Basket cannot exceed {_MAX_BASKET_ITEMS} lines "
                f"(received {len(ean_list) + len(slot_list)})."
            )

        slots_map = self._get_slots_map()
        evo_items: list[EvolutionBasketItem] = []
        used_slots: list[ProductSlotSpec] = []
        seen_keys: set[str] = set()

        for it in ean_list:
            clean_ean = it.ean.strip()
            if not clean_ean:
                raise ValueError("Item EAN cannot be empty.")
            if clean_ean in seen_keys:
                raise ValueError(f"Duplicate EAN '{clean_ean}' in basket items.")
            seen_keys.add(clean_ean)
            evo_items.append(
                EvolutionBasketItem(
                    ean=clean_ean,
                    quantity=it.quantity,
                    numerator=it.numerator,
                    denominator=it.denominator,
                    item_kind="ean",
                )
            )

        for sl in slot_list:
            sid = sl.slot_id.strip()
            if sid not in slots_map:
                available = ", ".join(sorted(slots_map.keys()))
                raise LookupError(
                    f"Unknown slot_id '{sid}'. Available slots: {available}."
                )
            slot_key = f"slot:{sid}"
            if slot_key in seen_keys:
                raise ValueError(f"Duplicate slot_id '{sid}' in basket slots.")
            seen_keys.add(slot_key)
            slot_spec = slots_map[sid]
            used_slots.append(slot_spec)
            evo_items.append(
                EvolutionBasketItem(
                    ean=slot_key,
                    quantity=1,
                    numerator=1,
                    denominator=1,
                    name=f"{slot_spec.label_es} ({_format_target_qty(sl.target_quantity, slot_spec.base_unit)})",
                    item_kind="slot",
                    slot_id=sid,
                    target_quantity=float(sl.target_quantity),
                    base_unit=slot_spec.base_unit,
                    selection_policy=sl.selection_policy,
                )
            )

        spec = EvolutionBasketSpec(
            key=basket_key,
            name=name.strip() or "Canasta Ad-Hoc",
            items=tuple(evo_items),
        )
        return spec, used_slots

    # ------------------------------------------------------------------
    # Catalog & price discovery
    # ------------------------------------------------------------------

    def get_catalog_status(self) -> CatalogStatusResult:
        """Returns configured region, DB availability, date bounds, cities, chains, and units."""
        config = self._ctx.config
        active_path, active_slot, is_populated = self._ctx.get_public_db_info()

        earliest: date | None = None
        latest: date | None = None
        cities: list[str] = []
        chains: list[str] = []
        package_units: list[str] = []

        if is_populated:
            with self._ctx.public_session() as session:
                cat_repo = SqlAlchemyCatalogRepository(session)
                price_repo = SqlAlchemyPriceRepository(session)
                earliest, latest = price_repo.get_price_date_bounds()
                cities = cat_repo.get_cities_for_region(config.get_region())
                chains = cat_repo.get_available_chains()
                package_units = cat_repo.get_available_package_units()

        hist_earliest: str | None = None
        hist_latest: str | None = None
        hist_days = 0
        has_history = self._ctx.has_history_db
        if has_history:
            cov = self._ctx.get_history_reader().get_coverage_status()
            hist_earliest = cov.earliest_date.isoformat() if cov.earliest_date else None
            hist_latest = cov.latest_date.isoformat() if cov.latest_date else None
            hist_days = cov.days_count

        slots_count = len(self._ctx.load_slots())

        return CatalogStatusResult(
            app_name=config.get_app_name(),
            region=config.get_region(),
            workdir=str(config.workdir),
            public_db_available=is_populated,
            active_slot=active_slot,
            active_catalog_file=active_path.name,
            user_db_available=self._ctx.has_user_db,
            evolution_db_available=self._ctx.has_evolution_db,
            history_db_available=has_history,
            earliest_price_date=earliest.isoformat() if earliest else None,
            latest_price_date=latest.isoformat() if latest else None,
            history_earliest_date=hist_earliest,
            history_latest_date=hist_latest,
            history_days_count=hist_days,
            slots_count=slots_count,
            cities=cities,
            chains=chains,
            package_units=package_units,
        )

    def list_departments(self) -> DepartmentsResult:
        """Returns the Department -> Subcategory taxonomy tree."""
        with self._ctx.public_session() as session:
            cat_repo = SqlAlchemyCatalogRepository(session)
            departments = cat_repo.get_departments()
            return DepartmentsResult(
                departments=[
                    DepartmentResult(
                        name=dept.name,
                        slug=dept.slug,
                        subcategories=[
                            CategoryNodeResult(name=child.name, slug=child.slug)
                            for child in (dept.children or [])
                        ],
                    )
                    for dept in departments
                ]
            )

    def list_stores(
        self,
        city: str | None = None,
        chain: str | None = None,
    ) -> StoresListResult:
        """Lists supermarket points of sale, optionally filtered by city and/or chain."""
        chain_clean = (chain or "").strip() or None
        with self._ctx.public_session() as session:
            cat_repo = SqlAlchemyCatalogRepository(session)
            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )

            stmt = select(PointOfSale)
            if resolved_city:
                stmt = stmt.where(
                    _sql_unaccent_lower(PointOfSale.city)
                    == strip_accents(resolved_city.lower())
                )
            if chain_clean:
                stmt = stmt.where(
                    _sql_unaccent_lower(PointOfSale.brand_name)
                    == strip_accents(chain_clean.lower())
                )
            stmt = stmt.order_by(
                PointOfSale.city,
                PointOfSale.brand_name,
                PointOfSale.branch_name,
            )
            rows = list(session.scalars(stmt).all())

            stores = [
                StoreResult(
                    code=pos.code,
                    chain_name=pos.chain_name,
                    branch_name=pos.store_name,
                    address=pos.address,
                    city=pos.city,
                    province=pos.province,
                    province_code=pos.province_code,
                    store_format=pos.store_format,
                    latitude=pos.latitude,
                    longitude=pos.longitude,
                )
                for pos in rows
            ]
            return StoresListResult(
                city_filter=resolved_city,
                chain_filter=chain_clean,
                total=len(stores),
                stores=stores,
            )

    def search_articles(
        self,
        *,
        query: str = "",
        mode: str = "fuzzy",
        city: str | None = None,
        brands: Sequence[str] = (),
        exclude_terms: Sequence[str] = (),
        department_slug: str | None = None,
        category_slugs: Sequence[str] = (),
        tags: Sequence[str] = (),
        package_units: Sequence[str] = (),
        chains: Sequence[str] = (),
        priced_only: bool = True,
        window_days: int | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        sort_by: str = "relevance",
        page: int = 1,
        per_page: int = 20,
        include_facets: bool = False,
    ) -> ArticleSearchResult:
        """Executes composable multi-criteria catalog search via SearchArticlesUseCase."""
        mode_clean = mode.strip().lower()
        if mode_clean not in ("fuzzy", "exact"):
            raise ValueError(
                f"Invalid search mode '{mode}'. Expected 'fuzzy' or 'exact'."
            )
        search_mode = cast(SearchMode, mode_clean)

        sort_clean = sort_by.strip().lower()
        if sort_clean not in _VALID_SORT_OPTIONS:
            raise ValueError(
                f"Invalid sort_by '{sort_by}'. Expected one of: {sorted(_VALID_SORT_OPTIONS)}."
            )
        sort_option = cast(SearchSortOption, sort_clean)

        parsed_from = _parse_optional_iso_date(date_from, "date_from")
        parsed_to = _parse_optional_iso_date(date_to, "date_to")
        clamped_page = max(1, page)
        clamped_per_page = max(1, min(_MAX_PER_PAGE, per_page))

        with self._ctx.public_session() as session:
            cat_repo = SqlAlchemyCatalogRepository(session)
            price_repo = SqlAlchemyPriceRepository(session)
            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )

            criteria = ArticleSearchCriteria(
                query=query.strip(),
                mode=search_mode,
                brands=tuple(brands),
                exclude_terms=tuple(exclude_terms),
                department_slug=(department_slug or "").strip() or None,
                category_slugs=tuple(category_slugs),
                tags=tuple(tags),
                package_units=tuple(package_units),
                price_window=PriceWindow(
                    priced_only=priced_only,
                    window_days=window_days,
                    date_from=parsed_from,
                    date_to=parsed_to,
                    min_price=min_price,
                    max_price=max_price,
                    city=resolved_city,
                    chains=tuple(chains),
                ),
                sort_by=sort_option,
                page=clamped_page,
                per_page=clamped_per_page,
                include_facets=include_facets,
            )

            use_case = SearchArticlesUseCase(cat_repo, price_repo)
            page_result = use_case.execute(criteria)

            items = [_serialize_hit(hit) for hit in page_result.hits]
            total_pages = max(1, math.ceil(page_result.total / clamped_per_page))

            facets_result: SearchFacetsResult | None = None
            if include_facets:
                facets_result = SearchFacetsResult(
                    brands=[
                        FacetItemResult(value=f.value, label=f.label, count=f.count)
                        for f in page_result.facets.brands
                    ],
                    categories=[
                        FacetItemResult(value=f.value, label=f.label, count=f.count)
                        for f in page_result.facets.categories
                    ],
                    available_date_min=(
                        page_result.facets.available_date_min.isoformat()
                        if page_result.facets.available_date_min
                        else None
                    ),
                    available_date_max=(
                        page_result.facets.available_date_max.isoformat()
                        if page_result.facets.available_date_max
                        else None
                    ),
                )

            effective_window = EffectiveWindowResult(
                priced_only=priced_only,
                window_days=window_days,
                date_from=(
                    page_result.effective_date_from.isoformat()
                    if page_result.effective_date_from
                    else None
                ),
                date_to=(
                    page_result.effective_date_to.isoformat()
                    if page_result.effective_date_to
                    else None
                ),
                min_price=min_price,
                max_price=max_price,
                city=resolved_city,
                chains=list(chains),
            )

            return ArticleSearchResult(
                items=items,
                total=page_result.total,
                page=page_result.page,
                per_page=page_result.per_page,
                total_pages=total_pages,
                effective_window=effective_window,
                facets=facets_result,
            )

    def suggest_brands(
        self,
        *,
        prefix: str = "",
        limit: int = 20,
        city: str | None = None,
        window_days: int | None = None,
    ) -> BrandSuggestionsResult:
        """Returns brand autocomplete suggestions scoped to optional city/date window."""
        clamped_limit = max(1, min(100, limit))
        with self._ctx.public_session() as session:
            cat_repo = SqlAlchemyCatalogRepository(session)
            price_repo = SqlAlchemyPriceRepository(session)
            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )
            window = PriceWindow(
                priced_only=True,
                window_days=window_days,
                city=resolved_city,
            )
            use_case = SearchArticlesUseCase(cat_repo, price_repo)
            suggestions = use_case.suggest_brands(
                prefix=prefix.strip(),
                limit=clamped_limit,
                price_window=window,
            )
            return BrandSuggestionsResult(
                prefix=prefix.strip(),
                suggestions=[
                    BrandSuggestionResult(name=name, count=count)
                    for name, count in suggestions
                ],
            )

    def get_article_price_stats(
        self,
        *,
        ean: str,
        city: str | None = None,
        price_date: str | None = None,
    ) -> ArticlePriceStatsResult:
        """Returns price statistics and per-store prices for a single article EAN."""
        clean_ean = ean.strip()
        if not clean_ean:
            raise ValueError("Parameter 'ean' cannot be empty.")

        parsed_date = _parse_optional_iso_date(price_date, "price_date")
        with self._ctx.public_session() as session:
            cat_repo = SqlAlchemyCatalogRepository(session)
            price_repo = SqlAlchemyPriceRepository(session)
            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )
            stats = price_repo.get_article_price_stats(
                ean=clean_ean,
                city=resolved_city,
                price_date=parsed_date,
            )
            if stats is None:
                raise LookupError(f"Article with EAN '{clean_ean}' not found.")

            return ArticlePriceStatsResult(
                ean=stats.ean,
                name=stats.name,
                clean_description=stats.clean_description,
                brand_name=stats.brand_name,
                package=stats.package,
                category_name=stats.category_name,
                date=stats.date.isoformat() if stats.date else None,
                city=stats.city,
                min_price=stats.min_price,
                max_price=stats.max_price,
                reference_price=stats.reference_price,
                price_dispersion=stats.price_dispersion,
                cheapest_store=stats.cheapest_store,
                most_expensive_store=stats.most_expensive_store,
                stores_count=stats.stores_count,
                store_prices=[
                    StorePriceDetailResult(
                        chain_name=st.chain_name,
                        branch_name=st.branch_name,
                        city=st.city,
                        price=st.price,
                        unit_price=st.unit_price,
                        unit=st.unit,
                        date=st.date.isoformat() if st.date else None,
                    )
                    for st in stats.store_prices
                ],
            )

    # ------------------------------------------------------------------
    # Baskets & optimization (supports fixed EANs + hybrid Product Slots)
    # ------------------------------------------------------------------

    def list_baskets(self) -> BasketsListResult:
        """Lists benchmark YAML baskets and public baskets from user_data.sqlite."""
        summaries: list[BasketSummaryResult] = []

        baskets_dir = self._ctx.baskets_dir
        if baskets_dir.is_dir():
            for loaded in load_baskets_from_directory(baskets_dir):
                if loaded.ok and loaded.spec is not None:
                    summaries.append(
                        BasketSummaryResult(
                            source="benchmark_yaml",
                            key_or_uuid=loaded.spec.key,
                            name=loaded.spec.name,
                            items_count=len(loaded.spec.items),
                            has_slots=loaded.spec.has_slots,
                            source_file=loaded.spec.source_file,
                        )
                    )

        if self._ctx.has_user_db:
            with self._ctx.user_session() as u_session:
                user_repo = SqlAlchemyUserRepository(u_session)
                for basket in user_repo.get_all_baskets():
                    if not basket.is_public:
                        continue
                    active_count = sum(
                        1
                        for it in basket.items
                        if getattr(it, "selected", True) is not False
                    )
                    summaries.append(
                        BasketSummaryResult(
                            source="public_user_db",
                            key_or_uuid=basket.uuid,
                            name=basket.name,
                            items_count=active_count,
                            has_slots=False,
                            source_file=None,
                        )
                    )

        return BasketsListResult(baskets=summaries)

    def _load_benchmark_basket_spec(self, basket_key: str) -> EvolutionBasketSpec:
        baskets_dir = self._ctx.baskets_dir
        if not baskets_dir.is_dir():
            raise LookupError(
                f"Benchmark basket '{basket_key}' not found (baskets directory '{baskets_dir}' does not exist)."
            )
        target = basket_key.strip().lower()
        for loaded in load_baskets_from_directory(baskets_dir):
            if loaded.ok and loaded.spec is not None:
                stem = (
                    Path(loaded.spec.source_file).stem.lower()
                    if loaded.spec.source_file
                    else ""
                )
                if loaded.spec.key.lower() == target or (stem and stem == target):
                    return loaded.spec
        raise LookupError(
            f"Benchmark basket '{basket_key}' not found in '{baskets_dir}'."
        )

    def _load_public_user_basket(self, public_uuid: str) -> Basket:
        clean_uuid = public_uuid.strip()
        if not clean_uuid:
            raise ValueError("Parameter 'public_basket_uuid' cannot be empty.")
        with self._ctx.user_session() as u_session:
            user_repo = SqlAlchemyUserRepository(u_session)
            basket = user_repo.get_basket_by_uuid(clean_uuid)
            if basket is None or not basket.is_public:
                raise LookupError(
                    f"Public basket with UUID '{clean_uuid}' not found or is private."
                )
            return basket

    def get_basket_details(
        self,
        *,
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
    ) -> BasketDetailResult:
        """Returns enriched item list for either a public basket or a YAML benchmark basket."""
        provided = int(bool(public_basket_uuid)) + int(bool(benchmark_basket_key))
        if provided != 1:
            raise ValueError(
                "Provide exactly one of 'public_basket_uuid' or 'benchmark_basket_key'."
            )

        if public_basket_uuid:
            basket = self._load_public_user_basket(public_basket_uuid)
            source: Literal["benchmark_yaml", "public_user_db"] = "public_user_db"
            key_or_uuid = basket.uuid
            name = basket.name
            is_public = bool(basket.is_public)
            evo_items = [
                EvolutionBasketItem(
                    ean=it.ean,
                    quantity=it.quantity,
                    numerator=getattr(it, "numerator", 1) or 1,
                    denominator=getattr(it, "denominator", 1) or 1,
                    item_kind="ean",
                )
                for it in basket.items
            ]
            selected_flags = [
                getattr(it, "selected", True) is not False for it in basket.items
            ]
            has_slots = False
        else:
            assert benchmark_basket_key is not None
            spec = self._load_benchmark_basket_spec(benchmark_basket_key)
            source = "benchmark_yaml"
            key_or_uuid = spec.key
            name = spec.name
            is_public = True
            evo_items = list(spec.items)
            selected_flags = [True for _ in evo_items]
            has_slots = spec.has_slots

        slots_map = self._get_slots_map() if has_slots else {}
        enriched: list[BasketDetailItemResult] = []

        def _append_item(
            item: EvolutionBasketItem,
            selected_flag: bool,
            cat_repo: SqlAlchemyCatalogRepository | None,
        ) -> None:
            if item.is_slot and item.slot_id:
                slot_spec = slots_map.get(item.slot_id)
                unit = item.base_unit or (slot_spec.base_unit if slot_spec else "u")
                qty_val = float(item.target_quantity or 1.0)
                enriched.append(
                    BasketDetailItemResult(
                        ean=item.ean,
                        name=item.name
                        or (
                            f"{slot_spec.label_es} ({_format_target_qty(qty_val, unit)})"
                            if slot_spec
                            else f"Slot {item.slot_id}"
                        ),
                        brand=slot_spec.slot_group if slot_spec else "product_slot",
                        category=_slot_category(slot_spec) if slot_spec else "",
                        package=_format_target_qty(qty_val, unit),
                        quantity=1,
                        selected=selected_flag,
                        numerator=1,
                        denominator=1,
                        item_kind="slot",
                        slot_id=item.slot_id,
                        target_quantity=qty_val,
                        base_unit=unit,
                        selection_policy=item.selection_policy,
                    )
                )
            else:
                card = (
                    cat_repo.get_article_by_ean(item.ean)
                    if cat_repo is not None
                    else None
                )
                enriched.append(
                    BasketDetailItemResult(
                        ean=item.ean,
                        name=(
                            card.name if card else (item.name or f"Producto {item.ean}")
                        ),
                        brand=(getattr(card, "brand_name", None) or "") if card else "",
                        category=(getattr(card, "category_name", None) or "")
                        if card
                        else "",
                        package=(getattr(card, "package", None) or "") if card else "",
                        quantity=item.quantity,
                        selected=selected_flag,
                        numerator=item.numerator,
                        denominator=item.denominator,
                        item_kind="ean",
                    )
                )

        if self._ctx.has_public_db:
            with self._ctx.public_session() as pub_session:
                cat_repo = SqlAlchemyCatalogRepository(pub_session)
                for item, sel in zip(evo_items, selected_flags, strict=True):
                    _append_item(item, sel, cat_repo)
        else:
            for item, sel in zip(evo_items, selected_flags, strict=True):
                _append_item(item, sel, None)

        return BasketDetailResult(
            source=source,
            key_or_uuid=key_or_uuid,
            name=name,
            is_public=is_public,
            has_slots=has_slots,
            items=enriched,
        )

    def optimize_basket(
        self,
        *,
        city: str,
        items: Sequence[BasketItemInput] | None = None,
        slots: Sequence[BasketSlotInput] | None = None,
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
        price_date: str | None = None,
        include_store_item_matrix: bool = False,
        max_partial_stores: int = 10,
    ) -> BasketOptimizationReportResult:
        """Optimizes a fixed-EAN or hybrid EAN+slot basket across city stores."""
        if not city or not city.strip():
            raise ValueError("Parameter 'city' is required.")

        has_adhoc = bool(
            (items is not None and len(items) > 0)
            or (slots is not None and len(slots) > 0)
        )
        sources_provided = (
            int(has_adhoc)
            + int(bool(public_basket_uuid))
            + int(bool(benchmark_basket_key))
        )
        if sources_provided != 1:
            raise ValueError(
                "Provide exactly one basket source: non-empty 'items'/'slots', "
                "'public_basket_uuid', or 'benchmark_basket_key'."
            )

        basket_entity: Basket | None = None
        requested_fixed_items: list[BasketItem] = []
        requested_slot_items: list[EvolutionBasketItem] = []
        used_slots: list[ProductSlotSpec] = []

        if has_adhoc:
            spec, used_slots = self._build_adhoc_evolution_spec(
                name="Canasta Ad-Hoc",
                items=items,
                slots=slots,
            )
            requested_fixed_items = [
                BasketItem(
                    ean=it.ean,
                    quantity=it.quantity,
                    selected=True,
                    numerator=it.numerator,
                    denominator=it.denominator,
                )
                for it in spec.ean_items
            ]
            requested_slot_items = list(spec.slot_items)
        elif public_basket_uuid:
            basket_entity = self._load_public_user_basket(public_basket_uuid)
            requested_fixed_items = [
                it
                for it in basket_entity.items
                if getattr(it, "selected", True) is not False
            ]
            if not requested_fixed_items:
                raise ValueError(
                    f"Public basket '{public_basket_uuid}' has no selected items."
                )
        else:
            assert benchmark_basket_key is not None
            spec = self._load_benchmark_basket_spec(benchmark_basket_key)
            slots_map = self._get_slots_map()
            for sl_it in spec.slot_items:
                if sl_it.slot_id not in slots_map:
                    raise LookupError(
                        f"Benchmark basket '{spec.key}' references unknown slot_id '{sl_it.slot_id}'."
                    )
                used_slots.append(slots_map[sl_it.slot_id])
            requested_fixed_items = [
                BasketItem(
                    ean=it.ean,
                    quantity=it.quantity,
                    selected=True,
                    numerator=it.numerator,
                    denominator=it.denominator,
                )
                for it in spec.ean_items
            ]
            requested_slot_items = list(spec.slot_items)
            basket_entity = Basket(
                user_id=0,
                uuid=spec.key,
                name=spec.name,
                is_public=True,
                items=requested_fixed_items,
            )

        parsed_date = _parse_optional_iso_date(price_date, "price_date")
        clamped_partial = max(0, min(100, max_partial_stores))

        with self._ctx.public_session() as pub_session:
            cat_repo = SqlAlchemyCatalogRepository(pub_session)
            price_repo = SqlAlchemyPriceRepository(pub_session)

            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )
            assert resolved_city is not None

            target_date = parsed_date or price_repo.get_latest_price_date()
            if target_date is None:
                raise LookupError("No price dates available in the public catalog.")

            stores = cat_repo.get_stores_by_city(resolved_city)
            products_map: dict[str, ArticleCard] = {}
            prices_all: list[Any] = []
            reference_prices: dict[str, int] = {}
            all_requested_items: list[BasketItem] = list(requested_fixed_items)

            # 1. Fixed EAN prices and metadata
            unique_fixed_eans = list(
                dict.fromkeys(it.ean for it in requested_fixed_items)
            )
            if unique_fixed_eans:
                for ean in unique_fixed_eans:
                    art = cat_repo.get_article_by_ean(ean)
                    if art:
                        products_map[ean] = art
                prices_all.extend(
                    price_repo.get_prices_for_basket(
                        resolved_city, target_date, unique_fixed_eans
                    )
                )
                reference_prices.update(
                    price_repo.get_reference_prices(
                        resolved_city, target_date, unique_fixed_eans
                    )
                )

            # 2. Homogeneous Product Slot offers
            slot_winning_eans: dict[tuple[str, str], str] = {}
            slot_specs_by_key: dict[
                str, tuple[EvolutionBasketItem, ProductSlotSpec]
            ] = {}
            if requested_slot_items:
                slots_by_id = {s.slot_id: s for s in used_slots}
                resolver = PublicDbSlotResolver(pub_session, used_slots)
                slot_obs, winners_by_slot = resolver.resolve_city_slot_observations(
                    city=resolved_city,
                    price_date=target_date,
                    slot_items=requested_slot_items,
                )
                slot_prices_by_key: dict[str, list[int]] = defaultdict(list)
                for sl_it in requested_slot_items:
                    assert sl_it.slot_id is not None
                    sl_spec = slots_by_id[sl_it.slot_id]
                    slot_key = f"slot:{sl_it.slot_id}"
                    qty_val = float(sl_it.target_quantity or 1.0)
                    pkg_label = _format_target_qty(qty_val, sl_spec.base_unit)
                    slot_specs_by_key[slot_key] = (sl_it, sl_spec)
                    all_requested_items.append(
                        BasketItem(
                            ean=slot_key,
                            quantity=1,
                            selected=True,
                            numerator=1,
                            denominator=1,
                        )
                    )
                    products_map[slot_key] = ArticleCard(
                        article_number=ArticleNumber(ean=slot_key),
                        description=ArticleDescription(
                            content=f"{sl_spec.label_es} ({pkg_label})"
                        ),
                        brand_name=sl_spec.slot_group,
                        category=Category(
                            name=_slot_category(sl_spec),
                            slug=sl_spec.slot_group,
                            level=2,
                        ),
                        package=pkg_label,
                    )
                    for sc, win_ean in winners_by_slot.get(sl_it.slot_id, {}).items():
                        slot_winning_eans[(sc, slot_key)] = win_ean

                for obs in slot_obs:
                    sl_it, sl_spec = slot_specs_by_key[obs.ean]
                    qty_val = float(sl_it.target_quantity or 1.0)
                    u_price = round(obs.price / qty_val, 2) if qty_val > 0 else None
                    prices_all.append(
                        SimpleNamespace(
                            store_code=obs.store_code,
                            ean=obs.ean,
                            price=obs.price,
                            unit_price=u_price,
                            unit=sl_spec.base_unit,
                        )
                    )
                    slot_prices_by_key[obs.ean].append(obs.price)

                for slot_key, p_list in slot_prices_by_key.items():
                    gmean = geometric_mean(p_list)
                    if gmean is not None:
                        reference_prices[slot_key] = gmean

            result = BasketOptimizerService.optimize_basket(
                city=resolved_city,
                calc_date=target_date,
                requested_items=all_requested_items,
                products_map=products_map,
                stores=stores,
                prices=prices_all,
                reference_prices=reference_prices,
            )

            # Collect unpriced items (fixed EANs + slots)
            priced_eans = {
                opt.product.ean for opt in (result.item_by_item_optimal or [])
            }
            unpriced_items: list[dict[str, Any]] = []
            for item in all_requested_items:
                if item.ean in priced_eans:
                    continue
                if item.ean in slot_specs_by_key:
                    sl_it, sl_spec = slot_specs_by_key[item.ean]
                    unpriced_items.append(
                        {
                            "ean": item.ean,
                            "name": f"{sl_spec.label_es} ({_format_target_qty(float(sl_it.target_quantity or 1.0), sl_spec.base_unit)})",
                            "brand": sl_spec.slot_group,
                            "item_kind": "slot",
                            "slot_id": sl_it.slot_id,
                        }
                    )
                else:
                    art = products_map.get(item.ean)
                    unpriced_items.append(
                        {
                            "ean": item.ean,
                            "name": (
                                getattr(art, "name", f"Producto {item.ean}")
                                if art
                                else f"Producto {item.ean}"
                            ),
                            "brand": (getattr(art, "brand_name", None) or "")
                            if art
                            else "",
                            "item_kind": "ean",
                            "slot_id": None,
                        }
                    )

            report = BasketPriceReportService.build_report_dict(
                result=result,
                basket=basket_entity,
                unpriced_items=unpriced_items,
            )

            # Enrich slot lines with resolved winning SKU metadata
            articles_models: list[ReportArticleItem] = []
            for art_dict in report["articles"]:
                ean_key = str(art_dict["ean"])
                if ean_key in slot_specs_by_key:
                    sl_it, _ = slot_specs_by_key[ean_key]
                    cheapest_st = art_dict.get("cheapest_store")
                    res_ean: str | None = None
                    res_name: str | None = None
                    if isinstance(cheapest_st, dict):
                        sc = str(cheapest_st.get("store_code", ""))
                        matched_win_ean = slot_winning_eans.get((sc, ean_key))
                        if matched_win_ean:
                            res_ean = matched_win_ean
                            matched_card = cat_repo.get_article_by_ean(res_ean)
                            res_name = (
                                matched_card.name if matched_card is not None else None
                            )
                    art_dict = {
                        **art_dict,
                        "item_kind": "slot",
                        "slot_id": sl_it.slot_id,
                        "resolved_cheapest_ean": res_ean,
                        "resolved_cheapest_name": res_name,
                    }
                articles_models.append(ReportArticleItem.model_validate(art_dict))

            complete_models: list[ReportCompleteStore] = []
            for st_dict in report["complete_stores"]:
                payload = (
                    st_dict
                    if include_store_item_matrix
                    else {k: v for k, v in st_dict.items() if k != "item_prices"}
                )
                complete_models.append(ReportCompleteStore.model_validate(payload))

            partial_models: list[ReportPartialStore] = []
            for st_dict in report["partial_stores"][:clamped_partial]:
                payload = (
                    st_dict
                    if include_store_item_matrix
                    else {k: v for k, v in st_dict.items() if k != "item_prices"}
                )
                partial_models.append(ReportPartialStore.model_validate(payload))

            return BasketOptimizationReportResult(
                report_type=str(report["report_type"]),
                version="1.1" if requested_slot_items else str(report["version"]),
                generated_at=str(report["generated_at"]),
                basket=ReportBasketInfo.model_validate(report["basket"]),
                parameters=ReportParameters.model_validate(report["parameters"]),
                summary=ReportSummary.model_validate(report["summary"]),
                articles=articles_models,
                unpriced_articles=[
                    ReportUnpricedArticle.model_validate(u)
                    for u in report["unpriced_articles"]
                ],
                complete_stores=complete_models,
                partial_stores=partial_models,
            )

    # ------------------------------------------------------------------
    # Historical basket evolution analytics (evolution.sqlite)
    # ------------------------------------------------------------------

    def list_tracked_baskets(self) -> TrackedBasketsListResult:
        """Lists all benchmark baskets tracked in evolution.sqlite."""
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            baskets = use_case.list_tracked_baskets()
            return TrackedBasketsListResult(
                baskets=[
                    TrackedBasketResult(
                        basket_key=b.basket_key,
                        name=b.name,
                        items_count=b.items_count,
                        composition_hash=b.composition_hash,
                        source_file=b.source_file,
                        first_date=b.first_date.isoformat() if b.first_date else None,
                        last_date=b.last_date.isoformat() if b.last_date else None,
                        evaluations_count=b.evaluations_count,
                    )
                    for b in baskets
                ]
            )

    def get_basket_trend(
        self,
        *,
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> BasketTrendResult:
        """Returns historical inflation trend points for a tracked basket."""
        clean_key = basket_key.strip()
        if not clean_key:
            raise ValueError("Parameter 'basket_key' cannot be empty.")

        since_date = _parse_optional_iso_date(since, "since")
        until_date = _parse_optional_iso_date(until, "until")
        if since_date and until_date and since_date > until_date:
            raise ValueError("'since' date cannot be after 'until' date.")

        resolved_city = self._resolve_city_if_public_available(city)
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            rows = use_case.get_trend(
                basket_key=clean_key,
                city=resolved_city,
                since=since_date,
                until=until_date,
            )
            return BasketTrendResult(
                basket_key=clean_key,
                city=resolved_city,
                since=since_date.isoformat() if since_date else None,
                until=until_date.isoformat() if until_date else None,
                points=[
                    BasketTrendPointResult(
                        price_date=row.price_date.isoformat(),
                        city=row.record.city,
                        region=row.record.region,
                        requested_items=row.record.requested_items_count,
                        matched_items=row.record.matched_items_count,
                        is_complete=row.record.is_complete,
                        active_stores=row.record.active_stores_count,
                        complete_stores=row.record.complete_stores_count,
                        total_min_price=row.record.total_min_price,
                        total_reference_price=row.record.total_reference_price,
                        total_max_price=row.record.total_max_price,
                        best_store_label=row.record.best_store_label,
                        best_store_total=row.record.best_store_total,
                        worst_store_label=row.record.worst_store_label,
                        worst_store_total=row.record.worst_store_total,
                        dispersion_pct=row.record.dispersion_pct,
                        store_dispersion_pct=row.record.store_dispersion_pct,
                        change_prev_pct=row.change_prev_pct,
                        change_base_pct=row.change_base_pct,
                        comparable_with_prev=row.comparable_with_prev,
                    )
                    for row in rows
                ],
            )

    def compare_cities_basket(
        self,
        *,
        basket_key: str,
        target_date: str | None = None,
    ) -> CityComparisonResult:
        """Compares a tracked basket across cities on a date (defaults to latest evaluated)."""
        clean_key = basket_key.strip()
        if not clean_key:
            raise ValueError("Parameter 'basket_key' cannot be empty.")

        parsed_date = _parse_optional_iso_date(target_date, "target_date")
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            resolved_date = parsed_date or evo_repo.get_latest_date(clean_key)
            regional_ref, rows = use_case.compare_cities_on_date(
                basket_key=clean_key,
                target_date=resolved_date,
            )
            return CityComparisonResult(
                basket_key=clean_key,
                target_date=resolved_date.isoformat() if resolved_date else None,
                regional_reference_total=regional_ref,
                cities=[
                    CityComparisonItemResult(
                        rank=row.rank,
                        city=row.record.city,
                        price_date=row.record.price_date.isoformat(),
                        is_complete=row.record.is_complete,
                        matched_items=row.record.matched_items_count,
                        requested_items=row.record.requested_items_count,
                        total_min_price=row.record.total_min_price,
                        total_reference_price=row.record.total_reference_price,
                        total_max_price=row.record.total_max_price,
                        best_store_label=row.record.best_store_label,
                        best_store_total=row.record.best_store_total,
                        dispersion_pct=row.record.dispersion_pct,
                        gap_vs_regional_pct=row.gap_vs_regional_pct,
                    )
                    for row in rows
                ],
            )

    def rank_basket_stores(
        self,
        *,
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> StoreRankingResult:
        """Ranks stores by how frequently they offered the cheapest complete basket."""
        clean_key = basket_key.strip()
        if not clean_key:
            raise ValueError("Parameter 'basket_key' cannot be empty.")

        since_date = _parse_optional_iso_date(since, "since")
        until_date = _parse_optional_iso_date(until, "until")
        if since_date and until_date and since_date > until_date:
            raise ValueError("'since' date cannot be after 'until' date.")

        resolved_city = self._resolve_city_if_public_available(city)
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            rows = use_case.rank_stores(
                basket_key=clean_key,
                city=resolved_city,
                since=since_date,
                until=until_date,
            )
            return StoreRankingResult(
                basket_key=clean_key,
                city=resolved_city,
                since=since_date.isoformat() if since_date else None,
                until=until_date.isoformat() if until_date else None,
                rankings=[
                    StoreRankingItemResult(
                        city=row.city,
                        store_label=row.store_label,
                        days_best=row.days_best,
                        days_evaluated=row.days_evaluated,
                        share_pct=row.share_pct,
                    )
                    for row in rows
                ],
            )

    def get_inflation_drivers(
        self,
        *,
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 20,
    ) -> InflationDriversResult:
        """Returns item-level inflation drivers between earliest and latest date in range."""
        clean_key = basket_key.strip()
        if not clean_key:
            raise ValueError("Parameter 'basket_key' cannot be empty.")

        since_date = _parse_optional_iso_date(since, "since")
        until_date = _parse_optional_iso_date(until, "until")
        if since_date and until_date and since_date > until_date:
            raise ValueError("'since' date cannot be after 'until' date.")

        resolved_city = self._resolve_city_if_public_available(city)
        clamped_limit = max(1, min(200, limit))
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            all_drivers = use_case.get_inflation_drivers(
                basket_key=clean_key,
                city=resolved_city,
                since=since_date,
                until=until_date,
            )
            top_drivers = all_drivers[:clamped_limit]
            return InflationDriversResult(
                basket_key=clean_key,
                city=resolved_city,
                since=since_date.isoformat() if since_date else None,
                until=until_date.isoformat() if until_date else None,
                total_drivers=len(all_drivers),
                drivers=[
                    InflationDriverItemResult(
                        ean=d.ean,
                        product_name=d.product_name,
                        quantity=d.quantity,
                        numerator=d.numerator,
                        denominator=d.denominator,
                        initial_price=d.initial_price,
                        latest_price=d.latest_price,
                        initial_line_cost=d.initial_line_cost,
                        latest_line_cost=d.latest_line_cost,
                        cost_change=d.cost_change,
                        change_pct=d.change_pct,
                        weight_pct=d.weight_pct,
                        contribution_pct=d.contribution_pct,
                        latest_dispersion_pct=d.latest_dispersion_pct,
                        cheapest_store_code=d.cheapest_store_code,
                    )
                    for d in top_drivers
                ],
            )

    # ------------------------------------------------------------------
    # History coverage, Product Slots, validation & authoring tools
    # ------------------------------------------------------------------

    def get_history_coverage_status(self) -> HistoryCoverageStatusResult:
        """Reports DuckDB archive coverage, pending raw dates, and feed completeness."""
        reader = self._ctx.get_history_reader()
        cov = reader.get_coverage_status(raw_dir=self._ctx.raw_dir)

        tracked_keys: list[str] = []
        if self._ctx.has_evolution_db:
            with self._ctx.evolution_session() as evo_session:
                evo_repo = SqlAlchemyEvolutionRepository(evo_session)
                tracked_keys = [b.basket_key for b in evo_repo.list_baskets()]

        pub_latest: str | None = None
        if self._ctx.has_public_db:
            with self._ctx.public_session() as pub_session:
                latest_d = SqlAlchemyPriceRepository(
                    pub_session
                ).get_latest_price_date()
                pub_latest = latest_d.isoformat() if latest_d else None

        return HistoryCoverageStatusResult(
            duckdb_available=cov.duckdb_available,
            duckdb_path=str(cov.duckdb_path),
            earliest_date=cov.earliest_date.isoformat() if cov.earliest_date else None,
            latest_date=cov.latest_date.isoformat() if cov.latest_date else None,
            days_count=cov.days_count,
            clean_rows_count=cov.clean_rows_count,
            stores_count=cov.stores_count,
            articles_count=cov.articles_count,
            pending_local_raw_dates=[
                d.isoformat() for d in cov.pending_local_raw_dates
            ],
            partial_feed_warnings_count=cov.partial_feed_warnings_count,
            recent_partial_feeds=[
                PartialFeedWarningResult(
                    price_date=pf.price_date.isoformat(),
                    city=pf.city,
                    chain_name=pf.chain_name,
                    stores_reported=pf.stores_reported,
                    eans_reported=pf.eans_reported,
                    ean_coverage_ratio=pf.ean_coverage_ratio,
                )
                for pf in cov.recent_partial_feeds
            ],
            evolution_db_available=self._ctx.has_evolution_db,
            evolution_tracked_baskets=tracked_keys,
            public_latest_date=pub_latest,
        )

    def list_product_slots(
        self,
        *,
        include_fresh: bool = True,
        city: str | None = None,
    ) -> ProductSlotsListResult:
        """Lists configured Product Slots with live catalog match & coverage counts."""
        all_slots = self._ctx.load_slots()
        filtered = [
            s for s in all_slots if include_fresh or not s.is_fresh_variable_weight
        ]
        resolved_city: str | None = None
        summaries: list[ProductSlotSummaryResult] = []

        if self._ctx.has_public_db and filtered:
            with self._ctx.public_session() as pub_session:
                cat_repo = SqlAlchemyCatalogRepository(pub_session)
                resolved_city = _resolve_canonical_city(
                    cat_repo, self._ctx.config.get_region(), city, strict=True
                )
                resolver = PublicDbSlotResolver(pub_session, filtered)
                matched_map = resolver.match_catalog_articles(
                    [s.slot_id for s in filtered]
                )
                all_eans = sorted(
                    {m[0] for matches in matched_map.values() for m in matches}
                )
                ean_to_slots: dict[str, list[str]] = defaultdict(list)
                ean_base_amt: dict[str, float | None] = {}
                for sid, mlist in matched_map.items():
                    for m in mlist:
                        ean_to_slots[m[0]].append(sid)
                        ean_base_amt[m[0]] = m[4]

                slot_stores: dict[str, set[str]] = defaultdict(set)
                slot_chains: dict[str, set[str]] = defaultdict(set)
                slot_uprices: dict[str, list[float]] = defaultdict(list)

                if all_eans:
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
                        .where(DailyPrice.price > 0, DailyPrice.ean.in_(all_eans))
                        .order_by(DailyPrice.date.desc())
                    )
                    if resolved_city:
                        stmt = stmt.where(
                            _sql_unaccent_lower(PointOfSale.city)
                            == strip_accents(resolved_city.lower())
                        )
                    dedup: dict[tuple[str, str], tuple[int, float | None, str]] = {}
                    for r_ean, r_sc, _r_dt, r_p, r_up, r_ch in pub_session.execute(
                        stmt
                    ).all():
                        k = (str(r_ean), str(r_sc))
                        if k not in dedup:
                            dedup[k] = (
                                int(r_p),
                                float(r_up) if r_up is not None else None,
                                str(r_ch or ""),
                            )
                    for (r_ean, r_sc), (r_p, r_up, r_ch) in dedup.items():
                        sids = ean_to_slots.get(r_ean)
                        if not sids:
                            continue
                        base_amt = ean_base_amt.get(r_ean)
                        u_val: float | None = None
                        if r_up is not None and r_up > 0:
                            u_val = r_up
                        elif base_amt is not None and base_amt > 0:
                            u_val = r_p / base_amt
                        for sid in sids:
                            slot_stores[sid].add(r_sc)
                            if r_ch:
                                slot_chains[sid].add(r_ch)
                            if u_val is not None and u_val > 0:
                                slot_uprices[sid].append(u_val)

                for s in filtered:
                    ups = slot_uprices.get(s.slot_id, [])
                    min_up = round(min(ups), 2) if ups else None
                    ref_up = (
                        round(math.exp(sum(math.log(v) for v in ups) / len(ups)), 2)
                        if ups
                        else None
                    )
                    summaries.append(
                        ProductSlotSummaryResult(
                            slot_id=s.slot_id,
                            label=s.label_es,
                            category=_slot_category(s),
                            slot_group=s.slot_group,
                            base_unit=s.base_unit,
                            min_amount=s.min_pkg_base,
                            max_amount=s.max_pkg_base,
                            is_fresh_variable_weight=s.is_fresh_variable_weight,
                            has_fixed_anchors=s.has_fixed_anchors,
                            leader_ean=s.leader_ean or None,
                            matched_articles_count=len(matched_map.get(s.slot_id, [])),
                            priced_stores_count=len(slot_stores.get(s.slot_id, set())),
                            priced_chains_count=len(slot_chains.get(s.slot_id, set())),
                            min_unit_price=min_up,
                            reference_unit_price=ref_up,
                        )
                    )
        else:
            for s in filtered:
                summaries.append(
                    ProductSlotSummaryResult(
                        slot_id=s.slot_id,
                        label=s.label_es,
                        category=_slot_category(s),
                        slot_group=s.slot_group,
                        base_unit=s.base_unit,
                        min_amount=s.min_pkg_base,
                        max_amount=s.max_pkg_base,
                        is_fresh_variable_weight=s.is_fresh_variable_weight,
                        has_fixed_anchors=s.has_fixed_anchors,
                        leader_ean=s.leader_ean or None,
                    )
                )

        return ProductSlotsListResult(
            city_filter=resolved_city,
            slots_file=str(self._ctx.slots_path),
            total=len(summaries),
            slots=summaries,
        )

    def preview_slot_matches(
        self,
        *,
        slot_id: str,
        city: str | None = None,
        price_date: str | None = None,
        limit: int = 20,
    ) -> SlotMatchesPreviewResult:
        """Previews actual catalog articles, chains, and unit prices matching a Product Slot."""
        sid = slot_id.strip()
        slots_map = self._get_slots_map()
        if sid not in slots_map:
            available = ", ".join(sorted(slots_map.keys()))
            raise LookupError(f"Unknown slot_id '{sid}'. Available slots: {available}.")
        slot_spec = slots_map[sid]
        parsed_date = _parse_optional_iso_date(price_date, "price_date")
        clamped_limit = max(1, min(100, limit))

        with self._ctx.public_session() as pub_session:
            cat_repo = SqlAlchemyCatalogRepository(pub_session)
            price_repo = SqlAlchemyPriceRepository(pub_session)
            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city, strict=True
            )
            effective_date = parsed_date or price_repo.get_latest_price_date()

            resolver = PublicDbSlotResolver(pub_session, [slot_spec])
            _, matched_articles = resolver.preview_slot_matches(
                slot_id=sid,
                city=resolved_city,
                price_date=effective_date,
                limit=clamped_limit,
            )

            # Compute exact priced stores & total catalog matches across all matched articles
            matched_all = resolver.match_catalog_articles([sid]).get(sid, [])
            priced_stores: set[str] = set()
            priced_chains: set[str] = set()
            if matched_all:
                stmt = (
                    select(DailyPrice.store_code, PointOfSale.brand_name)
                    .join(PointOfSale, DailyPrice.store_code == PointOfSale.code)
                    .where(
                        DailyPrice.price > 0,
                        DailyPrice.ean.in_([m[0] for m in matched_all]),
                    )
                    .distinct()
                )
                if resolved_city:
                    stmt = stmt.where(
                        _sql_unaccent_lower(PointOfSale.city)
                        == strip_accents(resolved_city.lower())
                    )
                if effective_date is not None:
                    stmt = stmt.where(DailyPrice.date <= effective_date)
                for sc, ch in pub_session.execute(stmt).all():
                    priced_stores.add(str(sc))
                    if ch:
                        priced_chains.add(str(ch))

            return SlotMatchesPreviewResult(
                slot_id=slot_spec.slot_id,
                label=slot_spec.label_es,
                category=_slot_category(slot_spec),
                base_unit=slot_spec.base_unit,
                city_filter=resolved_city,
                price_date=effective_date.isoformat() if effective_date else None,
                total_matched_articles=len(matched_all),
                priced_stores_count=len(priced_stores),
                priced_chains=sorted(priced_chains),
                matches=[
                    SlotMatchItemResult(
                        ean=m.ean,
                        name=m.name,
                        brand=m.brand_name,
                        package=m.package,
                        pkg_base_amount=m.pkg_base_amount,
                        stores_count=m.stores_count,
                        chains=list(m.chains),
                        min_price=m.min_price,
                        reference_price=(
                            geometric_mean(
                                [p for p in (m.min_price, m.max_price) if p is not None]
                            )
                            if m.min_price is not None
                            else None
                        ),
                        min_unit_price=m.min_unit_price,
                        base_unit=m.base_unit or slot_spec.base_unit,
                    )
                    for m in matched_articles
                ],
            )

    def validate_basket(
        self,
        *,
        items: Sequence[BasketItemInput] | None = None,
        slots: Sequence[BasketSlotInput] | None = None,
        benchmark_basket_key: str | None = None,
        cities: Sequence[str] | None = None,
        check_history: bool = True,
    ) -> BasketValidationResult:
        """Audits a candidate fixed or hybrid basket across cities and DuckDB history."""
        has_adhoc = bool(
            (items is not None and len(items) > 0)
            or (slots is not None and len(slots) > 0)
        )
        if int(has_adhoc) + int(bool(benchmark_basket_key)) != 1:
            raise ValueError(
                "Provide either non-empty 'items'/'slots' OR 'benchmark_basket_key'."
            )

        if benchmark_basket_key:
            spec = self._load_benchmark_basket_spec(benchmark_basket_key)
            slots_map = self._get_slots_map()
            used_slots: list[ProductSlotSpec] = []
            for sl_it in spec.slot_items:
                if sl_it.slot_id not in slots_map:
                    raise LookupError(
                        f"Basket '{spec.key}' references unknown slot_id '{sl_it.slot_id}'."
                    )
                used_slots.append(slots_map[sl_it.slot_id])
        else:
            spec, used_slots = self._build_adhoc_evolution_spec(
                name="Candidate Basket",
                items=items,
                slots=slots,
            )

        slots_by_id = {s.slot_id: s for s in used_slots}
        global_warnings: list[str] = []

        with self._ctx.public_session() as pub_session:
            cat_repo = SqlAlchemyCatalogRepository(pub_session)
            price_repo = SqlAlchemyPriceRepository(pub_session)
            region = self._ctx.config.get_region()
            latest_date = price_repo.get_latest_price_date()
            if latest_date is None:
                raise LookupError("No price dates available in public.sqlite.")

            if cities:
                resolved_cities: list[str] = []
                for c in cities:
                    rc = _resolve_canonical_city(cat_repo, region, c, strict=True)
                    if rc and rc not in resolved_cities:
                        resolved_cities.append(rc)
            else:
                resolved_cities = cat_repo.get_cities_for_region(region)

            slot_resolver = (
                PublicDbSlotResolver(pub_session, used_slots) if used_slots else None
            )
            matched_slot_cache = (
                slot_resolver.match_catalog_articles([s.slot_id for s in used_slots])
                if slot_resolver is not None
                else {}
            )

            # Build per-item aggregate stats across checked cities + per-city evaluations
            item_stores: dict[str, set[str]] = defaultdict(set)
            item_chains: dict[str, set[str]] = defaultdict(set)
            item_prices: dict[str, list[int]] = defaultdict(list)

            # Map store_code -> chain_name once
            store_chain_map: dict[str, str] = {
                str(sc): str(ch or "")
                for sc, ch in pub_session.execute(
                    select(PointOfSale.code, PointOfSale.brand_name)
                ).all()
            }

            fixed_eans = [it.ean for it in spec.ean_items]
            city_summaries: list[BasketValidationCitySummaryResult] = []
            for city_name in resolved_cities:
                city_obs: list[StorePriceObservation] = []
                if fixed_eans:
                    for dp in price_repo.get_prices_for_basket(
                        city=city_name, price_date=latest_date, eans=fixed_eans
                    ):
                        pos = dp.point_of_sale
                        lbl = (
                            f"{pos.chain_name} {pos.store_name}".strip()
                            if pos
                            else dp.store_code
                        )
                        city_obs.append(
                            StorePriceObservation(
                                ean=dp.ean,
                                store_code=dp.store_code,
                                store_label=lbl,
                                price=dp.price,
                            )
                        )
                if slot_resolver is not None and spec.slot_items:
                    s_obs, _ = slot_resolver.resolve_city_slot_observations(
                        city=city_name,
                        price_date=latest_date,
                        slot_items=spec.slot_items,
                        matched_articles_cache=matched_slot_cache,
                    )
                    city_obs.extend(s_obs)

                for obs in city_obs:
                    item_stores[obs.ean].add(obs.store_code)
                    ch = store_chain_map.get(obs.store_code, "")
                    if ch:
                        item_chains[obs.ean].add(ch)
                    item_prices[obs.ean].append(obs.price)

                ev = BasketEvolutionEvaluator.evaluate_city(
                    city=city_name,
                    basket=spec,
                    observations=city_obs,
                )
                missing_keys = [it.ean for it in ev.items if it.reference_price is None]
                # Determine which chains have at least one complete store in this city
                store_items_seen: dict[str, set[str]] = defaultdict(set)
                for obs in city_obs:
                    store_items_seen[obs.store_code].add(obs.ean)
                complete_chains = sorted(
                    {
                        store_chain_map.get(sc, "")
                        for sc, e_set in store_items_seen.items()
                        if len(e_set) == len(spec.items) and store_chain_map.get(sc, "")
                    }
                )
                city_summaries.append(
                    BasketValidationCitySummaryResult(
                        city=city_name,
                        requested_items=ev.requested_items_count,
                        matched_items=ev.matched_items_count,
                        missing_items=missing_keys,
                        active_stores=ev.active_stores_count,
                        complete_stores=ev.complete_stores_count,
                        complete_chains=complete_chains,
                        best_single_store=ev.best_store_label,
                        best_single_store_total=ev.best_store_total,
                        total_reference_price=ev.total_reference_price,
                    )
                )

            # Optional DuckDB historical continuity check
            history_cov: dict[str, Any] = {}
            history_checked = False
            if check_history and self._ctx.has_history_db:
                history_cov = (
                    self._ctx.get_history_reader().check_items_history_coverage(
                        eans=fixed_eans,
                        slot_items=spec.slot_items,
                        slots=used_slots,
                        cities=resolved_cities if cities else None,
                    )
                )
                history_checked = True

            # Assemble per-item validation rows
            val_items: list[BasketValidationItemResult] = []
            catalog_matched = 0
            current_priced = 0

            for it in spec.items:
                item_warns: list[str] = []
                prices_for_it = item_prices.get(it.ean, [])
                stores_cnt = len(item_stores.get(it.ean, set()))
                chains_cnt = len(item_chains.get(it.ean, set()))
                min_p = min(prices_for_it) if prices_for_it else None
                ref_p = geometric_mean(prices_for_it) if prices_for_it else None
                if prices_for_it:
                    current_priced += 1
                else:
                    item_warns.append("No active prices in selected cities.")

                h_cov = history_cov.get(it.ean)
                if h_cov is not None and h_cov.availability_pct < 50.0:
                    item_warns.append(
                        f"Low historical coverage: present in {h_cov.days_present}/{h_cov.total_history_days} days ({h_cov.availability_pct}%)."
                    )

                if it.is_slot and it.slot_id:
                    sl_spec = slots_by_id[it.slot_id]
                    matched_arts = matched_slot_cache.get(it.slot_id, [])
                    exists = len(matched_arts) > 0
                    if exists:
                        catalog_matched += 1
                    else:
                        item_warns.append(
                            f"Slot '{it.slot_id}' matched 0 catalog articles."
                        )
                    val_items.append(
                        BasketValidationItemResult(
                            key=it.ean,
                            item_kind="slot",
                            slot_id=it.slot_id,
                            name=it.name or sl_spec.label_es,
                            brand=sl_spec.slot_group,
                            package=_format_target_qty(
                                float(it.target_quantity or 1.0), sl_spec.base_unit
                            ),
                            exists_in_catalog=exists,
                            is_variable_weight_2xxx=sl_spec.is_fresh_variable_weight,
                            current_stores_count=stores_cnt,
                            current_chains_count=chains_cnt,
                            current_min_price=min_p,
                            current_reference_price=ref_p,
                            history_days_present=h_cov.days_present if h_cov else None,
                            history_total_days=h_cov.total_history_days
                            if h_cov
                            else None,
                            history_availability_pct=h_cov.availability_pct
                            if h_cov
                            else None,
                            history_first_date=h_cov.first_date.isoformat()
                            if (h_cov and h_cov.first_date)
                            else None,
                            history_last_date=h_cov.last_date.isoformat()
                            if (h_cov and h_cov.last_date)
                            else None,
                            warnings=item_warns,
                        )
                    )
                else:
                    card = cat_repo.get_article_by_ean(it.ean)
                    exists = card is not None
                    if exists:
                        catalog_matched += 1
                    else:
                        item_warns.append(f"EAN '{it.ean}' not found in public.sqlite.")
                    is_2xxx = bool(_VARIABLE_WEIGHT_EAN_RE.match(it.ean))
                    if is_2xxx:
                        item_warns.append(
                            "Chain-specific 2xxx variable-weight PLU: will lock completeness to one supermarket group. Prefer a Product Slot from list_product_slots."
                        )
                    if chains_cnt == 1 and stores_cnt > 0:
                        item_warns.append(
                            "Priced in only 1 supermarket chain across checked cities."
                        )
                    val_items.append(
                        BasketValidationItemResult(
                            key=it.ean,
                            item_kind="ean",
                            slot_id=None,
                            name=card.name if card else f"Producto {it.ean}",
                            brand=(getattr(card, "brand_name", None) or "")
                            if card
                            else "",
                            package=(getattr(card, "package", None) or "")
                            if card
                            else "",
                            exists_in_catalog=exists,
                            is_variable_weight_2xxx=is_2xxx,
                            current_stores_count=stores_cnt,
                            current_chains_count=chains_cnt,
                            current_min_price=min_p,
                            current_reference_price=ref_p,
                            history_days_present=h_cov.days_present if h_cov else None,
                            history_total_days=h_cov.total_history_days
                            if h_cov
                            else None,
                            history_availability_pct=h_cov.availability_pct
                            if h_cov
                            else None,
                            history_first_date=h_cov.first_date.isoformat()
                            if (h_cov and h_cov.first_date)
                            else None,
                            history_last_date=h_cov.last_date.isoformat()
                            if (h_cov and h_cov.last_date)
                            else None,
                            warnings=item_warns,
                        )
                    )

            if all(cs.complete_stores == 0 for cs in city_summaries):
                global_warnings.append(
                    "No single store carries 100% of this basket in any checked city."
                )
            if any(
                vi.is_variable_weight_2xxx and vi.item_kind == "ean" for vi in val_items
            ):
                global_warnings.append(
                    "Basket contains fixed 2xxx variable-weight EAN(s); consider replacing them with Product Slots for cross-chain comparability."
                )

            is_valid = (
                catalog_matched == len(spec.items)
                and current_priced == len(spec.items)
                and len(spec.items) > 0
            )
            return BasketValidationResult(
                is_valid=is_valid,
                requested_items_count=len(spec.items),
                catalog_matched_count=catalog_matched,
                current_priced_count=current_priced,
                has_slots=spec.has_slots,
                history_checked=history_checked,
                cities_checked=resolved_cities,
                items=val_items,
                city_summaries=city_summaries,
                warnings=global_warnings,
            )

    def build_basket_yaml(
        self,
        *,
        name: str,
        items: Sequence[BasketItemInput] | None = None,
        slots: Sequence[BasketSlotInput] | None = None,
        is_public: bool = True,
        basket_uuid: str | None = None,
        version: str | None = None,
    ) -> BasketYamlBuildResult:
        """Builds and validates a v1.0 (fixed EAN) or v1.1 (hybrid EAN+slot) basket YAML."""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Basket 'name' cannot be empty.")

        spec, used_slots = self._build_adhoc_evolution_spec(
            name=clean_name,
            items=items,
            slots=slots,
        )
        slots_by_id = {s.slot_id: s for s in used_slots}
        resolved_uuid = (basket_uuid or "").strip() or str(uuid.uuid4())
        resolved_version = (version or "").strip() or (
            "1.1" if spec.has_slots else "1.0"
        )

        parsed_items: list[ParsedBasketItem] = []
        warnings: list[str] = []

        if self._ctx.has_public_db:
            with self._ctx.public_session() as pub_session:
                cat_repo = SqlAlchemyCatalogRepository(pub_session)
                for it in spec.items:
                    if it.is_slot and it.slot_id:
                        sl_spec = slots_by_id[it.slot_id]
                        parsed_items.append(
                            ParsedBasketItem(
                                ean=it.ean,
                                quantity=1,
                                selected=True,
                                numerator=1,
                                denominator=1,
                                name=it.name or sl_spec.label_es,
                                category=_slot_category(sl_spec),
                                item_kind="slot",
                                slot_id=it.slot_id,
                                target_quantity=float(it.target_quantity or 1.0),
                                base_unit=sl_spec.base_unit,
                                selection_policy=it.selection_policy,
                            )
                        )
                    else:
                        card = cat_repo.get_article_by_ean(it.ean)
                        if card is None:
                            warnings.append(
                                f"EAN '{it.ean}' not found in current public.sqlite."
                            )
                        parsed_items.append(
                            ParsedBasketItem(
                                ean=it.ean,
                                quantity=it.quantity,
                                selected=True,
                                numerator=it.numerator,
                                denominator=it.denominator,
                                name=card.name if card else "",
                                brand=(getattr(card, "brand_name", None) or "")
                                if card
                                else "",
                                category=(getattr(card, "category_name", None) or "")
                                if card
                                else "",
                                item_kind="ean",
                            )
                        )
        else:
            for it in spec.items:
                if it.is_slot and it.slot_id:
                    sl_spec = slots_by_id[it.slot_id]
                    parsed_items.append(
                        ParsedBasketItem(
                            ean=it.ean,
                            item_kind="slot",
                            slot_id=it.slot_id,
                            target_quantity=float(it.target_quantity or 1.0),
                            base_unit=sl_spec.base_unit,
                            selection_policy=it.selection_policy,
                            name=it.name or sl_spec.label_es,
                            category=_slot_category(sl_spec),
                        )
                    )
                else:
                    parsed_items.append(
                        ParsedBasketItem(
                            ean=it.ean,
                            quantity=it.quantity,
                            numerator=it.numerator,
                            denominator=it.denominator,
                            item_kind="ean",
                        )
                    )

        yaml_text = BasketYamlService.export_hybrid_to_yaml(
            name=clean_name,
            items=parsed_items,
            basket_uuid=resolved_uuid,
            is_public=is_public,
            version=resolved_version,
        )
        # Round-trip schema verification
        BasketYamlService.import_from_yaml(yaml_text)

        return BasketYamlBuildResult(
            version=resolved_version,
            basket_uuid=resolved_uuid,
            name=clean_name,
            items_count=len(parsed_items),
            has_slots=spec.has_slots,
            yaml_content=yaml_text,
            warnings=warnings,
        )

    def save_benchmark_basket(
        self,
        *,
        filename: str,
        name: str,
        items: Sequence[BasketItemInput] | None = None,
        slots: Sequence[BasketSlotInput] | None = None,
        is_public: bool = True,
        basket_uuid: str | None = None,
        overwrite: bool = False,
    ) -> BasketSaveResult:
        """Atomically writes a validated benchmark basket YAML under <workdir>/data/baskets/."""
        clean_name = filename.strip()
        if not _SAFE_BASKET_FILENAME_RE.match(clean_name) or ".." in clean_name:
            raise ValueError(
                f"Invalid basket filename '{filename}'. "
                "Must be a bare filename ending in '.yaml' or '.yml' with only letters, digits, '.', '-', '_'."
            )

        built = self.build_basket_yaml(
            name=name,
            items=items,
            slots=slots,
            is_public=is_public,
            basket_uuid=basket_uuid,
        )

        baskets_dir = self._ctx.baskets_dir
        baskets_dir.mkdir(parents=True, exist_ok=True)
        target = (baskets_dir / clean_name).resolve()
        if target.parent != baskets_dir.resolve():
            raise ValueError(f"Resolved basket path escapes '{baskets_dir}'.")

        existed = target.exists()
        if existed and not overwrite:
            raise ValueError(
                f"Basket file '{target.name}' already exists in '{baskets_dir}'. "
                "Pass overwrite=True to replace it."
            )

        tmp_path = target.with_suffix(f"{target.suffix}.tmp.{uuid.uuid4().hex[:8]}")
        try:
            tmp_path.write_text(built.yaml_content, encoding="utf-8")
            tmp_path.replace(target)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

        workdir_str = str(self._ctx.config.workdir)
        return BasketSaveResult(
            saved_path=str(target),
            filename=target.name,
            basket_key=built.basket_uuid,
            name=built.name,
            version=built.version,
            items_count=built.items_count,
            has_slots=built.has_slots,
            overwritten=existed,
            next_steps=(
                f"Run 'uv run python -m sur_en_precios.tools.run_basket_evolution "
                f"--workdir {workdir_str} --backfill-history --basket {built.basket_uuid}' "
                "to backfill evolution.sqlite across all local historical dates."
            ),
        )

    def analyze_adhoc_basket_history(
        self,
        *,
        items: Sequence[BasketItemInput] | None = None,
        slots: Sequence[BasketSlotInput] | None = None,
        benchmark_basket_key: str | None = None,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
        pricing_mode: Literal["list", "promo"] = "list",
    ) -> AdhocBasketHistoryResult:
        """Evaluates any fixed or hybrid basket across all local DuckDB + public.sqlite dates."""
        has_adhoc = bool(
            (items is not None and len(items) > 0)
            or (slots is not None and len(slots) > 0)
        )
        if int(has_adhoc) + int(bool(benchmark_basket_key)) != 1:
            raise ValueError(
                "Provide either non-empty 'items'/'slots' OR 'benchmark_basket_key'."
            )
        if pricing_mode not in ("list", "promo"):
            raise ValueError(
                f"Invalid pricing_mode '{pricing_mode}'. Expected 'list' or 'promo'."
            )

        since_date = _parse_optional_iso_date(since, "since")
        until_date = _parse_optional_iso_date(until, "until")
        if since_date and until_date and since_date > until_date:
            raise ValueError("'since' date cannot be after 'until' date.")

        resolved_city = self._resolve_city_if_public_available(city)

        if benchmark_basket_key:
            spec = self._load_benchmark_basket_spec(benchmark_basket_key)
            slots_map = self._get_slots_map()
            used_slots = []
            for sl_it in spec.slot_items:
                if sl_it.slot_id not in slots_map:
                    raise LookupError(
                        f"Basket '{spec.key}' references unknown slot_id '{sl_it.slot_id}'."
                    )
                used_slots.append(slots_map[sl_it.slot_id])
        else:
            spec, used_slots = self._build_adhoc_evolution_spec(
                name="Canasta Histórica Ad-Hoc",
                items=items,
                slots=slots,
            )

        reader = self._ctx.get_history_reader()
        if not reader.is_available and not self._ctx.has_public_db:
            raise FileNotFoundError(
                f"Neither DuckDB history ('{reader.duckdb_path}') nor public.sqlite is available."
            )

        if self._ctx.has_public_db:
            with self._ctx.public_session() as pub_session:
                analysis = reader.evaluate_basket_across_history(
                    spec,
                    slots=used_slots,
                    region=self._ctx.config.get_region(),
                    city=resolved_city,
                    since=since_date,
                    until=until_date,
                    pricing_mode=pricing_mode,
                    public_session=pub_session,
                )
        else:
            analysis = reader.evaluate_basket_across_history(
                spec,
                slots=used_slots,
                region=self._ctx.config.get_region(),
                city=resolved_city,
                since=since_date,
                until=until_date,
                pricing_mode=pricing_mode,
                public_session=None,
            )

        city_series: list[AdhocBasketCitySeriesResult] = []
        for city_name, t_rows in sorted(analysis.trend_by_city.items()):
            pts: list[AdhocBasketTrendPointResult] = []
            complete_refs: list[int] = []
            pf_days = 0
            for tr in t_rows:
                rec = tr.record
                is_pf = (tr.price_date, city_name) in analysis.partial_feed_keys
                if is_pf:
                    pf_days += 1
                if rec.is_complete and rec.total_reference_price is not None:
                    complete_refs.append(rec.total_reference_price)
                pts.append(
                    AdhocBasketTrendPointResult(
                        price_date=tr.price_date.isoformat(),
                        city=city_name,
                        requested_items=rec.requested_items_count,
                        matched_items=rec.matched_items_count,
                        is_complete=rec.is_complete,
                        active_stores=rec.active_stores_count,
                        complete_stores=rec.complete_stores_count,
                        total_min_price=rec.total_min_price,
                        total_reference_price=rec.total_reference_price,
                        total_max_price=rec.total_max_price,
                        best_store_label=rec.best_store_label,
                        best_store_total=rec.best_store_total,
                        dispersion_pct=rec.dispersion_pct,
                        change_prev_pct=tr.change_prev_pct,
                        change_base_pct=tr.change_base_pct,
                        partial_feed_day=is_pf,
                    )
                )
            init_ref = complete_refs[0] if complete_refs else None
            last_ref = complete_refs[-1] if complete_refs else None
            cum_pct = (
                round(((last_ref - init_ref) / init_ref) * 100.0, 2)
                if (init_ref and last_ref and init_ref > 0)
                else None
            )
            city_series.append(
                AdhocBasketCitySeriesResult(
                    city=city_name,
                    days_count=len(pts),
                    complete_days_count=len(complete_refs),
                    partial_feed_days_count=pf_days,
                    first_date=pts[0].price_date if pts else None,
                    last_date=pts[-1].price_date if pts else None,
                    initial_reference_total=init_ref,
                    latest_reference_total=last_ref,
                    cumulative_change_pct=cum_pct,
                    points=pts,
                )
            )

        return AdhocBasketHistoryResult(
            basket_key=analysis.basket_key,
            basket_name=analysis.basket_name,
            composition_hash=analysis.composition_hash,
            pricing_mode=analysis.pricing_mode,
            city_filter=resolved_city,
            since=since_date.isoformat() if since_date else None,
            until=until_date.isoformat() if until_date else None,
            dates_count=len(analysis.dates_evaluated),
            earliest_date=(
                analysis.dates_evaluated[0].isoformat()
                if analysis.dates_evaluated
                else None
            ),
            latest_date=(
                analysis.dates_evaluated[-1].isoformat()
                if analysis.dates_evaluated
                else None
            ),
            city_series=city_series,
            store_rankings=[
                StoreRankingItemResult(
                    city=r.city,
                    store_label=r.store_label,
                    days_best=r.days_best,
                    days_evaluated=r.days_evaluated,
                    share_pct=r.share_pct,
                )
                for r in analysis.store_rankings
            ],
            inflation_drivers=[
                InflationDriverItemResult(
                    ean=d.ean,
                    product_name=d.product_name,
                    quantity=d.quantity,
                    numerator=d.numerator,
                    denominator=d.denominator,
                    initial_price=d.initial_price,
                    latest_price=d.latest_price,
                    initial_line_cost=d.initial_line_cost,
                    latest_line_cost=d.latest_line_cost,
                    cost_change=d.cost_change,
                    change_pct=d.change_pct,
                    weight_pct=d.weight_pct,
                    contribution_pct=d.contribution_pct,
                    latest_dispersion_pct=d.latest_dispersion_pct,
                    cheapest_store_code=d.cheapest_store_code,
                )
                for d in analysis.inflation_drivers
            ],
            source_notes=analysis.source_notes,
        )

    def get_article_price_history(
        self,
        *,
        ean: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> ArticlePriceHistoryResult:
        """Returns daily price history for a single product EAN over DuckDB + public.sqlite."""
        clean_ean = ean.strip()
        if not clean_ean:
            raise ValueError("Parameter 'ean' cannot be empty.")

        since_date = _parse_optional_iso_date(since, "since")
        until_date = _parse_optional_iso_date(until, "until")
        if since_date and until_date and since_date > until_date:
            raise ValueError("'since' date cannot be after 'until' date.")

        resolved_city = self._resolve_city_if_public_available(city)
        reader = self._ctx.get_history_reader()

        art_name = f"Producto {clean_ean}"
        art_brand = ""
        art_pkg = ""
        points_raw = []

        if self._ctx.has_public_db:
            with self._ctx.public_session() as pub_session:
                art = pub_session.scalars(
                    select(Article).where(Article.ean == clean_ean)
                ).first()
                if art is not None:
                    art_name = art.name
                    art_brand = art.brand_name or ""
                    art_pkg = art.package or ""
                points_raw = reader.get_article_price_history(
                    clean_ean,
                    city=resolved_city,
                    since=since_date,
                    until=until_date,
                    public_session=pub_session,
                )
        else:
            if not reader.is_available:
                raise FileNotFoundError(
                    f"Neither DuckDB history ('{reader.duckdb_path}') nor public.sqlite is available."
                )
            points_raw = reader.get_article_price_history(
                clean_ean,
                city=resolved_city,
                since=since_date,
                until=until_date,
                public_session=None,
            )

        if not points_raw and art_name == f"Producto {clean_ean}":
            raise LookupError(
                f"No catalog metadata or historical prices found for EAN '{clean_ean}'."
            )

        init_ref = points_raw[0].reference_price if points_raw else None
        last_ref = points_raw[-1].reference_price if points_raw else None
        cum_pct = (
            round(((last_ref - init_ref) / init_ref) * 100.0, 2)
            if (init_ref and last_ref and init_ref > 0)
            else None
        )

        return ArticlePriceHistoryResult(
            ean=clean_ean,
            name=art_name,
            brand=art_brand,
            package=art_pkg,
            city_filter=resolved_city,
            since=since_date.isoformat() if since_date else None,
            until=until_date.isoformat() if until_date else None,
            days_count=len(points_raw),
            first_date=points_raw[0].price_date.isoformat() if points_raw else None,
            last_date=points_raw[-1].price_date.isoformat() if points_raw else None,
            initial_reference_price=init_ref,
            latest_reference_price=last_ref,
            cumulative_change_pct=cum_pct,
            points=[
                ArticleHistoryDayPointResult(
                    price_date=pt.price_date.isoformat(),
                    stores_count=pt.stores_count,
                    chains_count=pt.chains_count,
                    min_price=pt.min_price,
                    reference_price=pt.reference_price,
                    max_price=pt.max_price,
                    cheapest_store=pt.cheapest_store,
                    promo_stores_count=pt.promo_stores_count,
                    min_promo_price=pt.min_promo_price,
                )
                for pt in points_raw
            ],
        )
