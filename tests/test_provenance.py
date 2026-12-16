"""Offline tests for the provenance footer: SQL and table parsing, data cutoff, checks and footer text."""
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analyst import provenance as P  # noqa: E402
from analyst.data_quality import data_quality_status  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
TODAY = NOW.date()

EXPLAIN = """

⠋ Initiating query…

⠙ Initiating query…
✔ Success 🦄 - query completed after 0.06 seconds
🔎 SQL (remove --explain to see data or add --show-dataflow-plan to see the generated dataflow plan):

SELECT
  TIMESTAMP_TRUNC(date, month) AS metric_time__month
  , SUM(net_revenue) AS net_revenue
FROM `ai-project-20260601`.`marts`.`fct_channel_margin_daily` channel_margin_daily_src_10000
GROUP BY
  metric_time__month

"""


@pytest.fixture(autouse=True)
def fresh_cache():
    P.clear_cache()
    yield
    P.clear_cache()


def dq(case):
    return data_quality_status(FIX / "dq" / case, now=NOW)


def fake_fetch(dates, calls=None):
    def fetch(tables):
        if calls is not None:
            calls.append(list(tables))
        return {t: dates.get(t) for t in tables}
    return fetch


# ------------------------------------------------------------------------------------------- SQL and sources
def test_parse_explain_keeps_only_the_sql():
    sql = P.parse_explain(EXPLAIN)
    assert sql.startswith("SELECT") and sql.rstrip().endswith("metric_time__month")
    assert "Initiating" not in sql and "🔎" not in sql
    assert P.parse_explain("\x1b[32mError\x1b[0m: no SQL here") is None


def test_tables_from_compiled_sql():
    assert P.tables_in_sql(P.parse_explain(EXPLAIN)) == ["marts.fct_channel_margin_daily"]


@pytest.mark.parametrize("sql,expected", [
    ("select * from marts.fct_order_margin o join marts.dim_wholesale_accounts a on a.account_id = o.customer_id",
     ["marts.fct_order_margin", "marts.dim_wholesale_accounts"]),
    ("with x as (select * from `ai-project-20260601.marts.fct_order_line_margin`) select x.sku from x",
     ["marts.fct_order_line_margin"]),
    ("select (select max(date) from audit.audit_issues_daily), (select 1 from audit.audit_issues_daily)",
     ["audit.audit_issues_daily"]),
    ("select table_name from marts.INFORMATION_SCHEMA.COLUMNS", []),
])
def test_tables_in_sql(sql, expected):
    assert P.tables_in_sql(sql) == expected


def test_semantic_sources_from_manifest():
    s = P.semantic_sources(["net_revenue", "roas"], FIX / "semantic_manifest.json")
    assert "marts.fct_channel_margin_daily" in s["tables"] and "marts.fct_ad_attribution_daily" in s["tables"]
    assert P.semantic_sources(["x"], FIX / "missing.json") == {"semantic_models": [], "tables": []}


# ------------------------------------------------------------------------------------------- data cutoff
def test_cutoff_is_the_earliest_table_end_and_cached():
    calls = []
    fetch = fake_fetch({"marts.fct_order_margin": "2026-11-30", "marts.fct_customer_cohorts": "2026-10-31"}, calls)
    tables = ["marts.fct_order_margin", "marts.fct_customer_cohorts"]
    c = P.data_cutoff(tables, fetch=fetch, today=date(2026, 12, 1))
    assert c["data_cutoff"] == "2026-10-31" and c["age_days"] == 31 and c["stale"]
    P.data_cutoff(tables, fetch=fetch, today=date(2026, 12, 1))
    assert len(calls) == 1          # second call served from the cache


def test_recent_cutoff_is_not_stale():
    c = P.data_cutoff(["marts.fct_order_margin"], fetch=fake_fetch({"marts.fct_order_margin": "2026-12-13"}),
                      today=TODAY)
    assert (c["data_cutoff"], c["age_days"], c["stale"]) == ("2026-12-13", 1, False)


def test_cutoff_lookup_failure_does_not_raise():
    def broken(tables):
        raise RuntimeError("BigQuery unavailable")
    c = P.data_cutoff(["marts.fct_order_margin", "raw.shopify__orders"], fetch=broken, today=TODAY)
    assert c["data_cutoff"] is None and "BigQuery" in c["error"]
    assert c["no_cutoff_for"] == ["raw.shopify__orders"]


@pytest.mark.parametrize("sql,end_time,expected", [
    ("where order_date >= '2026-11-01' and order_date < '2026-12-01'", None, "2026-11-30"),
    ("WHERE TIMESTAMP_TRUNC(date, day) BETWEEN '2026-11-01' AND '2026-11-30'", None, "2026-11-30"),
    ("where date = '2026-11-15'", None, "2026-11-15"),
    ("select max(order_date) from marts.fct_order_margin", None, None),
    ("anything", "2026-10-31", "2026-10-31"),
])
def test_period_end(sql, end_time, expected):
    assert P.period_end(sql, end_time) == expected


def test_old_data_covering_the_asked_period_is_not_stale():
    """November figures are complete when the data run through 30 Nov, however long ago that was."""
    fetch = fake_fetch({"marts.fct_order_margin": "2026-11-30"})
    nov = P.data_cutoff(["marts.fct_order_margin"], fetch=fetch, today=TODAY, asked_through="2026-11-30")
    assert nov["covers_period"] and not nov["stale"]
    dec = P.data_cutoff(["marts.fct_order_margin"], fetch=fetch, today=TODAY, asked_through="2026-12-13")
    assert not dec["covers_period"] and dec["stale"]
    open_ended = P.data_cutoff(["marts.fct_order_margin"], fetch=fetch, today=TODAY)
    assert open_ended["stale"]


# ------------------------------------------------------------------------------------------- footer
def footer_for(case, cutoff_date):
    cutoff = P.data_cutoff(["marts.fct_channel_margin_daily"],
                           fetch=fake_fetch({"marts.fct_channel_margin_daily": cutoff_date}), today=TODAY)
    return P.build(["marts.fct_channel_margin_daily"], "select 1", cutoff, dq(case))


def test_footer_all_good():
    p = footer_for("ok", "2026-12-13")
    assert p["footer"] == ("Source: marts.fct_channel_margin_daily · Data through: 2026-12-13 · "
                           "Checks: 3/3 passed, last run 4 h ago")
    assert p["sql"] == "select 1" and p["data_quality"]["status"] == "ok"
    assert "⚠" not in p["footer"]


def test_footer_stale_demo_state():
    """The demo data end on 30 Nov 2026 and the loads are days old: the footer must say so."""
    p = footer_for("stale", "2026-11-30")
    f = p["footer"]
    assert "Data through: ⚠ 2026-11-30 (14 days ago)" in f
    assert "⚠ Checks: 3/3 passed, last run 29 h ago; stale sources: shopify__orders, meta_ads__campaign_daily, " \
           "google_ads__campaign_daily (loaded 2 days ago)" in f
    assert "FAILED" not in f                     # tests passed; only freshness is the problem
    assert p["data_cutoff"]["stale"] and p["data_quality"]["status"] == "fail"
    assert set(p["data_quality"]["stale_sources"]) == {"raw.shopify__orders", "raw.meta_ads__campaign_daily",
                                                       "raw.google_ads__campaign_daily"}


def test_footer_for_a_covered_month_keeps_only_the_checks_warning():
    cutoff = P.data_cutoff(["marts.fct_channel_margin_daily"],
                           fetch=fake_fetch({"marts.fct_channel_margin_daily": "2026-11-30"}), today=TODAY,
                           asked_through="2026-11-30")
    f = P.build(["marts.fct_channel_margin_daily"], None, cutoff, dq("stale"))["footer"]
    assert "Data through: 2026-11-30 · ⚠ Checks: 3/3 passed" in f


def test_attach_puts_footer_and_rule_next_to_rows():
    prov = footer_for("ok", "2026-12-13")
    r = P.attach({"rows": []}, prov)
    assert r["answer_footer"] == prov["footer"] and "copied exactly" in r["answer_footer_rule"]
    assert r["provenance"] is prov


def test_footer_failed_test():
    f = footer_for("test_failed", "2026-12-13")["footer"]
    assert f.startswith("Source: marts.fct_channel_margin_daily · Data through: 2026-12-13 · ⚠ Checks FAILED: 2/3 passed (failed: ")


def test_footer_unknown_when_dbt_never_ran(tmp_path):
    p = P.build(["marts.fct_order_margin"], None, {"data_cutoff": None}, data_quality_status(tmp_path, now=NOW))
    assert p["footer"] == "Source: marts.fct_order_margin · Data through: unknown · ⚠ Checks: unknown, dbt has not run"


@pytest.mark.parametrize("hours,text", [(0.2, "12 min ago"), (4, "4 h ago"), (47.6, "48 h ago"), (52.5, "2 days ago"),
                                        (None, "at an unknown time")])
def test_ago(hours, text):
    assert P.ago(hours) == text


# ------------------------------------------------------------------------------------------- MCP tools
YESTERDAY = (datetime.now(timezone.utc).date() - __import__("datetime").timedelta(days=1)).isoformat()

@pytest.fixture
def server(monkeypatch):
    pytest.importorskip("mcp")
    from analyst import mcp_server as S
    monkeypatch.setattr(S, "_dq_status", lambda: dq("ok"))
    monkeypatch.setattr(P, "_bigquery_fetch", lambda project, location: fake_fetch(
        {t: YESTERDAY for t in P.CUTOFF_EXPR}))
    return S


def test_query_metrics_returns_compiled_sql_and_footer(server, monkeypatch):
    sql = P.parse_explain(EXPLAIN)
    monkeypatch.setattr(server.tools, "query_metrics",
                        lambda *a, **k: {"rows": [{"net_revenue": "1"}], "row_count": 1, "sql": sql})
    r = server.query_metrics(["net_revenue"])
    p = r["provenance"]
    assert p["sql"] == sql and p["sources"] == ["marts.fct_channel_margin_daily"]
    assert p["data_cutoff"]["data_cutoff"] == YESTERDAY
    assert p["footer"].startswith(f"Source: marts.fct_channel_margin_daily · Data through: {YESTERDAY} · Checks: 3/3")
    assert "sql" not in r                       # the SQL lives in provenance only
    assert r["answer_footer"] == p["footer"]


def test_query_metrics_for_a_finished_month_is_not_flagged_stale(server, monkeypatch):
    monkeypatch.setattr(P, "_bigquery_fetch", lambda project, location: fake_fetch(
        {"marts.fct_channel_margin_daily": "2026-11-30"}))
    monkeypatch.setattr(server.tools, "query_metrics",
                        lambda *a, **k: {"rows": [], "row_count": 0, "sql": P.parse_explain(EXPLAIN)})
    r = server.query_metrics(["net_revenue"], start_time="2026-11-01", end_time="2026-11-30")
    assert "Data through: 2026-11-30 · Checks" in r["answer_footer"]


def test_mart_sql_returns_executed_sql_and_tables(server, monkeypatch):
    monkeypatch.setattr(server.tools, "guarded_sql", lambda *a, **k: {"rows": [], "row_count": 0})
    q = "select sku from marts.fct_order_line_margin l join marts.fct_order_margin o using (order_id);"
    p = server.mart_sql(q)["provenance"]
    assert p["sql"] == "select sku from marts.fct_order_line_margin l join marts.fct_order_margin o using (order_id)"
    assert p["sources"] == ["marts.fct_order_line_margin", "marts.fct_order_margin"]
    assert p["footer"].startswith("Source: marts.fct_order_line_margin, marts.fct_order_margin · ")


def test_errors_carry_no_provenance(server, monkeypatch):
    monkeypatch.setattr(server.tools, "guarded_sql", lambda *a, **k: {"error": "Only SELECT"})
    assert server.mart_sql("delete from marts.x") == {"error": "Only SELECT"}
