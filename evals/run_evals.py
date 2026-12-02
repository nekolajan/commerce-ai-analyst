"""Measure how accurately an AI agent answers business questions, with and without the semantic layer.

Two agents get the same 30 questions and the same model:
- raw:      can list and describe the raw source tables and run read-only SQL on them
            (what most "chat with your data" setups provide).
- semantic: searches approved metric definitions, queries them through MetricFlow and can
            drill down with read-only SQL on the cleaned marts.

Every answer is scored against the ground truth. The model only orchestrates; all numbers come
from tool results.

Usage:
    export ANTHROPIC_API_KEY=...
    python evals/run_evals.py                                # 10 core questions, both agents, Haiku
    python evals/run_evals.py --set all --model claude-sonnet-5-5   # all 30 questions, stronger model
    python evals/run_evals.py --questions q01,q27            # quick check
    python evals/run_evals.py --resume data/evals/results/<run>.jsonl  # finish an interrupted run
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analyst import tools  # noqa: E402

try:
    import anthropic
except ImportError:          # tests import score() without the SDK
    anthropic = None

# 10 questions that together cover every data problem (E1-E6) plus one control question without a
# planted problem. Default, so a run stays cheap; use --set all for the full 30.
CORE = ["q01", "q03", "q05", "q08", "q15", "q17", "q20", "q23", "q27", "q28"]

COMPANY = (
    "You are a data analyst at Hearth & Hollow, a US home & kitchen brand selling through its own webshop, "
    "Amazon (US, Canada, UK marketplaces) and wholesale accounts, advertising on Meta and Google. "
    "Reporting currency is USD; the reporting timezone is America/Los_Angeles. "
    "Answer the question with the tools. Base every number on tool results; never estimate. "
    "When you are done, call submit_answer exactly once with the final value.")

SUBMIT = {
    "name": "submit_answer",
    "description": "Submit the final answer. value: the number (USD amounts as plain numbers, percentages as "
                   "percent e.g. 12.5, ratios e.g. 1.25) or, for questions asking for a name or month, the text.",
    "input_schema": {"type": "object", "properties": {
        "value": {"type": ["number", "string"]},
        "explanation": {"type": "string", "description": "One sentence: which data/metric you used."}},
        "required": ["value", "explanation"]},
}

SEMANTIC_TOOLS = [
    {"name": "search_semantic",
     "description": "Find approved metric definitions (with owners and valid group-by options) for a question.",
     "input_schema": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}},
    {"name": "query_metrics",
     "description": ("Query approved metrics through the semantic layer. group_by values must come from "
                     "group_by_options, e.g. metric_time__month, channel_day__channel. where example: "
                     "\"{{ Dimension('channel_day__channel') }} = 'webshop'\". start_time/end_time are "
                     "inclusive dates YYYY-MM-DD. order_by e.g. [\"-cm3\"]."),
     "input_schema": {"type": "object", "properties": {
         "metrics": {"type": "array", "items": {"type": "string"}},
         "group_by": {"type": "array", "items": {"type": "string"}},
         "where": {"type": "string"}, "start_time": {"type": "string"}, "end_time": {"type": "string"},
         "order_by": {"type": "array", "items": {"type": "string"}}, "limit": {"type": "integer"}},
         "required": ["metrics"]}},
    {"name": "mart_sql",
     "description": ("Read-only BigQuery SQL over cleaned marts: marts.fct_order_margin (one row per order), "
                     "marts.fct_channel_margin_daily, marts.fct_ad_attribution_daily. Use only when metrics "
                     "cannot answer. Max 200 rows."),
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}},
    SUBMIT,
]

RAW_TOOLS = [
    {"name": "list_tables", "description": "List the tables in the raw dataset.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "describe_table", "description": "Columns and a 3-row sample of a raw table, e.g. raw.shopify__orders.",
     "input_schema": {"type": "object", "properties": {"table": {"type": "string"}}, "required": ["table"]}},
    {"name": "raw_sql",
     "description": "Read-only BigQuery SQL over the raw dataset (tables raw.*). Max 200 rows.",
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}},
    SUBMIT,
]


def make_executor(mode: str, project: str, location: str):
    layer = tools.SemanticLayer() if mode == "semantic" else None

    def run(name: str, args: dict):
        if name == "search_semantic":
            return tools.search_semantic(args["question"], layer)
        if name == "query_metrics":
            return tools.query_metrics(args["metrics"], args.get("group_by"), args.get("where"),
                                       args.get("start_time"), args.get("end_time"), args.get("order_by"),
                                       args.get("limit"))
        if name == "mart_sql":
            return tools.guarded_sql(args["sql"], ["marts"], project, location, "mart_sql")
        if name == "list_tables":
            return tools.list_tables("raw", project, location)
        if name == "describe_table":
            t = args["table"] if "." in args["table"] else f"raw.{args['table']}"
            if not t.startswith("raw."):
                return {"error": "Only raw tables are available."}
            return tools.describe_table(t, project, location)
        if name == "raw_sql":
            return tools.guarded_sql(args["sql"], ["raw"], project, location, "raw_sql")
        return {"error": f"Unknown tool {name}"}
    return run


def _cache_last_turn(messages: list[dict]):
    """Prompt caching: mark only the newest user turn, so each call re-reads the conversation from cache."""
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            for block in m["content"]:
                if isinstance(block, dict):
                    block.pop("cache_control", None)
    last = messages[-1]
    if isinstance(last["content"], str):
        last["content"] = [{"type": "text", "text": last["content"]}]
    last["content"][-1]["cache_control"] = {"type": "ephemeral"}


def ask(client, model: str, mode: str, item: dict, run_tool, max_turns: int) -> dict:
    messages = [{"role": "user", "content": item["question"]}]
    tool_defs = [dict(t) for t in (SEMANTIC_TOOLS if mode == "semantic" else RAW_TOOLS)]
    tool_defs[-1]["cache_control"] = {"type": "ephemeral"}          # cache system + tools
    calls, t0 = [], time.time()
    usage = {"input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "output_tokens": 0}
    answer = None
    for _ in range(max_turns):
        _cache_last_turn(messages)
        resp = client.messages.create(model=model, max_tokens=2000, system=COMPANY, tools=tool_defs,
                                      messages=messages)
        for k in usage:
            usage[k] += getattr(resp.usage, k, 0) or 0
        messages.append({"role": "assistant", "content": resp.content})
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            break
        results = []
        for u in uses:
            if u.name == "submit_answer":
                answer = u.input
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": "Answer recorded."})
                continue
            try:
                out = run_tool(u.name, u.input)
            except Exception as e:  # noqa: BLE001
                out = {"error": str(e)[:1000]}
            calls.append({"tool": u.name, "input": u.input, "error": out.get("error")})
            results.append({"type": "tool_result", "tool_use_id": u.id,
                            "content": json.dumps(out, default=str)[:8000]})
        messages.append({"role": "user", "content": results})
        if answer is not None:
            break
    return {"answer": answer, "tool_calls": calls, "usage": usage, "seconds": round(time.time() - t0, 1)}


def score(item: dict, answer: dict | None) -> bool:
    if not answer or answer.get("value") is None:
        return False
    v, exp = answer["value"], item["expected"]
    if item["answer_type"] == "category":
        return str(exp).strip().lower() in str(v).strip().lower()
    try:
        v = float(str(v).replace(",", "").replace("$", "").replace("%", "").strip())
    except ValueError:
        return False
    kind = item["answer_type"]
    if kind == "percent":                      # 0.1 percentage point; accept 0.284 for 28.4 %
        return abs(v - exp) <= 0.1 or abs(v * 100 - exp) <= 0.1
    if kind == "ratio":                        # e.g. ROAS rounded to two decimals
        return abs(v - exp) <= 0.01
    if item.get("unit") == "orders":           # counts must be exact
        return round(v) == round(exp)
    return abs(v - exp) <= abs(exp) * 0.001    # USD amounts: within 0.1 %


def _tokens_in(r: dict) -> int:
    u = r["usage"]
    return u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)


def summarize(results: list[dict]) -> str:
    import collections
    lines = ["| Agent | Correct | Accuracy | Avg tool calls | Avg seconds | Tokens (in/out) |", "|---|---:|---:|---:|---:|---:|"]
    by_trap = collections.defaultdict(lambda: collections.Counter())
    for mode in ("raw", "semantic"):
        rs = [r for r in results if r["mode"] == mode]
        if not rs:
            continue
        ok = sum(r["correct"] for r in rs)
        lines.append(f"| {mode} | {ok}/{len(rs)} | {ok / len(rs):.0%} | "
                     f"{sum(len(r['tool_calls']) for r in rs) / len(rs):.1f} | "
                     f"{sum(r['seconds'] for r in rs) / len(rs):.0f} | "
                     f"{sum(_tokens_in(r) for r in rs):,} / {sum(r['usage']['output_tokens'] for r in rs):,} |")
        for r in rs:
            for t in r["traps"] or ["none"]:
                by_trap[t][f"{mode}_n"] += 1
                by_trap[t][f"{mode}_ok"] += r["correct"]
    lines += ["", "| Data problem in the question | raw agent | semantic agent |", "|---|---:|---:|"]
    for t in sorted(by_trap):
        c = by_trap[t]
        cell = lambda m: f"{c[m + '_ok']}/{c[m + '_n']}" if c[m + "_n"] else "-"  # noqa: E731
        lines.append(f"| {t} | {cell('raw')} | {cell('semantic')} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["raw", "semantic", "both"], default="both")
    ap.add_argument("--model", default="claude-haiku-5-5",
                    help="Anthropic model id; the same model answers for both agents")
    ap.add_argument("--project", default="ai-project-20260601")
    ap.add_argument("--location", default="EU")
    ap.add_argument("--eval-set", default="data/evals/eval_set.json")
    ap.add_argument("--set", choices=["core", "all"], default="core",
                    help="core = 10 questions covering E1-E6 (default), all = 30")
    ap.add_argument("--questions", help="comma-separated ids, e.g. q01,q27 (overrides --set)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-turns", type=int, default=15)
    ap.add_argument("--resume", help="results .jsonl of an interrupted run; finished answers are skipped")
    args = ap.parse_args()

    client = anthropic.Anthropic()
    items = json.loads(Path(args.eval_set).read_text())
    if args.questions:
        wanted = set(args.questions.split(","))
        items = [i for i in items if i["id"] in wanted]
    elif args.set == "core":
        items = [i for i in items if i["id"] in CORE]
    modes = ["raw", "semantic"] if args.mode == "both" else [args.mode]

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = Path(args.resume) if args.resume else Path("data/evals/results") / f"{stamp}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    results = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
    done = {(r["mode"], r["id"]) for r in results}
    # Interleave agents per question, so a partial run still compares like with like.
    jobs = [(m, i) for i in items for m in modes if (m, i["id"]) not in done]
    if done:
        print(f"Resuming {out}: {len(done)} answers already done, {len(jobs)} to go.")
    executors = {m: make_executor(m, args.project, args.location) for m in modes}
    stop = threading.Event()
    lock = threading.Lock()

    def work(job):
        if stop.is_set():
            return None
        mode, item = job
        try:
            r = ask(client, args.model, mode, item, executors[mode], args.max_turns)
        except anthropic.APIStatusError as e:
            stop.set()
            print(f"API error, stopping (finished answers are saved): {e.message}", flush=True)
            return None
        ok = score(item, r["answer"])
        got = (r["answer"] or {}).get("value")
        print(f"{'OK  ' if ok else 'MISS'} {mode:<8} {item['id']}  expected {item['expected']!s:<14} got {got!s:<14} "
              f"({len(r['tool_calls'])} tool calls)", flush=True)
        row = {"mode": mode, **item, **r, "correct": ok}
        with lock:
            with out.open("a") as f:
                f.write(json.dumps(row, default=str) + "\n")
        return row

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results += [r for r in pool.map(work, jobs) if r]
    if stop.is_set():
        print(f"\nStopped early. Re-run with --resume {out} to finish.")

    summary = summarize(results)
    report = Path("reports/eval_results.md")
    report.parent.mkdir(exist_ok=True)
    n_q = len({r["id"] for r in results})
    report.write_text(f"# AI analyst accuracy: raw tables vs semantic layer\n\nModel: `{args.model}` · "
                      f"{n_q} questions · results {out.name}\n\n{summary}\n")
    print("\n" + summary + f"\n\nDetails: {out}\nReport: {report}")


if __name__ == "__main__":
    main()
