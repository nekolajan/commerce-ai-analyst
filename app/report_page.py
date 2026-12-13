"""Commerce overview: answer -> root cause -> action.

Reads the verified marts in BigQuery live (no copies, no exports), shows the headline numbers for a
month or a week, a three-sentence summary, what changed, retention, products, wholesale accounts, and every
problem with its root cause and one action from a fixed catalog.

Run:
    streamlit run app/report_page.py
Settings (env): COMMERCE_PROJECT (default ai-project-20260601), COMMERCE_LOCATION (default EU).
"""
from __future__ import annotations

import html
import os
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import insights  # noqa: E402

PROJECT = os.environ.get("COMMERCE_PROJECT", "ai-project-20260601")
LOCATION = os.environ.get("COMMERCE_LOCATION", "EU")
CHANNELS = ["webshop", "amazon_us", "amazon_ca", "amazon_uk", "wholesale"]

st.set_page_config(page_title="Hearth & Hollow · Commerce Overview", layout="wide")

# ---------------------------------------------------------------------------------------------- design
# Data colors: the validated reference palette (dataviz skill), categorical slots in fixed order.
# UI chrome: a slate/indigo system (navy header, white cards, soft shadows); status colors are reserved
# for good/bad and severity and always come with a text label or an arrow.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]
CHANNEL_COLORS = dict(zip(CHANNELS, SERIES))
BLUES = ["#eef4fd", "#d3e3fa", "#a9c9f5", "#73a8ee", "#3d86e4", "#1f63b8", "#14427d"]   # sequential, light->dark
INK, INK_2, GRID, MUTED, PRIOR = "#101828", "#667085", "#eef0f4", "#d0d5dd", "#98a2b3"
SEVERITY = {"high": ("#d92d20", "High"), "medium": ("#f79009", "Medium")}
STATUS = {"new": ("#257de0", "New"), "worse": ("#d92d20", "Worse"), "ongoing": ("#667085", "Ongoing")}

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html, body, .stApp, .stMarkdown, button, input, textarea, [data-testid="stDataFrame"] {
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }
.stApp { background: #f5f7fb; }
.block-container { padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1360px; }
[data-testid="stVerticalBlockBorderWrapper"] { background: #ffffff; border: 1px solid #eaecf0 !important;
  border-radius: 14px; box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 1px 3px rgba(16,24,40,.06); }

.hero { background: linear-gradient(120deg, #0b1530 0%, #14295c 55%, #1f4fa8 100%); color: #fff;
  border-radius: 18px; padding: 22px 28px 20px; margin-bottom: 14px; }
.hero .eyebrow { color: #9db8ef; font-size: .74rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; }
.hero h1 { color: #fff; font-size: 1.85rem; font-weight: 700; letter-spacing: -.02em; margin: 2px 0 4px; padding: 0; }
.hero .sub { color: #c7d3ec; font-size: .92rem; }
.hero .chips { margin-top: 12px; }
.hero .chip { display: inline-block; background: rgba(255,255,255,.10); border: 1px solid rgba(255,255,255,.16);
  color: #e6ecf8; border-radius: 999px; padding: 2px 11px; font-size: .75rem; margin: 0 6px 4px 0; }

.section { margin: 2.1rem 0 .7rem; }
.section .eyebrow { color: #257de0; font-size: .72rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
.section .title { color: #101828; font-size: 1.22rem; font-weight: 650; letter-spacing: -.01em; }
.section .note { color: #667085; font-size: .86rem; margin-top: 2px; }
.chart-title { color: #101828; font-weight: 600; font-size: .95rem; }
.chart-note { color: #667085; font-size: .8rem; margin-bottom: 4px; }

.kpi-label { color: #475467; font-size: .82rem; font-weight: 500; }
.kpi-label .info { color: #98a2b3; cursor: help; margin-left: 3px; }
.kpi-value { color: #101828; font-size: 1.72rem; font-weight: 650; letter-spacing: -.02em; margin: 2px 0 6px; }
.pill-row { font-size: .76rem; color: #667085; margin-bottom: 3px; white-space: nowrap; }
.pill { display: inline-block; border-radius: 999px; padding: 1px 8px; font-weight: 600; margin-right: 5px; }
.pill.good { background: #ecfdf3; color: #067647; }
.pill.bad { background: #fef3f2; color: #b42318; }
.pill.flat { background: #f2f4f7; color: #475467; }

.card { background: #fff; border: 1px solid #eaecf0; border-left: 4px solid var(--accent);
  border-radius: 12px; padding: 14px 18px; margin-bottom: 10px;
  box-shadow: 0 1px 2px rgba(16,24,40,.04); display: flex; gap: 18px; }
.card .body { flex: 1; }
.card .head { margin-bottom: 4px; }
.badge { display: inline-block; border-radius: 999px; padding: 1px 9px; font-size: .7rem; font-weight: 650;
  letter-spacing: .02em; margin-right: 6px; vertical-align: 2px; }
.card .subject { font-weight: 650; color: #101828; }
.card .meta { color: #667085; font-size: .8rem; margin-left: 4px; }
.card .text { color: #344054; font-size: .88rem; line-height: 1.5; }
.card .kv { color: #667085; font-size: .7rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; margin-right: 6px; }
.card .impact { text-align: right; min-width: 170px; }
.card .impact .amount { color: #101828; font-size: 1.3rem; font-weight: 700; letter-spacing: -.01em; }
.card .impact small { display: block; color: #667085; font-size: .74rem; line-height: 1.3; }
.summary { background: #fff; border: 1px solid #eaecf0; border-radius: 14px; padding: 16px 22px 12px;
  box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 1px 3px rgba(16,24,40,.06); margin: 4px 0 2px;
  border-top: 3px solid #257de0; }
.summary .eyebrow { color: #257de0; font-size: .72rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
.summary ol { margin: 6px 0 4px 1.1rem; padding: 0; }
.summary li { color: #101828; font-size: .96rem; line-height: 1.55; margin-bottom: 4px; padding-left: 4px; }
.summary .foot { color: #98a2b3; font-size: .74rem; margin-top: 4px; }
.callout { background: #eef4fd; border: 1px solid #d3e3fa; color: #14427d; border-radius: 12px;
  padding: 10px 14px; font-size: .88rem; margin-bottom: 10px; }
</style>
""", unsafe_allow_html=True)



def style(chart):
    """Shared chart styling (Inter, transparent background, recessive axes). Charts are drawn with
    theme=None so Streamlit's own chart theme does not override it."""
    return (chart.configure(font="Inter", background="transparent")
            .configure_view(strokeWidth=0)
            .configure_axis(labelColor=INK_2, titleColor=INK_2, gridColor=GRID, domainColor=MUTED, tickColor=MUTED,
                            labelFontSize=11, titleFontSize=11, titleFontWeight=500)
            .configure_legend(labelColor=INK_2, labelFontSize=11, orient="top", title=None))


def show_chart(chart):
    st.altair_chart(style(chart), use_container_width=True, theme=None)


# ---------------------------------------------------------------------------------------------- data
@st.cache_data(ttl=3600, show_spinner="Reading the marts...")
def load() -> tuple[pd.DataFrame, ...]:
    from google.cloud import bigquery
    client = bigquery.Client(project=PROJECT, location=LOCATION)
    q = lambda sql: client.query(sql).to_dataframe()  # noqa: E731
    daily = q(f"select * from `{PROJECT}.marts.fct_channel_margin_daily`")
    ads = q(f"select date, platform, campaign_name, spend, impressions, clicks, warehouse_orders, "
            f"platform_conversions, platform_revenue, warehouse_revenue "
            f"from `{PROJECT}.marts.fct_ad_attribution_daily`")
    audit = q(f"select * from `{PROJECT}.audit.audit_data_trust_report`")
    lines = q(f"select format_date('%Y-%m', order_date) as month, channel, sku, product_title, category, "
              f"sum(quantity) as units, sum(net_sales) as net_sales, sum(refunds) as refunds, sum(cogs) as cogs "
              f"from `{PROJECT}.marts.fct_order_line_margin` group by 1, 2, 3, 4, 5")
    lines[["units", "net_sales", "refunds", "cogs"]] = lines[["units", "net_sales", "refunds", "cogs"]].astype(float)
    cohorts = q(f"select * from `{PROJECT}.marts.fct_customer_cohorts`")
    for c in cohorts.columns:
        if c != "cohort_month":
            cohorts[c] = cohorts[c].astype(float)
    cohorts["cohort_month"] = pd.to_datetime(cohorts["cohort_month"]).dt.strftime("%Y-%m")
    for df in (daily, ads):
        for c in df.columns:
            if c not in ("date", "channel", "platform", "campaign_name"):
                df[c] = df[c].astype(float)
    audit["impact_usd"] = audit["impact_usd"].astype(float)
    wholesale = q(f"select order_id, order_date, customer_id as account_id, net_revenue, cogs, shipping_cost, cm2 "
                  f"from `{PROJECT}.marts.fct_order_margin` where channel = 'wholesale'")
    for c in ["net_revenue", "cogs", "shipping_cost", "cm2"]:
        wholesale[c] = wholesale[c].astype(float)
    accounts = q(f"select account_id, account_name, country, contract_currency "
                 f"from `{PROJECT}.marts.dim_wholesale_accounts`")
    return daily, ads, audit, lines, cohorts, wholesale, accounts


def usd(x, cents=False):
    if x is None or pd.isna(x) or (round(x) == 0 and not cents):
        return "–"
    s = f"${abs(x):,.2f}" if cents else f"${abs(x):,.0f}"
    return f"−{s}" if x < 0 else s


def ratio(x):
    """ROAS / MER: dollars of revenue per dollar of ad spend, shown as a multiple."""
    return "–" if x is None or pd.isna(x) else f"{x:.2f}x"


def label(key, long=False):
    return insights.period_label(key, long)


def section(eyebrow, title, note=""):
    st.markdown(f"<div class='section'><div class='eyebrow'>{eyebrow}</div><div class='title'>{title}</div>"
                f"<div class='note'>{note}</div></div>", unsafe_allow_html=True)


def pill(cur, base, pct=True, vs="", inverse=False):
    """'▲ +10.0%  vs Aug 2026' as a green / red / grey pill. inverse: lower is better (costs)."""
    if cur is None or base is None or pd.isna(cur) or pd.isna(base) or base == 0:
        return f"<div class='pill-row'><span class='pill flat'>n/a</span>vs {vs or 'earlier'}</div>"
    change = (cur / base - 1) if pct else (cur - base)
    text = f"{change:+.1%}" if pct else f"{change * 100:+.1f} pp"
    arrow = "▲" if change > 0 else "▼" if change < 0 else "■"
    kind = "flat" if abs(change) < 1e-9 else ("good" if (change < 0) == inverse else "bad")
    return f"<div class='pill-row'><span class='pill {kind}'>{arrow} {text}</span>vs {vs}</div>"


# ---------------------------------------------------------------------------------------------- charts
def sparkline(values: pd.DataFrame, field: str, fmt: str):
    """Recent trend in grey; the selected period is the blue dot."""
    base = alt.Chart(values).encode(
        x=alt.X("key:N", sort=None, axis=None),
        y=alt.Y(f"{field}:Q", axis=None, scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("label:N", title="Period"), alt.Tooltip(f"{field}:Q", title="Value", format=fmt)])
    area = base.mark_area(color=SERIES[0], opacity=0.07, interpolate="monotone")
    line = base.mark_line(strokeWidth=2, color=PRIOR, interpolate="monotone")
    dot = base.transform_filter(alt.datum.selected).mark_circle(size=70, color=SERIES[0], opacity=1)
    return (area + line + dot).properties(height=48)


def yoy_chart(df: pd.DataFrame, field: str, title: str, fmt: str, selected: str, grain: str):
    """One line per year over Jan..Dec (or week 1..53): a period sits above the same period last year.
    The latest year is the accent, earlier years recede to grey; the dot is the selected period."""
    d = df[["month", field]].copy()
    d["year"] = d["month"].str[:4]
    if grain == "week":
        d["x"] = d["month"].str[-2:].astype(int)
        x = alt.X("x:Q", title="ISO week", scale=alt.Scale(domain=[1, 53]), axis=alt.Axis(tickCount=13, grid=False))
    else:
        d["x"] = pd.to_datetime(d["month"] + "-01").dt.strftime("%b")
        x = alt.X("x:N", sort=insights_month_order(), title=None, axis=alt.Axis(labelAngle=0, grid=False))
    years = sorted(d["year"].unique())
    color = alt.Color("year:N", scale=alt.Scale(domain=years, range=[PRIOR] * (len(years) - 1) + [SERIES[0]]),
                      legend=alt.Legend(symbolType="stroke", symbolStrokeWidth=2))
    y = alt.Y(f"{field}:Q", title=title, axis=alt.Axis(format=fmt, tickCount=5, domain=False, ticks=False))
    tip = [alt.Tooltip("month:N", title="Period"), alt.Tooltip(f"{field}:Q", title=title, format=fmt)]
    lines = alt.Chart(d).mark_line(strokeWidth=2.2, interpolate="monotone").encode(x=x, y=y, color=color)
    hover = alt.Chart(d).mark_circle(size=60, opacity=0.001).encode(x=x, y=y, tooltip=tip)
    sel = alt.Chart(d[d["month"] == selected]).mark_circle(size=90, color=SERIES[0]).encode(x=x, y=y, tooltip=tip)
    return (lines + hover + sel).properties(height=270)


def insights_month_order():
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def line_chart(df: pd.DataFrame, y: str, color: str, y_title: str, y_format: str, domain, colors, selected_date):
    """Thin lines, recessive axes, hover tooltips and a dashed rule at the selected period."""
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%b %y", labelAngle=0, grid=False))
    yy = alt.Y(f"{y}:Q", title=y_title, axis=alt.Axis(format=y_format, tickCount=5, domain=False, ticks=False))
    c = alt.Color(f"{color}:N", scale=alt.Scale(domain=domain, range=colors),
                  legend=alt.Legend(symbolType="stroke", symbolStrokeWidth=2))
    lines = alt.Chart(df).mark_line(strokeWidth=2.2, interpolate="monotone").encode(x=x, y=yy, color=c)
    tip = [alt.Tooltip("date:T", title="Period", format="%d %b %Y"), alt.Tooltip(f"{color}:N", title=""),
           alt.Tooltip(f"{y}:Q", title=y_title, format=y_format)]
    pts = alt.Chart(df).mark_circle(size=50, opacity=0.001).encode(x="date:T", y=f"{y}:Q", tooltip=tip)
    rule = alt.Chart(pd.DataFrame({"date": [selected_date]})).mark_rule(color=PRIOR, strokeDash=[4, 4]).encode(x="date:T")
    return (rule + lines + pts).properties(height=270)


def channel_margin_chart(cur_df: pd.DataFrame, ya_df: pd.DataFrame, period_text: str, ya_text: str):
    """CM2 % per channel: a bar for the selected period, a dark tick for the same period last year."""
    d = cur_df.assign(when=period_text)
    ticks = ya_df.assign(when=ya_text)
    y = alt.Y("channel:N", sort=CHANNELS, title=None, axis=alt.Axis(domain=False, ticks=False))
    top = max(float(cur_df["margin"].max()), float(ya_df["margin"].max()) if len(ya_df) else 0)
    x = alt.X("margin:Q", title="CM2 % of net revenue", axis=alt.Axis(format=".0%", tickCount=5),
              scale=alt.Scale(domain=[0, top * 1.18]))   # room for the value labels
    tip = [alt.Tooltip("channel:N"), alt.Tooltip("when:N", title=""), alt.Tooltip("margin:Q", title="CM2 %", format=".1%"),
           alt.Tooltip("net_revenue:Q", title="Net revenue", format="$,.0f")]
    bars = alt.Chart(d).mark_bar(cornerRadiusEnd=4, height=18).encode(
        x=x, y=y, color=alt.Color("channel:N", scale=alt.Scale(domain=CHANNELS, range=SERIES), legend=None),
        tooltip=tip)
    # label after the bar or the year-ago tick, whichever ends further right, so the tick never crosses it
    ya_m = ya_df.set_index("channel")["margin"] if len(ya_df) else pd.Series(dtype=float)
    d["label_x"] = d[["margin"]].assign(ya=d["channel"].map(ya_m)).max(axis=1)
    labels = alt.Chart(d).mark_text(align="left", dx=8, color=INK, fontSize=11, fontWeight=600).encode(
        x=alt.X("label_x:Q", scale=alt.Scale(domain=[0, top * 1.18])), y=y, text=alt.Text("margin:Q", format=".1%"))
    tick = alt.Chart(ticks).mark_tick(color=INK, thickness=2, size=24).encode(x=x, y=y, tooltip=tip)
    return (bars + tick + labels).properties(height=230)


def retention_heatmap(grid: pd.DataFrame, fmt: str = ".0%"):
    """Cohort x months since the first order; sequential blues, value printed in each cell."""
    g = grid.copy()
    g["cohort_label"] = g["cohort_month"].map(label)
    order = list(dict.fromkeys(g.sort_values("cohort_month", ascending=False)["cohort_label"]))
    top = g["value"].max() or 1
    x = alt.X("months_since_first_order:O", title="Months since first order", axis=alt.Axis(labelAngle=0, domain=False, ticks=False))
    y = alt.Y("cohort_label:N", sort=order, title=None, axis=alt.Axis(domain=False, ticks=False))
    tip = [alt.Tooltip("cohort_label:N", title="Cohort"), alt.Tooltip("months_since_first_order:O", title="Month"),
           alt.Tooltip("value:Q", title="Rate", format=".1%"), alt.Tooltip("cohort_customers:Q", title="Customers", format=",.0f")]
    rect = alt.Chart(g).mark_rect(cornerRadius=3, stroke="#ffffff", strokeWidth=2).encode(
        x=x, y=y, color=alt.Color("value:Q", scale=alt.Scale(range=BLUES[:6], domain=[0, top]), legend=None),
        tooltip=tip)
    text = alt.Chart(g).mark_text(fontSize=10.5, fontWeight=500).encode(
        x=x, y=y, text=alt.Text("value:Q", format=fmt),
        color=alt.condition(alt.datum.value > top * 0.6, alt.value("#ffffff"), alt.value(INK)))
    return (rect + text).properties(height=max(220, 26 * len(order)))


def bold_total(row):
    return ["font-weight: 700; background-color: #f5f7fb" if row.name == "Total" or
            row.get("Campaign") == "Total" else "" for _ in row]


def top_products_chart(p: pd.DataFrame):
    """Horizontal bars, one hue (one series), value labels at the bar ends."""
    d = p.assign(name=p["product_title"], margin_txt=p["margin"].map(lambda x: f"{x:.0%}"))
    y = alt.Y("name:N", sort="-x", title=None, axis=alt.Axis(labelLimit=180, domain=False, ticks=False))
    tip = [alt.Tooltip("name:N", title="Product"), alt.Tooltip("profit:Q", title="Profit", format="$,.0f"),
           alt.Tooltip("net_sales:Q", title="Net sales", format="$,.0f"), alt.Tooltip("margin_txt:N", title="Margin")]
    bars = alt.Chart(d).mark_bar(color=SERIES[0], cornerRadiusEnd=4, height=16).encode(
        x=alt.X("profit:Q", title=None, axis=alt.Axis(format="$,.0f", tickCount=4, domain=False, ticks=False),
                scale=alt.Scale(domain=[0, float(d["profit"].max()) * 1.18])),   # room for the value labels
        y=y, tooltip=tip)
    text = alt.Chart(d).mark_text(align="left", dx=4, fontSize=10.5, color=INK_2).encode(
        x=alt.X("profit:Q", scale=alt.Scale(domain=[0, float(d["profit"].max()) * 1.18])), y=y,
        text=alt.Text("profit:Q", format="$,.0f"))
    return (bars + text).properties(height=300)


def product_scatter(p: pd.DataFrame, range_margin: float):
    """Every product: x = net sales (log), y = margin. Flagged bestsellers in the accent, the rest grey."""
    d = p.assign(flag=p["low_margin_bestseller"].map({True: "Low-margin bestseller", False: "Other products"}),
                 cat=p["category"].str.replace("_", " ").str.capitalize())
    tip = [alt.Tooltip("product_title:N", title="Product"), alt.Tooltip("cat:N", title="Category"),
           alt.Tooltip("net_sales:Q", title="Net sales", format="$,.0f"),
           alt.Tooltip("profit:Q", title="Profit", format="$,.0f"), alt.Tooltip("margin:Q", title="Margin", format=".1%"),
           alt.Tooltip("refund_rate:Q", title="Refund rate", format=".1%"), alt.Tooltip("sales_rank:Q", title="Sales rank")]
    pts = alt.Chart(d).mark_circle(size=70, opacity=0.85, stroke="#ffffff", strokeWidth=1).encode(
        x=alt.X("net_sales:Q", title="Net sales (log scale)", scale=alt.Scale(type="log"),
                axis=alt.Axis(format="$,.0s", tickCount=5, grid=False)),
        y=alt.Y("margin:Q", title="Margin", axis=alt.Axis(format=".0%", tickCount=5, domain=False, ticks=False)),
        color=alt.Color("flag:N", scale=alt.Scale(domain=["Other products", "Low-margin bestseller"],
                                                  range=[PRIOR, SERIES[1]]), legend=alt.Legend(title=None)),
        order=alt.Order("low_margin_bestseller:N"), tooltip=tip)
    rule = alt.Chart(pd.DataFrame({"y": [range_margin]})).mark_rule(strokeDash=[4, 4], color=INK_2).encode(y="y:Q")
    return (rule + pts).properties(height=300)


def account_share_chart(a: pd.DataFrame):
    d = a.assign(flag=(a["quiet"] | a["low_margin"]).map({True: "Needs attention", False: "Other accounts"}),
                 last=a["last_invoice"].dt.strftime("%d %b %Y"), share_txt=a["share"].map(lambda x: f"{x:.1%}"))
    y = alt.Y("account_name:N", sort=d["account_name"].tolist(), title=None,
              axis=alt.Axis(labelLimit=160, domain=False, ticks=False))
    tip = [alt.Tooltip("account_name:N", title="Account"), alt.Tooltip("revenue:Q", title="Revenue", format="$,.0f"),
           alt.Tooltip("share_txt:N", title="Share"), alt.Tooltip("last:N", title="Last invoice"),
           alt.Tooltip("days_since:Q", title="Days since")]
    bars = alt.Chart(d).mark_bar(cornerRadiusEnd=4, height=13).encode(
        x=alt.X("share:Q", title=None, axis=alt.Axis(format=".0%", tickCount=4, domain=False, ticks=False)), y=y,
        color=alt.Color("flag:N", scale=alt.Scale(domain=["Other accounts", "Needs attention"],
                                                  range=[SERIES[0], SERIES[1]]), legend=alt.Legend(title=None)),
        tooltip=tip)
    text = alt.Chart(d).mark_text(align="left", dx=4, fontSize=10.5, color=INK_2).encode(
        x="share:Q", y=y, text="share_txt:N")
    return (bars + text).properties(height=22 * len(d) + 30)


def account_margin_chart(a: pd.DataFrame, avg: float):
    d = a.assign(flag=a["low_margin"].map({True: "Low margin", False: "Other accounts"}))
    y = alt.Y("account_name:N", sort=d["account_name"].tolist(), title=None,
              axis=alt.Axis(labelLimit=160, domain=False, ticks=False))
    tip = [alt.Tooltip("account_name:N", title="Account"), alt.Tooltip("margin:Q", title="CM2 margin", format=".1%"),
           alt.Tooltip("cm2:Q", title="CM2", format="$,.0f"), alt.Tooltip("revenue:Q", title="Revenue", format="$,.0f")]
    lo = min(float(d["margin"].min()), avg) - 0.03
    dots = alt.Chart(d).mark_circle(size=80, opacity=1, stroke="#ffffff", strokeWidth=1).encode(
        x=alt.X("margin:Q", title=None, scale=alt.Scale(domain=[max(lo, -1), float(d["margin"].max()) + 0.03]),
                axis=alt.Axis(format=".0%", tickCount=5, domain=False, ticks=False)), y=y,
        color=alt.Color("flag:N", scale=alt.Scale(domain=["Other accounts", "Low margin"], range=[SERIES[0], SERIES[1]]),
                        legend=alt.Legend(title=None)), tooltip=tip)
    rule = alt.Chart(pd.DataFrame({"x": [avg]})).mark_rule(strokeDash=[4, 4], color=INK_2).encode(x="x:Q")
    return (rule + dots).properties(height=22 * len(d) + 30)


# ---------------------------------------------------------------------------------------------- header
daily, ads, audit, lines, cohorts, wholesale, accounts = load()
st.markdown(
    "<div class='hero'><div class='eyebrow'>Hearth &amp; Hollow</div><h1>Commerce Overview</h1>"
    "<div class='sub'>AI-powered commerce analytics · Explore performance, uncover trends and turn data into decisions</div>"
    "<div class='chips'><span class='chip'>USD</span><span class='chip'>America/Los_Angeles calendar</span>"
    "<span class='chip'>Live from BigQuery marts</span><span class='chip'>✓ Matched to ground truth</span></div></div>",
    unsafe_allow_html=True)

with st.container(border=True):
    c0, c1, c2 = st.columns([1, 1.3, 3], vertical_alignment="bottom")
    with c0:
        try:
            grain_label = st.segmented_control("View by", ["Month", "Week"], default="Month") or "Month"
        except AttributeError:      # older Streamlit
            grain_label = st.radio("View by", ["Month", "Week"], horizontal=True)
    grain = grain_label.lower()
    m = insights.monthly(daily, grain)
    # only complete weeks (the first and the last week of the data can be partial)
    if grain == "week":
        days = daily.assign(key=insights.period_key(daily["date"], "week").values).groupby("key")["date"].nunique()
        m = m[m["month"].isin(days[days == 7].index)]
    periods = sorted(m["month"].unique())
    period = c1.selectbox("Week" if grain == "week" else "Month", periods[::-1], index=0,
                          format_func=lambda k: label(k, long=True))
    channels = c2.multiselect("Channels", CHANNELS, default=CHANNELS)
    channels = channels or CHANNELS

camp = insights.campaigns_monthly(ads, grain)
m_month = insights.monthly(daily)                       # the problem rules and cohorts run on calendar months
camp_month = insights.campaigns_monthly(ads)
rule_month = (insights.period_start(period) + pd.Timedelta(days=3)).strftime("%Y-%m") if grain == "week" else period

# ---------------------------------------------------------------------------------------------- headline numbers
k = insights.kpis(m, camp, period, channels)
cur, prev, ya = k["current"], k["previous"] or {}, k["year_ago"] or {}
vs_prev, vs_ya = label(k["previous_month"]), label(k["year_ago_month"])
n_spark = 13 if grain == "week" else 12
window = periods[max(0, periods.index(period) - n_spark + 1): periods.index(period) + 1]
trend = pd.DataFrame([{"key": p, "label": label(p, long=True), "selected": p == period,
                       **insights.kpis(m, camp, p, channels)["current"]} for p in window])
for f in trend.columns.drop(["key", "label", "selected"]):
    trend[f] = pd.to_numeric(trend[f], errors="coerce")
LOWER_IS_BETTER = {"ncac"}


def tiles(specs):
    """Stat tiles: value, change vs the previous period and vs a year ago, and a recent-trend sparkline."""
    for col, (name, field, value, pct, help_text, fmt) in zip(st.columns(len(specs)), specs):
        inverse = field in LOWER_IS_BETTER
        with col.container(border=True):
            st.markdown(
                f"<div class='kpi-label'>{name}<span class='info' title='{html.escape(help_text, quote=True)}'>ⓘ</span></div>"
                f"<div class='kpi-value'>{value}</div>"
                + pill(cur.get(field), prev.get(field), pct, vs_prev, inverse)
                + pill(cur.get(field), ya.get(field), pct, vs_ya or "a year ago", inverse),
                unsafe_allow_html=True)
            if field in trend and trend[field].notna().sum() > 1:
                show_chart(sparkline(trend, field, fmt))


probs = insights.problems(m_month, camp_month, None, rule_month, lines)
if channels != CHANNELS:
    probs = probs[(probs["area"] != "margin") | probs["subject"].isin(channels)]
probs = insights.with_history(probs, m_month, camp_month, rule_month, lines)

# ---------------------------------------------------------------------------------------------- summary
sentences = insights.summary(k, m, period, channels, probs, label, rule_month)
st.markdown("<div class='summary'><div class='eyebrow'>In short · " + html.escape(label(period, long=True)) + "</div><ol>"
            + "".join(f"<li>{html.escape(x)}</li>" for x in sentences)
            + "</ol><div class='foot'>Written by the page's rules from the numbers below, not by AI. "
            + ("Compared with the same period a year ago." if k["year_ago_month"] else "Compared with the previous period.")
            + "</div></div>", unsafe_allow_html=True)

section("Performance", f"Headline numbers · {label(period, long=True)}",
        "Each number against the previous period and the same period last year. The line shows the last "
        f"{n_spark} {grain}s.")
tiles([
    ("Net revenue", "net_revenue", usd(cur["net_revenue"]), True,
     "Gross revenue minus discounts and refunds (refunds attributed to the order date).", "$,.0f"),
    ("Profit after ads (CM3)", "cm3", usd(cur["cm3"]), True,
     "Contribution margin 3: net revenue minus COGS, shipping, payment and marketplace fees and ad spend.", "$,.0f"),
    ("Profit margin after ads", "cm3_margin", f"{cur['cm3_margin']:.1%}" if cur["cm3_margin"] else "–", False,
     "CM3 as a share of net revenue.", ".1%"),
    ("Marketing efficiency (MER)", "mer", ratio(cur["mer"]), True,
     "All net revenue of the selected channels / all ad spend. Unlike ROAS it does not rely on deciding which "
     "ad caused which sale.", ".2f"),
    ("Attributed ROAS", "roas", ratio(cur["roas"]), True,
     f"Revenue of UTM-matched orders / ad spend. The platforms report {ratio(cur['platform_roas'])}."
     if cur["platform_roas"] else "Revenue of UTM-matched orders / ad spend.", ".2f"),
])

if "orders" in cur:
    section("Customers · webshop", "Where the revenue comes from",
            "Revenue = orders × average order value; orders = new + returning customers. Shows whether a change "
            "comes from acquisition, retention or basket size.")
    tiles([
        ("Orders", "orders", f"{cur['orders']:,.0f}", True, "Webshop orders.", ",.0f"),
        ("Average order value", "aov", usd(cur["aov"], cents=True), True, "Webshop net revenue per order.", "$.2f"),
        ("New customers", "new_customers", f"{cur['new_customers']:,.0f}", True,
         "Customers placing their first order (since Jan 2025; early months overstate new customers).", ",.0f"),
        ("Repeat order share", "returning_share", f"{cur['returning_share']:.1%}" if cur["returning_share"] else "–",
         False, "Share of webshop orders from customers who bought before. It grows as the customer base grows; "
         "see Retention for how well each new cohort comes back.", ".1%"),
        ("New-customer cost (nCAC)", "ncac", usd(cur["ncac"], cents=True), True,
         "Total ad spend / new customers (blended). Lower is better.", "$.2f"),
    ])

# ---------------------------------------------------------------------------------------------- what needs attention

IMPACT_LABELS = {
    "campaign_break_even": "lost after margin this month",
    "campaign_vs_account": "below the account average this month",
    "attribution": "revenue over-claimed by the platform",
    "data": "misstated in the sources",
    "margin_6m": "margin lost vs the 6-month average",
    "margin_yoy": "margin lost vs the same month last year",
    "product_low_margin": "margin vs the range average this month",
    "product_refunds": "refunds above the range rate (6 months)",
    "account_concentration": "revenue of the largest account (12 months)",
    "account_quiet": "usual monthly revenue at risk",
    "account_low_margin": "margin vs the wholesale average (12 months)",
}


def card_html(r) -> str:
    sev_color, sev_label = SEVERITY.get(r.severity, SEVERITY["medium"])
    status = getattr(r, "status", None)
    since = ("" if status in ("new", None) else
             f"<span class='meta'>· since {label(r.since)} ({int(r.months)} months)</span>")
    st_badge = ""
    if status in STATUS:
        st_color, st_label = STATUS[status]
        st_badge = f"<span class='badge' style='color:{st_color};border:1px solid {st_color}'>{st_label}</span>"
    impact = ""
    if r.impact_usd:
        total = (f"<small>{usd(r.cumulative_impact)} since {label(r.since)}</small>"
                 if getattr(r, "months", 1) > 1 else "")
        impact = (f"<div class='impact'><div class='amount'>{usd(r.impact_usd)}</div>"
                  f"<small>{IMPACT_LABELS.get(r.rule, 'this month')}</small>{total}</div>")
    return (f"<div class='card' style='--accent:{sev_color}'><div class='body'><div class='head'>"
            f"<span class='badge' style='background:{sev_color};color:#fff'>{sev_label}</span>"
            f"{st_badge}"
            f"<span class='subject'>{html.escape(str(r.subject))}</span><span class='meta'>· {r.area}</span>{since}</div>"
            f"<div class='text'>{html.escape(r.finding)}<br><span class='kv'>Why</span>{html.escape(r.root_cause)}<br>"
            f"<span class='kv'>Action</span><b>{html.escape(r.action)}</b> · owner: {r.owner}</div></div>{impact}</div>")


fresh = probs[probs["status"].isin(["new", "worse"])]
ongoing = probs[probs["status"] == "ongoing"]
week_note = (f" Problem checks run on calendar months, so this shows {label(rule_month)}, the month of the "
             "selected week." if grain == "week" else "")
section("Needs attention", f"New or worse in {label(rule_month)}",
        "What happened, why, and the one action from the catalog. Highest severity first." + week_note)
if probs.empty:
    st.success("No problems above the thresholds this month.")
elif fresh.empty:
    st.markdown(f"<div class='callout'>Nothing new or worse in {label(rule_month)}. "
                f"{len(ongoing)} ongoing problem{'s' if len(ongoing) != 1 else ''} below are still open.</div>",
                unsafe_allow_html=True)
for r in fresh.itertuples():
    st.markdown(card_html(r), unsafe_allow_html=True)
if not ongoing.empty:
    st.markdown("<div class='chart-title' style='margin-top:14px'>Ongoing</div><div class='chart-note'>Open for more "
                "than one month and not worse than last month. Expand for the full card.</div>", unsafe_allow_html=True)
    for r in ongoing.itertuples():
        _, sev_label = SEVERITY.get(r.severity, SEVERITY["medium"])
        cost = f" · {usd(r.cumulative_impact)} so far" if r.impact_usd else ""
        with st.expander(f"{sev_label} · {r.subject} · since {label(r.since)} ({int(r.months)} months){cost}"):
            st.markdown(card_html(r), unsafe_allow_html=True)
with st.expander("How problems are detected"):
    st.caption(
        f"Campaigns with ≥ ${insights.CAMPAIGN_MIN_SPEND:,} monthly spend whose ROAS is below break-even "
        "(1 / webshop CM2 margin), i.e. they lose money after margin; platforms claiming more than "
        f"{insights.OVER_CLAIM_LIMIT:.0%} of warehouse revenue; channels whose CM2 margin is more than "
        f"{insights.MARGIN_DROP_PP} pp below their previous {insights.TREND_MONTHS}-month average, or more than "
        f"{insights.YOY_DROP_PP} pp below the same month last year (slow erosion); a product-cost driven drop is "
        "split into product mix and unit margin. New = first month; Worse = higher severity than last month; "
        "Ongoing = also open last month. Every action comes from a fixed catalog (app/actions.yml).")

# ---------------------------------------------------------------------------------------------- trends
unit = "week" if grain == "week" else "month"
section("Trends", "How the business moves over time",
        f"Year over year: one line per year, so each {unit} sits above the same {unit} last year. "
        f"The dot is {label(period)}. Hover for values.")
mm = m[m["channel"].isin(channels)].groupby("month", as_index=False)[["net_revenue", "cm3"]].sum()
r1, r2 = st.columns(2)
with r1.container(border=True):
    st.markdown(f"<div class='chart-title'>Net revenue by {unit}</div>", unsafe_allow_html=True)
    show_chart(yoy_chart(mm, "net_revenue", "Net revenue", "$,.0f", period, grain))
with r2.container(border=True):
    st.markdown(f"<div class='chart-title'>Profit after ads (CM3) by {unit}</div>", unsafe_allow_html=True)
    show_chart(yoy_chart(mm, "cm3", "Profit after ads", "$,.0f", period, grain))

r3, r4 = st.columns(2)
web = m[m["channel"] == "webshop"]
if "webshop" in channels and "new_customer_revenue" in web:
    nv = web[["month", "new_customer_revenue", "returning_revenue"]].copy()
    nv["date"] = nv["month"].map(insights.period_start)
    nv = nv.melt(id_vars=["date"], value_vars=["new_customer_revenue", "returning_revenue"], var_name="type",
                 value_name="usd")
    nv["type"] = nv["type"].map({"new_customer_revenue": "New customers", "returning_revenue": "Returning customers"})
    with r3.container(border=True):
        st.markdown("<div class='chart-title'>Webshop revenue: new vs returning customers</div>", unsafe_allow_html=True)
        show_chart(line_chart(nv, "usd", "type", "USD", "$,.0f", ["New customers", "Returning customers"],
                                   SERIES[:2], insights.period_start(period)))
ya_key = insights.year_ago(period)
cm = m[m["channel"].isin(channels)].copy()
cm["margin"] = (cm["cm2"] / cm["net_revenue"]).replace([float("inf"), float("-inf")], float("nan"))
with r4.container(border=True):
    st.markdown(f"<div class='chart-title'>Profit margin before ads (CM2 %) by channel</div><div class='chart-note'>"
                f"CM2 / net revenue: what is left after product cost, shipping and payment or marketplace fees, "
                f"before ad spend. Bar = {label(period)}, black tick = {label(ya_key)}.</div>", unsafe_allow_html=True)
    show_chart(channel_margin_chart(cm[cm["month"] == period], cm[cm["month"] == ya_key],
                                         label(period), label(ya_key)))

# ---------------------------------------------------------------------------------------------- retention
if "webshop" in channels and not cohorts.empty:
    cmonth = rule_month
    section("Retention · webshop", "Do new customers come back?",
            "Customers grouped by the month of their first order (cohort). Each cell: share of the cohort that has "
            "placed a second order by that month. Read across a row for one cohort, down a column to compare cohorts.")
    r = cohorts.set_index(["cohort_month", "months_since_first_order"])["repeat_rate"]
    c_now, c_ya = insights.month_shift(cmonth, -3), insights.month_shift(cmonth, -15)
    now_v, ya_v = r.get((c_now, 3.0)), r.get((c_ya, 3.0))
    if now_v is not None and pd.notna(now_v):
        tail = (f", vs {ya_v:.1%} for the {label(c_ya)} cohort a year earlier." if ya_v is not None and pd.notna(ya_v)
                else ".")
        st.markdown(f"<div class='callout'>Of the customers who first ordered in <b>{label(c_now)}</b>, "
                    f"<b>{now_v:.1%}</b> came back for a second order within 3 months{tail}</div>",
                    unsafe_allow_html=True)
    grid = insights.retention(cohorts[cohorts["cohort_month"] <= cmonth])
    recent = sorted(grid["cohort_month"].unique())[-12:]
    with st.container(border=True):
        st.markdown("<div class='chart-title'>Repeat rate by cohort (cumulative)</div>", unsafe_allow_html=True)
        show_chart(retention_heatmap(grid[grid["cohort_month"].isin(recent)]))

    with st.expander("Customer value by cohort: margin per customer vs acquisition cost (nCAC)"):
        cv = insights.cohort_value(cohorts)
        cv = cv[cv["cohort"] <= cmonth].tail(12).iloc[::-1]
        cv["cohort"] = cv["cohort"].map(label)
        cv["payback"] = cv["payback_month"].map(lambda x: "–" if pd.isna(x) else f"M{int(x)}")
        cv["ltv_cac"] = cv.apply(lambda q: f"{q.ltv_cac:.1f}x (M{int(q.ltv_cac_horizon)})" if pd.notna(q.ltv_cac)
                                 else "–", axis=1)
        show = cv[["cohort", "customers", "ncac", "m0", "m1", "m3", "m6", "m12", "ltv_cac", "payback"]].rename(columns={
            "cohort": "Cohort", "customers": "Customers", "ncac": "nCAC", "m0": "M0", "m1": "M1", "m3": "M3",
            "m6": "M6", "m12": "M12", "ltv_cac": "Margin : nCAC", "payback": "Payback"})
        money = lambda x: "" if pd.isna(x) else f"${x:,.2f}"  # noqa: E731
        st.dataframe(show.style.format({"Customers": "{:,.0f}", "nCAC": money, "M0": money, "M1": money,
                                        "M3": money, "M6": money, "M12": money}),
                     hide_index=True, use_container_width=True)
        st.caption("Cumulative CM2 per customer after 0, 1, 3, 6 and 12 months vs what it cost to acquire them. "
                   "Payback = the month the margin covers the nCAC (M0 = on the first order). Empty = not reached yet.")


# ---------------------------------------------------------------------------------------------- products
pmonth = rule_month
prod = insights.products(lines, pmonth, channels) if "product_title" in lines else pd.DataFrame()
if not prod.empty:
    win = prod.attrs["refund_window"]
    section("Products", f"Which products make money · {label(pmonth, long=True)}",
            "Profit = net sales − refunds − product cost (COGS), before shipping, fees and ads. Refund rates use "
            f"{label(win[0])}–{label(win[-1])}: refunds arrive up to ~45 days after the order, so recent months "
            "are not complete yet." + (f" Products are monthly, so this shows {label(pmonth)}, the month of the "
                                       "selected week." if grain == "week" else ""))
    p1, p2 = st.columns([1, 1.15])
    with p1.container(border=True):
        st.markdown("<div class='chart-title'>Top 10 products by profit</div><div class='chart-note'>"
                    f"They earn {prod.head(10)['profit'].sum() / prod['profit'].sum():.0%} of the product profit "
                    f"of {label(pmonth)}.</div>", unsafe_allow_html=True)
        show_chart(top_products_chart(prod.head(10)))
    with p2.container(border=True):
        st.markdown("<div class='chart-title'>Sales vs margin, every product</div><div class='chart-note'>"
                    f"Dashed line = range margin ({prod.attrs['range_margin']:.0%}). Orange = bestseller (top "
                    f"{insights.BESTSELLER_TOP_N} by sales) earning less than {insights.LOW_MARGIN_FACTOR:.0%} of "
                    "that. Hover for the product.</div>", unsafe_allow_html=True)
        show_chart(product_scatter(prod, prod.attrs["range_margin"]))

    pprobs = pd.DataFrame(insights.product_problems(lines, pmonth, channels))
    if pprobs.empty:
        st.markdown(f"<div class='callout'>No low-margin bestsellers and no product with refunds above "
                    f"{insights.HIGH_REFUND_FACTOR:.0f}× the range rate "
                    f"({prod.attrs['range_refund_rate']:.1%}) in {label(pmonth)}.</div>"
                    if prod.attrs["range_refund_rate"] else
                    f"<div class='callout'>No low-margin bestsellers in {label(pmonth)}.</div>", unsafe_allow_html=True)
    if not pprobs.empty:
        pprobs = pprobs.sort_values("impact_usd", ascending=False)
        for r in pprobs.head(3).itertuples():
            st.markdown(card_html(r), unsafe_allow_html=True)
        if len(pprobs) > 3:
            with st.expander(f"{len(pprobs) - 3} more product{'s' if len(pprobs) > 4 else ''} to review"):
                for r in pprobs.iloc[3:].itertuples():
                    st.markdown(card_html(r), unsafe_allow_html=True)

    cat = insights.categories(lines, pmonth, channels)
    cv = cat[["net_sales", "sales_share", "refunds", "cogs", "profit", "margin", "margin_change_pp", "refund_rate"]].rename(
        columns={"net_sales": "Net sales", "sales_share": "Share", "refunds": "Refunds", "cogs": "COGS",
                 "profit": "Profit", "margin": "Margin", "margin_change_pp": "Margin vs year ago",
                 "refund_rate": "Refund rate"})
    cv.index = [i.replace("_", " ").capitalize() if i != "Total" else i for i in cv.index]
    cv.index.name = "Category"
    pp = lambda x: "–" if pd.isna(x) else f"{x:+.1f} pp"  # noqa: E731
    pct = lambda x: "–" if pd.isna(x) else f"{x:.1%}"  # noqa: E731
    with st.container(border=True):
        st.markdown("<div class='chart-title'>By category</div>", unsafe_allow_html=True)
        st.dataframe(cv.style.format({"Net sales": usd, "Share": pct, "Refunds": usd, "COGS": usd, "Profit": usd,
                                      "Margin": pct, "Margin vs year ago": pp, "Refund rate": pct})
                     .apply(bold_total, axis=1), use_container_width=True)
    with st.expander(f"All {len(prod)} products"):
        pv = prod[["product_title", "category", "units", "net_sales", "refunds", "cogs", "profit", "margin",
                   "margin_ya", "refund_rate", "sales_rank"]].copy()
        pv["category"] = pv["category"].str.replace("_", " ").str.capitalize()
        pv.columns = ["Product", "Category", "Units", "Net sales", "Refunds", "COGS", "Profit", "Margin",
                      "Margin a year ago", "Refund rate", "Sales rank"]
        st.dataframe(pv.style.format({"Units": "{:,.0f}", "Net sales": usd, "Refunds": usd, "COGS": usd,
                                      "Profit": usd, "Margin": pct, "Margin a year ago": pct, "Refund rate": pct}),
                     hide_index=True, use_container_width=True)
        st.caption("Sorted by profit. Click a column header to sort. Refund rate over the settled window above.")


# ---------------------------------------------------------------------------------------------- wholesale accounts
if "wholesale" in channels and not wholesale.empty:
    amonth = rule_month
    last_day = pd.Timestamp(daily["date"].max())
    as_of = min(insights.period_start(period) + (pd.Timedelta(days=6) if grain == "week" else pd.offsets.MonthEnd(0)),
                last_day)
    acc = insights.accounts(wholesale, accounts, amonth, as_of)
    if not acc.empty:
        at = acc.attrs
        win = f"{label(at['window'][0])}–{label(at['window'][-1])}"
        section("Wholesale accounts", f"Who buys, and how much they leave · {win}",
                f"The last {insights.ACCOUNT_WINDOW_MONTHS} months, because one account orders every few weeks and a "
                f"single month is lumpy. Margin = CM2 (net revenue − product cost − freight). Days since the last "
                f"invoice count to {as_of:%d %b %Y}.")
        st.markdown(f"<div class='callout'>{html.escape(insights.wholesale_headline(acc))}</div>",
                    unsafe_allow_html=True)
        a1, a2 = st.columns(2)
        with a1.container(border=True):
            st.markdown("<div class='chart-title'>Share of wholesale revenue</div><div class='chart-note'>Orange = "
                        "needs attention (quiet or low margin). Hover for revenue and last invoice.</div>",
                        unsafe_allow_html=True)
            show_chart(account_share_chart(acc))
        with a2.container(border=True):
            st.markdown("<div class='chart-title'>Margin by account (CM2 %)</div><div class='chart-note'>Same order "
                        f"as on the left. Dashed line = all wholesale accounts ({at['wholesale_margin']:.1%}).</div>",
                        unsafe_allow_html=True)
            show_chart(account_margin_chart(acc, at["wholesale_margin"]))
        aprobs = pd.DataFrame(insights.account_problems(wholesale, accounts, amonth, as_of))
        for r in aprobs.itertuples():
            st.markdown(card_html(r), unsafe_allow_html=True)
        if aprobs.empty:
            st.markdown("<div class='callout'>No quiet or low-margin account.</div>", unsafe_allow_html=True)
        with st.expander(f"All {len(acc)} accounts"):
            av = acc[["account_name", "country", "contract_currency", "revenue", "share", "cm2", "margin", "invoices",
                      "change_usd", "last_invoice", "days_since", "usual_gap"]].copy()
            av.attrs = {}   # the table needs no metadata
            av["last_invoice"] = av["last_invoice"].dt.strftime("%d %b %Y")
            av.columns = ["Account", "Country", "Currency", "Revenue", "Share", "CM2", "Margin", "Invoices",
                          "Change vs a year ago", "Last invoice", "Days since", "Usual gap (days)"]
            pct = lambda x: "–" if pd.isna(x) else f"{x:.1%}"  # noqa: E731
            st.dataframe(av.style.format({"Revenue": usd, "Share": pct, "CM2": usd, "Margin": pct,
                                          "Change vs a year ago": lambda x: "–" if pd.isna(x) else f"{x:+,.0f}",
                                          "Usual gap (days)": "{:.0f}"}),
                         hide_index=True, use_container_width=True)
            st.caption(f"Revenue, CM2 and invoices over {win}. Quiet = {insights.QUIET_MIN_DAYS}+ days without an "
                       f"invoice and more than {insights.QUIET_GAP_FACTOR}x the account's usual gap. Low margin = more "
                       f"than {insights.ACCOUNT_MARGIN_GAP_PP:.0f} pp below the average, for accounts with at least "
                       f"{insights.ACCOUNT_MIN_SHARE:.0%} of revenue. Change vs a year ago = revenue "
                       f"over the same months as the callout above, USD.")


# ---------------------------------------------------------------------------------------------- detail tables
section("Channel profitability", f"Margin waterfall by channel · {label(period, long=True)}",
        "From net revenue to profit after ads. The total row adds the channels; its CM3 % comes from the totals.")
wf = insights.waterfall(m, period, channels)
wf.index.name = "Channel"
st.dataframe(wf.style.format({c: usd for c in wf.columns if c != "CM3 %"} | {"CM3 %": "{:.1%}"}).apply(bold_total, axis=1),
             use_container_width=True)

section("Campaign performance", f"Campaigns · {label(period, long=True)}",
        "What the platform says vs what the orders show. Orders (platform) = conversions the ad platform claims; "
        "Orders (attributed) = webshop orders matched by UTM. CVR = attributed orders per click; CPA and attributed "
        "ROAS from the same orders. The total row is calculated from the summed spend, clicks and orders.")
ct = insights.campaign_table(camp, period)
if ct.empty:
    st.caption("No campaign spend in this period.")
else:
    cols = [c for c in ["platform", "campaign_name", "spend", "ctr", "platform_conversions", "warehouse_orders", "cvr",
                        "cpa", "platform_roas", "roas", "over_claim"] if c in ct]
    view = ct[cols].rename(
        columns={"platform": "Platform", "campaign_name": "Campaign", "spend": "Spend", "ctr": "CTR",
                 "platform_conversions": "Orders (platform)", "warehouse_orders": "Orders (attributed)",
                 "cvr": "CVR", "cpa": "CPA", "platform_roas": "ROAS (platform)", "roas": "ROAS (attributed)",
                 "over_claim": "Over-claim"})
    st.dataframe(view.style.format({"Spend": "${:,.0f}", "CTR": "{:.2%}", "Orders (platform)": "{:,.0f}",
                                    "Orders (attributed)": "{:,.0f}", "CVR": "{:.1%}", "CPA": "${:,.2f}",
                                    "ROAS (platform)": "{:.2f}x", "ROAS (attributed)": "{:.2f}x",
                                    "Over-claim": "{:.2f}x"}).apply(bold_total, axis=1),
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
