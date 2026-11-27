"""Transport-agnostic read-only service backing the Sur en Precios MCP server.

All methods delegate to the hexagonal use cases, domain services, and
SQLAlchemy 2.0 repositories without depending on Flask or MCP transport details.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from datetime import date
from typing import Any, cast

from sqlalchemy import func, select

from sur_en_precios.adapters.basket_files import load_baskets_from_directory
from sur_en_precios.adapters.database.repositories import (
    SqlAlchemyCatalogRepository,
    SqlAlchemyPriceRepository,
    SqlAlchemyUserRepository,
)
from sur_en_precios.adapters.database.repositories_evolution import (
    SqlAlchemyEvolutionRepository,
)
from sur_en_precios.domain.cleaner.text_utils import strip_accents
from sur_en_precios.domain.models import (
    ArticleSearchCriteria,
    ArticleSearchHit,
    PriceWindow,
    SearchMode,
    SearchSortOption,
)
from sur_en_precios.domain.models_public import PointOfSale
from sur_en_precios.domain.models_user import Basket, BasketItem
from sur_en_precios.domain.services import BasketPriceReportService
from sur_en_precios.mcp.context import McpDataContext
from sur_en_precios.mcp.schemas import (
    ArticleHitResult,
    ArticlePriceStatsResult,
    ArticleSearchResult,
    BasketDetailItemResult,
    BasketDetailResult,
    BasketItemInput,
    BasketOptimizationReportResult,
    BasketsListResult,
    BasketSummaryResult,
    BasketTrendPointResult,
    BasketTrendResult,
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
    InflationDriverItemResult,
    InflationDriversResult,
    SearchFacetsResult,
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
from sur_en_precios.use_cases.optimize_basket import OptimizeBasketUseCase
from sur_en_precios.use_cases.search_articles import SearchArticlesUseCase

logger = logging.getLogger(__name__)

__all__ = ["SurEnPreciosMcpService"]

_MAX_PER_PAGE = 100
_MAX_BASKET_ITEMS = 200
_VALID_SORT_OPTIONS = frozenset(
    {"relevance", "price_asc", "price_desc", "name_asc", "brand_asc", "stores_desc"}
)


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
) -> str | None:
    """Resolves a city string case- and accent-insensitively against known region cities."""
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


class SurEnPreciosMcpService:
    """Read-only facade exposing Sur en Precios use cases for MCP tools and resources."""

    def __init__(self, context: McpDataContext) -> None:
        self._ctx = context

    @property
    def context(self) -> McpDataContext:
        return self._ctx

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

        return CatalogStatusResult(
            app_name=config.get_app_name(),
            region=config.get_region(),
            workdir=str(config.workdir),
            public_db_available=is_populated,
            active_slot=active_slot,
            active_catalog_file=active_path.name,
            user_db_available=self._ctx.has_user_db,
            evolution_db_available=self._ctx.has_evolution_db,
            earliest_price_date=earliest.isoformat() if earliest else None,
            latest_price_date=latest.isoformat() if latest else None,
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
                cat_repo, self._ctx.config.get_region(), city
            )

            stmt = select(PointOfSale)
            if resolved_city:
                stmt = stmt.where(func.lower(PointOfSale.city) == resolved_city.lower())
            if chain_clean:
                stmt = stmt.where(
                    func.lower(PointOfSale.brand_name) == chain_clean.lower()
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
                cat_repo, self._ctx.config.get_region(), city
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
                cat_repo, self._ctx.config.get_region(), city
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
                cat_repo, self._ctx.config.get_region(), city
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
    # Baskets & optimization
    # ------------------------------------------------------------------

    def list_baskets(self) -> BasketsListResult:
        """Lists benchmark YAML baskets and public baskets from user_data.sqlite."""
        summaries: list[BasketSummaryResult] = []

        # 1. Local YAML benchmark baskets in <workdir>/data/baskets
        baskets_dir = (
            self._ctx.config.workdir / self._ctx.config.settings.evolution.baskets_dir
        )
        if baskets_dir.is_dir():
            for loaded in load_baskets_from_directory(baskets_dir):
                if loaded.ok and loaded.spec is not None:
                    summaries.append(
                        BasketSummaryResult(
                            source="benchmark_yaml",
                            key_or_uuid=loaded.spec.key,
                            name=loaded.spec.name,
                            items_count=len(loaded.spec.items),
                            source_file=loaded.spec.source_file,
                        )
                    )

        # 2. Public baskets only (is_public == True) from user_data.sqlite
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
                            source_file=None,
                        )
                    )

        return BasketsListResult(baskets=summaries)

    def _load_benchmark_basket(self, basket_key: str) -> tuple[str, list[BasketItem]]:
        baskets_dir = (
            self._ctx.config.workdir / self._ctx.config.settings.evolution.baskets_dir
        )
        if not baskets_dir.is_dir():
            raise LookupError(
                f"Benchmark basket '{basket_key}' not found (baskets directory '{baskets_dir}' does not exist)."
            )
        target = basket_key.strip().lower()
        for loaded in load_baskets_from_directory(baskets_dir):
            if (
                loaded.ok
                and loaded.spec is not None
                and loaded.spec.key.lower() == target
            ):
                items = [
                    BasketItem(
                        ean=it.ean,
                        quantity=it.quantity,
                        selected=True,
                        numerator=it.numerator,
                        denominator=it.denominator,
                    )
                    for it in loaded.spec.items
                ]
                return loaded.spec.name, items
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
            source: Any = "public_user_db"
            key_or_uuid = basket.uuid
            name = basket.name
            is_public = bool(basket.is_public)
            raw_items = list(basket.items)
        else:
            assert benchmark_basket_key is not None
            name, raw_items = self._load_benchmark_basket(benchmark_basket_key)
            source = "benchmark_yaml"
            key_or_uuid = benchmark_basket_key.strip()
            is_public = True

        enriched: list[BasketDetailItemResult] = []
        if self._ctx.has_public_db:
            with self._ctx.public_session() as pub_session:
                cat_repo = SqlAlchemyCatalogRepository(pub_session)
                for item in raw_items:
                    card = cat_repo.get_article_by_ean(item.ean)
                    enriched.append(
                        BasketDetailItemResult(
                            ean=item.ean,
                            name=card.name if card else f"Producto {item.ean}",
                            brand=(getattr(card, "brand_name", None) or "")
                            if card
                            else "",
                            category=(getattr(card, "category_name", None) or "")
                            if card
                            else "",
                            package=(getattr(card, "package", None) or "")
                            if card
                            else "",
                            quantity=item.quantity,
                            selected=getattr(item, "selected", True) is not False,
                            numerator=getattr(item, "numerator", 1) or 1,
                            denominator=getattr(item, "denominator", 1) or 1,
                        )
                    )
        else:
            for item in raw_items:
                enriched.append(
                    BasketDetailItemResult(
                        ean=item.ean,
                        name=f"Producto {item.ean}",
                        quantity=item.quantity,
                        selected=getattr(item, "selected", True) is not False,
                        numerator=getattr(item, "numerator", 1) or 1,
                        denominator=getattr(item, "denominator", 1) or 1,
                    )
                )

        return BasketDetailResult(
            source=source,
            key_or_uuid=key_or_uuid,
            name=name,
            is_public=is_public,
            items=enriched,
        )

    def optimize_basket(
        self,
        *,
        city: str,
        items: Sequence[BasketItemInput] | None = None,
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
        price_date: str | None = None,
        include_store_item_matrix: bool = False,
        max_partial_stores: int = 10,
    ) -> BasketOptimizationReportResult:
        """Optimizes a basket across city stores (best single store + multi-store optimum)."""
        if not city or not city.strip():
            raise ValueError("Parameter 'city' is required.")

        sources_provided = (
            int(items is not None and len(items) > 0)
            + int(bool(public_basket_uuid))
            + int(bool(benchmark_basket_key))
        )
        if sources_provided != 1:
            raise ValueError(
                "Provide exactly one basket source: non-empty 'items', "
                "'public_basket_uuid', or 'benchmark_basket_key'."
            )

        basket_entity: Basket | None = None
        requested_items: list[BasketItem] = []

        if items:
            if len(items) > _MAX_BASKET_ITEMS:
                raise ValueError(
                    f"Basket cannot exceed {_MAX_BASKET_ITEMS} items (received {len(items)})."
                )
            requested_items = [
                BasketItem(
                    ean=it.ean.strip(),
                    quantity=it.quantity,
                    selected=True,
                    numerator=it.numerator,
                    denominator=it.denominator,
                )
                for it in items
            ]
        elif public_basket_uuid:
            basket_entity = self._load_public_user_basket(public_basket_uuid)
            requested_items = [
                it
                for it in basket_entity.items
                if getattr(it, "selected", True) is not False
            ]
            if not requested_items:
                raise ValueError(
                    f"Public basket '{public_basket_uuid}' has no selected items."
                )
        else:
            assert benchmark_basket_key is not None
            b_name, requested_items = self._load_benchmark_basket(benchmark_basket_key)
            basket_entity = Basket(
                user_id=0,
                uuid=benchmark_basket_key.strip(),
                name=b_name,
                is_public=True,
                items=requested_items,
            )

        parsed_date = _parse_optional_iso_date(price_date, "price_date")
        clamped_partial = max(0, min(100, max_partial_stores))

        with self._ctx.public_session() as pub_session:
            cat_repo = SqlAlchemyCatalogRepository(pub_session)
            price_repo = SqlAlchemyPriceRepository(pub_session)

            resolved_city = _resolve_canonical_city(
                cat_repo, self._ctx.config.get_region(), city
            )
            assert resolved_city is not None

            target_date = parsed_date or price_repo.get_latest_price_date()
            if target_date is None:
                raise LookupError("No price dates available in the public catalog.")

            use_case = OptimizeBasketUseCase(cat_repo, price_repo)
            result = use_case.execute(resolved_city, target_date, requested_items)

            requested_products: list[dict[str, str]] = []
            for item in requested_items:
                art = cat_repo.get_article_by_ean(item.ean)
                requested_products.append(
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
                    }
                )

            priced_eans = {
                opt.product.ean for opt in (result.item_by_item_optimal or [])
            }
            unpriced_items = [
                prod for prod in requested_products if prod["ean"] not in priced_eans
            ]

            report = BasketPriceReportService.build_report_dict(
                result=result,
                basket=basket_entity,
                unpriced_items=unpriced_items,
            )

            complete_stores: list[dict[str, Any]] = list(report["complete_stores"])
            partial_stores: list[dict[str, Any]] = list(report["partial_stores"])[
                :clamped_partial
            ]

            if not include_store_item_matrix:
                complete_stores = [
                    {k: v for k, v in st.items() if k != "item_prices"}
                    for st in complete_stores
                ]
                partial_stores = [
                    {k: v for k, v in st.items() if k != "item_prices"}
                    for st in partial_stores
                ]

            return BasketOptimizationReportResult(
                report_type=str(report["report_type"]),
                version=str(report["version"]),
                generated_at=str(report["generated_at"]),
                basket=dict(report["basket"]),
                parameters=dict(report["parameters"]),
                summary=dict(report["summary"]),
                articles=list(report["articles"]),
                unpriced_articles=list(report["unpriced_articles"]),
                complete_stores=complete_stores,
                partial_stores=partial_stores,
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

        clean_city = (city or "").strip() or None
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            rows = use_case.get_trend(
                basket_key=clean_key,
                city=clean_city,
                since=since_date,
                until=until_date,
            )
            return BasketTrendResult(
                basket_key=clean_key,
                city=clean_city,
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

        clean_city = (city or "").strip() or None
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            rows = use_case.rank_stores(
                basket_key=clean_key,
                city=clean_city,
                since=since_date,
                until=until_date,
            )
            return StoreRankingResult(
                basket_key=clean_key,
                city=clean_city,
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

        clean_city = (city or "").strip() or None
        clamped_limit = max(1, min(200, limit))
        with self._ctx.evolution_session() as evo_session:
            evo_repo = SqlAlchemyEvolutionRepository(evo_session)
            use_case = AnalyzeBasketEvolutionUseCase(evo_repo)
            all_drivers = use_case.get_inflation_drivers(
                basket_key=clean_key,
                city=clean_city,
                since=since_date,
                until=until_date,
            )
            top_drivers = all_drivers[:clamped_limit]
            return InflationDriversResult(
                basket_key=clean_key,
                city=clean_city,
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
