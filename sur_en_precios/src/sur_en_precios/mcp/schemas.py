"""Pydantic v2 input and output schemas for Sur en Precios MCP tools and resources."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

__all__ = [
    "AdhocBasketCitySeriesResult",
    "AdhocBasketHistoryResult",
    "AdhocBasketTrendPointResult",
    "ArticleHistoryDayPointResult",
    "ArticleHitResult",
    "ArticlePriceHistoryResult",
    "ArticlePriceStatsResult",
    "ArticleSearchResult",
    "BasketDetailItemResult",
    "BasketDetailResult",
    "BasketItemInput",
    "BasketOptimizationReportResult",
    "BasketSaveResult",
    "BasketSlotInput",
    "BasketSummaryResult",
    "BasketTrendPointResult",
    "BasketTrendResult",
    "BasketValidationCitySummaryResult",
    "BasketValidationItemResult",
    "BasketValidationResult",
    "BasketYamlBuildResult",
    "BasketsListResult",
    "BrandSuggestionResult",
    "BrandSuggestionsResult",
    "CatalogStatusResult",
    "CategoryNodeResult",
    "CityComparisonItemResult",
    "CityComparisonResult",
    "DepartmentResult",
    "DepartmentsResult",
    "EffectiveWindowResult",
    "FacetItemResult",
    "HistoryCoverageStatusResult",
    "InflationDriverItemResult",
    "InflationDriversResult",
    "PartialFeedWarningResult",
    "ProductSlotSummaryResult",
    "ProductSlotsListResult",
    "ReportArticleItem",
    "ReportBasketInfo",
    "ReportBestSingleStore",
    "ReportCompleteStore",
    "ReportParameters",
    "ReportPartialStore",
    "ReportStoreItemPrice",
    "ReportStoreRef",
    "ReportSummary",
    "ReportUnpricedArticle",
    "SearchFacetsResult",
    "SlotMatchItemResult",
    "SlotMatchesPreviewResult",
    "StorePriceDetailResult",
    "StoreRankingItemResult",
    "StoreRankingResult",
    "StoreResult",
    "StoresListResult",
    "TrackedBasketResult",
    "TrackedBasketsListResult",
]


class _DictCompatModel(BaseModel):
    """Pydantic model supporting read-only dict-style lookup for backward compatibility."""

    def __getitem__(self, key: str) -> Any:
        if key not in type(self).model_fields:
            raise KeyError(key)
        return getattr(self, key)

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str) or key not in type(self).model_fields:
            return False
        if key == "item_prices" and getattr(self, "item_prices", None) is None:
            return False
        return True

    def get(self, key: str, default: Any = None) -> Any:
        if key in self:
            return getattr(self, key)
        return default


class CatalogStatusResult(BaseModel):
    """Overview of the active catalog, available filters, and local databases."""

    app_name: str
    region: str
    workdir: str
    public_db_available: bool
    active_slot: str | None = None
    active_catalog_file: str
    user_db_available: bool
    evolution_db_available: bool
    history_db_available: bool = False
    earliest_price_date: str | None = None
    latest_price_date: str | None = None
    history_earliest_date: str | None = None
    history_latest_date: str | None = None
    history_days_count: int = 0
    slots_count: int = 0
    cities: list[str] = Field(default_factory=list)
    chains: list[str] = Field(default_factory=list)
    package_units: list[str] = Field(default_factory=list)


class CategoryNodeResult(BaseModel):
    """Subcategory entry inside a retail department."""

    name: str
    slug: str


class DepartmentResult(BaseModel):
    """Top-level retail department and its subcategories."""

    name: str
    slug: str
    subcategories: list[CategoryNodeResult] = Field(default_factory=list)


class DepartmentsResult(BaseModel):
    """Full hierarchical taxonomy tree available in the catalog."""

    departments: list[DepartmentResult] = Field(default_factory=list)


class StoreResult(BaseModel):
    """Supermarket point of sale metadata."""

    code: str
    chain_name: str
    branch_name: str
    address: str | None = None
    city: str | None = None
    province: str | None = None
    province_code: str | None = None
    store_format: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class StoresListResult(BaseModel):
    """List of matching supermarket points of sale."""

    city_filter: str | None = None
    chain_filter: str | None = None
    total: int
    stores: list[StoreResult] = Field(default_factory=list)


class ArticleHitResult(BaseModel):
    """Single article search match with window-scoped ARS price summary."""

    ean: str
    name: str
    brand: str = ""
    category: str = ""
    package: str = ""
    min_price: int | None = None
    max_price: int | None = None
    reference_price: int | None = None
    stores_count: int = 0
    latest_price_date: str | None = None


class FacetItemResult(BaseModel):
    """Single facet bucket with matching article count."""

    value: str
    label: str
    count: int


class SearchFacetsResult(BaseModel):
    """Disjunctive brand and category facets for refining a search."""

    brands: list[FacetItemResult] = Field(default_factory=list)
    categories: list[FacetItemResult] = Field(default_factory=list)
    available_date_min: str | None = None
    available_date_max: str | None = None


class EffectiveWindowResult(BaseModel):
    """Resolved price/date filter window applied to a catalog search."""

    priced_only: bool = True
    window_days: int | None = None
    date_from: str | None = None
    date_to: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    city: str | None = None
    chains: list[str] = Field(default_factory=list)


class ArticleSearchResult(BaseModel):
    """Paginated article search payload."""

    items: list[ArticleHitResult] = Field(default_factory=list)
    total: int
    page: int
    per_page: int
    total_pages: int
    effective_window: EffectiveWindowResult
    facets: SearchFacetsResult | None = None


class BrandSuggestionResult(BaseModel):
    """Brand autocomplete suggestion with article count."""

    name: str
    count: int


class BrandSuggestionsResult(BaseModel):
    """List of matching brand names for a prefix."""

    prefix: str
    suggestions: list[BrandSuggestionResult] = Field(default_factory=list)


class StorePriceDetailResult(BaseModel):
    """Observed price for a product at a specific store branch."""

    chain_name: str
    branch_name: str
    city: str
    price: int
    unit_price: float | None = None
    unit: str | None = None
    date: str | None = None


class ArticlePriceStatsResult(BaseModel):
    """Full price statistics and store-by-store breakdown for one EAN."""

    ean: str
    name: str
    clean_description: str
    brand_name: str | None = None
    package: str | None = None
    category_name: str | None = None
    date: str | None = None
    city: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    reference_price: int | None = None
    price_dispersion: float | None = None
    cheapest_store: str | None = None
    most_expensive_store: str | None = None
    stores_count: int = 0
    store_prices: list[StorePriceDetailResult] = Field(default_factory=list)


class BasketItemInput(BaseModel):
    """One fixed-EAN item line for ad-hoc basket optimization, validation, or history."""

    ean: str = Field(..., min_length=1, description="Product EAN barcode.")
    quantity: int = Field(default=1, ge=1, description="Integer item quantity (>= 1).")
    numerator: int = Field(
        default=1,
        ge=1,
        description="Fractional weight numerator (default 1; e.g. 1/2 package -> numerator=1, denominator=2).",
    )
    denominator: int = Field(
        default=1,
        ge=1,
        description="Fractional weight denominator (default 1, must be >= 1).",
    )


class BasketSlotInput(BaseModel):
    """One homogeneous Product Slot line (ideal for fresh beef, produce, eggs, or regional staples)."""

    slot_id: str = Field(
        ...,
        min_length=1,
        description="Product Slot identifier from list_product_slots (e.g. 'huevos_frescos', 'carne_picada_vacuna').",
    )
    target_quantity: float = Field(
        default=1.0,
        gt=0.0,
        description="Requested quantity expressed in the slot's base unit (e.g. 1.0 kg, 12.0 u, 1.0 l).",
    )
    selection_policy: Literal[
        "cheapest_unit_price", "median_unit_price", "leader_fallback"
    ] = Field(
        default="cheapest_unit_price",
        description="Rule for selecting a representative offer per store when multiple SKUs match the slot.",
    )


class BasketSummaryResult(BaseModel):
    """Read-only summary of an available public or benchmark basket."""

    source: Literal["benchmark_yaml", "public_user_db"]
    key_or_uuid: str
    name: str
    items_count: int
    has_slots: bool = False
    source_file: str | None = None


class BasketsListResult(BaseModel):
    """Available benchmark YAML baskets and public user baskets."""

    baskets: list[BasketSummaryResult] = Field(default_factory=list)


class BasketDetailItemResult(BaseModel):
    """Enriched line item (fixed EAN or Product Slot) of a public or benchmark basket."""

    ean: str
    name: str
    brand: str = ""
    category: str = ""
    package: str = ""
    quantity: int = 1
    selected: bool = True
    numerator: int = 1
    denominator: int = 1
    item_kind: Literal["ean", "slot"] = "ean"
    slot_id: str | None = None
    target_quantity: float | None = None
    base_unit: str | None = None
    selection_policy: str | None = None


class BasketDetailResult(BaseModel):
    """Detailed item composition of a public or benchmark basket."""

    source: Literal["benchmark_yaml", "public_user_db"]
    key_or_uuid: str
    name: str
    is_public: bool
    has_slots: bool = False
    items: list[BasketDetailItemResult] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Typed Optimization Report Schemas (dict-compatible for Python callers)
# ---------------------------------------------------------------------------


class ReportBasketInfo(_DictCompatModel):
    id: int | None = None
    uuid: str | None = None
    name: str = "Canasta de Compras"
    is_public: bool = False


class ReportParameters(_DictCompatModel):
    city: str
    date: str


class ReportStoreRef(_DictCompatModel):
    store_code: str
    chain_name: str
    branch_name: str
    address: str | None = None
    city: str | None = None


class ReportBestSingleStore(ReportStoreRef):
    total_price: int
    matched_items_count: int
    requested_items_count: int
    is_complete: bool


class ReportSummary(_DictCompatModel):
    total_requested_items: int
    priced_items_count: int
    unpriced_items_count: int
    best_single_store: ReportBestSingleStore | None = None
    multi_store_optimal_total: int
    potential_savings: int
    potential_savings_percent: float


class ReportArticleItem(_DictCompatModel):
    ean: str
    name: str
    brand: str = ""
    category: str = ""
    package: str = ""
    quantity: int = 1
    numerator: int = 1
    denominator: int = 1
    weight: float = 1.0
    cheapest_store: ReportStoreRef | None = None
    min_price: int
    reference_price: int | None = None
    max_price: int | None = None
    price_dispersion_pct: float | None = None
    unit_price: float | None = None
    unit: str | None = None
    weighted_subtotal: int
    item_kind: Literal["ean", "slot"] = "ean"
    slot_id: str | None = None
    resolved_cheapest_ean: str | None = None
    resolved_cheapest_name: str | None = None


class ReportUnpricedArticle(_DictCompatModel):
    ean: str
    name: str
    brand: str = ""
    item_kind: Literal["ean", "slot"] = "ean"
    slot_id: str | None = None


class ReportStoreItemPrice(_DictCompatModel):
    price: int
    unit_price: float | None = None
    unit: str | None = None
    is_lowest: bool = False
    is_highest: bool = False
    is_above_reference: bool = False


class ReportCompleteStore(ReportStoreRef):
    total_price: int
    coverage_percent: float
    matched_items: int
    item_prices: dict[str, ReportStoreItemPrice] | None = None


class ReportPartialStore(ReportStoreRef):
    subtotal_price: int
    coverage_percent: float
    matched_items: int
    total_requested_items: int
    item_prices: dict[str, ReportStoreItemPrice] | None = None


class BasketOptimizationReportResult(BaseModel):
    """Structured multi-store and single-store basket optimization report."""

    report_type: str = "basket_prices_report"
    version: str = "1.0"
    generated_at: str
    basket: ReportBasketInfo
    parameters: ReportParameters
    summary: ReportSummary
    articles: list[ReportArticleItem] = Field(default_factory=list)
    unpriced_articles: list[ReportUnpricedArticle] = Field(default_factory=list)
    complete_stores: list[ReportCompleteStore] = Field(default_factory=list)
    partial_stores: list[ReportPartialStore] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Historical Evolution Schemas (evolution.sqlite & chubut_history.duckdb)
# ---------------------------------------------------------------------------


class TrackedBasketResult(BaseModel):
    """Benchmark basket tracked in evolution.sqlite."""

    basket_key: str
    name: str
    items_count: int
    composition_hash: str
    source_file: str | None = None
    first_date: str | None = None
    last_date: str | None = None
    evaluations_count: int = 0


class TrackedBasketsListResult(BaseModel):
    """All benchmark baskets tracked in the historical evolution store."""

    baskets: list[TrackedBasketResult] = Field(default_factory=list)


class BasketTrendPointResult(BaseModel):
    """Single day observation in a basket's historical inflation trend."""

    price_date: str
    city: str
    region: str
    requested_items: int
    matched_items: int
    is_complete: bool
    active_stores: int
    complete_stores: int
    total_min_price: int | None = None
    total_reference_price: int | None = None
    total_max_price: int | None = None
    best_store_label: str | None = None
    best_store_total: int | None = None
    worst_store_label: str | None = None
    worst_store_total: int | None = None
    dispersion_pct: float | None = None
    store_dispersion_pct: float | None = None
    change_prev_pct: float | None = None
    change_base_pct: float | None = None
    comparable_with_prev: bool = False


class BasketTrendResult(BaseModel):
    """Historical price evolution time series for a tracked basket."""

    basket_key: str
    city: str | None = None
    since: str | None = None
    until: str | None = None
    points: list[BasketTrendPointResult] = Field(default_factory=list)


class CityComparisonItemResult(BaseModel):
    """Single city's basket cost compared against the regional geometric benchmark."""

    rank: int
    city: str
    price_date: str
    is_complete: bool
    matched_items: int
    requested_items: int
    total_min_price: int | None = None
    total_reference_price: int | None = None
    total_max_price: int | None = None
    best_store_label: str | None = None
    best_store_total: int | None = None
    dispersion_pct: float | None = None
    gap_vs_regional_pct: float | None = None


class CityComparisonResult(BaseModel):
    """Cross-city comparison of a tracked basket on a single date."""

    basket_key: str
    target_date: str | None = None
    regional_reference_total: int | None = None
    cities: list[CityComparisonItemResult] = Field(default_factory=list)


class StoreRankingItemResult(BaseModel):
    """Frequency with which a supermarket offered the cheapest complete basket."""

    city: str
    store_label: str
    days_best: int
    days_evaluated: int
    share_pct: float


class StoreRankingResult(BaseModel):
    """Store ranking over time for a tracked basket."""

    basket_key: str
    city: str | None = None
    since: str | None = None
    until: str | None = None
    rankings: list[StoreRankingItemResult] = Field(default_factory=list)


class InflationDriverItemResult(BaseModel):
    """Item-level inflation contribution decomposition between two dates."""

    ean: str
    product_name: str
    quantity: int
    numerator: int
    denominator: int
    initial_price: int | None = None
    latest_price: int | None = None
    initial_line_cost: int | None = None
    latest_line_cost: int | None = None
    cost_change: int | None = None
    change_pct: float | None = None
    weight_pct: float | None = None
    contribution_pct: float | None = None
    latest_dispersion_pct: float | None = None
    cheapest_store_code: str | None = None


class InflationDriversResult(BaseModel):
    """Top items driving basket inflation over a date range."""

    basket_key: str
    city: str | None = None
    since: str | None = None
    until: str | None = None
    total_drivers: int
    drivers: list[InflationDriverItemResult] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# History Coverage, Product Slots, Basket Validation & Authoring Schemas
# ---------------------------------------------------------------------------


class PartialFeedWarningResult(BaseModel):
    """Single day/city/chain partial SEPA feed warning from v_feed_completeness."""

    price_date: str
    city: str
    chain_name: str
    stores_reported: int
    eans_reported: int
    ean_coverage_ratio: float | None = None


class HistoryCoverageStatusResult(BaseModel):
    """Coverage report for the local DuckDB/Parquet archive and raw SEPA dumps."""

    duckdb_available: bool
    duckdb_path: str
    earliest_date: str | None = None
    latest_date: str | None = None
    days_count: int = 0
    clean_rows_count: int = 0
    stores_count: int = 0
    articles_count: int = 0
    pending_local_raw_dates: list[str] = Field(default_factory=list)
    partial_feed_warnings_count: int = 0
    recent_partial_feeds: list[PartialFeedWarningResult] = Field(default_factory=list)
    evolution_db_available: bool = False
    evolution_tracked_baskets: list[str] = Field(default_factory=list)
    public_latest_date: str | None = None


class ProductSlotSummaryResult(BaseModel):
    """Metadata and live catalog availability summary for one Product Slot."""

    slot_id: str
    label: str
    category: str
    slot_group: str
    base_unit: str
    min_amount: float
    max_amount: float
    is_fresh_variable_weight: bool
    has_fixed_anchors: bool
    leader_ean: str | None = None
    matched_articles_count: int = 0
    priced_stores_count: int = 0
    priced_chains_count: int = 0
    min_unit_price: float | None = None
    reference_unit_price: float | None = None


class ProductSlotsListResult(BaseModel):
    """Catalog of configured Product Slots for hybrid basket authoring."""

    city_filter: str | None = None
    slots_file: str
    total: int
    slots: list[ProductSlotSummaryResult] = Field(default_factory=list)


class SlotMatchItemResult(BaseModel):
    """Single live catalog article matching a Product Slot."""

    ean: str
    name: str
    brand: str = ""
    package: str = ""
    pkg_base_amount: float | None = None
    stores_count: int = 0
    chains: list[str] = Field(default_factory=list)
    min_price: int | None = None
    reference_price: int | None = None
    min_unit_price: float | None = None
    base_unit: str


class SlotMatchesPreviewResult(BaseModel):
    """Preview of live catalog products and per-chain coverage matching a Product Slot."""

    slot_id: str
    label: str
    category: str
    base_unit: str
    city_filter: str | None = None
    price_date: str | None = None
    total_matched_articles: int
    priced_stores_count: int
    priced_chains: list[str] = Field(default_factory=list)
    matches: list[SlotMatchItemResult] = Field(default_factory=list)


class BasketValidationItemResult(BaseModel):
    """Coverage and historical continuity audit for one basket line (EAN or slot)."""

    key: str
    item_kind: Literal["ean", "slot"]
    slot_id: str | None = None
    name: str
    brand: str = ""
    package: str = ""
    exists_in_catalog: bool
    is_variable_weight_2xxx: bool = False
    current_stores_count: int = 0
    current_chains_count: int = 0
    current_min_price: int | None = None
    current_reference_price: int | None = None
    history_days_present: int | None = None
    history_total_days: int | None = None
    history_availability_pct: float | None = None
    history_first_date: str | None = None
    history_last_date: str | None = None
    warnings: list[str] = Field(default_factory=list)


class BasketValidationCitySummaryResult(BaseModel):
    """Completeness summary of the candidate basket in one city."""

    city: str
    requested_items: int
    matched_items: int
    missing_items: list[str] = Field(default_factory=list)
    active_stores: int
    complete_stores: int
    complete_chains: list[str] = Field(default_factory=list)
    best_single_store: str | None = None
    best_single_store_total: int | None = None
    total_reference_price: int | None = None


class BasketValidationResult(BaseModel):
    """Full validation report for a fixed-EAN or hybrid EAN+slot candidate basket."""

    is_valid: bool
    requested_items_count: int
    catalog_matched_count: int
    current_priced_count: int
    has_slots: bool
    history_checked: bool
    cities_checked: list[str] = Field(default_factory=list)
    items: list[BasketValidationItemResult] = Field(default_factory=list)
    city_summaries: list[BasketValidationCitySummaryResult] = Field(
        default_factory=list
    )
    warnings: list[str] = Field(default_factory=list)


class BasketYamlBuildResult(BaseModel):
    """Validated YAML string ready for Sur en Precios import or evolution tracking."""

    version: str
    basket_uuid: str
    name: str
    items_count: int
    has_slots: bool
    yaml_content: str
    warnings: list[str] = Field(default_factory=list)


class BasketSaveResult(BaseModel):
    """Result of saving a validated benchmark YAML basket into <workdir>/data/baskets/."""

    saved_path: str
    filename: str
    basket_key: str
    name: str
    version: str
    items_count: int
    has_slots: bool
    overwritten: bool
    next_steps: str


class AdhocBasketTrendPointResult(BaseModel):
    """Single day evaluation point from DuckDB/public historical analysis."""

    price_date: str
    city: str
    requested_items: int
    matched_items: int
    is_complete: bool
    active_stores: int
    complete_stores: int
    total_min_price: int | None = None
    total_reference_price: int | None = None
    total_max_price: int | None = None
    best_store_label: str | None = None
    best_store_total: int | None = None
    dispersion_pct: float | None = None
    change_prev_pct: float | None = None
    change_base_pct: float | None = None
    partial_feed_day: bool = False


class AdhocBasketCitySeriesResult(BaseModel):
    """Per-city summary statistics and daily time series for an ad-hoc historical analysis."""

    city: str
    days_count: int
    complete_days_count: int
    partial_feed_days_count: int
    first_date: str | None = None
    last_date: str | None = None
    initial_reference_total: int | None = None
    latest_reference_total: int | None = None
    cumulative_change_pct: float | None = None
    points: list[AdhocBasketTrendPointResult] = Field(default_factory=list)


class AdhocBasketHistoryResult(BaseModel):
    """Complete longitudinal evaluation of any fixed or hybrid basket over local history."""

    basket_key: str
    basket_name: str
    composition_hash: str
    pricing_mode: Literal["list", "promo"]
    city_filter: str | None = None
    since: str | None = None
    until: str | None = None
    dates_count: int
    earliest_date: str | None = None
    latest_date: str | None = None
    city_series: list[AdhocBasketCitySeriesResult] = Field(default_factory=list)
    store_rankings: list[StoreRankingItemResult] = Field(default_factory=list)
    inflation_drivers: list[InflationDriverItemResult] = Field(default_factory=list)
    source_notes: list[str] = Field(default_factory=list)


class ArticleHistoryDayPointResult(BaseModel):
    """Single day price summary for one article EAN across local history."""

    price_date: str
    stores_count: int
    chains_count: int
    min_price: int
    reference_price: int
    max_price: int
    cheapest_store: str | None = None
    promo_stores_count: int = 0
    min_promo_price: int | None = None


class ArticlePriceHistoryResult(BaseModel):
    """Longitudinal daily price series for a single product EAN."""

    ean: str
    name: str
    brand: str = ""
    package: str = ""
    city_filter: str | None = None
    since: str | None = None
    until: str | None = None
    days_count: int
    first_date: str | None = None
    last_date: str | None = None
    initial_reference_price: int | None = None
    latest_reference_price: int | None = None
    cumulative_change_pct: float | None = None
    points: list[ArticleHistoryDayPointResult] = Field(default_factory=list)
