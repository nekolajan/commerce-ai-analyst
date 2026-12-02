"""Report logic: KPIs and problem detection with root cause and a recommended action.

Pure functions on DataFrames, so the logic is tested without a warehouse and the Streamlit page
(app/report_page.py) stays a thin layer. Every number comes from the marts; the rules are
deterministic and every action comes from the fixed catalog in app/actions.yml.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

ACTIONS = yaml.safe_load((Path(__file__).parent / "actions.yml").read_text())

# Thresholds (business rules, documented on the page)
CAMPAIGN_MIN_SPEND = 1500          # USD per month before a campaign is judged
CAMPAIGN_ROAS_FLOOR = 0.80         # campaign ROAS below 80% of the account's ROAS that month
OVER_CLAIM_LIMIT = 1.20            # platform claims > 120% of warehouse revenue
MARGIN_DROP_PP = 1.5               # CM2 margin down more than 1.5 percentage points
TREND_MONTHS = 6                   # ... vs the average of the previous 6 months
CHANNEL_MIN_REVENUE = 20000        # USD net revenue per month before a channel is judged

COST_SHARES = {                    # margin component -> action when it drives a margin drop
    "discounts": "review_discounts",
    "cogs": "review_supplier_costs",
    "net_shipping": "review_shipping",
    "payment_fees": "review_payment_fees",
    "marketplace_fees": "review_marketplace_fees",
}
COST_LABELS = {"discounts": "discount rate", "cogs": "product cost (COGS)", "net_shipping": "net shipping cost",
               "payment_fees": "payment fees", "marketplace_fees": "marketplace fees"}
SUM_COLS = ["orders", "gross_revenue", "discounts", "refunds", "net_revenue", "cogs", "cm1", "shipping_income",
            "shipping_cost", "payment_fees", "marketplace_fees", "cm2", "ad_spend", "cm3"]


def monthly(channel_daily: pd.DataFrame) -> pd.DataFrame:
    """Channel margin per month from marts.fct_channel_margin_daily."""
    d = channel_daily.copy()
    d["month"] = pd.to_datetime(d["date"]).dt.strftime("%Y-%m")
    m = d.groupby(["month", "channel"], as_index=False)[SUM_COLS].sum()
    return m


def campaigns_monthly(ads_daily: pd.DataFrame) -> pd.DataFrame:
    """Spend, platform-reported and warehouse revenue per campaign and month."""
    a = ads_daily.copy()
    a["month"] = pd.to_datetime(a["date"]).dt.strftime("%Y-%m")
    c = a.groupby(["month", "platform", "campaign_name"], as_index=False)[
        ["spend", "platform_revenue", "warehouse_revenue"]].sum()
    c["platform_roas"] = c["platform_revenue"] / c["spend"]
    c["roas"] = c["warehouse_revenue"] / c["spend"]
    c["over_claim"] = c["platform_revenue"] / c["warehouse_revenue"]
    return c


def kpis(m: pd.DataFrame, camp: pd.DataFrame, month: str, channels: list[str] | None = None) -> dict:
    """Headline numbers for a month, with the previous month for deltas."""
    months = sorted(m["month"].unique())
    prev = months[months.index(month) - 1] if months.index(month) > 0 else None

    def calc(mo):
        if mo is None:
            return None
        x = m[(m["month"] == mo) & (m["channel"].isin(channels) if channels else True)]
        c = camp[camp["month"] == mo]
        nr, ads = x["net_revenue"].sum(), x["ad_spend"].sum()
        return {"net_revenue": nr, "cm3": x["cm3"].sum(), "cm3_margin": x["cm3"].sum() / nr if nr else None,
                "mer": nr / ads if ads else None,
                "roas": c["warehouse_revenue"].sum() / c["spend"].sum() if len(c) else None,
                "platform_roas": c["platform_revenue"].sum() / c["spend"].sum() if len(c) else None}
    return {"current": calc(month), "previous": calc(prev), "previous_month": prev}


def _problem(severity, area, subject, finding, root_cause, action_id, impact=None):
    a = ACTIONS[action_id]
    return {"severity": severity, "area": area, "subject": subject, "finding": finding,
            "root_cause": root_cause, "action_id": action_id, "action": a["label"], "owner": a["owner"],
            "impact_usd": impact}


def campaign_problems(camp: pd.DataFrame, month: str) -> list[dict]:
    c = camp[camp["month"] == month]
    if c.empty:
        return []
    account_roas = c["warehouse_revenue"].sum() / c["spend"].sum()
    out = []
    for r in c[c["spend"] >= CAMPAIGN_MIN_SPEND].itertuples():
        if r.roas < CAMPAIGN_ROAS_FLOOR * account_roas:
            lost = r.spend * account_roas - r.warehouse_revenue
            platform_view = (f" The platform reports ROAS {r.platform_roas:.2f}, which hides the gap."
                             if r.platform_roas >= CAMPAIGN_ROAS_FLOOR * account_roas else "")
            out.append(_problem(
                "high" if r.roas < 0.6 * account_roas else "medium", "marketing", r.campaign_name,
                f"ROAS {r.roas:.2f} vs {account_roas:.2f} for the account (spend ${r.spend:,.0f}).",
                f"Orders attributed to the campaign return {r.roas / account_roas:.0%} of the account average "
                f"per dollar.{platform_view}",
                "reduce_campaign_budget", round(lost, 2)))
    return out


def attribution_problems(camp: pd.DataFrame, month: str) -> list[dict]:
    c = camp[camp["month"] == month].groupby("platform")[["spend", "platform_revenue", "warehouse_revenue"]].sum()
    out = []
    for platform, r in c.iterrows():
        ratio = r.platform_revenue / r.warehouse_revenue if r.warehouse_revenue else None
        if ratio and ratio > OVER_CLAIM_LIMIT:
            out.append(_problem(
                "high" if ratio > 1.3 else "medium", "marketing", platform.title(),
                f"{platform.title()} claims {ratio:.2f}x the revenue its orders show "
                f"(ROAS {r.platform_revenue / r.spend:.2f} reported vs {r.warehouse_revenue / r.spend:.2f} actual).",
                "View-through and modelled conversions are counted as sales; UTM-matched orders are lower.",
                "judge_on_warehouse_roas", round(r.platform_revenue - r.warehouse_revenue, 2)))
    return out


def _cost_shares(x: pd.DataFrame) -> pd.Series:
    nr = x["net_revenue"].sum()
    gross = x["gross_revenue"].sum()
    return pd.Series({
        # Discounts lower net revenue, which raises every cost share; measured on gross revenue,
        # a deeper promotion shows up here instead of as "more expensive products".
        "discounts": x["discounts"].sum() / gross if gross else 0.0,
        "cogs": x["cogs"].sum() / nr,
        "net_shipping": (x["shipping_cost"].sum() - x["shipping_income"].sum()) / nr,
        "payment_fees": x["payment_fees"].sum() / nr,
        "marketplace_fees": x["marketplace_fees"].sum() / nr,
    })


def margin_problems(m: pd.DataFrame, month: str) -> list[dict]:
    """CM2 margin of a channel clearly below its own recent average; the driver is the cost share that grew most."""
    months = sorted(m["month"].unique())
    i = months.index(month)
    if i < TREND_MONTHS:
        return []
    base_months = months[i - TREND_MONTHS:i]
    out = []
    for ch in sorted(m["channel"].unique()):
        cur = m[(m["month"] == month) & (m["channel"] == ch)]
        base = m[(m["month"].isin(base_months)) & (m["channel"] == ch)]
        if cur.empty or cur["net_revenue"].sum() < CHANNEL_MIN_REVENUE:
            continue
        cur_margin = cur["cm2"].sum() / cur["net_revenue"].sum()
        base_margin = base["cm2"].sum() / base["net_revenue"].sum()
        drop_pp = (base_margin - cur_margin) * 100
        if drop_pp <= MARGIN_DROP_PP:
            continue
        delta = _cost_shares(cur) - _cost_shares(base)
        driver = delta.idxmax()
        lost = (base_margin - cur_margin) * cur["net_revenue"].sum()
        out.append(_problem(
            "high" if drop_pp > 3 else "medium", "margin", ch,
            f"CM2 margin {cur_margin:.1%} vs {base_margin:.1%} average of the previous {TREND_MONTHS} months "
            f"({drop_pp:.1f} pp lower).",
            f"Mainly {COST_LABELS[driver]}: {delta[driver] * 100:+.1f} pp of revenue "
            f"({', '.join(f'{COST_LABELS[k]} {v * 100:+.1f} pp' for k, v in delta.drop(driver).items() if abs(v) >= 0.001) or 'other costs stable'}).",
            COST_SHARES[driver], round(lost, 2)))
    return out


def data_trust_problems(audit: pd.DataFrame) -> list[dict]:
    out = []
    for r in audit.itertuples():
        if r.severity == "high":
            out.append(_problem("high", "data", f"{r.check_id} {r.check_name}", r.finding,
                                "Known source data problem found by the Data Trust Audit.", "fix_data_source",
                                float(r.impact_usd)))
    return out


def problems(m: pd.DataFrame, camp: pd.DataFrame, audit: pd.DataFrame | None, month: str) -> pd.DataFrame:
    rows = (margin_problems(m, month) + campaign_problems(camp, month) + attribution_problems(camp, month)
            + (data_trust_problems(audit) if audit is not None else []))
    order = {"high": 0, "medium": 1, "low": 2}
    rows.sort(key=lambda r: (order[r["severity"]], -(r["impact_usd"] or 0)))
    return pd.DataFrame(rows, columns=["severity", "area", "subject", "finding", "root_cause", "action",
                                       "owner", "impact_usd", "action_id"])
