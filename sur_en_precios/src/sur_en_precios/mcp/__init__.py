"""Model Context Protocol (MCP) driving adapter for Sur en Precios.

Exposes read-only catalog search, price statistics, multi-store basket
optimization, and historical basket evolution analytics over local ``stdio``.
"""

from sur_en_precios.mcp.context import McpDataContext
from sur_en_precios.mcp.service import SurEnPreciosMcpService

__all__ = [
    "McpDataContext",
    "SurEnPreciosMcpService",
]
