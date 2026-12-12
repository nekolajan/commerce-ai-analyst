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

    failed += check_product_lines(client, args)
    failed += check_audit(client, args)

    if failed:
        print(f"\nFAILED: {', '.join(failed)}")
        sys.exit(1)
    print("\nAll metrics match the ground truth.")


def check_product_lines(client, args) -> list[str]:
    """Product lines (fct_order_line_margin) must add up to the true monthly figures per channel."""
    cols = ["gross_revenue", "discounts", "refunds", "cogs"]
    got = client.query(f"""
        select format_date('%Y-%m', order_date) as month, channel,
               {", ".join(f"sum({c}) as {c}" for c in cols)}
        from `{args.project}.marts.fct_order_line_margin`
        group by 1, 2
    """).to_dataframe().set_index(["month", "channel"]).astype(float)
    truth = pd.read_csv(Path(args.truth) / "monthly_by_channel.csv").set_index(["month", "channel"])[cols]
    got, truth = got.align(truth, join="outer", fill_value=0)
    print("\nProduct lines      lines total       truth total       max monthly diff")
    failed = []
    for c in cols:
        mx = (got[c] - truth[c]).abs().max()
        ok = mx <= args.tolerance
        if not ok:
            failed.append(f"lines_{c}")
        print(f"{c:<18}{got[c].sum():>14,.2f}{truth[c].sum():>18,.2f}{mx:>18,.2f}  {'OK' if ok else 'FAIL'}")
    return failed


def check_audit(client, args) -> list[str]:
    """Every planted anomaly must be found by the Data Trust Audit with the right size."""
    import json
    truth = json.loads((Path(args.truth) / "anomalies.json").read_text())
    rows = client.query(f"select * from `{args.project}.audit.audit_data_trust_report`").to_dataframe()
    rows = {(r.check_id, r.check_name): r for r in rows.itertuples()}

    def find(check_id, name_part=""):
        return next(r for (cid, name), r in rows.items() if cid == check_id and name_part.lower() in name.lower())

    expected = [
        ("E1", "", truth["E1_duplicate_orders"]["duplicated_orders"],
         truth["E1_duplicate_orders"]["inflated_item_revenue_usd_if_not_deduplicated"]),
        ("E2", "", truth["E2_refund_period"]["refunds_in_later_month"],
         truth["E2_refund_period"]["amount_in_later_month_usd"]),
        ("E3", "", truth["E3_currency_mislabel"]["affected_invoices"], truth["E3_currency_mislabel"]["error_usd"]),
        ("E4", "", truth["E4_timezone"]["webshop_orders_on_different_day_in_utc"], None),
        ("E6", "", None, truth["E6_current_vs_historical_cost"]["overstatement_usd"]),
    ]
    for p, v in truth["E5_platform_attribution"]["by_platform"].items():
        expected.append(("E5", p, None, v["platform_reported_revenue_usd"] - v["true_utm_revenue_usd"]))

    print("\nData Trust Audit     records found / planted        impact found / planted")
    failed = []
    for cid, part, n_true, usd_true in expected:
        r = find(cid, part)
        ok_n = n_true is None or int(r.affected_records) == int(n_true)
        ok_usd = usd_true is None or abs(float(r.impact_usd) - usd_true) <= args.tolerance
        ok = ok_n and ok_usd
        if not ok:
            failed.append(f"audit_{cid}{part}")
        n_txt = f"{int(r.affected_records):>9,} / {int(n_true):<9,}" if n_true is not None else f"{int(r.affected_records):>9,} / {'-':<9}"
        u_txt = f"{float(r.impact_usd):>14,.2f} / {usd_true:<14,.2f}" if usd_true is not None else f"{float(r.impact_usd):>14,.2f} / {'-':<14}"
        print(f"{(cid + ' ' + part).strip():<20}{n_txt}   {u_txt} {'OK' if ok else 'FAIL'}")
    return failed


if __name__ == "__main__":
    main()
