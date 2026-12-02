"""Offline tests for the analyst tools: SQL guardrails, semantic search and answer scoring."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))

from analyst.tools import SemanticLayer, SqlGuardError, check_sql  # noqa: E402
from run_evals import score  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "semantic_manifest.json"


@pytest.mark.parametrize("sql", [
    "select * from raw.shopify__orders",
    "with o as (select * from `ai-project-20260601.raw.shopify__orders`) select count(*) from o",
    "select 'drop table' as note from raw.shopify__orders",
    "SELECT created_at FROM raw.shopify__orders AS o -- trailing comment",
])
def test_guard_allows_read_only(sql):
    assert check_sql(sql, ["raw"])


@pytest.mark.parametrize("sql,reason", [
    ("delete from raw.shopify__orders where true", "Only SELECT"),
    ("select 1 from raw.x; drop table raw.x", "one statement"),
    ("select * from marts.fct_order_margin", "not allowed"),
    ("select * from shopify__orders", "dataset.table"),
    ("with x as (select 1) select * from raw.a where exists (select 1) and 1=1 union all "
     "select * from raw.b; create table raw.c as select 1", "one statement"),
])
def test_guard_blocks(sql, reason):
    with pytest.raises(SqlGuardError, match=reason):
        check_sql(sql, ["raw"])


def test_semantic_search_finds_the_right_metric():
    layer = SemanticLayer(FIXTURE)
    assert layer.search("net revenue of the webshop")[0]["name"] == "net_revenue"
    assert layer.search("profit after advertising")[0]["name"] == "cm3"
    assert "roas" in [m["name"] for m in layer.search("actual ROAS of Meta")[:2]]
    assert "channel_day__channel" in layer.group_bys["cm3"]
    assert "campaign_day__platform" in layer.group_bys["roas"]


@pytest.mark.parametrize("answer_type,unit,expected,value,ok", [
    ("number", "USD", 420443.82, 420443.82, True),
    ("number", "USD", 420443.82, 420200, True),       # within 0.1 %
    ("number", "USD", 420443.82, 423449.87, False),   # 0.7 % off: wrong for finance
    ("number", "orders", 2471, "2,471", True),
    ("number", "orders", 2471, 2473, False),
    ("percent", "%", 28.4132, 28.4, True),
    ("percent", "%", 28.4132, 0.284, True),
    ("percent", "%", 28.4132, 28.7, False),
    ("ratio", "x", 4.3904, 4.39, True),
    ("ratio", "x", 4.3904, 4.62, False),
    ("category", "channel", "webshop", "Webshop", True),
    ("category", "month", "2025-12", "2025-11", False),
])
def test_scoring(answer_type, unit, expected, value, ok):
    assert score({"answer_type": answer_type, "unit": unit, "expected": expected}, {"value": value}) is ok
