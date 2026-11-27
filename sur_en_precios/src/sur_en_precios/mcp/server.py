"""Local stdio Model Context Protocol (MCP) server for Sur en Precios.

Run via:
    uv run sur-en-precios-mcp --workdir ~/Info/sur_en_precios
    uv run python -m sur_en_precios.mcp.server --workdir ~/Info/sur_en_precios
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Literal, Sequence

from sur_en_precios import __version__
from sur_en_precios.adapters.logging import setup_application_logging
from sur_en_precios.config import Config, read_config
from sur_en_precios.mcp.context import McpDataContext
from sur_en_precios.mcp.schemas import (
    ArticlePriceStatsResult,
    ArticleSearchResult,
    BasketDetailResult,
    BasketItemInput,
    BasketOptimizationReportResult,
    BasketsListResult,
    BasketTrendResult,
    BrandSuggestionsResult,
    CatalogStatusResult,
    CityComparisonResult,
    DepartmentsResult,
    InflationDriversResult,
    StoreRankingResult,
    StoresListResult,
    TrackedBasketsListResult,
)
from sur_en_precios.mcp.service import SurEnPreciosMcpService

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations
except ImportError as exc:  # pragma: no cover - guarded optional extra
    raise ImportError(
        "The 'mcp' extra is required to run the Sur en Precios MCP server. "
        "Install it with: uv sync --extra mcp"
    ) from exc

logger = logging.getLogger(__name__)

__all__ = ["create_mcp_server", "main"]

_SERVER_INSTRUCTIONS = (
    "Sur en Precios provides Argentine regional supermarket price data sourced from "
    "official SEPA (Precios Claros) datasets. All prices are integer Pesos Argentinos (ARS). "
    "Start with get_catalog_status to discover available cities, chains, date bounds, and "
    "whether historical basket evolution (evolution.sqlite) is available. Use search_articles "
    "to find product EAN barcodes, get_article_price_stats for store-by-store comparisons, "
    "and optimize_basket to find the cheapest single store or multi-store split."
)

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


def create_mcp_server(
    *,
    workdir: Path | None = None,
    config: Config | None = None,
    service: SurEnPreciosMcpService | None = None,
) -> MCPServer:
    """Builds and configures the Sur en Precios MCPServer with read-only tools, resources, and prompts."""
    if service is None:
        if config is not None:
            ctx = McpDataContext(config)
        else:
            ctx = McpDataContext.from_workdir(workdir)
        service = SurEnPreciosMcpService(ctx)

    mcp = MCPServer(
        name="sur-en-precios",
        title="Sur en Precios",
        description=(
            "Regional Argentine supermarket price catalog, multi-store basket "
            "optimizer, and historical inflation analytics."
        ),
        instructions=_SERVER_INSTRUCTIONS,
        version=__version__,
    )

    # ------------------------------------------------------------------
    # Tools: Catalog & price discovery
    # ------------------------------------------------------------------

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_catalog_status() -> CatalogStatusResult:
        """Return active region, price date bounds, available cities, supermarket chains, package units, and DB availability."""
        return service.get_catalog_status()

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_departments() -> DepartmentsResult:
        """Return the hierarchical Department -> Subcategory taxonomy tree (names and slugs) for filtering searches."""
        return service.list_departments()

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_stores(
        city: str | None = None,
        chain: str | None = None,
    ) -> StoresListResult:
        """List supermarket points of sale in the regional catalog, optionally filtered by city and/or supermarket chain."""
        return service.list_stores(city=city, chain=chain)

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def search_articles(
        query: str = "",
        mode: Literal["fuzzy", "exact"] = "fuzzy",
        city: str | None = None,
        brands: list[str] | None = None,
        exclude_terms: list[str] | None = None,
        department_slug: str | None = None,
        category_slugs: list[str] | None = None,
        tags: list[str] | None = None,
        package_units: list[str] | None = None,
        chains: list[str] | None = None,
        priced_only: bool = True,
        window_days: int | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        sort_by: Literal[
            "relevance",
            "price_asc",
            "price_desc",
            "name_asc",
            "brand_asc",
            "stores_desc",
        ] = "relevance",
        page: int = 1,
        per_page: int = 20,
        include_facets: bool = False,
    ) -> ArticleSearchResult:
        """Search supermarket products with multi-criteria filters and ARS price summaries (min, reference, max).

        Dates must be ISO YYYY-MM-DD strings. Prices are integer Pesos Argentinos (ARS).
        """
        return service.search_articles(
            query=query,
            mode=mode,
            city=city,
            brands=brands or (),
            exclude_terms=exclude_terms or (),
            department_slug=department_slug,
            category_slugs=category_slugs or (),
            tags=tags or (),
            package_units=package_units or (),
            chains=chains or (),
            priced_only=priced_only,
            window_days=window_days,
            date_from=date_from,
            date_to=date_to,
            min_price=min_price,
            max_price=max_price,
            sort_by=sort_by,
            page=page,
            per_page=per_page,
            include_facets=include_facets,
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def suggest_brands(
        prefix: str = "",
        limit: int = 20,
        city: str | None = None,
        window_days: int | None = None,
    ) -> BrandSuggestionsResult:
        """Autocomplete product brand names with article counts, optionally scoped to a city or recent day window."""
        return service.suggest_brands(
            prefix=prefix,
            limit=limit,
            city=city,
            window_days=window_days,
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_article_price_stats(
        ean: str,
        city: str | None = None,
        price_date: str | None = None,
    ) -> ArticlePriceStatsResult:
        """Return min, max, geometric-mean reference price, dispersion, and per-store prices for a product EAN."""
        return service.get_article_price_stats(
            ean=ean,
            city=city,
            price_date=price_date,
        )

    # ------------------------------------------------------------------
    # Tools: Baskets & multi-store optimization
    # ------------------------------------------------------------------

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_baskets() -> BasketsListResult:
        """List available read-only benchmark YAML baskets and public user baskets."""
        return service.list_baskets()

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_basket_details(
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
    ) -> BasketDetailResult:
        """Inspect enriched item lines of either a public basket (by UUID) or a local benchmark YAML basket (by key)."""
        return service.get_basket_details(
            public_basket_uuid=public_basket_uuid,
            benchmark_basket_key=benchmark_basket_key,
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def optimize_basket(
        city: str,
        items: list[BasketItemInput] | None = None,
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
        price_date: str | None = None,
        include_store_item_matrix: bool = False,
        max_partial_stores: int = 10,
    ) -> BasketOptimizationReportResult:
        """Compute best single store, multi-store item-by-item optimum, and potential ARS savings for a shopping basket.

        Provide exactly one basket source: ad-hoc 'items', 'public_basket_uuid', or 'benchmark_basket_key'.
        Defaults to the latest price date available in the catalog when 'price_date' is omitted.
        """
        return service.optimize_basket(
            city=city,
            items=items,
            public_basket_uuid=public_basket_uuid,
            benchmark_basket_key=benchmark_basket_key,
            price_date=price_date,
            include_store_item_matrix=include_store_item_matrix,
            max_partial_stores=max_partial_stores,
        )

    # ------------------------------------------------------------------
    # Tools: Historical basket evolution & inflation analytics
    # ------------------------------------------------------------------

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_tracked_baskets() -> TrackedBasketsListResult:
        """List benchmark baskets tracked over time in evolution.sqlite with evaluated date ranges."""
        return service.list_tracked_baskets()

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_basket_trend(
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> BasketTrendResult:
        """Return historical daily cost and inflation percentage trend for a tracked basket."""
        return service.get_basket_trend(
            basket_key=basket_key,
            city=city,
            since=since,
            until=until,
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def compare_cities_basket(
        basket_key: str,
        target_date: str | None = None,
    ) -> CityComparisonResult:
        """Compare a tracked basket's total cost across regional cities on a date (defaults to latest evaluated date)."""
        return service.compare_cities_basket(
            basket_key=basket_key,
            target_date=target_date,
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def rank_basket_stores(
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> StoreRankingResult:
        """Rank supermarkets by how often they offered the cheapest complete tracked basket."""
        return service.rank_basket_stores(
            basket_key=basket_key,
            city=city,
            since=since,
            until=until,
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_inflation_drivers(
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 20,
    ) -> InflationDriversResult:
        """Decompose which specific basket products drove cost increases between the earliest and latest date in range."""
        return service.get_inflation_drivers(
            basket_key=basket_key,
            city=city,
            since=since,
            until=until,
            limit=limit,
        )

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------

    @mcp.resource(
        "surenprecios://catalog/status",
        name="catalog_status",
        title="Catalog Status",
        description="Active region, available cities, chains, date range, and DB availability.",
        mime_type="application/json",
    )
    def resource_catalog_status() -> str:
        return service.get_catalog_status().model_dump_json(indent=2)

    @mcp.resource(
        "surenprecios://catalog/departments",
        name="catalog_departments",
        title="Catalog Taxonomy",
        description="Full Department -> Subcategory taxonomy tree with slugs.",
        mime_type="application/json",
    )
    def resource_catalog_departments() -> str:
        return service.list_departments().model_dump_json(indent=2)

    @mcp.resource(
        "surenprecios://baskets/public/{basket_uuid}",
        name="public_basket",
        title="Public Basket Details",
        description="Enriched composition of a shared public shopping basket.",
        mime_type="application/json",
    )
    def resource_public_basket(basket_uuid: str) -> str:
        return service.get_basket_details(
            public_basket_uuid=basket_uuid
        ).model_dump_json(indent=2)

    # ------------------------------------------------------------------
    # Prompts
    # ------------------------------------------------------------------

    @mcp.prompt(
        name="plan_weekly_shopping",
        title="Plan and optimize a weekly shopping basket",
        description="Find matching catalog products and compare single-store vs multi-store totals in a city.",
    )
    def prompt_plan_weekly_shopping(city: str, shopping_list: str) -> str:
        return (
            f"Help the user plan and optimize a shopping trip in '{city}' using Sur en Precios.\n"
            f"Requested items:\n{shopping_list}\n\n"
            "Steps:\n"
            "1. Call get_catalog_status to confirm the exact city name and latest available price date.\n"
            "2. For each requested item, call search_articles(city=..., priced_only=True) to pick the best matching EAN(s).\n"
            "3. Call optimize_basket(city=..., items=[...]) to compute the cheapest single supermarket and the multi-store optimum.\n"
            "4. Present a clear summary in ARS comparing the best single store vs. splitting across stores, highlighting any unpriced items."
        )

    @mcp.prompt(
        name="analyze_basket_inflation",
        title="Analyze historical basket inflation",
        description="Summarize historical cost trend, city gaps, cheapest stores, and top inflation drivers.",
    )
    def prompt_analyze_basket_inflation(basket_key: str, city: str = "") -> str:
        city_clause = f" focusing on '{city}'" if city.strip() else ""
        return (
            f"Analyze historical price evolution for tracked basket '{basket_key}'{city_clause} using Sur en Precios.\n\n"
            "Steps:\n"
            "1. Call list_tracked_baskets to confirm the basket metadata and evaluated date range.\n"
            "2. Call get_basket_trend, compare_cities_basket, rank_basket_stores, and get_inflation_drivers.\n"
            "3. Summarize cumulative inflation (%), price dispersion across stores, regional city ranking, "
            "most consistently affordable supermarkets, and the top products driving cost increases."
        )

    return mcp


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="sur-en-precios-mcp",
        description="Run the Sur en Precios local stdio MCP server.",
    )
    parser.add_argument(
        "--workdir",
        type=str,
        default=None,
        help="Path to Sur en Precios working directory (overrides WORKING_DIRECTORY and ~/Info/sur_en_precios).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    """CLI entrypoint launching the Sur en Precios MCP server over stdio."""
    args = _parse_args(argv)
    workdir = Path(args.workdir).expanduser().resolve() if args.workdir else None

    ctx: McpDataContext | None = None
    try:
        config = read_config(workdir_override=workdir, should_create_override=False)
        setup_application_logging(config)
        logger.info(
            "Starting Sur en Precios MCP server (stdio)",
            extra={"workdir": str(config.workdir), "region": config.get_region()},
        )
        ctx = McpDataContext(config)
        server = create_mcp_server(service=SurEnPreciosMcpService(ctx))
        server.run(transport="stdio")
    except KeyboardInterrupt:
        logger.info("Sur en Precios MCP server interrupted by user")
        sys.exit(0)
    except Exception:
        logger.exception("Fatal error in Sur en Precios MCP server")
        sys.exit(1)
    finally:
        if ctx is not None:
            ctx.close()


if __name__ == "__main__":
    main()
