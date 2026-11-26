from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Literal, Optional, Tuple

from sur_en_precios.domain.models_public import ArticleCard, Store
from sur_en_precios.domain.models_user import BasketItem

SearchMode = Literal["fuzzy", "exact"]
SearchSortOption = Literal[
    "relevance",
    "price_asc",
    "price_desc",
    "name_asc",
    "brand_asc",
    "stores_desc",
]


@dataclass
class StoreItemPrice:
    ean: str
    price: int
    is_lowest: bool = False
    is_highest: bool = False
    is_above_reference: bool = False
    unit_price: Optional[float] = None
    unit: Optional[str] = None


@dataclass
class StoreBasketTotal:
    store: Store
    total_price: int
    matched_items_count: int
    requested_items_count: int
    is_complete: bool
    item_prices: Dict[str, StoreItemPrice] = field(default_factory=dict)


@dataclass
class ItemBestPrice:
    product: ArticleCard
    cheapest_store: Store
    price: int
    unit_price: Optional[float] = None
    unit: Optional[str] = None
    min_price: Optional[int] = None
    reference_price: Optional[int] = None
    max_price: Optional[int] = None
    price_dispersion: Optional[float] = None
    quantity: int = 1
    numerator: int = 1
    denominator: int = 1


@dataclass
class BasketOptimizationResult:
    city: str
    calculation_date: date
    requested_items: List[BasketItem]
    best_single_store: Optional[StoreBasketTotal]
    item_by_item_optimal: List[ItemBestPrice]
    complete_stores: List[StoreBasketTotal]
    partial_stores: List[StoreBasketTotal]
    reference_prices: Dict[str, int]  # Dict of ean -> reference_price
    multi_store_total_price: int = 0


@dataclass
class StorePriceDetail:
    chain_name: str
    branch_name: str
    city: str
    price: int
    unit_price: Optional[float] = None
    unit: Optional[str] = None
    date: Optional[date] = None


@dataclass
class ArticlePriceStats:
    ean: str
    name: str
    clean_description: str
    brand_name: Optional[str] = None
    package: Optional[str] = None
    category_name: Optional[str] = None
    date: Optional[date] = None
    city: Optional[str] = None
    min_price: Optional[int] = None
    max_price: Optional[int] = None
    reference_price: Optional[int] = None
    price_dispersion: Optional[float] = None
    cheapest_store: Optional[str] = None
    most_expensive_store: Optional[str] = None
    stores_count: int = 0
    store_prices: List[StorePriceDetail] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PriceWindow:
    """Filter criteria scoping article search to observed prices within a window."""

    priced_only: bool = True
    window_days: Optional[int] = None
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    min_price: Optional[int] = None
    max_price: Optional[int] = None
    city: Optional[str] = None
    chains: Tuple[str, ...] = ()

    @property
    def has_price_constraints(self) -> bool:
        return (
            self.window_days is not None
            or self.date_from is not None
            or self.date_to is not None
            or self.min_price is not None
            or self.max_price is not None
            or bool(self.city)
            or bool(self.chains)
        )

    @property
    def requires_price_match(self) -> bool:
        return self.priced_only or self.has_price_constraints


@dataclass(frozen=True, slots=True)
class ArticleSearchCriteria:
    """Composable multi-criteria specification for catalog article search."""

    query: str = ""
    mode: SearchMode = "fuzzy"
    brands: Tuple[str, ...] = ()
    exclude_terms: Tuple[str, ...] = ()
    department_slug: Optional[str] = None
    category_slugs: Tuple[str, ...] = ()
    tags: Tuple[str, ...] = ()
    package_units: Tuple[str, ...] = ()
    price_window: PriceWindow = field(default_factory=PriceWindow)
    sort_by: SearchSortOption = "relevance"
    page: int = 1
    per_page: int = 20
    include_facets: bool = False

    @property
    def has_active_filters(self) -> bool:
        """Returns True if any search term or structured filter is specified."""
        return bool(
            self.query.strip()
            or self.brands
            or self.exclude_terms
            or self.department_slug
            or self.category_slugs
            or self.tags
            or self.package_units
            or self.price_window.window_days is not None
            or self.price_window.date_from is not None
            or self.price_window.date_to is not None
            or self.price_window.min_price is not None
            or self.price_window.max_price is not None
            or self.price_window.chains
        )


@dataclass(frozen=True, slots=True)
class ArticlePriceSummary:
    """Window-scoped observed price summary for a single article."""

    min_price: Optional[int] = None
    max_price: Optional[int] = None
    reference_price: Optional[int] = None
    stores_count: int = 0
    latest_date: Optional[date] = None


@dataclass(frozen=True, slots=True)
class ArticleSearchHit:
    """Single article result enriched with its price summary in the active window."""

    article: ArticleCard
    price_summary: Optional[ArticlePriceSummary] = None
    score: float = 0.0


@dataclass(frozen=True, slots=True)
class SearchFacetValue:
    """Single facet bucket (e.g., brand or category) with matching article count."""

    value: str
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class ArticleSearchFacets:
    """Disjunctive facets and available price date bounds for refining a search."""

    brands: Tuple[SearchFacetValue, ...] = ()
    categories: Tuple[SearchFacetValue, ...] = ()
    available_date_min: Optional[date] = None
    available_date_max: Optional[date] = None


@dataclass(frozen=True, slots=True)
class ArticleSearchPage:
    """Paginated search result with hits, total count, facets, and resolved date window."""

    hits: Tuple[ArticleSearchHit, ...] = ()
    total: int = 0
    page: int = 1
    per_page: int = 20
    facets: ArticleSearchFacets = field(default_factory=ArticleSearchFacets)
    effective_date_from: Optional[date] = None
    effective_date_to: Optional[date] = None

    @property
    def articles(self) -> List[ArticleCard]:
        return [hit.article for hit in self.hits]
