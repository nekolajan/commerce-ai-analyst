"""Render the Data Trust Audit as a client-ready Markdown report.

Usage:
    python scripts/audit_report.py --project ai-project-20260601
Writes reports/data_trust_audit.md and prints it.
"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from google.cloud import bigquery


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--location", default="EU")
    ap.add_argument("--company", default="Hearth & Hollow")
    ap.add_argument("--out", default="reports/data_trust_audit.md")
    args = ap.parse_args()
    client = bigquery.Client(project=args.project, location=args.location)

    checks = client.query(f"""
        select * from `{args.project}.audit.audit_data_trust_report`
        order by check_id, check_name
    """).to_dataframe()
    base = client.query(f"""
        select min(order_date) as first_day, max(order_date) as last_day,
               sum(net_revenue) as net_revenue, count(*) as orders
        from `{args.project}.marts.fct_order_margin`
    """).to_dataframe().iloc[0]

    sev = checks["severity"].value_counts()
    impact = checks["impact_usd"].astype(float).abs()
    misstated = impact[checks["impact_type"] == "misstatement"].sum()
    shifted = impact[checks["impact_type"] == "timing"].sum()
    lines = [
        f"# Data Trust Audit: {args.company}",
        "",
        f"Period {base.first_day} to {base.last_day} · {int(base.orders):,} orders · "
        f"net revenue ${float(base.net_revenue):,.0f} · generated {date.today()}",
        "",
        "## Summary",
        "",
        f"**{len(checks)} data problems found** ({sev.get('high', 0)} high, {sev.get('medium', 0)} medium, "
        f"{sev.get('low', 0)} low severity).",
        "",
        f"- **${misstated:,.0f} misstated:** totals that are wrong if the problems are ignored "
        "(inflated revenue, over-claimed ad revenue, overstated cost).",
        f"- **${shifted:,.0f} in the wrong period:** totals are right, but revenue lands on the wrong day "
        "or month, which distorts monthly results and daily ROAS.",
        "",
        "Each one changes a number that management uses to decide: revenue, margin or marketing budget.",
        "",
        "| ID | Problem | Type | Records affected | Impact (USD) | % of net revenue | Severity |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for r in checks.itertuples():
        share = "" if r.affected_share != r.affected_share or r.affected_share is None else f" ({r.affected_share:.1%})"
        lines.append(f"| {r.check_id} | {r.check_name} | {r.impact_type} | {int(r.affected_records):,}{share} | "
                     f"{float(r.impact_usd):,.0f} | {r.impact_share_of_net_revenue:.2%} | {r.severity} |")
    lines += ["", "## Findings", ""]
    for r in checks.itertuples():
        lines += [f"### {r.check_id}: {r.check_name}", "", r.finding, "", f"**Fix:** {r.recommendation}", ""]
    lines += [
        "## Method",
        "",
        "The audit runs as dbt models directly on the raw source exports (webshop, payments, Amazon, ERP, "
        "3PL, ad platforms), so it can be re-run on every load. Impacts are in USD at the daily rate of "
        "the transaction date; dates are in the company reporting timezone.",
        "",
    ]
    text = "\n".join(lines)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(text)
    print(f"\nWritten to {out}")


if __name__ == "__main__":
    main()
