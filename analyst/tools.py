"""Tools for the AI analyst.

Two tool sets are compared in the evaluation:

- semantic: search_semantic -> query_metrics (MetricFlow over approved metric definitions),
            plus guarded_sql over the cleaned marts for drill-downs.
- raw:      list_tables / describe_table / guarded_sql over the raw source exports only,
            which is what most "chat with your data" setups give an agent.

Every tool is plain Python so the same functions back the MCP server (analyst/mcp_server.py)
and the evaluation runner (evals/run_evals.py). The model orchestrates and explains;
the numbers always come from the warehouse.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DBT_DIR = ROOT / "dbt"
LOG_PATH = ROOT / "logs" / "analyst_queries.jsonl"
MAX_ROWS = 200


def _mf_binary() -> str:
    """MetricFlow CLI from the same virtualenv; Claude Desktop starts servers with a minimal PATH."""
    local = Path(sys.executable).parent / "mf"
    return str(local) if local.exists() else (shutil.which("mf") or "mf")


MAX_BYTES = 2 * 1024 ** 3          # dry-run cost guard: 2 GB scanned per query
TIME_GRAINS = ["day", "week", "month", "quarter", "year"]
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|create|drop|alter|truncate|grant|revoke|call|execute|export|load|"
    r"declare|set|begin|commit|rollback)\b", re.I)


def _log(event: dict):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    event = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **event}
    with LOG_PATH.open("a") as f:
        f.write(json.dumps(event, default=str) + "\n")


# --------------------------------------------------------------------------- semantic layer
@dataclass
class SemanticLayer:
    """Index over dbt's semantic_manifest.json: metrics, their descriptions and valid group-bys."""
    manifest_path: Path = DBT_DIR / "target" / "semantic_manifest.json"
    metrics: dict = field(default_factory=dict)
    group_bys: dict = field(default_factory=dict)      # metric -> list of valid group-by names

    def __post_init__(self):
        m = json.loads(Path(self.manifest_path).read_text())
        measure_model = {}
        model_dims = {}
        for sm in m["semantic_models"]:
            primary = next((e["name"] for e in sm["entities"] if e["type"] == "primary"), sm["name"])
            dims = []
            for d in sm["dimensions"]:
                if d["type"] == "time":
                    dims += [f"{primary}__{d['name']}__{g}" for g in TIME_GRAINS]
                else:
                    dims.append({"name": f"{primary}__{d['name']}", "description": d.get("description") or ""})
            model_dims[sm["name"]] = dims
            for ms in sm["measures"]:
                measure_model[ms["name"]] = sm["name"]
        for met in m["metrics"]:
            models = {measure_model[i["name"]] for i in met["type_params"].get("input_measures") or []
                      if i["name"] in measure_model}
            dims = [f"metric_time__{g}" for g in TIME_GRAINS]
            for model in sorted(models):
                dims += [d["name"] for d in model_dims[model] if isinstance(d, dict)]
            self.metrics[met["name"]] = {
                "name": met["name"], "label": met.get("label") or met["name"], "type": met["type"],
                "description": " ".join((met.get("description") or "").split()),
                "owner": ((met.get("config") or {}).get("meta") or {}).get("owner"),
                "semantic_models": sorted(models),
            }
            self.group_bys[met["name"]] = dims

    def search(self, query: str, limit: int = 6) -> list[dict]:
        words = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2}
        scored = []
        for name, met in self.metrics.items():
            text = f"{name.replace('_', ' ')} {met['label']} {met['description']}".lower()
            score = sum(3 if w in name else 1 for w in words if w in text)
            if score:
                scored.append((score, name))
        scored.sort(key=lambda x: (-x[0], x[1]))
        names = [n for _, n in scored[:limit]] or list(self.metrics)[:limit]
        return [{**self.metrics[n], "group_by_options": self.group_bys[n]} for n in names]


def search_semantic(query: str, layer: SemanticLayer | None = None) -> dict:
    """Find approved metrics for a business question, with their definitions and valid group-bys."""
    layer = layer or SemanticLayer()
    return {
        "metrics": layer.search(query),
        "how_to_query": (
            "Call query_metrics with metric names and group_by values from group_by_options. "
            "Time: use metric_time__month etc. and start_time/end_time (YYYY-MM-DD, inclusive). "
            "Filter example: {{ Dimension('channel_day__channel') }} = 'webshop'."),
    }


def query_metrics(metrics: list[str], group_by: list[str] | None = None, where: str | None = None,
                  start_time: str | None = None, end_time: str | None = None,
                  order_by: list[str] | None = None, limit: int | None = None,
                  show_sql: bool = False) -> dict:
    """Query approved metrics through MetricFlow (dbt Semantic Layer)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "result.csv"
        cmd = [_mf_binary(), "query", "--metrics", ",".join(metrics)]
        if group_by:
            cmd += ["--group-by", ",".join(group_by)]
        if where:
            cmd += ["--where", where]
        if start_time:
            cmd += ["--start-time", start_time]
        if end_time:
            cmd += ["--end-time", end_time]
        if order_by:
            cmd += ["--order", ",".join(order_by)]
        cmd += ["--limit", str(min(limit or MAX_ROWS, MAX_ROWS))]
        env = {**os.environ, "DBT_PROFILES_DIR": str(DBT_DIR)}
        t0 = time.time()
        res = subprocess.run(cmd + ["--csv", str(out)], cwd=DBT_DIR, env=env, capture_output=True, text=True,
                             timeout=180)
        result = {"metrics": metrics, "group_by": group_by or [], "where": where,
                  "start_time": start_time, "end_time": end_time}
        if res.returncode != 0 or not out.exists():
            err = (res.stderr or res.stdout).strip().splitlines()
            result["error"] = "\n".join(err[-15:])
        else:
            with out.open() as f:
                rows = list(csv.DictReader(f))
            result["rows"] = rows
            result["row_count"] = len(rows)
        if show_sql and "error" not in result:
            from analyst.provenance import parse_explain
            ex = subprocess.run(cmd + ["--explain"], cwd=DBT_DIR, env=env, capture_output=True, text=True,
                                timeout=180)
            result["sql"] = parse_explain(ex.stdout) or ex.stdout[-4000:]
        _log({"tool": "query_metrics", "args": result | {"rows": None}, "ok": "error" not in result,
              "seconds": round(time.time() - t0, 2)})
        return result


# --------------------------------------------------------------------------- guarded SQL
class SqlGuardError(ValueError):
    pass


def check_sql(sql: str, allowed_datasets: list[str]) -> str:
    """Allow a single read-only SELECT that only touches the allowed datasets."""
    body = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip().rstrip(";").strip()
    if ";" in body:
        raise SqlGuardError("Only one statement is allowed.")
    if not re.match(r"^(select|with)\b", body, re.I):
        raise SqlGuardError("Only SELECT (or WITH ... SELECT) queries are allowed.")
    if FORBIDDEN.search(re.sub(r"'[^']*'", "''", body)):
        raise SqlGuardError("Query contains a forbidden keyword; only read-only queries are allowed.")
    refs = re.findall(r"`?(?:[\w-]+\.)?`?(\w+)`?\.`?(\w+)`?", body)
    datasets = {d.lower() for d, _ in refs if not d.isdigit()}
    known = {"raw", "staging", "intermediate", "marts", "audit"}
    used = datasets & known
    if not used:
        raise SqlGuardError(f"Reference tables as dataset.table; allowed datasets: {', '.join(allowed_datasets)}.")
    bad = used - set(allowed_datasets)
    if bad:
        raise SqlGuardError(f"Dataset(s) not allowed here: {', '.join(sorted(bad))}. "
                            f"Allowed: {', '.join(allowed_datasets)}.")
    return body


def guarded_sql(sql: str, allowed_datasets: list[str], project: str, location: str = "EU",
                tool_name: str = "guarded_sql") -> dict:
    """Run a read-only query with a dataset allowlist, a dry-run cost cap, a row cap and a log entry."""
    from google.cloud import bigquery
    try:
        body = check_sql(sql, allowed_datasets)
    except SqlGuardError as e:
        _log({"tool": tool_name, "sql": sql, "ok": False, "error": str(e)})
        return {"error": str(e)}
    client = bigquery.Client(project=project, location=location)
    job_config = bigquery.QueryJobConfig(default_dataset=f"{project}.{allowed_datasets[0]}",
                                         labels={"app": "commerce-ai-analyst", "tool": tool_name})
    try:
        dry = client.query(body, job_config=bigquery.QueryJobConfig(
            dry_run=True, use_query_cache=False, default_dataset=job_config.default_dataset))
        if dry.total_bytes_processed and dry.total_bytes_processed > MAX_BYTES:
            raise SqlGuardError(f"Query would scan {dry.total_bytes_processed / 1e9:.1f} GB (limit 2 GB).")
        t0 = time.time()
        rows = [dict(r) for r in client.query(body, job_config=job_config).result(max_results=MAX_ROWS)]
    except Exception as e:  # noqa: BLE001 - errors go back to the agent as text
        _log({"tool": tool_name, "sql": body, "ok": False, "error": str(e)[:500]})
        return {"error": str(e)[:1500]}
    _log({"tool": tool_name, "sql": body, "ok": True, "rows": len(rows), "seconds": round(time.time() - t0, 2)})
    return {"rows": rows, "row_count": len(rows), "truncated": len(rows) == MAX_ROWS}


def list_tables(dataset: str, project: str, location: str = "EU") -> dict:
    from google.cloud import bigquery
    client = bigquery.Client(project=project, location=location)
    return {"dataset": dataset, "tables": sorted(t.table_id for t in client.list_tables(f"{project}.{dataset}"))}


def describe_table(table: str, project: str, location: str = "EU") -> dict:
    """Columns and a 3-row sample of dataset.table."""
    from google.cloud import bigquery
    client = bigquery.Client(project=project, location=location)
    t = client.get_table(f"{project}.{table}")
    sample = [dict(r) for r in client.list_rows(t, max_results=3)]
    return {"table": table, "rows": t.num_rows,
            "columns": [{"name": f.name, "type": f.field_type, "description": f.description} for f in t.schema],
            "sample": sample}
