"""Commercial health report: answer -> root cause -> action.

Reads the verified marts in BigQuery live (no copies, no exports), shows the headline numbers for a
month and lists every problem with its root cause and one action from a fixed catalog.

Run:
    streamlit run app/report_page.py
Settings (env): COMMERCE_PROJECT (default ai-project-20260601), COMMERCE_LOCATION (default EU).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import insights  # noqa: E402

PROJECT = os.environ.get("COMMERCE_PROJECT", "ai-project-20260601")
LOCATION = os.environ.get("COMMERCE_LOCATION", "EU")
CHANNELS = ["webshop", "amazon_us", "amazon_ca", "amazon_uk", "wholesale"]

st.set_page_config(page_title="Hearth & Hollow: commercial health", layout="wide")


@st.cache_data(ttl=3600, show_spinner="Reading the marts...")
def load() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    from google.cloud import bigquery
    client = bigquery.Client(project=PROJECT, location=LOCATION)
    q = lambda sql: client.query(sql).to_dataframe()  # noqa: E731
    daily = q(f"select * from `{PROJECT}.marts.fct_channel_margin_daily`")
    ads = q(f"select date, platform, campaign_name, spend, impressions, clicks, warehouse_orders, "
            f"platform_conversions, platform_revenue, warehouse_revenue "
            f"from `{PROJECT}.marts.fct_ad_attribution_daily`")
    audit = q(f"select * from `{PROJECT}.audit.audit_data_trust_report`")
    lines = q(f"select format_date('%Y-%m', order_date) as month, channel, sku, category, "
              f"sum(net_sales) as net_sales, sum(cogs) as cogs "
              f"from `{PROJECT}.marts.fct_order_line_margin` group by 1, 2, 3, 4")
    lines[["net_sales", "cogs"]] = lines[["net_sales", "cogs"]].astype(float)
    for df in (daily, ads):
        for c in df.columns:
            if c not in ("date", "channel", "platform", "campaign_name"):
                df[c] = df[c].astype(float)
    audit["impact_usd"] = audit["impact_usd"].astype(float)
    return daily, ads, audit, lines


def usd(x):
    if x is None or pd.isna(x):
        return "–"
    if round(x) == 0:
        return "–"
    return f"−${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def delta(cur, prev, pct=True):
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev) or prev == 0:
        return None
    return f"{(cur / prev - 1):+.1%}" if pct else f"{(cur - prev) * 100:+.1f} pp"


daily, ads, audit, lines = load()
m = insights.monthly(daily)
camp = insights.campaigns_monthly(ads)
months = sorted(m["month"].unique())

# --------------------------------------------------------------------------- controls
st.title("Hearth & Hollow: commercial health")
c1, c2 = st.columns([1, 3])
month = c1.selectbox("Month", months[::-1], index=0)
channels = c2.multiselect("Channels", CHANNELS, default=CHANNELS)
st.caption("USD · America/Los_Angeles calendar · live from the verified marts in BigQuery "
           "(warehouse matches the ground truth to the cent).")

# --------------------------------------------------------------------------- answer
k = insights.kpis(m, camp, month, channels)
cur, prev = k["current"], k["previous"] or {}
cols = st.columns(5)
cols[0].metric("Net revenue", usd(cur["net_revenue"]), delta(cur["net_revenue"], prev.get("net_revenue")),
               help="Gross revenue minus discounts and refunds (refunds attributed to the order date).")
cols[1].metric("CM3 (after ads)", usd(cur["cm3"]), delta(cur["cm3"], prev.get("cm3")),
               help="Net revenue minus COGS, shipping, payment and marketplace fees and ad spend.")
cols[2].metric("CM3 margin", f"{cur['cm3_margin']:.1%}" if cur["cm3_margin"] else "–",
               delta(cur["cm3_margin"], prev.get("cm3_margin"), pct=False))
cols[3].metric("MER", f"{cur['mer']:.1f}x" if cur["mer"] else "–", delta(cur["mer"], prev.get("mer")),
               help="Net revenue of the selected channels per dollar of total ad spend.")
cols[4].metric("ROAS (actual)", f"{cur['roas']:.2f}" if cur["roas"] else "–", delta(cur["roas"], prev.get("roas")),
               help=f"From UTM-matched orders. The platforms report {cur['platform_roas']:.2f}."
               if cur["platform_roas"] else None)

# --------------------------------------------------------------------------- cause -> action
st.subheader("Problems, root cause and action")
probs = insights.problems(m, camp, None, month, lines)
if channels != CHANNELS:
    probs = probs[(probs["area"] != "margin") | probs["subject"].isin(channels)]
if probs.empty:
    st.success("No problems above the thresholds this month.")
# What the USD figure on a card means depends on the problem type (default: the margin rules).
IMPACT_LABELS = {
    "reduce_campaign_budget": "lost after margin this month",
    "judge_on_warehouse_roas": "revenue over-claimed by the platform",
    "fix_data_source": "misstated in the sources",
}
for r in probs.itertuples():
    with st.container(border=True):
        icon = "🔴" if r.severity == "high" else "🟠"
        head, impact = st.columns([4, 1])
        head.markdown(f"{icon} **{r.subject}** · {r.area} · {r.severity}")
        if r.impact_usd:
            impact.markdown(f"<div style='text-align:right'><b>{usd(r.impact_usd)}</b><br>"
                            f"<small>{IMPACT_LABELS.get(r.action_id, 'margin lost vs the 6-month average')}</small></div>",
                            unsafe_allow_html=True)
        st.markdown(f"{r.finding}  \n**Why:** {r.root_cause}  \n**Action:** {r.action} *(owner: {r.owner})*")
st.caption(
    f"Rules: campaigns with ≥ ${insights.CAMPAIGN_MIN_SPEND:,} spend whose ROAS is below break-even "
    "(1 / webshop CM2 margin), i.e. they lose money after margin; platforms claiming more than "
    f"{insights.OVER_CLAIM_LIMIT:.0%} of warehouse revenue; channels whose CM2 margin is more than "
    f"{insights.MARGIN_DROP_PP} pp below their previous {insights.TREND_MONTHS}-month average "
    "(a product-cost driven drop is split into product mix and unit margin). "
    "Every action comes from a fixed catalog (app/actions.yml).")

# --------------------------------------------------------------------------- detail
left, right = st.columns(2)
with left:
    st.subheader("Margin waterfall by channel")
    x = m[(m["month"] == month) & (m["channel"].isin(channels))].set_index("channel")
    wf = pd.DataFrame({
        "Net revenue": x["net_revenue"], "COGS": -x["cogs"], "CM1": x["cm1"],
        "Shipping, fees": x["cm2"] - x["cm1"], "CM2": x["cm2"], "Ad spend": -x["ad_spend"], "CM3": x["cm3"],
        "CM3 %": x["cm3"] / x["net_revenue"]})
    wf.index.name = "Channel"
    st.dataframe(wf.style.format({c: usd for c in wf.columns if c != "CM3 %"} | {"CM3 %": "{:.1%}"}))
with right:
    st.subheader("Net revenue and CM3 by month")
    t = m[m["channel"].isin(channels)].groupby("month")[["net_revenue", "cm3"]].sum()
    st.line_chart(t.rename(columns={"net_revenue": "Net revenue", "cm3": "CM3"}))

st.subheader("Campaigns: what the platform says vs what the orders show")
c = camp[camp["month"] == month].sort_values("spend", ascending=False)
st.dataframe(
    c[["platform", "campaign_name", "spend", "ctr", "cvr", "cpa", "platform_roas", "roas", "over_claim"]]
    .rename(columns={"platform": "Platform", "campaign_name": "Campaign", "spend": "Spend",
                     "ctr": "CTR", "cvr": "CVR (orders / click)", "cpa": "CPA (actual)",
                     "platform_roas": "ROAS (platform)", "roas": "ROAS (actual)", "over_claim": "Over-claim"})
    .style.format({"Spend": "${:,.0f}", "CTR": "{:.2%}", "CVR (orders / click)": "{:.1%}", "CPA (actual)": "${:,.2f}",
                   "ROAS (platform)": "{:.2f}", "ROAS (actual)": "{:.2f}", "Over-claim": "{:.2f}x"}),
    hide_index=True)

with st.expander("Data Trust Audit: known problems in the source data"):
    a = audit[["check_id", "check_name", "impact_type", "affected_records", "impact_usd", "severity",
               "first_seen", "last_seen"]].copy()
    a["impact_usd"] = a["impact_usd"].map(usd)
    a["affected_records"] = a["affected_records"].map(lambda n: f"{int(n):,}")
    a.columns = ["ID", "Problem", "Type", "Records affected", "Impact", "Severity", "First seen", "Last seen"]
    st.dataframe(a, hide_index=True)
    st.caption("Whole period. The numbers on this page are already corrected for these problems in the dbt "
               "models; the action for each is to fix it at the source.")
