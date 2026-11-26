"""Application use case for composable multi-criteria and price-window article search."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import List, Optional, Sequence, Tuple

from sur_en_precios.domain.models import (
    ArticleSearchCriteria,
    ArticleSearchFacets,
    ArticleSearchPage,
    PriceWindow,
)
from sur_en_precios.domain.ports import CatalogRepositoryPort, PriceRepositoryPort

logger = logging.getLogger(__name__)


def _normalize_str_tuple(values: Sequence[str]) -> Tuple[str, ...]:
    """Strips whitespace, drops empties, and deduplicates case-insensitively preserving order."""
    seen: set[str] = set()
    cleaned: List[str] = []
    for raw in values:
        item = (raw or "").strip()
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
    return tuple(cleaned)


def _normalize_city(city: Optional[str]) -> Optional[str]:
    """Normalizes optional city filter; empty or 'all' disables city scoping."""
    if not city:
        return None
    cleaned = city.strip()
    if not cleaned or cleaned.lower() == "all":
        return None
    return cleaned


class SearchArticlesUseCase:
    """Orchestrates multi-criteria article search with resolved price/date windows."""

    def __init__(
        self,
        catalog_repo: CatalogRepositoryPort,
        price_repo: PriceRepositoryPort,
    ) -> None:
        self._catalog_repo = catalog_repo
        self._price_repo = price_repo

    def _resolve_price_window(
        self,
        window: PriceWindow,
        db_max_date: Optional[date],
    ) -> PriceWindow:
        """Validates and resolves relative window_days into concrete inclusive date bounds."""
        if window.window_days is not None and window.window_days < 1:
            raise ValueError("window_days must be at least 1.")
        if window.min_price is not None and window.min_price < 0:
            raise ValueError("min_price must be non-negative.")
        if window.max_price is not None and window.max_price < 0:
            raise ValueError("max_price must be non-negative.")
        if (
            window.min_price is not None
            and window.max_price is not None
            and window.min_price > window.max_price
        ):
            raise ValueError("min_price cannot exceed max_price.")

        eff_from = window.date_from
        eff_to = window.date_to

        if window.window_days is not None and eff_from is None and eff_to is None:
            if db_max_date is not None:
                eff_to = db_max_date
                eff_from = db_max_date - timedelta(days=window.window_days - 1)
        elif window.window_days is not None and eff_to is not None and eff_from is None:
            eff_from = eff_to - timedelta(days=window.window_days - 1)

        if eff_from is not None and eff_to is not None and eff_from > eff_to:
            raise ValueError("date_from cannot be after date_to.")

        return PriceWindow(
            priced_only=window.priced_only,
            window_days=window.window_days,
            date_from=eff_from,
            date_to=eff_to,
            min_price=window.min_price,
            max_price=window.max_price,
            city=_normalize_city(window.city),
            chains=_normalize_str_tuple(window.chains),
        )

    def execute(self, criteria: ArticleSearchCriteria) -> ArticleSearchPage:
        """Executes validated multi-criteria article search and returns paginated hits + facets."""
        db_min_date, db_max_date = self._price_repo.get_price_date_bounds()
        resolved_window = self._resolve_price_window(criteria.price_window, db_max_date)

        dept_clean = (criteria.department_slug or "").strip() or None
        resolved_criteria = ArticleSearchCriteria(
            query=(criteria.query or "").strip(),
            mode="exact" if criteria.mode == "exact" else "fuzzy",
            brands=_normalize_str_tuple(criteria.brands),
            exclude_terms=_normalize_str_tuple(criteria.exclude_terms),
            department_slug=dept_clean,
            category_slugs=_normalize_str_tuple(criteria.category_slugs),
            tags=_normalize_str_tuple(criteria.tags),
            package_units=_normalize_str_tuple(criteria.package_units),
            price_window=resolved_window,
            sort_by=criteria.sort_by,
            page=max(1, criteria.page),
            per_page=max(1, criteria.per_page),
            include_facets=criteria.include_facets,
        )

        result = self._catalog_repo.search_articles_by_criteria(resolved_criteria)

        facets = ArticleSearchFacets(
            brands=result.facets.brands,
            categories=result.facets.categories,
            available_date_min=result.facets.available_date_min or db_min_date,
            available_date_max=result.facets.available_date_max or db_max_date,
        )

        return ArticleSearchPage(
            hits=result.hits,
            total=result.total,
            page=result.page,
            per_page=result.per_page,
            facets=facets,
            effective_date_from=resolved_window.date_from,
            effective_date_to=resolved_window.date_to,
        )

    def suggest_brands(
        self,
        prefix: str = "",
        limit: int = 20,
        price_window: Optional[PriceWindow] = None,
    ) -> List[Tuple[str, int]]:
        """Returns matching brand suggestions scoped to the resolved price window."""
        resolved_window: Optional[PriceWindow] = None
        if price_window is not None:
            _, db_max_date = self._price_repo.get_price_date_bounds()
            resolved_window = self._resolve_price_window(price_window, db_max_date)
        return self._catalog_repo.suggest_brands(
            prefix=(prefix or "").strip(),
            limit=max(1, min(100, limit)),
            price_window=resolved_window,
        )
