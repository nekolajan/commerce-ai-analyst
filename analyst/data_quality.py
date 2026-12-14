"""Data quality status from dbt artifacts: can the numbers be trusted right now?

Reads two files from dbt/target, because dbt writes them separately:
    run_results.json  written by `dbt build` (or `dbt test`): model and test results
    sources.json      written by `dbt source freshness`: max _loaded_at per source

Freshness is re-evaluated against the current time with the thresholds dbt stored, so a
check that passed yesterday turns into a warning today without re-running dbt.
Missing or unreadable files never raise: the status becomes "unknown".
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_TARGET = Path(__file__).resolve().parents[1] / "dbt" / "target"
TEST_COMMANDS = {"build", "test"}
PERIOD_SECONDS = {"minute": 60, "hour": 3600, "day": 86400}
RANK = {"ok": 0, "warn": 1, "unknown": 2, "fail": 3}


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _hours(delta_seconds: float) -> float:
    return round(delta_seconds / 3600, 1)


def _load(path: Path) -> tuple[dict | None, str | None]:
    if not path.exists():
        return None, f"{path.name} not found"
    try:
        return json.loads(path.read_text()), None
    except (OSError, ValueError) as e:
        return None, f"{path.name} unreadable: {e}"


def _short_name(unique_id: str) -> str:
    """test.project.not_null_orders_id.1a2b3c -> not_null_orders_id"""
    parts = unique_id.split(".")
    if len(parts) >= 4 and len(parts[-1]) == 10 and parts[-1].isalnum():
        parts = parts[:-1]
    return ".".join(parts[2:]) or unique_id


def _worst(statuses) -> str:
    return max(statuses, key=RANK.__getitem__, default="ok")


def _tests_part(run_results: dict | None, error: str | None, now: datetime) -> dict:
    if run_results is None:
        return {"status": "unknown", "note": f"{error}: run `dbt build`"}
    command = (run_results.get("args") or {}).get("which", "?")
    meta = run_results.get("metadata") or {}
    finished = _parse_ts(meta.get("generated_at"))
    started = _parse_ts(meta.get("invocation_started_at")) or finished
    part = {
        "command": f"dbt {command}",
        "last_run_at": finished.isoformat() if finished else None,
        "age_hours": _hours((now - finished).total_seconds()) if finished else None,
        "_started": started,
    }
    if command not in TEST_COMMANDS:
        part.update(status="unknown",
                    note=f"run_results.json comes from `dbt {command}`, which runs no tests: run `dbt build`")
        return part

    results = run_results.get("results") or []
    tests = [r for r in results if r.get("unique_id", "").startswith(("test.", "unit_test."))]
    models = [r for r in results if r.get("unique_id", "").startswith(("model.", "seed.", "snapshot."))]
    failed = [{"test": _short_name(r["unique_id"]), "status": r.get("status"),
               "failures": r.get("failures"), "message": r.get("message")}
              for r in tests if r.get("status") in ("fail", "error", "warn")]
    model_errors = [_short_name(r["unique_id"]) for r in models if r.get("status") == "error"]
    skipped = sum(r.get("status") == "skipped" for r in results)

    if any(f["status"] in ("fail", "error") for f in failed) or model_errors:
        status = "fail"
    elif failed or skipped:
        status = "warn"
    elif not tests:
        status = "unknown"
    else:
        status = "ok"
    part.update(status=status,
                tests_passed=sum(r.get("status") == "pass" for r in tests),
                tests_total=len(tests),
                failed_tests=failed)
    if model_errors:
        part["failed_models"] = model_errors
    if skipped:
        part["skipped"] = skipped
    if not tests:
        part["note"] = "no tests in the last run"
    return part


def _threshold_seconds(t: dict | None) -> float | None:
    if not t or not t.get("count") or t.get("period") not in PERIOD_SECONDS:
        return None
    return t["count"] * PERIOD_SECONDS[t["period"]]


def _expected_sources(target: Path) -> set[str]:
    """Sources with a freshness threshold in manifest.json (empty set if unavailable)."""
    manifest, _ = _load(target / "manifest.json")
    out = set()
    for uid, src in ((manifest or {}).get("sources") or {}).items():
        f = src.get("freshness") or {}
        if _threshold_seconds(f.get("warn_after")) or _threshold_seconds(f.get("error_after")):
            out.add(uid)
    return out


def _freshness_part(sources: dict | None, error: str | None, expected: set[str], now: datetime) -> dict:
    if sources is None:
        return {"status": "unknown", "note": f"{error}: run `dbt source freshness`"}
    checked = _parse_ts((sources.get("metadata") or {}).get("generated_at"))
    rows, seen = [], set()
    for r in sources.get("results") or []:
        uid = r.get("unique_id", "?")
        seen.add(uid)
        name = uid.split(".", 2)[-1]
        if r.get("status") == "runtime error":
            rows.append({"source": name, "status": "error", "note": str(r.get("error"))[:200]})
            continue
        loaded = _parse_ts(r.get("max_loaded_at"))
        crit = r.get("criteria") or {}
        warn_s, error_s = _threshold_seconds(crit.get("warn_after")), _threshold_seconds(crit.get("error_after"))
        age = (now - loaded).total_seconds() if loaded else None
        if age is None:
            state = "error"
        elif error_s and age > error_s:
            state = "error"
        elif warn_s and age > warn_s:
            state = "warn"
        else:
            state = "ok"
        rows.append({"source": name, "status": state,
                     "last_loaded_at": loaded.isoformat() if loaded else None,
                     "age_hours": _hours(age) if age is not None else None,
                     "warn_after_hours": _hours(warn_s) if warn_s else None,
                     "error_after_hours": _hours(error_s) if error_s else None})
    for uid in sorted(expected - seen):
        rows.append({"source": uid.split(".", 2)[-1], "status": "unknown",
                     "note": "not in sources.json (freshness query failed or source added since)"})

    states = [r["status"] for r in rows]
    status = ("fail" if "error" in states else
              "warn" if "warn" in states or "unknown" in states else
              "ok" if rows else "unknown")
    newest = max((_parse_ts(r.get("last_loaded_at")) for r in rows if r.get("last_loaded_at")), default=None)
    return {"status": status,
            "checked_at": checked.isoformat() if checked else None,
            "sources": rows,
            "_newest_load": newest}


def data_quality_status(target_dir: str | Path | None = None, now: datetime | None = None) -> dict:
    target = Path(target_dir or os.environ.get("DBT_TARGET_DIR") or DEFAULT_TARGET)
    now = now or datetime.now(timezone.utc)
    run_results, rr_err = _load(target / "run_results.json")
    sources, src_err = _load(target / "sources.json")

    if run_results is None and sources is None:
        return {"status": "unknown",
                "summary": "status unknown, dbt has not run (no run_results.json or sources.json)",
                "checked_at": now.isoformat()}

    tests = _tests_part(run_results, rr_err, now)
    fresh = _freshness_part(sources, src_err, _expected_sources(target), now)
    notes = [p["note"] for p in (tests, fresh) if p.get("note")]

    started, newest = tests.pop("_started", None), fresh.pop("_newest_load", None)
    extra = "ok"
    if started and newest and newest > started:
        extra = "warn"
        notes.append("raw data were loaded after the last dbt build: marts do not include the latest load yet")

    status = _worst([tests["status"], fresh["status"], extra])

    # one line Claude can attach to an answer
    bits = []
    if "tests_total" in tests:
        bits.append(f"data checks {tests['tests_passed']}/{tests['tests_total']} passed")
    else:
        bits.append("data checks unknown")
    if tests.get("age_hours") is not None:
        bits.append(f"last dbt run {tests['age_hours']} h ago")
    for r in fresh.get("sources", []):
        if r["status"] != "ok":
            age = f" (loaded {r['age_hours']} h ago)" if r.get("age_hours") is not None else ""
            bits.append(f"{r['source']}: {r['status']}{age}")
    if fresh.get("sources") and all(r["status"] == "ok" for r in fresh["sources"]):
        bits.append("sources fresh")
    if fresh["status"] == "unknown" and not fresh.get("sources"):
        bits.append("freshness unknown")

    return {"status": status,
            "summary": f"{status.upper()}: " + ", ".join(bits),
            "tests": tests,
            "freshness": fresh,
            "notes": notes,
            "checked_at": now.isoformat()}


if __name__ == "__main__":
    print(json.dumps(data_quality_status(), indent=2, default=str))
