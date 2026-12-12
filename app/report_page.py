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

# Chart colors from the validated reference palette (dataviz skill): categorical slots in fixed order,
# recessive grey chrome, status colors reserved for severity.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
CHANNEL_COLORS = dict(zip(CHANNELS, SERIES))
INK, INK_2, GRID, MUTED = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEVERITY = {"high": ("#dc3c3d", "#ffffff", "High"), "medium": ("#fbb315", "#0b0b0b", "Medium")}

st.markdown("""
<style>
.block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1320px;}
h1 {font-weight: 650; letter-spacing: -0.02em; margin-bottom: 0;}
.subtitle {color: #666; font-size: 0.95rem; margin: 0.1rem 0 1.2rem;}
.section {font-size: 1.15rem; font-weight: 650; letter-spacing: -0.01em; margin: 2rem 0 0.2rem;}
.section-note {color: #666; font-size: 0.85rem; margin-bottom: 0.6rem;}
[data-testid="stMetricValue"] {font-size: 1.75rem; font-weight: 600; letter-spacing: -0.02em;}
[data-testid="stMetricLabel"] p {font-size: 0.85rem; color: #666;}
[data-testid="stMetricDelta"] {font-size: 0.82rem;}
[data-testid="stVerticalBlockBorderWrapper"] {border-radius: 12px; background: #ffffff;}
.badge {display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: 0.72rem;
        font-weight: 650; letter-spacing: 0.02em; margin-right: 0.5rem; vertical-align: 2px;}
.card-title {font-weight: 650; font-size: 1.02rem;}
.card-meta {color: #666; font-size: 0.8rem; margin-left: 0.3rem;}
.impact {text-align: right; font-size: 1.35rem; font-weight: 650; letter-spacing: -0.01em; line-height: 1.2;}
.impact small {display: block; color: #666; font-size: 0.75rem; font-weight: 400;}
.kv {color: #666; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600;}
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=3600, show_spinner="Reading the marts...")
def load() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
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
    cohorts = q(f"select * from `{PROJECT}.marts.fct_customer_cohorts`")
    for c in ("cumulative_cm2_per_customer", "ncac", "cm2", "net_revenue", "cumulative_cm2", "cohort_ad_spend"):
        cohorts[c] = cohorts[c].astype(float)
    cohorts["cohort_month"] = pd.to_datetime(cohorts["cohort_month"]).dt.strftime("%Y-%m")
    for df in (daily, ads):
        for c in df.columns:
            if c not in ("date", "channel", "platform", "campaign_name"):
                df[c] = df[c].astype(float)
    audit["impact_usd"] = audit["impact_usd"].astype(float)
    return daily, ads, audit, lines, cohorts


def usd(x):
    if x is None or pd.isna(x):
        return "–"
    if round(x) == 0:
        return "–"
    return f"−${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def month_label(mo: str | None) -> str:
    return pd.to_datetime(mo + "-01").strftime("%b %Y") if mo else ""


def delta(cur, prev, pct=True, vs=""):
    """Signed change vs the previous month, e.g. '+4.2% vs Aug 2026' (Streamlit colors it by the sign)."""
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev) or prev == 0:
        return None
    change = f"{(cur / prev - 1):+.1%}" if pct else f"{(cur - prev) * 100:+.1f} pp"
    return f"{change} vs {vs}" if vs else change


def sparkline(values: pd.DataFrame, field: str, fmt: str):
    """12-month trend in a de-emphasis grey; the selected month is the blue dot."""
    import altair as alt
    base = alt.Chart(values).encode(
        x=alt.X("month:N", sort=None, axis=None),
        y=alt.Y(f"{field}:Q", axis=None, scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("label:N", title="Month"), alt.Tooltip(f"{field}:Q", title="Value", format=fmt)])
    line = base.mark_line(strokeWidth=2, color=MUTED, interpolate="monotone")
    dot = base.transform_filter(alt.datum.selected).mark_circle(size=64, color=SERIES[0])
    return (line + dot).properties(height=46).configure_view(strokeWidth=0)


def yoy_text(cur, ya, pct=True, label="", inverse=False):
    """Colored year-over-year line under a tile, e.g. ':green[▲ +36.6%] vs Jan 2025'.
    inverse: lower is better (costs), so a fall is green."""
    if cur is None or ya is None or pd.isna(cur) or pd.isna(ya) or ya == 0:
        return "Year over year: no data a year ago"
    change = (cur / ya - 1) if pct else (cur - ya)
    text = f"{change:+.1%}" if pct else f"{change * 100:+.1f} pp"
    good = (change < 0) if inverse else (change > 0)
    arrow = "▲" if change > 0 else "▼" if change < 0 else "■"
    color = "gray" if change == 0 else ("green" if good else "red")
    return f":{color}[{arrow} {text}] vs {label}"


MONTH_ORDER = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def yoy_chart(df: pd.DataFrame, field: str, title: str, fmt: str, selected: str):
    """One line per year over Jan..Dec, so a month is compared with the same month last year.
    The latest year is the accent; earlier years recede to grey. The dot marks the selected month."""
    import altair as alt
    d = df[["month", field]].copy()
    d["year"] = d["month"].str[:4]
    d["mon"] = pd.to_datetime(d["month"] + "-01").dt.strftime("%b")
    years = sorted(d["year"].unique())
    colors = ["#9c9c9c"] * (len(years) - 1) + [SERIES[0]]
    c = alt.Color("year:N", title=None, scale=alt.Scale(domain=years, range=colors),
                  legend=alt.Legend(orient="top", labelColor=INK_2, symbolType="stroke", symbolStrokeWidth=2))
    x = alt.X("mon:N", sort=MONTH_ORDER, title=None,
              axis=alt.Axis(labelColor=INK_2, tickColor=MUTED, domainColor=MUTED, labelAngle=0))
    yy = alt.Y(f"{field}:Q", title=title, axis=alt.Axis(format=fmt, labelColor=INK_2, titleColor=INK_2,
                                                        gridColor=GRID, domain=False, ticks=False, tickCount=5))
    tip = [alt.Tooltip("mon:N", title="Month"), alt.Tooltip("year:N", title="Year"),
           alt.Tooltip(f"{field}:Q", title=title, format=fmt)]
    lines = alt.Chart(d).mark_line(strokeWidth=2, interpolate="monotone").encode(x=x, y=yy, color=c)
    pts = alt.Chart(d).mark_circle(size=40, opacity=0.001).encode(x=x, y=yy, tooltip=tip)
    sel = alt.Chart(d[d["month"] == selected]).mark_circle(size=80, color=SERIES[0]).encode(x=x, y=yy, tooltip=tip)
    return (lines + pts + sel).properties(height=280).configure_view(strokeWidth=0)


def line_chart(df: pd.DataFrame, y: str, color: str, y_title: str, y_format: str, domain, colors, selected: str):
    """Thin lines, recessive axes, a crosshair-style tooltip and a rule at the selected month."""
    import altair as alt
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%b %y", labelColor=INK_2, tickColor=MUTED,
                                                    domainColor=MUTED, grid=False, labelAngle=0))
    yy = alt.Y(f"{y}:Q", title=y_title, axis=alt.Axis(format=y_format, labelColor=INK_2, titleColor=INK_2,
                                                      gridColor=GRID, domain=False, ticks=False, tickCount=5))
    c = alt.Color(f"{color}:N", title=None, scale=alt.Scale(domain=domain, range=colors),
                  legend=alt.Legend(orient="top", labelColor=INK_2, symbolType="stroke", symbolStrokeWidth=2))
    lines = alt.Chart(df).mark_line(strokeWidth=2, interpolate="monotone").encode(x=x, y=yy, color=c)
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False)
    points = alt.Chart(df).mark_circle(size=60).encode(
        x="date:T", y=f"{y}:Q", color=c,
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("date:T", title="Month", format="%b %Y"), alt.Tooltip(f"{color}:N", title=""),
                 alt.Tooltip(f"{y}:Q", title=y_title, format=y_format)]).add_params(hover)
    rule = alt.Chart(pd.DataFrame({"date": [pd.to_datetime(selected + "-01")]})).mark_rule(
        color=MUTED, strokeDash=[4, 4]).encode(x="date:T")
    return (rule + lines + points).properties(height=300).configure_view(strokeWidth=0)


daily, ads, audit, lines, cohorts = load()
m = insights.monthly(daily)
camp = insights.campaigns_monthly(ads)
months = sorted(m["month"].unique())

# --------------------------------------------------------------------------- header + controls
head, c1, c2 = st.columns([2.2, 1, 2.2], vertical_alignment="bottom")
head.title("Commerce Overview")
month = c1.selectbox("Month", months[::-1], index=0, format_func=month_label)
channels = c2.multiselect("Channels", CHANNELS, default=CHANNELS)
st.markdown(
    "<div class='subtitle'>"
    "AI-powered commerce analytics · "
    "Explore performance, uncover trends and turn data into decisions"
    "</div>",
    unsafe_allow_html=True
)

# --------------------------------------------------------------------------- headline numbers + 12-month trend
k = insights.kpis(m, camp, month, channels)
cur, prev = k["current"], k["previous"] or {}
vs = month_label(k["previous_month"])
window = months[max(0, months.index(month) - 11): months.index(month) + 1]
trend = pd.DataFrame([{"month": mo, "label": month_label(mo), "selected": mo == month,
                       **insights.kpis(m, camp, mo, channels)["current"]} for mo in window])
for f in ("net_revenue", "cm3", "cm3_margin", "mer", "roas", "orders", "aov", "new_customers", "returning_share", "ncac"):
    if f not in trend:
        continue
    trend[f] = pd.to_numeric(trend[f], errors="coerce")

ya = k["year_ago"] or {}
ya_label = month_label(k["year_ago_month"])


LOWER_IS_BETTER = {"ncac"}


def tiles(specs):
    """Stat tiles: value, delta vs the previous month, year over year, and a 12-month sparkline."""
    for col, (label, field, value, pct, help_text, fmt) in zip(st.columns(len(specs)), specs):
        inverse = field in LOWER_IS_BETTER
        with col.container(border=True):
            st.metric(label, value, delta(cur.get(field), prev.get(field), pct=pct, vs=vs), help=help_text,
                      delta_color="inverse" if inverse else "normal")
            st.markdown(yoy_text(cur.get(field), ya.get(field), pct=pct, label=ya_label, inverse=inverse) if ya_label
                        else "Year over year: no data a year ago")
            if field in trend and trend[field].notna().sum() > 1:
                st.altair_chart(sparkline(trend, field, fmt), use_container_width=True)


# label, field, value, delta as % (else pp), help, sparkline tooltip format
tiles([
    ("Net revenue", "net_revenue", usd(cur["net_revenue"]), True,
     "Gross revenue minus discounts and refunds (refunds attributed to the order date).", "$,.0f"),
    ("Profit after ads (CM3)", "cm3", usd(cur["cm3"]), True,
     "Contribution margin 3: net revenue minus COGS, shipping, payment and marketplace fees and ad spend.", "$,.0f"),
    ("Profit margin after ads", "cm3_margin", f"{cur['cm3_margin']:.1%}" if cur["cm3_margin"] else "–", False,
     "CM3 as a share of net revenue.", ".1%"),
    ("Marketing efficiency (MER)", "mer", f"${cur['mer']:.2f}" if cur["mer"] else "–", True,
     "Marketing efficiency ratio: net revenue of the selected channels per dollar of total ad spend. "
     "Does not depend on attribution.", "$.2f"),
    ("Attributed ROAS", "roas", f"${cur['roas']:.2f}" if cur["roas"] else "–", True,
     f"Revenue of UTM-matched orders per ad dollar. The platforms report ${cur['platform_roas']:.2f}."
     if cur["platform_roas"] else "Revenue of UTM-matched orders per ad dollar.", "$.2f"),
])

if "orders" in cur:
    st.markdown("<div class='section'>Customers · webshop</div><div class='section-note'>Understand what "
                "drives revenue growth: customer acquisition, repeat purchases and average order value.</div>", unsafe_allow_html=True)
    tiles([
        ("Orders", "orders", f"{cur['orders']:,.0f}", True, "Webshop orders.", ",.0f"),
        ("Average order value", "aov", f"${cur['aov']:.2f}" if cur["aov"] else "–", True,
         "Webshop net revenue per order.", "$.2f"),
        ("New customers", "new_customers", f"{cur['new_customers']:,.0f}", True,
         "Customers placing their first order (since Jan 2025; early months overstate new customers).", ",.0f"),
        ("Repeat order share", "returning_share", f"{cur['returning_share']:.1%}" if cur["returning_share"] else "–",
         False, "Share of webshop orders from customers who bought before. The retention signal.", ".1%"),
        ("New-customer cost (nCAC)", "ncac", f"${cur['ncac']:.2f}" if cur["ncac"] else "–", True,
         "Total ad spend / new customers (blended). Lower is better.", "$.2f"),
    ])

# --------------------------------------------------------------------------- what needs attention
probs = insights.problems(m, camp, None, month, lines)
if channels != CHANNELS:
    probs = probs[(probs["area"] != "margin") | probs["subject"].isin(channels)]
probs = insights.with_history(probs, m, camp, month, lines)

# What the USD figure means depends on the rule that raised the problem.
IMPACT_LABELS = {
    "campaign_break_even": "lost after margin this month",
    "campaign_vs_account": "below the account average this month",
    "attribution": "revenue over-claimed by the platform",
    "data": "misstated in the sources",
    "margin_6m": "margin lost vs the 6-month average",
    "margin_yoy": "margin lost vs the same month last year",
}
STATUS = {"new": ("#257de0", "New"), "worse": ("#dc3c3d", "Worse")}


def problem_card(r):
    """Full card: what happened, why, the action, and the impact."""
    with st.container(border=True):
        bg, fg, label = SEVERITY.get(r.severity, SEVERITY["medium"])
        sc, st_label = STATUS.get(r.status, ("#666666", "Ongoing"))
        since = "" if r.status == "new" else f"<span class='card-meta'>· since {month_label(r.since)} ({r.months} months)</span>"
        left_col, right_col = st.columns([5, 1])
        left_col.markdown(
            f"<span class='badge' style='background:{bg};color:{fg}'>● {label}</span>"
            f"<span class='badge' style='background:transparent;color:{sc};border:1px solid {sc}'>{st_label}</span>"
            f"<span class='card-title'>{r.subject}</span><span class='card-meta'>· {r.area}</span>{since}",
            unsafe_allow_html=True)
        left_col.markdown(f"{r.finding}  \n<span class='kv'>Why</span>&nbsp; {r.root_cause}  \n"
                          f"<span class='kv'>Action</span>&nbsp; **{r.action}** · owner: {r.owner}",
                          unsafe_allow_html=True)
        if r.impact_usd:
            total = (f"<small>{usd(r.cumulative_impact)} since {month_label(r.since)}</small>"
                     if r.months > 1 else "")
            right_col.markdown(f"<div class='impact'>{usd(r.impact_usd)}"
                               f"<small>{IMPACT_LABELS.get(r.rule, 'this month')}</small>{total}</div>",
                               unsafe_allow_html=True)


fresh = probs[probs["status"].isin(["new", "worse"])]
ongoing = probs[probs["status"] == "ongoing"]
st.markdown(f"<div class='section'>Needs attention in {month_label(month)}</div>"
            "<div class='section-note'>New or worse than last month: what happened, why, and the one action "
            "from the catalog. Highest severity first.</div>", unsafe_allow_html=True)
if probs.empty:
    st.success("No problems above the thresholds this month.")
elif fresh.empty:
    st.info(f"Nothing new or worse in {month_label(month)}. The ongoing problems below are still open.")
for r in fresh.itertuples():
    problem_card(r)

if not ongoing.empty:
    st.markdown("<div class='section' style='font-size:1rem'>Ongoing</div><div class='section-note'>Open for "
                "more than one month and not worse than last month. Expand for the full card.</div>",
                unsafe_allow_html=True)
    for r in ongoing.itertuples():
        _, _, label = SEVERITY.get(r.severity, SEVERITY["medium"])
        cost = f" · {usd(r.cumulative_impact)} so far" if r.impact_usd else ""
        with st.expander(f"{label} · {r.subject} · since {month_label(r.since)} ({r.months} months){cost}"):
            problem_card(r)

with st.expander("How problems are detected"):
    st.caption(
        f"Campaigns with ≥ ${insights.CAMPAIGN_MIN_SPEND:,} spend whose ROAS is below break-even "
        "(1 / webshop CM2 margin), i.e. they lose money after margin; platforms claiming more than "
        f"{insights.OVER_CLAIM_LIMIT:.0%} of warehouse revenue; channels whose CM2 margin is more than "
        f"{insights.MARGIN_DROP_PP} pp below their previous {insights.TREND_MONTHS}-month average, or more than "
        f"{insights.YOY_DROP_PP} pp below the same month last year (slow erosion) "
        "(a product-cost driven drop is split into product mix and unit margin). "
        "Every action comes from a fixed catalog (app/actions.yml).")

# --------------------------------------------------------------------------- trends
st.markdown("<div class='section'>Trends</div><div class='section-note'>Year over year: each line is one "
            f"year, so a month sits above the same month last year; the dot is {month_label(month)}. "
            "Hover for values.</div>", unsafe_allow_html=True)
mm = m[m["channel"].isin(channels)].groupby("month", as_index=False)[["net_revenue", "cm3"]].sum()
r1, r2 = st.columns(2)
with r1.container(border=True):
    st.markdown("**Net revenue by month, year over year**")
    st.altair_chart(yoy_chart(mm, "net_revenue", "Net revenue", "$,.0f", month), use_container_width=True)
with r2.container(border=True):
    st.markdown("**Profit after ads (CM3) by month, year over year**")
    st.altair_chart(yoy_chart(mm, "cm3", "Profit after ads", "$,.0f", month), use_container_width=True)

r3, r4 = st.columns(2)
web = m[m["channel"] == "webshop"]
if "webshop" in channels and "new_customer_revenue" in web:
    nv = web[["month", "new_customer_revenue", "returning_revenue"]].copy()
    nv["date"] = pd.to_datetime(nv["month"] + "-01")
    nv = nv.melt(id_vars=["date"], value_vars=["new_customer_revenue", "returning_revenue"],
                 var_name="type", value_name="usd")
    nv["type"] = nv["type"].map({"new_customer_revenue": "New customers", "returning_revenue": "Returning customers"})
    with r3.container(border=True):
        st.markdown("**Webshop revenue: new vs returning customers**")
        st.altair_chart(line_chart(nv, "usd", "type", "USD", "$,.0f", ["New customers", "Returning customers"],
                                   SERIES[:2], month), use_container_width=True)
cm = m[m["channel"].isin(channels)].copy()
cm["date"] = pd.to_datetime(cm["month"] + "-01")
cm["margin"] = (cm["cm2"] / cm["net_revenue"]).replace([float("inf"), float("-inf")], float("nan"))
with r4.container(border=True):
    st.markdown("**Margin before ads (CM2 %), by channel**")
    st.altair_chart(line_chart(cm, "margin", "channel", "CM2 margin", ".0%",
                               [c for c in CHANNELS if c in channels],
                               [CHANNEL_COLORS[c] for c in CHANNELS if c in channels], month),
                    use_container_width=True)

# --------------------------------------------------------------------------- customer value by cohort
if "webshop" in channels and not cohorts.empty:
    st.markdown("<div class='section'>Customer value by cohort · webshop</div><div class='section-note'>"
                "Customers grouped by the month of their first order. CM2 per customer, cumulative, after 0, 1, 3, "
                "6 and 12 months, against what it cost to acquire them (nCAC). Payback = the month the margin "
                "covers the nCAC (M0 = on the first order). Empty = not reached yet.</div>", unsafe_allow_html=True)
    cv = insights.cohort_value(cohorts)
    cv = cv[cv["cohort"] <= month].tail(12).iloc[::-1]
    cv["cohort"] = cv["cohort"].map(month_label)
    cv["payback"] = cv["payback_month"].map(lambda x: "–" if pd.isna(x) else f"M{int(x)}")
    cv["ltv_cac"] = cv.apply(lambda r: f"{r.ltv_cac:.1f}x (M{int(r.ltv_cac_horizon)})" if pd.notna(r.ltv_cac) else "–",
                             axis=1)
    show = cv[["cohort", "customers", "ncac", "m0", "m1", "m3", "m6", "m12", "ltv_cac", "payback"]].rename(columns={
        "cohort": "Cohort", "customers": "Customers", "ncac": "nCAC", "m0": "M0", "m1": "M1", "m3": "M3",
        "m6": "M6", "m12": "M12", "ltv_cac": "Margin : nCAC", "payback": "Payback"})
    money = lambda x: "" if pd.isna(x) else f"${x:,.2f}"  # noqa: E731
    st.dataframe(show.style.format({"Customers": "{:,.0f}", "nCAC": money, "M0": money, "M1": money, "M3": money,
                                    "M6": money, "M12": money}),
                 hide_index=True, use_container_width=True)

# --------------------------------------------------------------------------- detail
st.markdown(f"<div class='section'>Margin waterfall by channel · {month_label(month)}</div>"
            "<div class='section-note'>From net revenue to profit after ads.</div>", unsafe_allow_html=True)
x = m[(m["month"] == month) & (m["channel"].isin(channels))].set_index("channel")
wf = pd.DataFrame({
    "Net revenue": x["net_revenue"], "COGS": -x["cogs"], "CM1": x["cm1"],
    "Shipping, fees": x["cm2"] - x["cm1"], "CM2": x["cm2"], "Ad spend": -x["ad_spend"], "CM3": x["cm3"],
    "CM3 %": x["cm3"] / x["net_revenue"]})
wf.index.name = "Channel"
st.dataframe(wf.style.format({c: usd for c in wf.columns if c != "CM3 %"} | {"CM3 %": "{:.1%}"}),
             use_container_width=True)

st.markdown(f"<div class='section'>Campaigns · {month_label(month)}</div><div class='section-note'>"
            "What the platform says vs what the orders show. CVR = orders per click; CPA and actual ROAS "
            "from UTM-matched orders.</div>", unsafe_allow_html=True)
c = camp[camp["month"] == month].sort_values("spend", ascending=False)
st.dataframe(
    c[["platform", "campaign_name", "spend", "ctr", "cvr", "cpa", "platform_roas", "roas", "over_claim"]]
    .rename(columns={"platform": "Platform", "campaign_name": "Campaign", "spend": "Spend",
                     "ctr": "CTR", "cvr": "CVR (orders / click)", "cpa": "CPA (actual)",
                     "platform_roas": "ROAS (platform)", "roas": "ROAS (actual)", "over_claim": "Over-claim"})
    .style.format({"Spend": "${:,.0f}", "CTR": "{:.2%}", "CVR (orders / click)": "{:.1%}", "CPA (actual)": "${:,.2f}",
                   "ROAS (platform)": "{:.2f}", "ROAS (actual)": "{:.2f}", "Over-claim": "{:.2f}x"}),
    hide_index=True, use_container_width=True)

with st.expander("Data Trust Audit: known problems in the source data"):
    a = audit[["check_id", "check_name", "impact_type", "affected_records", "impact_usd", "severity",
               "first_seen", "last_seen"]].copy()
    a["impact_usd"] = a["impact_usd"].map(usd)
    a["affected_records"] = a["affected_records"].map(lambda n: f"{int(n):,}")
    a.columns = ["ID", "Problem", "Type", "Records affected", "Impact", "Severity", "First seen", "Last seen"]
    st.dataframe(a, hide_index=True)
    st.caption("Whole period. The numbers on this page are already corrected for these problems in the dbt "
               "models; the action for each is to fix it at the source.")
