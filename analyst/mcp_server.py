"""MCP server: the AI analyst's gateway to the warehouse.

Agents start from approved metric definitions (search_semantic -> query_metrics) and drop to
read-only SQL over the cleaned marts only when a question needs a drill-down.

Run for Claude Code / Claude Desktop:
    COMMERCE_PROJECT=ai-project-20260601 python analyst/mcp_server.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyst import tools  # noqa: E402

try:                                    # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:                     # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP as Server

PROJECT = os.environ.get("COMMERCE_PROJECT", "ai-project-20260601")
LOCATION = os.environ.get("COMMERCE_LOCATION", "EU")

server = Server(
    "commerce-ai-analyst",
    instructions=(
        "You are the analyst for Hearth & Hollow, a US home & kitchen brand (webshop, Amazon US/CA/UK, "
        "wholesale). Always start with search_semantic, answer with query_metrics, and use mart_sql only "
        "for drill-downs the metrics cannot express. Amounts are USD, dates America/Los_Angeles. "
        "Never present platform-reported ad revenue without attributed (warehouse) revenue next to it. "
        "State which metric definition you used."),
)


@server.tool()
def search_semantic(question: str) -> dict:
    """Find approved metrics for a business question, with definitions, owners and valid group-bys."""
    return tools.search_semantic(question)


@server.tool()
def query_metrics(metrics: list[str], group_by: list[str] | None = None, where: str | None = None,
                  start_time: str | None = None, end_time: str | None = None,
                  order_by: list[str] | None = None, limit: int | None = None, show_sql: bool = False) -> dict:
    """Query approved metrics (dbt Semantic Layer / MetricFlow).

    group_by: e.g. ["metric_time__month", "channel_day__channel"].
    where: e.g. "{{ Dimension('channel_day__channel') }} = 'webshop'".
    start_time / end_time: YYYY-MM-DD, inclusive. order_by: e.g. ["-cm3"] for descending.
    """
    return tools.query_metrics(metrics, group_by, where, start_time, end_time, order_by, limit, show_sql)


@server.tool()
def mart_sql(sql: str) -> dict:
    """Read-only SQL over the cleaned marts (marts.fct_order_margin, marts.fct_channel_margin_daily,
    marts.fct_ad_attribution_daily). Max 200 rows, 2 GB scan limit, every query is logged."""
    return tools.guarded_sql(sql, ["marts"], PROJECT, LOCATION, tool_name="mart_sql")


@server.tool()
def data_trust_report() -> dict:
    """Known data problems in the sources and their impact (Data Trust Audit)."""
    return tools.guarded_sql("select * from audit.audit_data_trust_report order by check_id",
                             ["audit"], PROJECT, LOCATION, tool_name="data_trust_report")


if __name__ == "__main__":
    server.run()
