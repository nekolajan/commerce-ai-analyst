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
CAMPAIGN_ROAS_FLOOR = 0.80         # fallback without margins: ROAS below 80% of the account's ROAS
OVER_CLAIM_LIMIT = 1.20            # platform claims > 120% of warehouse revenue
MARGIN_DROP_PP = 1.5               # CM2 margin down more than 1.5 percentage points
TREND_MONTHS = 6                   # ... vs the average of the previous 6 months
YOY_DROP_PP = 2.0                  # or more than 2 pp below the same month last year (slow erosion)
CHANNEL_MIN_REVENUE = 20000        # USD net revenue per month before a channel is judged
BESTSELLER_TOP_N = 20              # the 20 products with the highest net sales count as bestsellers
LOW_MARGIN_FACTOR = 0.80           # a bestseller is low-margin below 80% of the range's product margin
REFUND_WINDOW_MONTHS = 6           # refund rates over 6 months ...
REFUND_LAG_MONTHS = 2              # ... ending 2 months back: refunds arrive up to ~45 days after the order
HIGH_REFUND_FACTOR = 2.0           # refund rate above 2x the range's refund rate
HIGH_REFUND_MIN_USD = 300          # and at least $300 refunded in the window
ACCOUNT_WINDOW_MONTHS = 12         # wholesale accounts are judged over the last 12 months (orders are lumpy)
TOP_ACCOUNT_LIMIT = 0.25           # one account above 25% of wholesale revenue is a concentration risk
TOP3_ACCOUNT_LIMIT = 0.50          # ... or the three largest above 50%
QUIET_MIN_DAYS = 45                # an account is quiet after 45+ days without an invoice
QUIET_GAP_FACTOR = 3               # ... and more than 3x its usual (median) gap between invoices
ACCOUNT_MARGIN_GAP_PP = 5.0        # account CM2 margin more than 5 pp below the wholesale average
ACCOUNT_MIN_SHARE = 0.02           # ... for accounts with at least 2% of wholesale revenue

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
            "shipping_cost", "payment_fees", "marketplace_fees", "cm2", "ad_spend", "cm3",
            "new_customers", "returning_orders", "new_customer_revenue", "returning_revenue"]


def period_key(dates, grain: str = "month") -> pd.Series:
    """'2026-09' for a month, '2026-W37' for an ISO week (Monday to Sunday, ISO week-numbering year)."""
    d = pd.to_datetime(pd.Series(dates))
    if grain == "week":
        iso = d.dt.isocalendar()
        return iso["year"].astype(str) + "-W" + iso["week"].astype(int).map("{:02d}".format)
    return d.dt.strftime("%Y-%m")


def period_start(key: str) -> pd.Timestamp:
    if "-W" in key:
        y, w = key.split("-W")
        return pd.Timestamp.fromisocalendar(int(y), int(w), 1)
    return pd.Timestamp(key + "-01")


def period_label(key: str | None, long: bool = False) -> str:
    """'Sep 2026'; 'W37 2026', or with long=True 'W37 2026 · Sep 7–13'."""
    if not key:
        return ""
    if "-W" in key:
        y, w = key.split("-W")
        if not long:
            return f"W{w} {y}"
        a = period_start(key)
        b = a + pd.Timedelta(days=6)
        span = f"{a:%b} {a.day}–{b.day}" if a.month == b.month else f"{a:%b} {a.day} – {b:%b} {b.day}"
        return f"W{w} {y} · {span}"
    return pd.Timestamp(key + "-01").strftime("%b %Y")


def year_ago(key: str) -> str:
    """Same period last year: the same month, or the same ISO week number."""
    if "-W" in key:
        y, w = key.split("-W")
        return f"{int(y) - 1}-W{w}"
    return month_shift(key, -12)


def monthly(channel_daily: pd.DataFrame, grain: str = "month") -> pd.DataFrame:
    """Channel margin per period from marts.fct_channel_margin_daily.

    The period key sits in the column "month" for every grain ('2026-09' or '2026-W37'), so the KPI and
    trend code works the same for months and weeks. The problem rules run on calendar months only.
    """
    d = channel_daily.copy()
    d["month"] = period_key(d["date"], grain).values
    m = d.groupby(["month", "channel"], as_index=False)[[c for c in SUM_COLS if c in d]].sum()
    return m


def month_shift(month: str, months: int) -> str:
    """'2026-01' shifted by -12 -> '2025-01'."""
    return (pd.Period(month, "M") + months).strftime("%Y-%m")


def campaigns_monthly(ads_daily: pd.DataFrame, grain: str = "month") -> pd.DataFrame:
    """Spend, funnel, platform-reported and warehouse revenue per campaign and period (month or week)."""
    a = ads_daily.copy()
    a["month"] = period_key(a["date"], grain).values
    funnel = [col for col in ("impressions", "clicks", "warehouse_orders", "platform_conversions") if col in a]
    c = a.groupby(["month", "platform", "campaign_name"], as_index=False)[
        ["spend", "platform_revenue", "warehouse_revenue"] + funnel].sum()
    c["platform_roas"] = c["platform_revenue"] / c["spend"]
    c["roas"] = c["warehouse_revenue"] / c["spend"]
    c["over_claim"] = c["platform_revenue"] / c["warehouse_revenue"]
    if {"impressions", "clicks", "warehouse_orders"} <= set(funnel):
        c["ctr"] = c["clicks"] / c["impressions"]
        c["cvr"] = c["warehouse_orders"] / c["clicks"]
        c["cpa"] = c["spend"] / c["warehouse_orders"]
    return c


def kpis(m: pd.DataFrame, camp: pd.DataFrame, month: str, channels: list[str] | None = None) -> dict:
    """Headline numbers for a month, with the previous month and the same month last year for deltas.

    Customer numbers (orders, AOV, new and returning customers, nCAC) are webshop-only: Amazon sends
    no customer ids and a wholesale invoice is not comparable to a consumer order.
    """
    months = sorted(m["month"].unique())
    prev = months[months.index(month) - 1] if months.index(month) > 0 else None
    ya = year_ago(month)
    ya = ya if ya in months else None
    has_webshop = not channels or "webshop" in channels

    def calc(mo):
        if mo is None:
            return None
        x = m[(m["month"] == mo) & (m["channel"].isin(channels) if channels else True)]
        w = m[(m["month"] == mo) & (m["channel"] == "webshop")]
        c = camp[camp["month"] == mo]
        nr, ads = x["net_revenue"].sum(), x["ad_spend"].sum()
        out = {"net_revenue": nr, "cm3": x["cm3"].sum(), "cm3_margin": x["cm3"].sum() / nr if nr else None,
               "mer": nr / ads if ads else None,
               "roas": c["warehouse_revenue"].sum() / c["spend"].sum() if len(c) and has_webshop else None,
               "platform_roas": c["platform_revenue"].sum() / c["spend"].sum() if len(c) and has_webshop else None}
        if has_webshop and "new_customers" in w:
            orders, new = w["orders"].sum(), w["new_customers"].sum()
            out |= {"orders": orders,
                    "aov": w["net_revenue"].sum() / orders if orders else None,
                    "new_customers": new,
                    "returning_orders": w["returning_orders"].sum(),
                    "returning_share": w["returning_orders"].sum() / orders if orders else None,
                    "ncac": w["ad_spend"].sum() / new if new else None}
        return out
    return {"current": calc(month), "previous": calc(prev), "previous_month": prev,
            "year_ago": calc(ya), "year_ago_month": ya}


def waterfall(m: pd.DataFrame, month: str, channels: list[str]) -> pd.DataFrame:
    """Margin waterfall per channel for one period, plus a Total row (ratios from the totals, not averaged)."""
    x = m[(m["month"] == month) & (m["channel"].isin(channels))].set_index("channel")
    cols = ["net_revenue", "cogs", "cm1", "cm2", "ad_spend", "cm3"]
    x = x[cols]
    if len(x) > 1:
        x.loc["Total"] = x.sum()
    return pd.DataFrame({
        "Net revenue": x["net_revenue"], "COGS": -x["cogs"], "CM1": x["cm1"],
        "Shipping, fees": x["cm2"] - x["cm1"], "CM2": x["cm2"], "Ad spend": -x["ad_spend"], "CM3": x["cm3"],
        "CM3 %": x["cm3"] / x["net_revenue"]})


def campaign_table(camp: pd.DataFrame, month: str) -> pd.DataFrame:
    """Campaigns of one period with a Total row; CTR, CVR, CPA and ROAS of the total from summed inputs."""
    c = camp[camp["month"] == month].sort_values("spend", ascending=False).copy()
    if c.empty:
        return c
    sums = ["spend", "impressions", "clicks", "warehouse_orders", "platform_conversions", "platform_revenue",
            "warehouse_revenue"]
    total = {k: c[k].sum() for k in sums if k in c}
    total |= {"month": month, "platform": "", "campaign_name": "Total"}
    c = pd.concat([c, pd.DataFrame([total])], ignore_index=True)
    c["platform_roas"] = c["platform_revenue"] / c["spend"]
    c["roas"] = c["warehouse_revenue"] / c["spend"]
    c["over_claim"] = c["platform_revenue"] / c["warehouse_revenue"]
    if {"impressions", "clicks", "warehouse_orders"} <= set(c.columns):
        c["ctr"] = c["clicks"] / c["impressions"]
        c["cvr"] = c["warehouse_orders"] / c["clicks"]
        c["cpa"] = c["spend"] / c["warehouse_orders"]
    return c


def retention(cohorts: pd.DataFrame, measure: str = "repeat_rate", max_months: int = 12) -> pd.DataFrame:
    """Cohort x months-since-first-order grid of a retention measure (long format, for a heatmap).
    repeat_rate: share of the cohort with a second order by that month; active_rate: share ordering in it."""
    r = cohorts[(cohorts["months_since_first_order"] >= 1) & (cohorts["months_since_first_order"] <= max_months)]
    r = r[["cohort_month", "months_since_first_order", "cohort_customers", measure]].copy()
    if measure == "repeat_rate":     # cumulative: carry it into months without a new second order
        full = []
        for cohort, g in r.groupby("cohort_month"):
            reached = int(g["months_since_first_order"].max())
            g = g.set_index("months_since_first_order").reindex(range(1, reached + 1))
            g[measure] = g[measure].ffill()
            g["cohort_month"], g["cohort_customers"] = cohort, g["cohort_customers"].ffill().bfill()
            full.append(g.reset_index())
        r = pd.concat(full, ignore_index=True) if full else r
    return r.rename(columns={measure: "value"})


def cohort_value(cohorts: pd.DataFrame, horizons=(0, 1, 3, 6, 12)) -> pd.DataFrame:
    """Per cohort: customers, nCAC, cumulative CM2 per customer at each horizon, LTV:CAC and payback month.

    A horizon the cohort has not reached yet stays empty. Payback = first month in which cumulative CM2
    per customer covers the nCAC (0 = already on the first order).
    """
    rows = []
    for cohort, g in cohorts.sort_values("months_since_first_order").groupby("cohort_month"):
        g = g.set_index("months_since_first_order")
        reached = int(g.index.max())
        cum = g["cumulative_cm2_per_customer"].reindex(range(reached + 1)).ffill()
        ncac = float(g["ncac"].iloc[0]) if pd.notna(g["ncac"].iloc[0]) else None
        paid = cum[cum >= ncac] if ncac else pd.Series(dtype=float)
        row = {"cohort": cohort, "customers": int(g["cohort_customers"].iloc[0]), "ncac": ncac}
        for h in horizons:
            row[f"m{h}"] = float(cum[h]) if h <= reached else None
        top = max(h for h in horizons if h <= reached)
        row["ltv_cac"] = row[f"m{top}"] / ncac if ncac else None
        row["ltv_cac_horizon"] = top
        row["payback_month"] = int(paid.index[0]) if len(paid) else None
        rows.append(row)
    return pd.DataFrame(rows)


def _problem(severity, area, subject, finding, root_cause, action_id, impact=None, rule=""):
    a = ACTIONS[action_id]
    return {"severity": severity, "area": area, "subject": subject, "finding": finding,
            "root_cause": root_cause, "action_id": action_id, "action": a["label"], "owner": a["owner"],
            "impact_usd": impact, "rule": rule or area}


def campaign_problems(camp: pd.DataFrame, month: str, m: pd.DataFrame | None = None) -> list[dict]:
    """Campaigns that lose money once margins are counted.

    Break-even ROAS = 1 / webshop CM2 margin: below it, the margin on the campaign's orders does not
    cover its spend. Without margins (m is None) the fallback is ROAS below 80% of the account's ROAS.
    """
    c = camp[camp["month"] == month]
    if c.empty:
        return []
    account_roas = c["warehouse_revenue"].sum() / c["spend"].sum()
    web = m[(m["month"] == month) & (m["channel"] == "webshop")] if m is not None else pd.DataFrame()
    margin = float(web["cm2"].sum() / web["net_revenue"].sum()) if not web.empty else None
    out = []
    for r in c[c["spend"] >= CAMPAIGN_MIN_SPEND].itertuples():
        if margin:
            break_even = 1 / margin
            profit = r.warehouse_revenue * margin - r.spend
            if profit >= 0:
                continue
            platform_view = (f" The platform reports ROAS {r.platform_roas:.2f}, which hides the loss."
                             if r.platform_roas >= break_even else "")
            out.append(_problem(
                "high" if r.roas < 0.75 * break_even else "medium", "marketing", r.campaign_name,
                f"ROAS {r.roas:.2f} vs break-even {break_even:.2f} (spend ${r.spend:,.0f}); "
                f"the campaign loses ${-profit:,.0f} after margin.",
                f"At a {margin:.1%} webshop CM2 margin, each ad dollar needs ${break_even:.2f} of revenue to pay back; "
                f"this campaign brings ${r.roas:.2f}.{platform_view}",
                "reduce_campaign_budget", round(-profit, 2), rule="campaign_break_even"))
        elif r.roas < CAMPAIGN_ROAS_FLOOR * account_roas:
            platform_view = (f" The platform reports ROAS {r.platform_roas:.2f}, which hides the gap."
                             if r.platform_roas >= CAMPAIGN_ROAS_FLOOR * account_roas else "")
            out.append(_problem(
                "high" if r.roas < 0.6 * account_roas else "medium", "marketing", r.campaign_name,
                f"ROAS {r.roas:.2f} vs {account_roas:.2f} for the account (spend ${r.spend:,.0f}).",
                f"Orders attributed to the campaign return {r.roas / account_roas:.0%} of the account average "
                f"per dollar.{platform_view}",
                "reduce_campaign_budget", round(r.spend * account_roas - r.warehouse_revenue, 2),
                rule="campaign_vs_account"))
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
                "judge_on_warehouse_roas", round(r.platform_revenue - r.warehouse_revenue, 2), rule="attribution"))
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


def product_lines_monthly(lines: pd.DataFrame) -> pd.DataFrame:
    """Net sales and COGS per month, channel, SKU and category from marts.fct_order_line_margin."""
    d = lines.copy()
    if "month" not in d:
        d["month"] = pd.to_datetime(d["order_date"]).dt.strftime("%Y-%m")
    return d.groupby(["month", "channel", "sku", "category"], as_index=False)[["net_sales", "cogs"]].sum()


def mix_rate(lines: pd.DataFrame, channel: str, month: str, base_months: list[str]) -> dict | None:
    """Split the change in product margin (net sales - COGS) into product mix and unit margin.

    mix  = sum((share_now - share_before) * margin_before): more revenue from low-margin products.
    rate = sum(share_now * (margin_now - margin_before)): the same products earn less (cost up, price flat).
    The two add up exactly to the change. A product sold only now counts as mix at its current margin.
    """
    x = lines[(lines["channel"] == channel) & (lines["net_sales"] > 0)]
    cur = x[x["month"] == month].groupby("sku")[["net_sales", "cogs"]].sum()
    base = x[x["month"].isin(base_months)].groupby("sku")[["net_sales", "cogs"]].sum()
    if cur.empty or base.empty:
        return None
    idx = cur.index.union(base.index)
    w_cur = (cur["net_sales"] / cur["net_sales"].sum()).reindex(idx, fill_value=0.0)
    w_base = (base["net_sales"] / base["net_sales"].sum()).reindex(idx, fill_value=0.0)
    m_cur = (1 - cur["cogs"] / cur["net_sales"]).reindex(idx)
    m_base = (1 - base["cogs"] / base["net_sales"]).reindex(idx).fillna(m_cur)
    m_cur = m_cur.fillna(m_base)
    mix = float(((w_cur - w_base) * m_base).sum())
    rate = float((w_cur * (m_cur - m_base)).sum())

    cur_c = x[x["month"] == month].groupby("category")[["net_sales", "cogs"]].sum()
    base_c = x[x["month"].isin(base_months)].groupby("category")[["net_sales", "cogs"]].sum()
    c = pd.DataFrame({
        "share_now": cur_c["net_sales"] / cur_c["net_sales"].sum(),
        "share_before": base_c["net_sales"] / base_c["net_sales"].sum(),
        "margin_now": 1 - cur_c["cogs"] / cur_c["net_sales"],
        "margin_before": 1 - base_c["cogs"] / base_c["net_sales"]}).fillna(0.0)
    c["share_change"] = c["share_now"] - c["share_before"]
    return {"margin_now": float(1 - cur["cogs"].sum() / cur["net_sales"].sum()),
            "margin_before": float(1 - base["cogs"].sum() / base["net_sales"].sum()),
            "mix": mix, "rate": rate, "categories": c.sort_values("share_change", ascending=False)}


def _mix_rate_text(mr: dict) -> str:
    grew = mr["categories"]
    grew = grew[(grew["share_change"] >= 0.02) & (grew["margin_now"] < mr["margin_now"])].head(2)
    detail = "; ".join(f"{cat} {r.share_now:.0%} of sales ({r.share_before:.0%} before) at {r.margin_now:.1%} margin"
                       for cat, r in grew.iterrows())
    return (f" Product margin {mr['margin_now']:.1%} vs {mr['margin_before']:.1%}: product mix "
            f"{mr['mix'] * 100:+.1f} pp, unit cost vs price {mr['rate'] * 100:+.1f} pp."
            + (f" More low-margin sales: {detail}." if detail else ""))


def _margin_drop(m, ch, month, base_months, lines, threshold, baseline_text, rule):
    """One channel's CM2 margin vs a baseline period; returns a problem when it dropped more than threshold."""
    cur = m[(m["month"] == month) & (m["channel"] == ch)]
    base = m[(m["month"].isin(base_months)) & (m["channel"] == ch)]
    if cur.empty or base.empty or cur["net_revenue"].sum() < CHANNEL_MIN_REVENUE or base["net_revenue"].sum() <= 0:
        return None
    cur_margin = cur["cm2"].sum() / cur["net_revenue"].sum()
    base_margin = base["cm2"].sum() / base["net_revenue"].sum()
    drop_pp = (base_margin - cur_margin) * 100
    if drop_pp <= threshold:
        return None
    delta = _cost_shares(cur) - _cost_shares(base)
    driver = delta.idxmax()
    lost = (base_margin - cur_margin) * cur["net_revenue"].sum()
    action = COST_SHARES[driver]
    cause = (f"Mainly {COST_LABELS[driver]}: {delta[driver] * 100:+.1f} pp of revenue "
             f"({', '.join(f'{COST_LABELS[k]} {v * 100:+.1f} pp' for k, v in delta.drop(driver).items() if abs(v) >= 0.001) or 'other costs stable'}).")
    if driver == "cogs" and lines is not None:
        mr = mix_rate(lines, ch, month, base_months)
        if mr is not None:
            cause += _mix_rate_text(mr)
            if mr["mix"] < mr["rate"]:          # mix lowered the margin more than unit costs did
                action = "review_low_margin_products"
    return _problem(
        "high" if drop_pp > 3 else "medium", "margin", ch,
        f"CM2 margin {cur_margin:.1%} vs {base_margin:.1%} {baseline_text} ({drop_pp:.1f} pp lower).",
        cause, action, round(lost, 2), rule=rule)


def margin_problems(m: pd.DataFrame, month: str, lines: pd.DataFrame | None = None) -> list[dict]:
    """CM2 margin of a channel clearly below its own recent average, or below the same month last year.

    The 6-month rule catches sudden drops; the year-over-year rule catches slow erosion (e.g. supplier
    prices creeping up), which drags the 6-month average down with it and never trips the first rule.
    The driver is the cost share that grew most. When product cost drives the drop and product lines are
    available, the drop is split into product mix and unit margin, so the action fits the cause.
    """
    months = sorted(m["month"].unique())
    i = months.index(month)
    out = []
    for ch in sorted(m["channel"].unique()):
        p = None
        if i >= TREND_MONTHS:
            p = _margin_drop(m, ch, month, months[i - TREND_MONTHS:i], lines, MARGIN_DROP_PP,
                             f"average of the previous {TREND_MONTHS} months", "margin_6m")
        year_ago = month_shift(month, -12)
        if p is None and year_ago in months:
            p = _margin_drop(m, ch, month, [year_ago], lines, YOY_DROP_PP,
                             f"in {pd.Period(year_ago, 'M').strftime('%b %Y')} (same month last year)", "margin_yoy")
        if p:
            out.append(p)
    return out


def data_trust_problems(audit: pd.DataFrame) -> list[dict]:
    out = []
    for r in audit.itertuples():
        if r.severity == "high":
            out.append(_problem("high", "data", f"{r.check_id} {r.check_name}", r.finding,
                                "Known source data problem found by the Data Trust Audit.", "fix_data_source",
                                float(r.impact_usd), rule="data"))
    return out


def problems(m: pd.DataFrame, camp: pd.DataFrame, audit: pd.DataFrame | None, month: str,
             lines: pd.DataFrame | None = None) -> pd.DataFrame:
    rows = (margin_problems(m, month, lines) + campaign_problems(camp, month, m) + attribution_problems(camp, month)
            + (data_trust_problems(audit) if audit is not None else []))
    order = {"high": 0, "medium": 1, "low": 2}
    rows.sort(key=lambda r: (order[r["severity"]], -(r["impact_usd"] or 0)))
    return pd.DataFrame(rows, columns=["severity", "area", "subject", "finding", "root_cause", "action",
                                       "owner", "impact_usd", "action_id", "rule"])


def with_history(probs: pd.DataFrame, m: pd.DataFrame, camp: pd.DataFrame, month: str,
                 lines: pd.DataFrame | None = None, lookback: int = 24) -> pd.DataFrame:
    """Mark each problem as new or ongoing.

    A problem is the same one when the same subject trips the same kind of rule (a margin card from the
    6-month and the year-over-year rule counts as one). It is ongoing when it also appeared in the
    previous month; the streak goes back month by month until a month without it. Adds: status
    ("new" / "worse" / "ongoing"; worse = ongoing but higher severity than last month), since (first
    month of the streak), months (length incl. this month) and cumulative_impact (summed over the streak).
    """
    out = probs.copy()
    out["key"] = out["area"] + "|" + out["subject"]
    out["status"], out["since"], out["months"], out["cumulative_impact"] = "new", month, 1, out["impact_usd"]
    if out.empty:
        return out.drop(columns="key")
    months = sorted(m["month"].unique())
    i = months.index(month)
    open_keys = set(out["key"])
    streak = {k: {"since": month, "months": 1, "impact": float(out.loc[out["key"] == k, "impact_usd"].fillna(0).iloc[0]),
                  "last_severity": None} for k in open_keys}
    for prev in reversed(months[max(0, i - lookback):i]):
        if not open_keys:
            break
        p = problems(m, camp, None, prev, lines)
        found = dict(zip(p["area"] + "|" + p["subject"], p["impact_usd"].fillna(0)))
        severity = dict(zip(p["area"] + "|" + p["subject"], p["severity"]))
        for k in list(open_keys):
            if k in found:
                if streak[k]["last_severity"] is None:
                    streak[k]["last_severity"] = severity[k]
                streak[k]["since"], streak[k]["months"] = prev, streak[k]["months"] + 1
                streak[k]["impact"] += float(found[k])
            else:
                open_keys.discard(k)
    rank = {"high": 0, "medium": 1, "low": 2}
    for k, v in streak.items():
        sel = out["key"] == k
        worse = v["last_severity"] is not None and rank[out.loc[sel, "severity"].iloc[0]] < rank[v["last_severity"]]
        out.loc[sel, "status"] = "new" if v["months"] == 1 else "worse" if worse else "ongoing"
        out.loc[sel, "since"], out.loc[sel, "months"], out.loc[sel, "cumulative_impact"] = \
            v["since"], v["months"], round(v["impact"], 2)
    return out.drop(columns="key")


# ------------------------------------------------------------------------------------------- products
def _product_frame(lines: pd.DataFrame, months: list[str], channels: list[str] | None, keys: list[str]) -> pd.DataFrame:
    x = lines[lines["month"].isin(months)]
    if channels:
        x = x[x["channel"].isin(channels)]
    cols = [c for c in ["units", "net_sales", "refunds", "cogs"] if c in x]
    g = x.groupby(keys, as_index=False)[cols].sum()
    if "refunds" not in g:
        g["refunds"] = 0.0
    g["profit"] = g["net_sales"] - g["refunds"] - g["cogs"]
    g["margin"] = g["profit"] / g["net_sales"].where(g["net_sales"] != 0)
    return g


def refund_window(month: str) -> list[str]:
    """Settled months for refund rates: refunds of recent orders have not all arrived yet."""
    end = month_shift(month, -REFUND_LAG_MONTHS)
    return [month_shift(end, -i) for i in range(REFUND_WINDOW_MONTHS)][::-1]


def products(lines: pd.DataFrame, month: str, channels: list[str] | None = None) -> pd.DataFrame:
    """One row per SKU for a month: units, net sales, refunds, COGS, profit and margin.

    profit = net sales - refunds - COGS (product margin after refunds, before shipping, fees and ads).
    refund_rate comes from the settled refund window (refund_window), not the month itself.
    Flags: low_margin_bestseller (top BESTSELLER_TOP_N by net sales, margin below LOW_MARGIN_FACTOR x the
    range's margin) and high_refunds (refund rate above HIGH_REFUND_FACTOR x the range's, >= HIGH_REFUND_MIN_USD).
    """
    keys = [k for k in ["sku", "product_title", "category"] if k in lines]
    p = _product_frame(lines, [month], channels, keys)
    if p.empty:
        return p
    total = p[["net_sales", "refunds", "cogs", "profit"]].sum()
    p["sales_share"] = p["net_sales"] / total["net_sales"]
    p["sales_rank"] = p["net_sales"].rank(ascending=False, method="first").astype(int)
    ya = _product_frame(lines, [year_ago(month)], channels, keys)
    p = p.merge(ya[["sku", "profit", "margin"]].rename(columns={"profit": "profit_ya", "margin": "margin_ya"}),
                on="sku", how="left")
    win = _product_frame(lines, refund_window(month), channels, keys)
    win["refund_rate"] = win["refunds"] / win["net_sales"].where(win["net_sales"] != 0)
    p = p.merge(win[["sku", "net_sales", "refunds", "refund_rate"]]
                .rename(columns={"net_sales": "window_net_sales", "refunds": "window_refunds"}), on="sku", how="left")
    range_margin = total["profit"] / total["net_sales"]
    range_refund = win["refunds"].sum() / win["net_sales"].sum() if len(win) and win["net_sales"].sum() else None
    p["low_margin_bestseller"] = (p["sales_rank"] <= BESTSELLER_TOP_N) & (p["margin"] < LOW_MARGIN_FACTOR * range_margin)
    p["high_refunds"] = ((p["refund_rate"] > HIGH_REFUND_FACTOR * range_refund) & (p["window_refunds"] >= HIGH_REFUND_MIN_USD)
                         if range_refund else False)
    p.attrs.update(range_margin=float(range_margin), range_refund_rate=range_refund,
                   refund_window=refund_window(month))
    return p.sort_values("profit", ascending=False).reset_index(drop=True)


def categories(lines: pd.DataFrame, month: str, channels: list[str] | None = None) -> pd.DataFrame:
    """Per category for a month: net sales, share, profit, margin, margin change vs a year ago (pp) and
    the settled refund rate. Plus a Total row."""
    c = _product_frame(lines, [month], channels, ["category"]).set_index("category")
    if c.empty:
        return c
    c.loc["Total"] = c[["net_sales", "refunds", "cogs", "profit"]].sum()
    c["margin"] = c["profit"] / c["net_sales"]
    c["sales_share"] = c["net_sales"] / c.loc["Total", "net_sales"]
    ya = _product_frame(lines, [year_ago(month)], channels, ["category"]).set_index("category")
    if not ya.empty:
        ya.loc["Total"] = ya[["net_sales", "refunds", "cogs", "profit"]].sum()
        ya["margin"] = ya["profit"] / ya["net_sales"]
    c["margin_change_pp"] = (c["margin"] - ya["margin"].reindex(c.index)) * 100 if not ya.empty else None
    w = _product_frame(lines, refund_window(month), channels, ["category"]).set_index("category")
    if not w.empty:
        w.loc["Total"] = w[["net_sales", "refunds", "cogs", "profit"]].sum()
        c["refund_rate"] = (w["refunds"] / w["net_sales"]).reindex(c.index)
    else:
        c["refund_rate"] = None
    order = c.drop(index="Total").sort_values("profit", ascending=False).index.tolist() + ["Total"]
    return c.loc[order]


def product_problems(lines: pd.DataFrame, month: str, channels: list[str] | None = None) -> list[dict]:
    """Low-margin bestsellers and products with high refunds, as cards for the product section."""
    p = products(lines, month, channels)
    if p.empty:
        return []
    out = []
    rm = p.attrs["range_margin"]
    for r in p[p["low_margin_bestseller"]].itertuples():
        lost = (rm - r.margin) * r.net_sales
        out.append(_problem(
            "medium", "product", r.product_title if hasattr(r, "product_title") else r.sku,
            f"Bestseller no. {r.sales_rank} ({_usd(r.net_sales)} net sales, {r.sales_share:.1%} of the range) "
            f"earns {r.margin:.0%} vs {rm:.0%} for the range.",
            "Price or unit cost leaves little margin on a product that sells in volume.",
            "review_low_margin_products", round(lost, 2), "product_low_margin"))
    rr = p.attrs["range_refund_rate"]
    for r in p[p["high_refunds"]].itertuples():
        w = p.attrs["refund_window"]
        out.append(_problem(
            "medium", "product", r.product_title if hasattr(r, "product_title") else r.sku,
            f"{r.refund_rate:.1%} of sales refunded in {period_label(w[0])}–{period_label(w[-1])} vs {rr:.1%} "
            f"for the range ({_usd(r.window_refunds)} refunded).",
            "Returns are concentrated on this product.", "check_product_returns",
            round(float(r.window_refunds - rr * r.window_net_sales), 2), "product_refunds"))  # refunds above the range rate
    return out


# ------------------------------------------------------------------------------------ executive summary
def _usd(x) -> str:
    x = float(x)
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x) / 1000:,.0f}k" if abs(x) >= 10000 else f"{sign}${abs(x):,.0f}"


def _change(cur, base) -> float | None:
    return None if cur is None or not base or pd.isna(base) else cur / base - 1


def _move(chg: float | None, flat: float = 0.03) -> str:
    if chg is None:
        return "n/a"
    return "flat" if abs(chg) < flat else f"up {chg:.0%}" if chg > 0 else f"down {abs(chg):.0%}"


def _cost_move(chg: float, flat: float = 0.03) -> str:
    if abs(chg) < flat:
        return "at a stable cost per new customer"
    return f"each costing {abs(chg):.0%} {'more' if chg > 0 else 'less'} to acquire"


CHANNEL_NAMES = {"webshop": "Webshop", "amazon_us": "Amazon US", "amazon_ca": "Amazon CA",
                 "amazon_uk": "Amazon UK", "wholesale": "Wholesale"}

SHORT = {"campaign_break_even": "loses money after margin", "campaign_vs_account": "returns less than the account",
         "attribution": "the platform over-claims revenue", "margin_6m": "margin is down vs the last 6 months",
         "margin_yoy": "margin is down vs a year ago", "data": "a data source misstates numbers"}


def summary(k: dict, m: pd.DataFrame, period: str, channels: list[str], probs: pd.DataFrame,
            label=period_label, problem_month: str | None = None) -> list[str]:
    """Three plain sentences for the top of the page: how we did, why, and the biggest open issue.

    Built only from the numbers on the page and the problem rules (no AI), so it can be tested.
    Compares with the same period a year ago when there is one, otherwise with the previous period.
    """
    cur = k["current"]
    base_key = k["year_ago_month"] or k["previous_month"]
    base = k["year_ago"] if k["year_ago_month"] else k["previous"]
    vs = "a year ago" if k["year_ago_month"] else label(k["previous_month"]) if base_key else None
    out = []

    # 1. how we did
    s = f"{label(period, True)}: net revenue {_usd(cur['net_revenue'])}"
    if base:
        s += f", {_change(cur['net_revenue'], base['net_revenue']):+.0%} vs {vs}"
    s += f". Profit after ads {_usd(cur['cm3'])}"
    if cur.get("cm3_margin") is not None:
        s += f" ({cur['cm3_margin']:.0%} margin"
        if base and base.get("cm3_margin") is not None:
            s += f", {(cur['cm3_margin'] - base['cm3_margin']) * 100:+.1f} pp"
        s += ")"
    out.append(s + ".")

    # 2. why: the channel that moved most, and the webshop customer engine
    if base:
        x = m[m["channel"].isin(channels)]
        by = (x[x["month"] == period].set_index("channel")["net_revenue"]
              .sub(x[x["month"] == base_key].set_index("channel")["net_revenue"], fill_value=0))
        total = by.sum()
        driver = by.idxmax() if total >= 0 else by.idxmin()
        parts = []
        if len(channels) > 1 and len(by):
            share = by[driver] / total if total else None
            what = "growth" if total >= 0 else "decline"
            parts.append(f"{CHANNEL_NAMES.get(driver, driver)} "
                         f"drove {'most' if share and share > 0.5 else 'the largest part'} of the {what} "
                         f"({'+' if by[driver] >= 0 else ''}{_usd(by[driver])})")
        if "new_customers" in cur and base.get("new_customers"):
            parts.append(f"in the webshop, returning orders were {_move(_change(cur['returning_orders'], base['returning_orders']))} "
                         f"and new customers {_move(_change(cur['new_customers'], base['new_customers']))}"
                         + (f", {_cost_move(_change(cur['ncac'], base['ncac']))} (nCAC ${cur['ncac']:,.2f})"
                            if cur.get("ncac") and base.get("ncac") else ""))
        if parts:
            s = "; ".join(parts)
            out.append(s[0].upper() + s[1:] + ".")

    # 3. the biggest open issue
    pm = label(problem_month or period)
    if probs is None or probs.empty:
        out.append(f"No problems above the thresholds in {pm}.")
    else:
        order = {"high": 0, "medium": 1, "low": 2}
        fresh = probs[probs["status"].isin(["new", "worse"])] if "status" in probs else probs
        pool = fresh if not fresh.empty else probs
        pool = pool.assign(_o=pool["severity"].map(order), _i=-pool["impact_usd"].fillna(0)).sort_values(["_o", "_i"])
        r = pool.iloc[0]
        what = SHORT.get(r["rule"], r["finding"].split(".")[0].lower())
        money = f" ({_usd(r['impact_usd'])} in {pm}" if r["impact_usd"] else ""
        if money and r.get("months", 1) > 1:
            money += f", {_usd(r['cumulative_impact'])} since {label(r['since'])}"
        money += ")" if money else ""
        if fresh.empty:
            out.append(f"Nothing new needs attention in {pm}; the biggest open issue: {r['subject']}, {what}{money}.")
        else:
            n = len(fresh)
            lead = f"{n} new or worse issue{'s' if n > 1 else ''} in {pm}; the biggest" if n > 1 else f"New in {pm}"
            out.append(f"{lead}: {r['subject']}, {what}{money}.")
    return out


# ------------------------------------------------------------------------------------ wholesale accounts
def accounts(invoices: pd.DataFrame, names: pd.DataFrame, month: str, as_of=None) -> pd.DataFrame:
    """One row per wholesale account over the ACCOUNT_WINDOW_MONTHS ending with `month`.

    invoices: fct_order_margin rows of channel wholesale (order_id, order_date, account_id, net_revenue,
    cogs, shipping_cost, cm2); names: dim_wholesale_accounts. as_of: the date to count days since the last
    invoice from (default: the end of `month`).
    Columns: revenue, cm2, margin, share, rank, invoices, revenue of the last 3 months vs the same 3 months a
    year ago, last invoice, days since, usual gap and the flags quiet / low_margin.
    attrs: top1_share, top3_share, top5_share, wholesale_margin, window, accounts (active in the window).
    """
    inv = invoices.copy()
    inv["order_date"] = pd.to_datetime(inv["order_date"])
    inv["month"] = inv["order_date"].dt.strftime("%Y-%m")
    as_of = pd.Timestamp(as_of) if as_of is not None else period_start(month) + pd.offsets.MonthEnd(0)
    window = [month_shift(month, -i) for i in range(ACCOUNT_WINDOW_MONTHS)][::-1]
    w = inv[inv["month"].isin(window)]
    if w.empty:
        return pd.DataFrame()
    a = w.groupby("account_id").agg(revenue=("net_revenue", "sum"), cm2=("cm2", "sum"), invoices=("order_id", "count"))
    a["margin"] = a["cm2"] / a["revenue"]
    a["share"] = a["revenue"] / a["revenue"].sum()
    a = a.sort_values("revenue", ascending=False)
    a["rank"] = range(1, len(a) + 1)
    # vs a year ago: only the window's months whose year-ago month has data (the data starts Jan 2025)
    have = set(inv["month"])
    cmp = [x for x in window if year_ago(x) in have]
    cur = inv[inv["month"].isin(cmp)]
    ya = inv[inv["month"].isin([year_ago(x) for x in cmp])]
    by_cur = cur.groupby("account_id")["net_revenue"].sum()
    by_ya = ya.groupby("account_id")["net_revenue"].sum()
    change = by_cur.sub(by_ya, fill_value=0)       # includes accounts lost or won since a year ago
    a["change_usd"] = change.reindex(a.index) if cmp else None
    hist = inv[inv["order_date"] <= as_of].sort_values("order_date")
    a["last_invoice"] = hist.groupby("account_id")["order_date"].max().reindex(a.index)
    a["days_since"] = (as_of - a["last_invoice"]).dt.days
    gaps = hist.groupby("account_id")["order_date"].apply(lambda d: d.diff().dt.days.median())
    a["usual_gap"] = gaps.reindex(a.index)
    a["quiet"] = (a["days_since"] >= QUIET_MIN_DAYS) & (a["days_since"] > QUIET_GAP_FACTOR * a["usual_gap"])
    wm = a["cm2"].sum() / a["revenue"].sum()
    a["low_margin"] = ((a["margin"] < wm - ACCOUNT_MARGIN_GAP_PP / 100) & (a["share"] >= ACCOUNT_MIN_SHARE))
    a = a.join(names.set_index("account_id")[["account_name", "country", "contract_currency"]], how="left")
    a["account_name"] = a["account_name"].fillna(a.index.to_series())
    a = a.reset_index()
    a.attrs.update(top1_share=float(a["share"].iloc[0]), top3_share=float(a["share"].head(3).sum()),
                   top5_share=float(a["share"].head(5).sum()), wholesale_margin=float(wm), window=window,
                   months_with_data=int(w["month"].nunique()), compare_months=cmp,
                   revenue_cmp=float(cur["net_revenue"].sum()), revenue_cmp_ya=float(ya["net_revenue"].sum()),
                   margin_cmp=float(cur["cm2"].sum() / cur["net_revenue"].sum()) if len(cur) else None,
                   margin_cmp_ya=float(ya["cm2"].sum() / ya["net_revenue"].sum()) if len(ya) else None,
                   # a plain dict: pandas compares attrs when it combines frames, and a Series there fails
                   changes={str(k): float(v) for k, v in change.rename(
                       index=names.set_index("account_id")["account_name"].to_dict()).sort_values().items()},
                   accounts=len(a), as_of=as_of)
    return a


def account_problems(invoices: pd.DataFrame, names: pd.DataFrame, month: str, as_of=None) -> list[dict]:
    """Concentration, quiet accounts and low-margin accounts, as cards for the accounts section."""
    a = accounts(invoices, names, month, as_of)
    if a.empty:
        return []
    out, at = [], a.attrs
    win = f"{period_label(at['window'][0])}–{period_label(at['window'][-1])}"
    top = a.iloc[0]
    if at["months_with_data"] >= ACCOUNT_WINDOW_MONTHS // 2 and (at["top1_share"] > TOP_ACCOUNT_LIMIT
                                                                or at["top3_share"] > TOP3_ACCOUNT_LIMIT):
        out.append(_problem(
            "high" if at["top1_share"] > TOP_ACCOUNT_LIMIT else "medium", "wholesale", "Account concentration",
            f"{top.account_name} is {at['top1_share']:.0%} of wholesale revenue in {win}; the top 3 accounts "
            f"are {at['top3_share']:.0%}.", "Wholesale revenue depends on a few accounts.",
            "diversify_wholesale", round(float(top.revenue), 2), "account_concentration"))
    for r in a[a["quiet"]].itertuples():
        out.append(_problem(
            "high" if r.share >= 0.05 else "medium", "wholesale", r.account_name,
            f"No invoice for {int(r.days_since)} days (since {r.last_invoice:%d %b %Y}); it usually orders every "
            f"{r.usual_gap:.0f} days. {r.share:.1%} of wholesale revenue in {win}.",
            "The account has stopped or paused ordering.", "contact_quiet_account",
            round(float(r.revenue) / ACCOUNT_WINDOW_MONTHS, 2), "account_quiet"))
    for r in a[a["low_margin"]].itertuples():
        out.append(_problem(
            "medium", "wholesale", r.account_name,
            f"CM2 margin {r.margin:.0%} vs {at['wholesale_margin']:.0%} for all wholesale accounts in {win} "
            f"({_usd(r.revenue)} revenue).", "Prices, product mix or freight leave less margin on this account.",
            "review_account_terms", round(float((at["wholesale_margin"] - r.margin) * r.revenue), 2),
            "account_low_margin"))
    return out


def wholesale_headline(a: pd.DataFrame) -> str:
    """What changed in wholesale and what is at risk, in plain words (the accounts section callout).

    Concentration is not repeated here: it only shows, as a card, when it crosses the limits.
    """
    at = a.attrs
    cmp = at["compare_months"]
    if not cmp:
        first = at["window"][-at["months_with_data"]]
        span = f"{period_label(first)}–{period_label(at['window'][-1])}" if at["months_with_data"] > 1 else period_label(first)
        return (f"Wholesale revenue {_usd(a['revenue'].sum())} in {span}, margin {at['wholesale_margin']:.1%}. "
                "No year-ago data to compare yet.")
    span = f"{period_label(cmp[0])}–{period_label(cmp[-1])}" if len(cmp) > 1 else period_label(cmp[0])
    chg = _change(at["revenue_cmp"], at["revenue_cmp_ya"])
    out = [f"Wholesale revenue {_usd(at['revenue_cmp'])} in {span}, {chg:+.0%} vs a year earlier."]
    ch = pd.Series(at["changes"], dtype=float).sort_values()
    up = [f"{n} ({'+' if v >= 0 else ''}{_usd(v)})" for n, v in ch[ch > 0].sort_values(ascending=False).head(2).items()]
    down = [f"{n} ({_usd(v)})" for n, v in ch[ch < 0].head(2).items()]
    parts = []
    if up:
        parts.append("Most growth from " + " and ".join(up))
    if down:
        parts.append(("biggest declines " if parts else "Biggest declines ") + " and ".join(down))
    if parts:
        out.append("; ".join(parts) + ".")
    q = a[a["quiet"]]
    if len(q):
        out.append(f"{len(q)} account{'s have' if len(q) > 1 else ' has'} gone quiet "
                   f"({_usd(q['revenue'].sum() / ACCOUNT_WINDOW_MONTHS)}/month at risk).")
    if at["margin_cmp"] is not None and at["margin_cmp_ya"] is not None:
        # the level over the whole window (as in the chart next to it), the change over the compared months
        out.append(f"Margin {at['wholesale_margin']:.1%} over 12 months; "
                   f"{(at['margin_cmp'] - at['margin_cmp_ya']) * 100:+.1f} pp in {span} vs a year earlier.")
    return " ".join(out)
