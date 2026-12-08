"""Local stdio Model Context Protocol (MCP) server for Sur en Precios.

Run via:
    uv run sur-en-precios-mcp --workdir ~/Info/sur_en_precios
    uv run python -m sur_en_precios.mcp.server --workdir ~/Info/sur_en_precios
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal, TypeVar

from sur_en_precios import __version__
from sur_en_precios.adapters.logging import setup_application_logging
from sur_en_precios.config import Config, read_config
from sur_en_precios.domain.services import YamlValidationError
from sur_en_precios.mcp.context import McpDataContext
from sur_en_precios.mcp.schemas import (
    AdhocBasketHistoryResult,
    ArticlePriceHistoryResult,
    ArticlePriceStatsResult,
    ArticleSearchResult,
    BasketDetailResult,
    BasketItemInput,
    BasketOptimizationReportResult,
    BasketSaveResult,
    BasketsListResult,
    BasketSlotInput,
    BasketTrendResult,
    BasketValidationResult,
    BasketYamlBuildResult,
    BrandSuggestionsResult,
    CatalogStatusResult,
    CityComparisonResult,
    DepartmentsResult,
    HistoryCoverageStatusResult,
    InflationDriversResult,
    ProductSlotsListResult,
    SlotMatchesPreviewResult,
    StoreRankingResult,
    StoresListResult,
    TrackedBasketsListResult,
)
from sur_en_precios.mcp.service import SurEnPreciosMcpService

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
except ImportError as exc:  # pragma: no cover - guarded optional extra
    raise ImportError(
        "The 'mcp' extra is required to run the Sur en Precios MCP server. "
        "Install it with: uv sync --extra mcp"
    ) from exc

logger = logging.getLogger(__name__)

__all__ = ["create_mcp_server", "main"]

_T = TypeVar("_T")

_SERVER_INSTRUCTIONS = (
    "Sur en Precios provides Argentine regional supermarket price data sourced from "
    "official SEPA (Precios Claros) datasets. All prices are integer Pesos Argentinos (ARS). "
    "Start with get_catalog_status or get_history_coverage_status to discover available cities, "
    "chains, date bounds, local DuckDB history coverage, and Product Slots. "
    "Use search_articles to find national EAN-13 barcodes for packaged goods, and use "
    "list_product_slots + preview_slot_matches for fresh/variable-weight items (beef, chicken, "
    "fruits, vegetables, eggs) whose 2xxx PLU codes differ by retail chain. "
    "Validate candidate fixed or hybrid baskets with validate_basket, optimize city shopping "
    "with optimize_basket, analyze historical evolution across all local DuckDB dates with "
    "analyze_adhoc_basket_history or get_article_price_history, and persist curated YAML "
    "baskets with build_basket_yaml / save_benchmark_basket."
)

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

_WRITE_BASKET_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


def _call(fn: Callable[[], _T]) -> _T:
    """Translates expected domain/validation errors into clean MCP ToolError messages."""
    try:
        return fn()
    except (ValueError, LookupError, FileNotFoundError, YamlValidationError) as exc:
        raise ToolError(str(exc)) from None


def create_mcp_server(
    *,
    workdir: Path | None = None,
    config: Config | None = None,
    service: SurEnPreciosMcpService | None = None,
) -> MCPServer:
    """Builds and configures the Sur en Precios MCPServer with tools, resources, and prompts."""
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
            "Regional Argentine supermarket price catalog, hybrid EAN+slot basket "
            "authoring & optimization, and longitudinal DuckDB/SQLite inflation analytics."
        ),
        instructions=_SERVER_INSTRUCTIONS,
        version=__version__,
    )

    # ------------------------------------------------------------------
    # Tools: Catalog & price discovery
    # ------------------------------------------------------------------

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_catalog_status() -> CatalogStatusResult:
        """Return active region, price date bounds, available cities, chains, package units, DuckDB history coverage, and slot count."""
        return _call(service.get_catalog_status)

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_departments() -> DepartmentsResult:
        """Return the hierarchical Department -> Subcategory taxonomy tree (names and slugs) for filtering searches."""
        return _call(service.list_departments)

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_stores(
        city: str | None = None,
        chain: str | None = None,
    ) -> StoresListResult:
        """List supermarket points of sale in the regional catalog, optionally filtered by city and/or supermarket chain."""
        return _call(lambda: service.list_stores(city=city, chain=chain))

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
        return _call(
            lambda: service.search_articles(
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
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def suggest_brands(
        prefix: str = "",
        limit: int = 20,
        city: str | None = None,
        window_days: int | None = None,
    ) -> BrandSuggestionsResult:
        """Autocomplete product brand names with article counts, optionally scoped to a city or recent day window."""
        return _call(
            lambda: service.suggest_brands(
                prefix=prefix,
                limit=limit,
                city=city,
                window_days=window_days,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_article_price_stats(
        ean: str,
        city: str | None = None,
        price_date: str | None = None,
    ) -> ArticlePriceStatsResult:
        """Return min, max, geometric-mean reference price, dispersion, and per-store prices for a product EAN."""
        return _call(
            lambda: service.get_article_price_stats(
                ean=ean,
                city=city,
                price_date=price_date,
            )
        )

    # ------------------------------------------------------------------
    # Tools: Baskets, Product Slots & multi-store optimization
    # ------------------------------------------------------------------

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_baskets() -> BasketsListResult:
        """List available read-only benchmark YAML baskets and public user baskets."""
        return _call(service.list_baskets)

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_basket_details(
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
    ) -> BasketDetailResult:
        """Inspect enriched item lines (fixed EANs and Product Slots) of a public basket or benchmark YAML basket."""
        return _call(
            lambda: service.get_basket_details(
                public_basket_uuid=public_basket_uuid,
                benchmark_basket_key=benchmark_basket_key,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def optimize_basket(
        city: str,
        items: list[BasketItemInput] | None = None,
        slots: list[BasketSlotInput] | None = None,
        public_basket_uuid: str | None = None,
        benchmark_basket_key: str | None = None,
        price_date: str | None = None,
        include_store_item_matrix: bool = False,
        max_partial_stores: int = 10,
    ) -> BasketOptimizationReportResult:
        """Compute best single store, multi-store item-by-item optimum, and potential ARS savings for a shopping basket.

        Provide exactly one basket source: ad-hoc 'items'/'slots', 'public_basket_uuid', or 'benchmark_basket_key'.
        Defaults to the latest price date available in the catalog when 'price_date' is omitted.
        """
        return _call(
            lambda: service.optimize_basket(
                city=city,
                items=items,
                slots=slots,
                public_basket_uuid=public_basket_uuid,
                benchmark_basket_key=benchmark_basket_key,
                price_date=price_date,
                include_store_item_matrix=include_store_item_matrix,
                max_partial_stores=max_partial_stores,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_product_slots(
        include_fresh: bool = True,
        city: str | None = None,
    ) -> ProductSlotsListResult:
        """List homogeneous Product Slots (fresh meat, produce, eggs, and staples) with live catalog coverage and unit prices."""
        return _call(
            lambda: service.list_product_slots(include_fresh=include_fresh, city=city)
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def preview_slot_matches(
        slot_id: str,
        city: str | None = None,
        price_date: str | None = None,
        limit: int = 20,
    ) -> SlotMatchesPreviewResult:
        """Preview actual catalog SKUs, supermarket chains, and unit prices that match a given Product Slot."""
        return _call(
            lambda: service.preview_slot_matches(
                slot_id=slot_id,
                city=city,
                price_date=price_date,
                limit=limit,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def validate_basket(
        items: list[BasketItemInput] | None = None,
        slots: list[BasketSlotInput] | None = None,
        benchmark_basket_key: str | None = None,
        cities: list[str] | None = None,
        check_history: bool = True,
    ) -> BasketValidationResult:
        """Audit a candidate fixed-EAN or hybrid EAN+slot basket for catalog presence, single-store completeness, 2xxx PLU warnings, and historical continuity."""
        return _call(
            lambda: service.validate_basket(
                items=items,
                slots=slots,
                benchmark_basket_key=benchmark_basket_key,
                cities=cities,
                check_history=check_history,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def build_basket_yaml(
        name: str,
        items: list[BasketItemInput] | None = None,
        slots: list[BasketSlotInput] | None = None,
        is_public: bool = True,
        basket_uuid: str | None = None,
        version: str | None = None,
    ) -> BasketYamlBuildResult:
        """Construct and validate a schema-compliant v1.0 (fixed EAN) or v1.1 (hybrid EAN+slot) basket YAML string."""
        return _call(
            lambda: service.build_basket_yaml(
                name=name,
                items=items,
                slots=slots,
                is_public=is_public,
                basket_uuid=basket_uuid,
                version=version,
            )
        )

    @mcp.tool(annotations=_WRITE_BASKET_ANNOTATIONS)
    def save_benchmark_basket(
        filename: str,
        name: str,
        items: list[BasketItemInput] | None = None,
        slots: list[BasketSlotInput] | None = None,
        is_public: bool = True,
        basket_uuid: str | None = None,
        overwrite: bool = False,
    ) -> BasketSaveResult:
        """Atomically save a validated benchmark basket YAML under <workdir>/data/baskets/ for longitudinal tracking."""
        return _call(
            lambda: service.save_benchmark_basket(
                filename=filename,
                name=name,
                items=items,
                slots=slots,
                is_public=is_public,
                basket_uuid=basket_uuid,
                overwrite=overwrite,
            )
        )

    # ------------------------------------------------------------------
    # Tools: Historical basket evolution & DuckDB longitudinal analytics
    # ------------------------------------------------------------------

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_history_coverage_status() -> HistoryCoverageStatusResult:
        """Report local DuckDB historical coverage, date range, pending unextracted raw SEPA dates, and partial-feed DQ warnings."""
        return _call(service.get_history_coverage_status)

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def analyze_adhoc_basket_history(
        items: list[BasketItemInput] | None = None,
        slots: list[BasketSlotInput] | None = None,
        benchmark_basket_key: str | None = None,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
        pricing_mode: Literal["list", "promo"] = "list",
    ) -> AdhocBasketHistoryResult:
        """Evaluate any fixed-EAN or hybrid EAN+slot basket across ALL local DuckDB + public.sqlite dates, returning daily trends, partial-feed flags, store rankings, and inflation drivers."""
        return _call(
            lambda: service.analyze_adhoc_basket_history(
                items=items,
                slots=slots,
                benchmark_basket_key=benchmark_basket_key,
                city=city,
                since=since,
                until=until,
                pricing_mode=pricing_mode,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_article_price_history(
        ean: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> ArticlePriceHistoryResult:
        """Return the daily min, reference (geometric mean), max, and promotional price trajectory for a single product EAN across all local historical dates."""
        return _call(
            lambda: service.get_article_price_history(
                ean=ean,
                city=city,
                since=since,
                until=until,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def list_tracked_baskets() -> TrackedBasketsListResult:
        """List benchmark baskets tracked over time in evolution.sqlite with evaluated date ranges."""
        return _call(service.list_tracked_baskets)

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def get_basket_trend(
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> BasketTrendResult:
        """Return historical daily cost and inflation percentage trend for a tracked basket in evolution.sqlite."""
        return _call(
            lambda: service.get_basket_trend(
                basket_key=basket_key,
                city=city,
                since=since,
                until=until,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def compare_cities_basket(
        basket_key: str,
        target_date: str | None = None,
    ) -> CityComparisonResult:
        """Compare a tracked basket's total cost across regional cities on a date (defaults to latest evaluated date)."""
        return _call(
            lambda: service.compare_cities_basket(
                basket_key=basket_key,
                target_date=target_date,
            )
        )

    @mcp.tool(annotations=_READ_ONLY_ANNOTATIONS)
    def rank_basket_stores(
        basket_key: str,
        city: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> StoreRankingResult:
        """Rank supermarkets by how often they offered the cheapest complete tracked basket."""
        return _call(
            lambda: service.rank_basket_stores(
                basket_key=basket_key,
                city=city,
                since=since,
                until=until,
            )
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
        return _call(
            lambda: service.get_inflation_drivers(
                basket_key=basket_key,
                city=city,
                since=since,
                until=until,
                limit=limit,
            )
        )

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------

    @mcp.resource(
        "surenprecios://catalog/status",
        name="catalog_status",
        title="Catalog Status",
        description="Active region, available cities, chains, date range, history coverage, and DB availability.",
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
        "surenprecios://catalog/slots",
        name="catalog_slots",
        title="Product Slots Catalog",
        description="Homogeneous Product Slots available for hybrid fresh + packaged baskets.",
        mime_type="application/json",
    )
    def resource_catalog_slots() -> str:
        return service.list_product_slots().model_dump_json(indent=2)

    @mcp.resource(
        "surenprecios://history/status",
        name="history_status",
        title="History Archive Status",
        description="Local DuckDB/Parquet coverage, pending raw dates, and feed completeness warnings.",
        mime_type="application/json",
    )
    def resource_history_status() -> str:
        return service.get_history_coverage_status().model_dump_json(indent=2)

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
        description="Find matching catalog products/slots and compare single-store vs multi-store totals in a city.",
    )
    def prompt_plan_weekly_shopping(city: str, shopping_list: str) -> str:
        return (
            f"Help the user plan and optimize a shopping trip in '{city}' using Sur en Precios.\n"
            f"Requested items:\n{shopping_list}\n\n"
            "Steps:\n"
            "1. Call get_catalog_status to confirm the exact city name and latest available price date.\n"
            "2. For packaged staples, call search_articles(city=..., priced_only=True) to pick national EAN-13 codes. "
            "For fresh items (beef, chicken, produce, eggs), call list_product_slots to pick matching Product Slots.\n"
            "3. Call validate_basket to verify store completeness and historical continuity.\n"
            "4. Call optimize_basket(city=..., items=[...], slots=[...]) to compute the cheapest single supermarket and multi-store optimum.\n"
            "5. Present a clear summary in ARS comparing the best single store vs. splitting across stores, highlighting any unpriced items."
        )

    @mcp.prompt(
        name="analyze_basket_inflation",
        title="Analyze historical basket inflation",
        description="Summarize historical cost trend, city gaps, cheapest stores, and top inflation drivers.",
    )
    def prompt_analyze_basket_inflation(basket_key: str, city: str = "") -> str:
        city_clause = f" focusing on '{city}'" if city.strip() else ""
        return (
            f"Analyze historical price evolution for basket '{basket_key}'{city_clause} using Sur en Precios.\n\n"
            "Steps:\n"
            "1. Call get_history_coverage_status and list_tracked_baskets to confirm date coverage and any partial-feed warnings.\n"
            "2. Call get_basket_trend, compare_cities_basket, rank_basket_stores, and get_inflation_drivers "
            "(or analyze_adhoc_basket_history if querying DuckDB directly or testing promo prices).\n"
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
