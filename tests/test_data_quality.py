"""Offline tests for data_quality_status, on fixture dbt artifacts (tests/fixtures/dq)."""
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analyst.data_quality import data_quality_status  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "dq"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def status(case_dir):
    return data_quality_status(case_dir, now=NOW)


def by_source(result):
    return {r["source"]: r for r in result["freshness"]["sources"]}


def test_all_passed():
    r = status(FIX / "ok")
    assert r["status"] == "ok"
    assert (r["tests"]["tests_passed"], r["tests"]["tests_total"]) == (3, 3)
    assert r["tests"]["failed_tests"] == []
    assert r["tests"]["age_hours"] == 4.0
    assert {s["status"] for s in r["freshness"]["sources"]} == {"ok"}
    assert by_source(r)["raw.shopify__orders"]["age_hours"] == 4.5
    assert r["summary"] == "OK: data checks 3/3 passed, last dbt run 4.0 h ago, sources fresh"


def test_failed_test():
    r = status(FIX / "test_failed")
    assert r["status"] == "fail"
    assert (r["tests"]["tests_passed"], r["tests"]["tests_total"]) == (2, 3)
    [failed] = r["tests"]["failed_tests"]
    assert failed["test"] == "assert_no_orders_lost_in_intermediate"
    assert failed["failures"] == 3
    assert "2/3 passed" in r["summary"]


def test_stale_data_is_rechecked_against_now():
    # dbt stored "pass" for every source yesterday; at NOW orders are 52.5 h old, ads 30 h
    r = status(FIX / "stale")
    src = by_source(r)
    assert src["raw.shopify__orders"]["status"] == "error"
    assert src["raw.shopify__orders"]["age_hours"] == 52.5
    assert src["raw.meta_ads__campaign_daily"]["status"] == "warn"
    assert r["freshness"]["status"] == "fail"
    assert r["tests"]["status"] == "ok"
    assert r["status"] == "fail"
    assert "raw.shopify__orders: error (loaded 52.5 h ago)" in r["summary"]


def test_only_warnings_give_warn(tmp_path):
    shutil.copy(FIX / "stale" / "run_results.json", tmp_path)
    data = json.loads((FIX / "stale" / "sources.json").read_text())
    data["results"] = [x for x in data["results"] if "ads" in x["unique_id"]]
    (tmp_path / "sources.json").write_text(json.dumps(data))
    assert status(tmp_path)["status"] == "warn"


def test_missing_files_do_not_raise(tmp_path):
    r = status(tmp_path)
    assert r["status"] == "unknown"
    assert "dbt has not run" in r["summary"]


def test_missing_sources_json(tmp_path):
    shutil.copy(FIX / "ok" / "run_results.json", tmp_path)
    r = status(tmp_path)
    assert r["status"] == "unknown"
    assert r["tests"]["tests_total"] == 3
    assert any("dbt source freshness" in n for n in r["notes"])


def test_missing_run_results(tmp_path):
    shutil.copy(FIX / "ok" / "sources.json", tmp_path)
    r = status(tmp_path)
    assert r["status"] == "unknown"
    assert any("dbt build" in n for n in r["notes"])


def test_run_results_from_compile_does_not_count_as_tests(tmp_path):
    shutil.copy(FIX / "ok" / "sources.json", tmp_path)
    data = json.loads((FIX / "ok" / "run_results.json").read_text())
    data["args"]["which"] = "compile"
    (tmp_path / "run_results.json").write_text(json.dumps(data))
    r = status(tmp_path)
    assert r["status"] == "unknown"
    assert "dbt compile" in r["tests"]["note"]


def test_corrupt_file_does_not_raise(tmp_path):
    (tmp_path / "run_results.json").write_text("{not json")
    shutil.copy(FIX / "ok" / "sources.json", tmp_path)
    assert status(tmp_path)["status"] == "unknown"


def test_load_after_build_warns(tmp_path):
    data = json.loads((FIX / "ok" / "run_results.json").read_text())
    data["metadata"]["invocation_started_at"] = "2026-12-14T07:00:00Z"   # before the 07:30 load
    (tmp_path / "run_results.json").write_text(json.dumps(data))
    shutil.copy(FIX / "ok" / "sources.json", tmp_path)
    r = status(tmp_path)
    assert r["status"] == "warn"
    assert any("loaded after the last dbt build" in n for n in r["notes"])


def test_source_missing_from_sources_json_is_flagged(tmp_path):
    shutil.copy(FIX / "ok" / "run_results.json", tmp_path)
    shutil.copy(FIX / "ok" / "sources.json", tmp_path)
    manifest = {"sources": {"source.commerce_ai_analyst.raw.amazon__settlements": {
        "freshness": {"warn_after": {"count": 24, "period": "hour"}, "error_after": {"count": None, "period": None}}}}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    r = status(tmp_path)
    assert by_source(r)["raw.amazon__settlements"]["status"] == "unknown"
    assert r["status"] == "warn"
