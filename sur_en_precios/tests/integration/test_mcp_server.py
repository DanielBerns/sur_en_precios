"""Integration and stdio round-trip tests for the Sur en Precios MCP server."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from sur_en_precios.mcp.server import create_mcp_server
from tests.unit.test_mcp_service import _populate_full_workdir


def test_mcp_server_in_memory_registry_tools_resources_prompts(
    tmp_path: Path,
) -> None:
    config, meta = _populate_full_workdir(tmp_path)
    server = create_mcp_server(config=config)

    async def _run() -> None:
        tools = await server.list_tools()
        tool_names = {t.name for t in tools}
        expected_tools = {
            "get_catalog_status",
            "list_departments",
            "list_stores",
            "search_articles",
            "suggest_brands",
            "get_article_price_stats",
            "list_baskets",
            "get_basket_details",
            "optimize_basket",
            "list_product_slots",
            "preview_slot_matches",
            "validate_basket",
            "build_basket_yaml",
            "save_benchmark_basket",
            "get_history_coverage_status",
            "analyze_adhoc_basket_history",
            "get_article_price_history",
            "list_tracked_baskets",
            "get_basket_trend",
            "compare_cities_basket",
            "rank_basket_stores",
            "get_inflation_drivers",
        }
        assert expected_tools == tool_names

        # All tools except save_benchmark_basket must advertise read_only_hint=True; none destructive
        for tool in tools:
            assert tool.annotations is not None
            assert tool.annotations.destructive_hint is False
            assert tool.output_schema is not None
            if tool.name == "save_benchmark_basket":
                assert tool.annotations.read_only_hint is False
            else:
                assert tool.annotations.read_only_hint is True

        # Domain/validation errors must raise clean ToolError messages (with actionable text)
        with pytest.raises(ToolError, match="Comodoro Rivadavia"):
            await server.call_tool("list_stores", {"city": "Comodoro"})

        with pytest.raises(ToolError, match="0000000000000"):
            await server.call_tool("get_article_price_stats", {"ean": "0000000000000"})

        # Call catalog status and search via MCPServer dispatch
        status_res = await server.call_tool("get_catalog_status", {})
        assert status_res.is_error is False
        assert status_res.structured_content is not None
        assert status_res.structured_content["region"] == "AR-U"

        search_res = await server.call_tool(
            "search_articles",
            {"query": "yerba", "city": "Comodoro Rivadavia"},
        )
        assert search_res.is_error is False
        assert search_res.structured_content is not None
        assert search_res.structured_content["total"] == 1
        assert search_res.structured_content["items"][0]["ean"] == "7790001000002"

        # Read static & templated resources
        resources = await server.list_resources()
        resource_uris = {str(r.uri) for r in resources}
        assert "surenprecios://catalog/status" in resource_uris
        assert "surenprecios://catalog/departments" in resource_uris
        assert "surenprecios://catalog/slots" in resource_uris
        assert "surenprecios://history/status" in resource_uris

        status_contents = list(
            await server.read_resource("surenprecios://catalog/status")
        )
        parsed_status = json.loads(status_contents[0].content)
        assert parsed_status["public_db_available"] is True

        basket_contents = list(
            await server.read_resource(
                f"surenprecios://baskets/public/{meta['public_uuid']}"
            )
        )
        parsed_basket = json.loads(basket_contents[0].content)
        assert parsed_basket["name"] == "Canasta Pública Test"

        # Prompts
        prompts = await server.list_prompts()
        prompt_names = {p.name for p in prompts}
        assert {"plan_weekly_shopping", "analyze_basket_inflation"}.issubset(
            prompt_names
        )
        prompt_res = await server.get_prompt(
            "plan_weekly_shopping",
            {"city": "Comodoro Rivadavia", "shopping_list": "leche y yerba"},
        )
        assert len(prompt_res.messages) >= 1

    asyncio.run(_run())


def test_mcp_server_stdio_subprocess_roundtrip(tmp_path: Path) -> None:
    """Spawns the real CLI module over stdio and validates JSON-RPC MCP tool & resource calls."""
    config, meta = _populate_full_workdir(tmp_path)

    async def _run_stdio() -> None:
        server_params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "sur_en_precios.mcp.server",
                "--workdir",
                str(config.workdir),
            ],
        )
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                init_result = await session.initialize()
                assert init_result.server_info.name == "sur-en-precios"

                tools_resp = await session.list_tools()
                assert len(tools_resp.tools) == 22

                status_call = await session.call_tool("get_catalog_status", {})
                assert status_call.is_error is False
                assert status_call.structured_content is not None
                assert status_call.structured_content["region"] == "AR-U"
                assert status_call.structured_content["evolution_db_available"] is True

                opt_call = await session.call_tool(
                    "optimize_basket",
                    {
                        "city": "Comodoro Rivadavia",
                        "public_basket_uuid": meta["public_uuid"],
                        "price_date": meta["day2"],
                    },
                )
                assert opt_call.is_error is False
                assert opt_call.structured_content is not None
                assert (
                    opt_call.structured_content["summary"]["multi_store_optimal_total"]
                    == 5300
                )

                trend_call = await session.call_tool(
                    "get_basket_trend",
                    {
                        "basket_key": meta["benchmark_key"],
                        "city": "Comodoro Rivadavia",
                    },
                )
                assert trend_call.is_error is False
                assert trend_call.structured_content is not None
                assert len(trend_call.structured_content["points"]) == 2

                # Over stdio JSON-RPC, ToolError returns is_error=True with the clean message
                bad_city_call = await session.call_tool(
                    "list_stores", {"city": "Comodoro"}
                )
                assert bad_city_call.is_error is True
                bad_city_text = " ".join(
                    getattr(c, "text", "") for c in (bad_city_call.content or [])
                )
                assert "Comodoro Rivadavia" in bad_city_text

    asyncio.run(_run_stdio())
