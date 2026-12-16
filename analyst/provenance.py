"""Provenance for every analytical answer: where the number came from and whether to trust it.

Each MCP tool that returns numbers attaches a `provenance` block:

    sources       tables the query read (dataset.table)
    sql           the SQL that ran (compiled by MetricFlow, or the guarded SQL as executed)
    data_cutoff   the latest event date in those tables, its age and whether it is stale
    data_quality  the result of data_quality_status, trimmed to what an answer needs
    footer        one line Claude ends the answer with:
                  Source: <tables> · Data through: <cutoff> · Checks: N/N passed, last run X ago

The footer is built here, not by the model, so it is the same every time and can be tested.
Nothing in this module changes a number: it only describes the query that produced it.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
SEMANTIC_MANIFEST = ROOT / "dbt" / "target" / "semantic_manifest.json"
RUN_RESULTS = ROOT / "dbt" / "target" / "run_results.json"

KNOWN_DATASETS = {"raw", "staging", "intermediate", "marts", "audit"}
CUTOFF_STALE_DAYS = 2          # data older than 2 days counts as stale for a daily business
CACHE_SECONDS = 600            # max-date lookups are cached for 10 minutes or until the next dbt run

# How to find the latest event date in each table the analyst can read.
CUTOFF_EXPR = {
    "marts.fct_order_margin": "max(order_date)",
    "marts.fct_order_line_margin": "max(order_date)",
    "marts.fct_channel_margin_daily": "max(date)",
    "marts.fct_ad_attribution_daily": "max(date)",
    "marts.fct_customer_cohorts":
        "last_day(max(date_add(cohort_month, interval months_since_first_order month)))",
    "marts.dim_wholesale_accounts": "max(last_invoice_date)",
    "audit.audit_issues_daily": "max(date)",
    "audit.audit_data_trust_report": "max(last_seen)",
}

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_cache: dict[str, tuple[str | None, float, float]] = {}     # table -> (cutoff, fetched_at, run_results mtime)


# ------------------------------------------------------------------------------------------- SQL and sources
def parse_explain(output: str) -> str | None:
    """The SQL from `mf query --explain` output, without spinners, emoji lines or colour codes."""
    text = _ANSI.sub("", output or "")
    marker = re.search(r"^.*\bSQL\b.*:\s*$", text, re.M)
    if not marker:
        return None
    sql = text[marker.end():].strip()
    return sql or None


def tables_in_sql(sql: str | None) -> list[str]:
    """dataset.table references in a query, in order of first use (project prefix dropped)."""
    out: list[str] = []
    for token in re.findall(r"[`\w.-]+", sql or ""):
        parts = [p for p in token.replace("`", "").split(".") if p]
        if len(parts) < 2:
            continue
        dataset, table = parts[-2].lower(), parts[-1]
        if dataset in KNOWN_DATASETS and table.upper() != "INFORMATION_SCHEMA":
            ref = f"{dataset}.{table}"
            if ref not in out:
                out.append(ref)
    return out


def semantic_sources(metrics: list[str], manifest_path: str | Path = SEMANTIC_MANIFEST) -> dict:
    """Semantic models and their tables behind a list of metrics (from semantic_manifest.json).

    Used when the compiled SQL is not available, and to name the semantic models in the answer.
    """
    try:
        m = json.loads(Path(manifest_path).read_text())
    except (OSError, ValueError):
        return {"semantic_models": [], "tables": []}
    measure_model = {ms["name"]: sm for sm in m.get("semantic_models", []) for ms in sm.get("measures", [])}
    metric_by_name = {x["name"]: x for x in m.get("metrics", [])}
    models: dict[str, str] = {}
    for name in metrics:
        met = metric_by_name.get(name)
        if not met:
            continue
        for inp in (met.get("type_params") or {}).get("input_measures") or []:
            sm = measure_model.get(inp["name"])
            if sm:
                rel = sm.get("node_relation") or {}
                models[sm["name"]] = f"{rel.get('schema_name')}.{rel.get('alias')}"
    return {"semantic_models": sorted(models), "tables": sorted(set(models.values()))}


# ------------------------------------------------------------------------------------------- data cutoff
def _bigquery_fetch(project: str, location: str) -> Callable[[list[str]], dict[str, str | None]]:
    def fetch(tables: list[str]) -> dict[str, str | None]:
        from google.cloud import bigquery
        parts = [f"select '{t}' as t, cast({CUTOFF_EXPR[t]} as string) as d from `{project}.{t}`" for t in tables]
        client = bigquery.Client(project=project, location=location)
        return {r["t"]: r["d"] for r in client.query(" union all ".join(parts)).result()}
    return fetch


def _run_mtime() -> float:
    try:
        return RUN_RESULTS.stat().st_mtime
    except OSError:
        return 0.0


def period_end(sql: str | None, end_time: str | None = None) -> str | None:
    """Last day the question asks about: end_time if given, else the latest date literal in the SQL.

    A literal compared with '<' (e.g. order_date < '2026-12-01') is exclusive, so its day before
    is the period end. Without any date the question is open-ended (e.g. "last 30 days").
    """
    if end_time:
        return str(end_time)[:10]
    best = None
    for op, lit in re.findall(r"(<=|<|>=|>|=|between|and)?\s*'(\d{4}-\d{2}-\d{2})", sql or "", re.I):
        d = date.fromisoformat(lit)
        if op == "<":
            d = date.fromordinal(d.toordinal() - 1)
        best = max(best, d) if best else d
    return best.isoformat() if best else None


def data_cutoff(tables: list[str], fetch: Callable[[list[str]], dict] | None = None,
                project: str = "", location: str = "EU", today: date | None = None,
                asked_through: str | None = None) -> dict:
    """Latest event date across the queried tables.

    data_cutoff is the earliest of the tables' latest dates: an answer that combines tables is
    only complete up to the table that ends first. Unknown tables are listed, not guessed.
    Stale means the data end more than CUTOFF_STALE_DAYS ago AND before the period the question
    asks about (asked_through): November figures are complete when the data run through 30 Nov,
    however long ago that was.
    """
    today = today or datetime.now(timezone.utc).date()
    known = [t for t in tables if t in CUTOFF_EXPR]
    by_table: dict[str, str | None] = {}
    missing, mtime, now_s = [], _run_mtime(), time.time()
    for t in known:
        hit = _cache.get(t)
        if hit and now_s - hit[1] < CACHE_SECONDS and hit[2] == mtime:
            by_table[t] = hit[0]
        else:
            missing.append(t)
    error = None
    if missing:
        try:
            got = (fetch or _bigquery_fetch(project, location))(missing)
            for t in missing:
                by_table[t] = got.get(t)
                _cache[t] = (got.get(t), now_s, mtime)
        except Exception as e:  # noqa: BLE001 - a failed lookup must not break the answer
            error = str(e)[:200]
    dates = [d for d in by_table.values() if d]
    cutoff = min(dates)[:10] if dates else None
    age = (today - date.fromisoformat(cutoff)).days if cutoff else None
    covers = bool(cutoff and asked_through and cutoff >= asked_through)
    out = {"data_cutoff": cutoff, "age_days": age, "asked_through": asked_through, "covers_period": covers,
           "stale": bool(age is not None and age > CUTOFF_STALE_DAYS and not covers), "by_table": by_table}
    if [t for t in tables if t not in CUTOFF_EXPR]:
        out["no_cutoff_for"] = [t for t in tables if t not in CUTOFF_EXPR]
    if error:
        out["error"] = error
    return out


def clear_cache():
    _cache.clear()


# ------------------------------------------------------------------------------------------- footer
def ago(hours: float | None) -> str:
    if hours is None:
        return "at an unknown time"
    if hours < 1:
        return f"{max(1, round(hours * 60))} min ago"
    if hours < 48:
        return f"{round(hours)} h ago"
    return f"{round(hours / 24)} days ago"


def checks_text(dq: dict) -> str:
    """'Checks: 45/45 passed, last run 2 h ago', or the same with a warning and the reason."""
    tests, fresh = dq.get("tests") or {}, dq.get("freshness") or {}
    status = dq.get("status", "unknown")
    if "tests_total" in tests:
        text = f"{tests['tests_passed']}/{tests['tests_total']} passed"
        bad = [t["test"] for t in tests.get("failed_tests") or [] if t.get("status") in ("fail", "error")]
        bad += [f"model {m}" for m in tests.get("failed_models") or []]
        if bad:
            text += f" (failed: {', '.join(bad[:3])}{', …' if len(bad) > 3 else ''})"
    else:
        text = "tests unknown"
    text += f", last run {ago(tests.get('age_hours'))}" if tests.get("age_hours") is not None else ""
    reasons = []
    late = [s for s in fresh.get("sources") or [] if s.get("status") not in ("ok", None)]
    if late:
        names = ", ".join(s["source"].split(".")[-1] for s in late)
        worst = max((s.get("age_hours") or 0) for s in late)
        reasons.append(f"stale sources: {names} (loaded {ago(worst)})")
    elif fresh.get("status") == "unknown":
        reasons.append("freshness unknown")
    if any("loaded after the last dbt build" in n for n in dq.get("notes") or []):
        reasons.append("marts miss the latest load")
    if status == "unknown" and "tests_total" not in tests and not fresh.get("sources"):
        return "⚠ Checks: unknown, dbt has not run"
    if status == "ok":
        return f"Checks: {text}"
    # name the cause: failed tests are "FAILED"; stale or unknown sources are a plain warning
    head = "⚠ Checks FAILED" if "(failed:" in text else "⚠ Checks"
    return f"{head}: {text}" + (f"; {'; '.join(reasons)}" if reasons else "")


def footer(sources: list[str], cutoff: dict, dq: dict) -> str:
    src = ", ".join(sources) if sources else "unknown"
    if cutoff.get("data_cutoff"):
        through = cutoff["data_cutoff"]
        if cutoff.get("stale"):
            through = f"⚠ {through} ({cutoff['age_days']} days ago)"
    else:
        through = "unknown"
    return f"Source: {src} · Data through: {through} · {checks_text(dq)}"


def trim_quality(dq: dict) -> dict:
    tests, fresh = dq.get("tests") or {}, dq.get("freshness") or {}
    return {"status": dq.get("status"), "summary": dq.get("summary"),
            "tests_passed": tests.get("tests_passed"), "tests_total": tests.get("tests_total"),
            "failed_tests": [t["test"] for t in tests.get("failed_tests") or []],
            "last_run_at": tests.get("last_run_at"), "last_run_age_hours": tests.get("age_hours"),
            "freshness": fresh.get("status"),
            "stale_sources": [s["source"] for s in fresh.get("sources") or [] if s.get("status") != "ok"],
            "notes": dq.get("notes") or []}


FOOTER_RULE = ("End your answer with this footer as its last line, copied exactly, including any ⚠. "
               "If you combine several tool results, write one footer: every table once, the earliest "
               "Data through, the Checks part of the latest result.")


def build(sources: list[str], sql: str | None, cutoff: dict, dq: dict, **extra) -> dict:
    return {"sources": sources, **extra, "sql": sql, "data_cutoff": cutoff,
            "data_quality": trim_quality(dq), "footer": footer(sources, cutoff, dq)}


def attach(result: dict, prov: dict) -> dict:
    """Put the footer and the rule for it next to the rows, where the model reads first."""
    result["answer_footer"] = prov["footer"]
    result["answer_footer_rule"] = FOOTER_RULE
    result["provenance"] = prov
    return result
