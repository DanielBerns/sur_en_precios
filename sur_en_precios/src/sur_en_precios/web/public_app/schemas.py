import datetime as dt
import math
import re
from typing import Any, Dict, Generator, Iterable, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field, field_validator

from sur_en_precios.domain.models import (
    ArticleSearchCriteria,
    PriceWindow,
    SearchSortOption,
)


class Pagination:
    """Helper class for paginating collections in Flask/Jinja templates."""

    def __init__(
        self,
        page: int,
        per_page: int,
        total_items: int,
        items: Optional[List[Any]] = None,
    ):
        self.per_page = max(1, per_page)
        self.total_items = max(0, total_items)
        self.total_pages = max(1, math.ceil(self.total_items / self.per_page))
        self.page = min(max(1, page), self.total_pages) if self.total_items > 0 else 1
        self.items = items if items is not None else []

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.total_pages

    @property
    def prev_num(self) -> int:
        return self.page - 1

    @property
    def next_num(self) -> int:
        return self.page + 1

    @property
    def start_item(self) -> int:
        if self.total_items == 0:
            return 0
        return (self.page - 1) * self.per_page + 1

    @property
    def end_item(self) -> int:
        return min(self.page * self.per_page, self.total_items)

    def iter_pages(
        self,
        left_edge: int = 2,
        left_current: int = 2,
        right_current: int = 2,
        right_edge: int = 2,
    ) -> Generator[Optional[int], None, None]:
        """Yields page numbers for pagination controls, inserting None for gaps."""
        last = 0
        for num in range(1, self.total_pages + 1):
            if (
                num <= left_edge
                or (
                    num >= self.page - left_current and num <= self.page + right_current
                )
                or num > self.total_pages - right_edge
            ):
                if last and num - last > 1:
                    yield None
                yield num
                last = num


def _normalize_city_value(value: Any) -> Optional[str]:
    """Normalizes optional city query parameter; empty or 'all' means all cities."""
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    return cleaned


_VALID_SORT_OPTIONS = frozenset(
    {"relevance", "price_asc", "price_desc", "name_asc", "brand_asc", "stores_desc"}
)


def _extract_multi_values(
    args: Any,
    keys: Sequence[str],
    *,
    split_commas: bool = True,
) -> List[str]:
    """Extracts and deduplicates multi-value query parameters from MultiDict or dict."""
    raw_items: List[str] = []
    has_getlist = hasattr(args, "getlist")
    for key in keys:
        if has_getlist:
            vals = args.getlist(key)
        else:
            val = args.get(key)
            if val is None:
                vals = []
            elif isinstance(val, (list, tuple)):
                vals = list(val)
            else:
                vals = [val]
        for v in vals:
            if v is None:
                continue
            s = str(v)
            if split_commas:
                raw_items.extend(s.split(","))
            else:
                raw_items.append(s)

    seen: set[str] = set()
    cleaned: List[str] = []
    for item in raw_items:
        stripped = item.strip()
        if not stripped:
            continue
        k = stripped.lower()
        if k in seen:
            continue
        seen.add(k)
        cleaned.append(stripped)
    return cleaned


def _parse_optional_price_int(raw: Any) -> Optional[int]:
    """Parses optional integer ARS price input (supports plain digits or '3.000' / '$3.000')."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("-"):
        return None
    cleaned = text.replace("$", "").replace("ARS", "").replace("ars", "").strip()
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", cleaned):
        cleaned = cleaned.replace(".", "")
    if not cleaned.isdigit():
        return None
    val = int(cleaned)
    return val if val >= 0 else None


def _parse_optional_iso_date(raw: Any) -> Optional[dt.date]:
    """Parses an optional ISO YYYY-MM-DD date string safely."""
    if raw is None:
        return None
    if isinstance(raw, dt.date) and not isinstance(raw, dt.datetime):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _parse_optional_bool(raw: Any) -> Optional[bool]:
    """Parses an optional boolean query parameter string."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return None


class ArticleSearchQuery(BaseModel):
    """Query parameters for composable multi-criteria and price-window article search."""

    q: str = ""
    mode: Literal["fuzzy", "exact"] = "fuzzy"
    city: Optional[str] = None
    brands: List[str] = Field(default_factory=list)
    exclude: List[str] = Field(default_factory=list)
    department: Optional[str] = None
    categories: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    package_units: List[str] = Field(default_factory=list)
    chains: List[str] = Field(default_factory=list)
    priced_only: bool = True
    window_days: Optional[int] = Field(default=None, ge=1, le=365)
    date_from: Optional[dt.date] = None
    date_to: Optional[dt.date] = None
    min_price: Optional[int] = Field(default=None, ge=0)
    max_price: Optional[int] = Field(default=None, ge=0)
    sort: SearchSortOption = "relevance"
    limit: Optional[int] = Field(default=None, ge=1)
    page: int = Field(default=1, ge=1)
    per_page: int = Field(default=20, ge=1, le=500)
    include_facets: bool = False

    @field_validator("city", mode="before")
    @classmethod
    def clean_city(cls, v: Any) -> Optional[str]:
        return _normalize_city_value(v)

    @field_validator("department", mode="before")
    @classmethod
    def clean_department(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        cleaned = str(v).strip()
        return cleaned or None

    @classmethod
    def from_request_args(cls, args: Any) -> "ArticleSearchQuery":
        """Parses and safely clamps search parameters from Flask request.args or a mapping."""
        q_raw = str(args.get("q", "") or "").strip()
        mode_raw = str(args.get("mode", "fuzzy") or "fuzzy").strip().lower()
        mode: Literal["fuzzy", "exact"] = "exact" if mode_raw == "exact" else "fuzzy"

        raw_city = args.get("city")
        raw_department = args.get("department")

        brands = _extract_multi_values(args, ("brand", "brands"))
        exclude = _extract_multi_values(args, ("exclude", "exclude_terms"))
        categories = _extract_multi_values(args, ("category", "categories"))
        tags = _extract_multi_values(args, ("tag", "tags"))
        package_units = _extract_multi_values(args, ("package_unit", "package_units"))
        chains = _extract_multi_values(args, ("chain", "chains"))

        # priced_only defaults to True; include_unpriced=1 or priced_only=0 opts out
        priced_only = True
        inc_unpriced = _parse_optional_bool(args.get("include_unpriced"))
        if inc_unpriced is True:
            priced_only = False
        explicit_priced = _parse_optional_bool(args.get("priced_only"))
        if explicit_priced is not None:
            priced_only = explicit_priced

        raw_window_days = args.get("window_days")
        window_days: Optional[int] = None
        if raw_window_days is not None and str(raw_window_days).strip():
            try:
                wd_int = int(str(raw_window_days).strip())
                if wd_int >= 1:
                    window_days = min(365, wd_int)
            except (ValueError, TypeError):
                window_days = None

        date_from = _parse_optional_iso_date(args.get("date_from"))
        date_to = _parse_optional_iso_date(args.get("date_to"))
        min_price = _parse_optional_price_int(args.get("min_price"))
        max_price = _parse_optional_price_int(args.get("max_price"))

        sort_raw = str(args.get("sort", "relevance") or "relevance").strip().lower()
        sort_val: SearchSortOption = (
            sort_raw if sort_raw in _VALID_SORT_OPTIONS else "relevance"  # type: ignore[assignment]
        )

        raw_page = args.get("page", 1)
        try:
            page = max(1, int(raw_page))
        except (ValueError, TypeError):
            page = 1

        raw_per_page = args.get("per_page", 20)
        try:
            per_page = max(1, min(500, int(raw_per_page)))
        except (ValueError, TypeError):
            per_page = 20

        raw_limit = args.get("limit")
        limit: Optional[int] = None
        if raw_limit is not None and str(raw_limit).strip():
            try:
                lim_int = int(str(raw_limit).strip())
                if lim_int >= 1:
                    limit = lim_int
            except (ValueError, TypeError):
                limit = None

        include_facets = _parse_optional_bool(args.get("include_facets")) is True

        return cls(
            q=q_raw,
            mode=mode,
            city=raw_city,
            brands=brands,
            exclude=exclude,
            department=raw_department,
            categories=categories,
            tags=tags,
            package_units=package_units,
            chains=chains,
            priced_only=priced_only,
            window_days=window_days,
            date_from=date_from,
            date_to=date_to,
            min_price=min_price,
            max_price=max_price,
            sort=sort_val,
            limit=limit,
            page=page,
            per_page=per_page,
            include_facets=include_facets,
        )

    @property
    def has_active_filters(self) -> bool:
        """True when any search text or structured criterion is active."""
        return bool(
            self.q.strip()
            or self.brands
            or self.exclude
            or self.department
            or self.categories
            or self.tags
            or self.package_units
            or self.chains
            or self.window_days is not None
            or self.date_from is not None
            or self.date_to is not None
            or self.min_price is not None
            or self.max_price is not None
        )

    @property
    def has_advanced_filters(self) -> bool:
        """True when any filter inside the collapsible advanced-filters panel is active."""
        return bool(
            self.brands
            or self.exclude
            or self.department
            or self.categories
            or self.tags
            or self.package_units
            or self.chains
            or self.date_from is not None
            or self.date_to is not None
            or self.min_price is not None
            or self.max_price is not None
            or self.sort != "relevance"
            or not self.priced_only
        )

    def to_criteria(
        self,
        *,
        city_override: Optional[str] = None,
        include_facets: Optional[bool] = None,
        per_page_override: Optional[int] = None,
        page_override: Optional[int] = None,
    ) -> ArticleSearchCriteria:
        """Converts validated HTTP query schema into a pure domain ArticleSearchCriteria."""
        resolved_city = city_override if city_override is not None else self.city
        return ArticleSearchCriteria(
            query=self.q,
            mode=self.mode,
            brands=tuple(self.brands),
            exclude_terms=tuple(self.exclude),
            department_slug=self.department,
            category_slugs=tuple(self.categories),
            tags=tuple(self.tags),
            package_units=tuple(self.package_units),
            price_window=PriceWindow(
                priced_only=self.priced_only,
                window_days=self.window_days,
                date_from=self.date_from,
                date_to=self.date_to,
                min_price=self.min_price,
                max_price=self.max_price,
                city=_normalize_city_value(resolved_city),
                chains=tuple(self.chains),
            ),
            sort_by=self.sort,
            page=page_override if page_override is not None else self.page,
            per_page=(
                per_page_override if per_page_override is not None else self.per_page
            ),
            include_facets=(
                include_facets if include_facets is not None else self.include_facets
            ),
        )

    def to_url_kwargs(
        self,
        *,
        city_override: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
        add_brand: Optional[str] = None,
        remove_brand: Optional[str] = None,
        remove_exclude: Optional[str] = None,
        toggle_category: Optional[str] = None,
        remove_category: Optional[str] = None,
        remove_chain: Optional[str] = None,
        remove_unit: Optional[str] = None,
        clear_fields: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """Builds keyword arguments for Flask url_for(), preserving multi-value criteria."""
        cleared = set(clear_fields or ())

        q_val = "" if "q" in cleared else self.q
        city_val = (
            ""
            if "city" in cleared
            else (city_override if city_override is not None else (self.city or ""))
        )
        dept_val = "" if "department" in cleared else (self.department or "")
        priced_only_val = True if "priced_only" in cleared else self.priced_only
        window_days_val = None if "window_days" in cleared else self.window_days
        date_from_val = None if "date_from" in cleared else self.date_from
        date_to_val = None if "date_to" in cleared else self.date_to
        min_price_val = None if "min_price" in cleared else self.min_price
        max_price_val = None if "max_price" in cleared else self.max_price
        sort_val = "relevance" if "sort" in cleared else self.sort

        brands = [] if "brands" in cleared else list(self.brands)
        if add_brand:
            low = add_brand.strip().lower()
            if low and all(b.lower() != low for b in brands):
                brands.append(add_brand.strip())
        if remove_brand:
            low = remove_brand.strip().lower()
            brands = [b for b in brands if b.lower() != low]

        exclude = [] if "exclude" in cleared else list(self.exclude)
        if remove_exclude:
            low = remove_exclude.strip().lower()
            exclude = [e for e in exclude if e.lower() != low]

        categories = [] if "categories" in cleared else list(self.categories)
        if toggle_category:
            low = toggle_category.strip().lower()
            if any(c.lower() == low for c in categories):
                categories = [c for c in categories if c.lower() != low]
            else:
                categories.append(toggle_category.strip())
        if remove_category:
            low = remove_category.strip().lower()
            categories = [c for c in categories if c.lower() != low]

        chains = [] if "chains" in cleared else list(self.chains)
        if remove_chain:
            low = remove_chain.strip().lower()
            chains = [c for c in chains if c.lower() != low]

        units = [] if "package_units" in cleared else list(self.package_units)
        if remove_unit:
            low = remove_unit.strip().lower()
            units = [u for u in units if u.lower() != low]

        params: Dict[str, Any] = {}
        if q_val:
            params["q"] = q_val
        if self.mode != "fuzzy":
            params["mode"] = self.mode
        if city_val:
            params["city"] = city_val
        if brands:
            params["brand"] = brands
        if exclude:
            params["exclude"] = ",".join(exclude)
        if dept_val:
            params["department"] = dept_val
        if categories:
            params["category"] = categories
        if self.tags and "tags" not in cleared:
            params["tag"] = list(self.tags)
        if units:
            params["package_unit"] = units
        if chains:
            params["chain"] = chains
        if not priced_only_val:
            params["include_unpriced"] = "1"
        if window_days_val is not None:
            params["window_days"] = window_days_val
        if date_from_val is not None:
            params["date_from"] = date_from_val.isoformat()
        if date_to_val is not None:
            params["date_to"] = date_to_val.isoformat()
        if min_price_val is not None:
            params["min_price"] = min_price_val
        if max_price_val is not None:
            params["max_price"] = max_price_val
        if sort_val != "relevance":
            params["sort"] = sort_val

        eff_per_page = per_page if per_page is not None else self.per_page
        if eff_per_page != 20:
            params["per_page"] = eff_per_page
        if page is not None:
            params["page"] = max(1, page)

        return params


class CategoryArticlesQuery(BaseModel):
    """Query parameters for category article listing."""

    limit: int = Field(default=150, ge=1, le=500)


class ArticlePriceStatsQuery(BaseModel):
    """Query parameters for article price statistics."""

    city: Optional[str] = None
    date: Optional[dt.date] = None

    @classmethod
    def from_request(
        cls, city: Optional[str], date_str: Optional[str]
    ) -> "ArticlePriceStatsQuery":
        target_date: Optional[dt.date] = None
        if date_str and date_str.strip():
            try:
                target_date = dt.date.fromisoformat(date_str.strip())
            except ValueError:
                target_date = None
        return cls(city=_normalize_city_value(city), date=target_date)


class ArticleSearchResultSchema(BaseModel):
    """JSON response schema for an article in search or category list."""

    ean: str
    name: str
    brand: str = ""
    category: str = ""
    package: str = ""
    min_price: Optional[int] = None
    max_price: Optional[int] = None
    reference_price: Optional[int] = None
    stores_count: int = 0
    latest_price_date: Optional[str] = None


class SearchFacetItemSchema(BaseModel):
    """Single facet entry returned in paginated search metadata."""

    value: str
    label: str
    count: int


class ArticleSearchFacetsSchema(BaseModel):
    """Facet summary returned alongside paginated search results."""

    brands: List[SearchFacetItemSchema] = Field(default_factory=list)
    categories: List[SearchFacetItemSchema] = Field(default_factory=list)
    available_date_min: Optional[str] = None
    available_date_max: Optional[str] = None


class EffectiveWindowSchema(BaseModel):
    """Resolved price and date window applied to a search execution."""

    priced_only: bool = True
    window_days: Optional[int] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    min_price: Optional[int] = None
    max_price: Optional[int] = None


class BrandSuggestionSchema(BaseModel):
    """Autocomplete suggestion entry for brand filtering."""

    name: str
    count: int


class ArticleSearchPaginatedSchema(BaseModel):
    """JSON response schema for paginated article search results."""

    items: List[ArticleSearchResultSchema]
    total: int
    page: int
    per_page: int
    total_pages: int
    effective_window: Optional[EffectiveWindowSchema] = None
    facets: Optional[ArticleSearchFacetsSchema] = None


class StorePriceItemSchema(BaseModel):
    """JSON response schema for a price offered by a specific store."""

    chain_name: str
    branch_name: Optional[str] = None
    city: Optional[str] = None
    price: int
    unit_price: Optional[float] = None
    unit: Optional[str] = None
    date: Optional[str] = None


class ArticlePriceStatsResponseSchema(BaseModel):
    """JSON response schema for article price statistics."""

    ean: str
    name: Optional[str] = None
    clean_description: Optional[str] = None
    brand_name: Optional[str] = None
    package: Optional[str] = None
    category_name: Optional[str] = None
    date: Optional[str] = None
    city: Optional[str] = None
    min_price: Optional[int] = None
    max_price: Optional[int] = None
    reference_price: Optional[int] = None
    price_dispersion: Optional[float] = None
    cheapest_store: Optional[str] = None
    most_expensive_store: Optional[str] = None
    stores_count: int = 0
    store_prices: List[StorePriceItemSchema] = []


class BasketCreateForm(BaseModel):
    """Form schema for creating a new basket from POST /baskets/create."""

    name: str = "Canasta de Compras"
    eans: str = ""

    @field_validator("name", mode="before")
    @classmethod
    def clean_name(cls, v: Any) -> str:
        s = str(v).strip() if v is not None else ""
        return s or "Canasta de Compras"

    @property
    def ean_list(self) -> List[str]:
        return [e.strip() for e in self.eans.split(",") if e.strip()]


class BasketItemUpdateSchema(BaseModel):
    """Schema representing one item's parameters within an edited basket."""

    ean: str
    quantity: int = Field(default=1, ge=1)
    selected: bool = True
    numerator: int = Field(default=1, ge=1)
    denominator: int = Field(default=1, ge=1)


class BasketSaveForm(BaseModel):
    """Form schema for saving updates to a basket."""

    action: str = "save"
    name: str = ""
    is_public: bool = False
    eans: str = ""
    items: List[BasketItemUpdateSchema] = []

    @classmethod
    def from_form(
        cls, form_data: Dict[str, Any], default_name: str = "Canasta de Compras"
    ) -> "BasketSaveForm":
        action = form_data.get("action", "save")
        raw_name = form_data.get("name", "")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        name = name or default_name
        is_public = form_data.get("is_public") == "1"
        eans_raw = form_data.get("eans", "")
        ean_list = [e.strip() for e in eans_raw.split(",") if e.strip()]

        items: List[BasketItemUpdateSchema] = []
        for ean in ean_list:
            qty_raw = form_data.get(f"item_quantity_{ean}", "1")
            sel_raw = form_data.get(f"item_selected_{ean}")
            num_raw = form_data.get(f"item_numerator_{ean}", "1")
            den_raw = form_data.get(f"item_denominator_{ean}", "1")

            try:
                qty = max(1, int(qty_raw))
            except (ValueError, TypeError):
                qty = 1

            try:
                num = max(1, int(num_raw))
            except (ValueError, TypeError):
                num = 1

            try:
                den = int(den_raw)
                if den <= 0:
                    den = 1
            except (ValueError, TypeError):
                den = 1

            selected = sel_raw == "1"
            items.append(
                BasketItemUpdateSchema(
                    ean=ean,
                    quantity=qty,
                    selected=selected,
                    numerator=num,
                    denominator=den,
                )
            )

        return cls(
            action=action,
            name=name,
            is_public=is_public,
            eans=eans_raw,
            items=items,
        )


class OptimizeQuerySchema(BaseModel):
    """Query schema for basket price optimization calculation."""

    city: Optional[str] = None
    date: Optional[str] = None
    eans: str = ""
    list_id: Optional[str] = None
    public_uuid: Optional[str] = None

    @property
    def ean_list(self) -> List[str]:
        if not self.eans.strip():
            return []
        return [e.strip() for e in re.split(r"[\s,]+", self.eans) if e.strip()]
