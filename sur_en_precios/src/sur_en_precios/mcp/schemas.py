"""Pydantic v2 input and output schemas for Sur en Precios MCP tools and resources."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

__all__ = [
    "ArticleHitResult",
    "ArticlePriceStatsResult",
    "ArticleSearchResult",
    "BasketDetailItemResult",
    "BasketDetailResult",
    "BasketItemInput",
    "BasketOptimizationReportResult",
    "BasketSummaryResult",
    "BasketTrendPointResult",
    "BasketTrendResult",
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
    "InflationDriverItemResult",
    "InflationDriversResult",
    "SearchFacetsResult",
    "StorePriceDetailResult",
    "StoreRankingItemResult",
    "StoreRankingResult",
    "StoreResult",
    "StoresListResult",
    "TrackedBasketResult",
    "TrackedBasketsListResult",
]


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
    earliest_price_date: str | None = None
    latest_price_date: str | None = None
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
    """One requested item line for ad-hoc basket price optimization."""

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


class BasketSummaryResult(BaseModel):
    """Read-only summary of an available public or benchmark basket."""

    source: Literal["benchmark_yaml", "public_user_db"]
    key_or_uuid: str
    name: str
    items_count: int
    source_file: str | None = None


class BasketsListResult(BaseModel):
    """Available benchmark YAML baskets and public user baskets."""

    baskets: list[BasketSummaryResult] = Field(default_factory=list)


class BasketDetailItemResult(BaseModel):
    """Enriched line item of a public or benchmark basket."""

    ean: str
    name: str
    brand: str = ""
    category: str = ""
    package: str = ""
    quantity: int = 1
    selected: bool = True
    numerator: int = 1
    denominator: int = 1


class BasketDetailResult(BaseModel):
    """Detailed item composition of a public or benchmark basket."""

    source: Literal["benchmark_yaml", "public_user_db"]
    key_or_uuid: str
    name: str
    is_public: bool
    items: list[BasketDetailItemResult] = Field(default_factory=list)


class BasketOptimizationReportResult(BaseModel):
    """Structured multi-store and single-store basket optimization report."""

    report_type: str = "basket_prices_report"
    version: str = "1.0"
    generated_at: str
    basket: dict[str, Any]
    parameters: dict[str, Any]
    summary: dict[str, Any]
    articles: list[dict[str, Any]] = Field(default_factory=list)
    unpriced_articles: list[dict[str, Any]] = Field(default_factory=list)
    complete_stores: list[dict[str, Any]] = Field(default_factory=list)
    partial_stores: list[dict[str, Any]] = Field(default_factory=list)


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
