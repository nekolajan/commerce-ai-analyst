"""Compare the dbt marts in BigQuery with the generator's ground truth.

This is the proof that the warehouse is right: every monthly metric per channel, and the
platform-vs-warehouse attribution, must match the known correct values.

Usage:
    python scripts/check_against_truth.py --project ai-project-20260601
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
from google.cloud import bigquery

METRICS = ["orders", "gross_revenue", "discounts", "refunds", "net_revenue", "cogs", "cm1",
           "shipping_income", "shipping_cost", "payment_fees", "marketplace_fees", "cm2", "ad_spend", "cm3"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--location", default="EU", help="BigQuery location of the datasets")
    ap.add_argument("--truth", default="data/ground_truth")
    ap.add_argument("--tolerance", type=float, default=1.0, help="max abs USD difference per month and channel")
    args = ap.parse_args()
    client = bigquery.Client(project=args.project, location=args.location)

    sql = f"""
        select format_date('%Y-%m', date) as month, channel,
               {", ".join(f"sum({m}) as {m}" for m in METRICS)}
        from `{args.project}.marts.fct_channel_margin_daily`
        group by 1, 2
    """
    got = client.query(sql).to_dataframe().set_index(["month", "channel"]).astype(float)
    truth = pd.read_csv(Path(args.truth) / "monthly_by_channel.csv").set_index(["month", "channel"])
    got, truth = got.align(truth, join="outer", fill_value=0)

    diff = (got[METRICS] - truth[METRICS]).abs()
    print(f"{'metric':<18}{'warehouse total':>18}{'truth total':>18}{'max monthly diff':>18}")
    failed = []
    for m in METRICS:
        mx = diff[m].max()
        flag = "OK" if mx <= args.tolerance else "FAIL"
        if flag == "FAIL":
            failed.append(m)
        print(f"{m:<18}{got[m].sum():>18,.2f}{truth[m].sum():>18,.2f}{mx:>18,.2f}  {flag}")

    sql = f"""
        select platform, sum(spend) as spend, sum(platform_revenue) as platform_revenue,
               sum(warehouse_revenue) as warehouse_revenue
        from `{args.project}.marts.fct_ad_attribution_daily`
        group by 1 order by 1
    """
    ads = client.query(sql).to_dataframe().set_index("platform").astype(float)
    ads_truth = pd.read_csv(Path(args.truth) / "ads_platform_monthly.csv").groupby("platform")[
        ["spend", "true_utm_revenue", "platform_reported_revenue"]].sum()
    print("\nAttribution        platform claims   warehouse shows   truth (UTM)   over-claim")
    for p, r in ads.iterrows():
        t = ads_truth.loc[p, "true_utm_revenue"]
        ok = abs(r.warehouse_revenue - t) <= args.tolerance * 30
        if not ok:
            failed.append(f"attribution_{p}")
        print(f"{p:<18}{r.platform_revenue:>16,.0f}{r.warehouse_revenue:>18,.0f}{t:>14,.0f}"
              f"{r.platform_revenue / r.warehouse_revenue:>12.2f}x  {'OK' if ok else 'FAIL'}")

    if failed:
        print(f"\nFAILED: {', '.join(failed)}")
        sys.exit(1)
    print("\nAll metrics match the ground truth.")


if __name__ == "__main__":
    main()
