"""Build the evaluation set: 30 business questions with correct answers from the ground truth.

Each question is tagged with the data problems (E1-E6) an agent must handle to get it right.
Answers are computed, never typed by hand, so they always match the generated data.

Usage:
    python evals/build_eval_set.py            # reads data/ground_truth, writes data/evals/eval_set.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

YEAR_2025 = ("2025-01", "2025-12")
YTD_2026 = ("2026-01", "2026-11")


def build(truth_dir: Path) -> list[dict]:
    m = pd.read_csv(truth_dir / "monthly_by_channel.csv")
    d = pd.read_csv(truth_dir / "daily_by_channel.csv")
    a = pd.read_csv(truth_dir / "ads_platform_monthly.csv")

    def months(lo, hi, channel=None):
        x = m[(m.month >= lo) & (m.month <= hi)]
        return x if channel is None else x[x.channel == channel]

    def ads(lo, hi, platform):
        return a[(a.month >= lo) & (a.month <= hi) & (a.platform == platform)]

    q = []

    def add(question, expected, answer_type, traps, unit="USD"):
        q.append({"id": f"q{len(q) + 1:02d}", "question": question, "expected": expected,
                  "answer_type": answer_type, "unit": unit, "traps": traps})

    y25 = months(*YEAR_2025)
    y26 = months(*YTD_2026)
    web25 = months(*YEAR_2025, "webshop")
    web26 = months(*YTD_2026, "webshop")

    # --- revenue ------------------------------------------------------------------------
    add("What was total net revenue across all channels in November 2025?",
        months("2025-11", "2025-11").net_revenue.sum(), "number", ["E1", "E2", "E3", "E4"])
    add("What was the webshop's net revenue in March 2026?",
        months("2026-03", "2026-03", "webshop").net_revenue.sum(), "number", ["E1", "E2", "E4"])
    add("How many webshop orders were placed in July 2025?",
        int(months("2025-07", "2025-07", "webshop").orders.sum()), "number", ["E1", "E4"], unit="orders")
    add("What was wholesale gross revenue in USD in Q2 2026 (April to June)?",
        months("2026-04", "2026-06", "wholesale").gross_revenue.sum(), "number", ["E3"])
    add("What was wholesale net revenue in USD from January to November 2026?",
        months(*YTD_2026, "wholesale").net_revenue.sum(), "number", ["E3"])
    add("What was Amazon UK net revenue in USD in 2025?",
        months(*YEAR_2025, "amazon_uk").net_revenue.sum(), "number", ["E4"])
    add("How many Amazon Canada orders were there from January to November 2026?",
        int(months(*YTD_2026, "amazon_ca").orders.sum()), "number", ["E4"], unit="orders")
    add("What was the webshop's net revenue on Black Friday, 28 November 2025?",
        d[(d.date == "2025-11-28") & (d.channel == "webshop")].net_revenue.sum(), "number", ["E1", "E2", "E4"])
    add("How many webshop orders were placed on 15 January 2026?",
        int(d[(d.date == "2026-01-15") & (d.channel == "webshop")].orders.sum()), "number", ["E1", "E4"],
        unit="orders")
    add("What were total webshop refunds for orders placed in October 2025?",
        months("2025-10", "2025-10", "webshop").refunds.sum(), "number", ["E2", "E4"])
    add("What was the webshop's average order value (net revenue per order) in 2025?",
        web25.net_revenue.sum() / web25.orders.sum(), "number", ["E1", "E2", "E4"])
    add("What was the webshop's refund rate (refunds as a percentage of gross revenue) in 2025?",
        100 * web25.refunds.sum() / web25.gross_revenue.sum(), "percent", ["E1", "E2"], unit="%")
    add("By what percentage did webshop net revenue grow from January-November 2025 to January-November 2026?",
        100 * (web26.net_revenue.sum() / months("2025-01", "2025-11", "webshop").net_revenue.sum() - 1),
        "percent", ["E1", "E2", "E4"], unit="%")
    add("What share of total net revenue in 2025 came from wholesale, in percent?",
        100 * months(*YEAR_2025, "wholesale").net_revenue.sum() / y25.net_revenue.sum(), "percent",
        ["E1", "E2", "E3"], unit="%")

    # --- margin -------------------------------------------------------------------------
    add("What was total cost of goods sold (COGS) across all channels in 2025?",
        y25.cogs.sum(), "number", ["E1", "E6"])
    add("What was the CM1 margin (net revenue minus COGS, as a percentage of net revenue) across all "
        "channels in 2025?", 100 * y25.cm1.sum() / y25.net_revenue.sum(), "percent", ["E1", "E2", "E3", "E6"],
        unit="%")
    add("What was the webshop's contribution margin after ad spend (CM3) in 2025?",
        web25.cm3.sum(), "number", ["E1", "E2", "E4", "E6"])
    add("What was the webshop's CM3 margin (CM3 as a percentage of net revenue) in Q4 2025?",
        100 * months("2025-10", "2025-12", "webshop").cm3.sum()
        / months("2025-10", "2025-12", "webshop").net_revenue.sum(), "percent", ["E1", "E2", "E4", "E6"], unit="%")
    add("What was Amazon US contribution margin after fees (CM2) from January to November 2026?",
        months(*YTD_2026, "amazon_us").cm2.sum(), "number", ["E6"])
    cm2m = y25.groupby("channel")[["cm2", "net_revenue"]].sum()
    add("Which sales channel had the highest CM2 margin (CM2 / net revenue) in 2025? "
        "Answer with one of: webshop, amazon_us, amazon_ca, amazon_uk, wholesale.",
        (cm2m.cm2 / cm2m.net_revenue).idxmax(), "category", ["E3", "E6"], unit="channel")
    by_month = y25.groupby("month").cm3.sum()
    add("Which month of 2025 had the highest total CM3 across all channels? Answer as YYYY-MM.",
        by_month.idxmax(), "category", ["E1", "E2", "E4", "E6"], unit="month")
    add("What was the webshop's CM3 in November 2025?",
        months("2025-11", "2025-11", "webshop").cm3.sum(), "number", ["E1", "E2", "E4", "E6"])
    add("How much did the company pay in Amazon marketplace fees (commission and FBA) in 2025, in USD?",
        y25.marketplace_fees.sum(), "number", [])
    add("What was the webshop's shipping cost from January to November 2026?",
        web26.shipping_cost.sum(), "number", ["E1"])

    # --- marketing ----------------------------------------------------------------------
    add("How much was spent on Meta ads in 2025?", ads(*YEAR_2025, "meta").spend.sum(), "number", [])
    add("What was total ad spend (Meta and Google) from January to November 2026?",
        a[(a.month >= YTD_2026[0]) & (a.month <= YTD_2026[1])].spend.sum(), "number", [])
    x = ads(*YEAR_2025, "meta")
    add("What was Meta's actual ROAS in 2025, based on the revenue of the orders it drove (not what Meta "
        "reports)?", x.true_utm_revenue.sum() / x.spend.sum(), "ratio", ["E1", "E4", "E5"], unit="x")
    x = ads(*YTD_2026, "meta")
    add("From January to November 2026, how many times more revenue did Meta claim than its orders actually "
        "generated? Answer as a ratio, e.g. 1.25.", x.platform_reported_revenue.sum() / x.true_utm_revenue.sum(),
        "ratio", ["E1", "E4", "E5"], unit="x")
    x = ads(*YTD_2026, "google")
    add("What was Google's actual ROAS from January to November 2026, based on the orders it drove?",
        x.true_utm_revenue.sum() / x.spend.sum(), "ratio", ["E1", "E4", "E5"], unit="x")
    add("What was the marketing efficiency ratio (total net revenue across all channels divided by total ad "
        "spend) in 2025?", y25.net_revenue.sum() / a[a.month.between(*YEAR_2025)].spend.sum(), "ratio",
        ["E1", "E2", "E3"], unit="x")

    for item in q:
        if isinstance(item["expected"], float):
            item["expected"] = round(item["expected"], 4)
    return q


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", default="data/ground_truth")
    ap.add_argument("--out", default="data/evals/eval_set.json")
    args = ap.parse_args()
    items = build(Path(args.truth))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(items, indent=2, default=str))
    print(f"Wrote {len(items)} questions to {out}")


if __name__ == "__main__":
    main()
