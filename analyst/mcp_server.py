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
from analyst.data_quality import data_quality_status as _dq_status  # noqa: E402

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
        "for drill-downs the metrics cannot express (product and SKU detail: marts.fct_order_line_margin). "
        "Answer only from these tools; do not read files or other databases. Amounts are USD, dates America/Los_Angeles. "
        "Never present platform-reported ad revenue without attributed (warehouse) revenue next to it. "
        "State which metric definition you used. To explain a change, compare the month with the average of "
        "the previous 6 months (the same baseline as the report page) unless the user asks for another one. "
        "Call data_quality_status once per conversation before giving numbers and end each answer with "
        "one line 'Data checks: ...' from its summary. If the status is warn, fail or unknown, say "
        "plainly which check or source is the problem and what it means for the numbers. "
        "Asked whether the numbers can be trusted: data_quality_status says whether the last load and "
        "dbt run are fresh and passed; data_trust_report lists source problems the marts already correct."),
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
    """Read-only SQL over the cleaned marts and the audit views. Max 200 rows, 2 GB scan limit,
    every query is logged.

    marts.fct_order_margin          one row per order, full margin waterfall, is_new_customer, cohort_month
    marts.fct_order_line_margin     one row per order line: sku, product_title, category, net_sales, refunds, cogs, product_margin, product_margin_after_refunds
    marts.fct_channel_margin_daily  per day and channel, incl. ad spend and CM3
    marts.fct_ad_attribution_daily  per campaign and day: spend, platform vs warehouse revenue
    marts.dim_wholesale_accounts    one row per wholesale account: name, country, currency, last invoice; join fct_order_margin on customer_id
    marts.fct_customer_cohorts      webshop cohorts by month since first order: cumulative CM2 per customer, nCAC
    audit.audit_data_trust_report   one row per data problem, with first_seen / last_seen
    audit.audit_issues_daily        per problem and day: affected records and USD impact
    """
    return tools.guarded_sql(sql, ["marts", "audit"], PROJECT, LOCATION, tool_name="mart_sql")


@server.tool()
def data_trust_report() -> dict:
    """Known data problems in the raw source exports (E1-E6): impact in USD, severity, first and
    last day seen. Every one is already corrected in the marts, the metrics (query_metrics) and the
    report page: dedupe of webhook retries, local-time dates, refunds in the right period, FX for
    mislabelled invoices, warehouse attribution instead of platform-reported revenue, historical
    cost. The impact is what a number built from raw exports would get wrong, not an error in
    the numbers these tools return. For a breakdown by month use mart_sql on audit.audit_issues_daily."""
    return tools.guarded_sql("select * from audit.audit_data_trust_report order by check_id",
                             ["audit"], PROJECT, LOCATION, tool_name="data_trust_report")


@server.tool()
def data_quality_status() -> dict:
    """Can the numbers be trusted right now? Status of the last dbt run, read from dbt artifacts:
    tests passed / total and which failed (run_results.json from dbt build), time of the last
    run, and freshness of the source loads (sources.json from dbt source freshness), re-checked
    against the current time. status: ok | warn | fail | unknown."""
    return _dq_status()


if __name__ == "__main__":
    server.run()
