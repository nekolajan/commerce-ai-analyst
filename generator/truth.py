"""Ground truth: the correct numbers, computed from the clean canonical world.

Definitions (also documented in docs/data_model.md):
- All amounts in USD, converted at the daily rate of the recognition date.
- Dates are in the company reporting timezone (America/Los_Angeles).
- Webshop: revenue recognised on the order date; refunds are attributed back to the
  original order date; duplicates do not exist in the truth.
- Amazon: recognised on the settlement posted date of the order (order dates are not in
  the settlement export); refunds are attributed back to the original order via order_id.
- Wholesale: recognised on the invoice date, in the invoice's true currency.
- Refunded webshop items are not restocked, so COGS is not reversed.
- COGS uses the unit cost valid on the recognition date (product_costs history).
- Ad spend (Meta + Google) is allocated to the webshop channel.

    net_revenue = gross_revenue - discounts - refunds
    cm1 = net_revenue - cogs
    cm2 = cm1 + shipping_income - shipping_cost - payment_fees - marketplace_fees
    cm3 = cm2 - ad_spend
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from simulate import World, usd_rate

METRICS = ["orders", "gross_revenue", "discounts", "refunds", "net_revenue", "cogs", "cm1",
           "shipping_income", "shipping_cost", "payment_fees", "marketplace_fees", "cm2", "ad_spend", "cm3"]


def _month(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.to_period("M").astype(str)


def daily_facts(w: World) -> pd.DataFrame:
    """One row per (date, channel) with every additive component, in USD."""
    o, l, r = w.canon["web_orders"], w.canon["web_lines"], w.canon["web_refunds"]
    cogs = (l["unit_cost"] * l["qty"]).groupby(l["order_id"]).sum()
    refunds = r.groupby("order_id")["amount"].sum()
    web = pd.DataFrame({
        "date": o["local_date"], "channel": "webshop", "orders": 1,
        "gross_revenue": o["subtotal"], "discounts": o["discount"],
        "refunds": o["order_id"].map(refunds).fillna(0).values,
        "cogs": o["order_id"].map(cogs).values, "shipping_income": o["shipping"],
        "shipping_cost": o["shipping_cost"], "payment_fees": o["payment_fee"], "marketplace_fees": 0.0,
    })

    am = w.canon["amazon"].copy()
    am["rate"] = usd_rate(w, am["date"], am["currency"])
    amz = pd.DataFrame({
        "date": am["date"], "channel": am["channel"], "orders": am["orders"],
        "gross_revenue": am["gross"] * am["rate"], "discounts": 0.0, "refunds": am["refund"] * am["rate"],
        "cogs": am["cogs_usd"], "shipping_income": 0.0, "shipping_cost": 0.0, "payment_fees": 0.0,
        "marketplace_fees": am["fees"] * am["rate"],
    })

    ws = w.canon["wholesale"]
    whs = pd.DataFrame({
        "date": ws["date"], "channel": "wholesale", "orders": ws["orders"],
        "gross_revenue": ws["gross"] * ws["rate"], "discounts": 0.0, "refunds": 0.0, "cogs": ws["cogs_usd"],
        "shipping_income": 0.0, "shipping_cost": ws["freight_usd"], "payment_fees": 0.0, "marketplace_fees": 0.0,
    })

    ads = w.canon["ads"].groupby("date")["spend"].sum().reset_index()
    adf = pd.DataFrame({"date": pd.to_datetime(ads["date"]), "channel": "webshop", "ad_spend": ads["spend"]})

    f = pd.concat([web, amz, whs, adf], ignore_index=True).fillna(0.0)
    f["date"] = pd.to_datetime(f["date"]).dt.normalize()
    g = f.groupby(["date", "channel"], as_index=False).sum(numeric_only=True)
    return _derive(g)


def _derive(g: pd.DataFrame) -> pd.DataFrame:
    g["net_revenue"] = g["gross_revenue"] - g["discounts"] - g["refunds"]
    g["cm1"] = g["net_revenue"] - g["cogs"]
    g["cm2"] = g["cm1"] + g["shipping_income"] - g["shipping_cost"] - g["payment_fees"] - g["marketplace_fees"]
    g["cm3"] = g["cm2"] - g["ad_spend"]
    return g


def monthly_by_channel(daily: pd.DataFrame) -> pd.DataFrame:
    d = daily.copy()
    d["month"] = _month(d["date"])
    m = d.groupby(["month", "channel"], as_index=False)[[c for c in METRICS]].sum()
    m["orders"] = m["orders"].astype(int)
    return m[["month", "channel"] + METRICS].round(2)


def ads_platform_monthly(w: World) -> pd.DataFrame:
    a = w.canon["ads"].copy()
    a["month"] = _month(a["date"])
    m = a.groupby(["month", "platform"], as_index=False).agg(
        spend=("spend", "sum"), true_utm_revenue=("_true_utm_revenue", "sum"),
        platform_reported_revenue=("attributed_revenue", "sum"))
    m["true_roas"] = (m["true_utm_revenue"] / m["spend"]).round(3)
    m["platform_roas"] = (m["platform_reported_revenue"] / m["spend"]).round(3)
    return m.round(2)


def log_derived_anomalies(w: World, monthly: pd.DataFrame):
    o, r = w.canon["web_orders"], w.canon["web_refunds"]

    # E2: refunds booked in a later month than their order
    rr = r.merge(o[["order_id", "local_date"]], on="order_id")
    rr["order_month"] = _month(rr["local_date"])
    rr["refund_month"] = _month(rr["local_ts"])
    cross = rr[rr["order_month"] != rr["refund_month"]]
    by_refund = rr.groupby("refund_month")["amount"].sum()
    by_order = rr.groupby("order_month")["amount"].sum()
    diff = (by_refund.reindex(by_order.index.union(by_refund.index), fill_value=0)
            - by_order.reindex(by_order.index.union(by_refund.index), fill_value=0))
    w.anomalies["E2_refund_period"] = {
        "description": "Refunds are created days or weeks after the order. Truth attributes them to the order "
                       "date; bucketing by refund date moves net revenue between months.",
        "tables": ["shopify/refunds", "shopify/orders"],
        "refunds_total": int(len(rr)), "refunds_in_later_month": int(len(cross)),
        "amount_in_later_month_usd": round(float(cross["amount"].sum()), 2),
        "max_monthly_net_revenue_shift_usd": round(float(diff.abs().max()), 2),
    }

    # E4: timezone
    utc_date = o["created_at_utc"].dt.tz_convert("UTC").dt.normalize().dt.tz_localize(None)
    moved = utc_date != o["local_date"]
    w.anomalies["E4_timezone"] = {
        "description": "Shopify, Stripe and Amazon timestamps are UTC; ad platforms report in the account "
                       "timezone (America/Los_Angeles), which is also the company reporting timezone. "
                       "Bucketing orders by UTC date misaligns them with ad spend.",
        "tables": ["shopify/orders", "amazon/settlements", "meta_ads/campaign_daily", "google_ads/campaign_daily"],
        "webshop_orders_on_different_day_in_utc": int(moved.sum()),
        "share_of_webshop_orders": round(float(moved.mean()), 4),
    }

    # E5: over-attribution
    ap = ads_platform_monthly(w).groupby("platform")[["spend", "true_utm_revenue", "platform_reported_revenue"]].sum()
    w.anomalies["E5_platform_attribution"] = {
        "description": "Ad platforms claim more revenue than the UTM-tagged orders they actually drove "
                       "(view-through and modelled conversions). Meta over-claims far more than Google.",
        "tables": ["meta_ads/campaign_daily", "google_ads/campaign_daily", "shopify/orders"],
        "by_platform": {p: {"spend_usd": round(float(v.spend), 2),
                            "true_utm_revenue_usd": round(float(v.true_utm_revenue), 2),
                            "platform_reported_revenue_usd": round(float(v.platform_reported_revenue), 2),
                            "over_claim_ratio": round(float(v.platform_reported_revenue / v.true_utm_revenue), 3)}
                        for p, v in ap.iterrows()},
    }

    # E6: current vs historical cost
    l = w.canon["web_lines"]
    web_hist = float((l["unit_cost"] * l["qty"]).sum())
    web_cur = float((w.canon["cost1"][l["sku_idx"].values] * l["qty"]).sum())
    hist = web_hist + float(w.canon["amazon"]["cogs_usd"].sum()) + float(w.canon["wholesale"]["cogs_usd"].sum())
    cur = web_cur + float(w.canon["amazon"]["cogs_current_usd"].sum()) + float(w.canon["wholesale"]["cogs_current_usd"].sum())
    w.anomalies["E6_current_vs_historical_cost"] = {
        "description": "erp/products.current_unit_cost shows only today's cost. Most products had a supplier "
                       "price increase; using it for past sales overstates COGS. Use erp/product_costs.",
        "tables": ["erp/products", "erp/product_costs"],
        "products_with_cost_change": int((~w.canon["change_date"].isna()).sum()),
        "true_cogs_usd": round(hist, 2), "cogs_usd_with_current_cost": round(cur, 2),
        "overstatement_usd": round(cur - hist, 2),
    }


def summary(monthly: pd.DataFrame) -> dict:
    tot = monthly.groupby("channel")[METRICS].sum().round(2)
    all_ = monthly[METRICS].sum().round(2)
    return {"by_channel": {ch: {k: (int(v) if k == "orders" else float(v)) for k, v in row.items()}
                           for ch, row in tot.iterrows()},
            "all_channels": {k: (int(v) if k == "orders" else float(v)) for k, v in all_.items()}}
