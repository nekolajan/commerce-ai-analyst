"""Report rules: each problem type fires on the right data, with the right root cause and action."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import insights  # noqa: E402

MONTHS = [f"2026-{i:02d}" for i in range(1, 9)]


def channel_month(month, channel, nr=100000, cogs=40000, discounts=3000, gross=None, ship_cost=8000,
                  ship_inc=2000, pay=2500, mkt=0, ads=10000):
    gross = gross or nr + discounts
    cm1 = nr - cogs
    cm2 = cm1 + ship_inc - ship_cost - pay - mkt
    return {"date": f"{month}-15", "channel": channel, "orders": 1000, "gross_revenue": gross,
            "discounts": discounts, "refunds": 0, "net_revenue": nr, "cogs": cogs, "cm1": cm1,
            "shipping_income": ship_inc, "shipping_cost": ship_cost, "payment_fees": pay,
            "marketplace_fees": mkt, "cm2": cm2, "ad_spend": ads, "cm3": cm2 - ads}


def test_margin_drop_from_supplier_costs():
    rows = [channel_month(mo, "wholesale") for mo in MONTHS[:-1]]
    rows.append(channel_month(MONTHS[-1], "wholesale", cogs=45000))          # COGS +5 pp
    p = insights.margin_problems(insights.monthly(pd.DataFrame(rows)), MONTHS[-1])
    assert len(p) == 1 and p[0]["action_id"] == "review_supplier_costs" and p[0]["severity"] == "high"
    assert "product cost" in p[0]["root_cause"]


def test_margin_drop_from_discounts_is_not_blamed_on_products():
    rows = [channel_month(mo, "webshop") for mo in MONTHS[:-1]]
    # a promotion: same products, 20% discount -> lower net revenue, higher COGS share
    rows.append(channel_month(MONTHS[-1], "webshop", nr=83000, discounts=20000, gross=103000))
    p = insights.margin_problems(insights.monthly(pd.DataFrame(rows)), MONTHS[-1])
    assert p and p[0]["action_id"] == "review_discounts"


def test_stable_margin_raises_nothing():
    rows = [channel_month(mo, "webshop") for mo in MONTHS]
    assert insights.margin_problems(insights.monthly(pd.DataFrame(rows)), MONTHS[-1]) == []


def ads_frame():
    rows = []
    for name, spend, plat, wh, platform in [
        ("A", 10000, 50000, 45000, "google"), ("B", 10000, 52000, 46000, "google"),
        ("WEAK", 4000, 18000, 9000, "meta"), ("STRONG", 6000, 40000, 27000, "meta")]:
        rows.append({"date": "2026-08-10", "platform": platform, "campaign_name": name, "spend": spend,
                     "platform_revenue": plat, "warehouse_revenue": wh})
    return insights.campaigns_monthly(pd.DataFrame(rows))


def test_campaign_below_break_even_is_flagged_with_its_loss():
    # webshop CM2 margin 40% -> break-even ROAS 2.5
    m = insights.monthly(pd.DataFrame([channel_month("2026-08", "webshop", nr=100000, cogs=45000,
                                                     ship_cost=10000, ship_inc=0, pay=5000)]))
    rows = []
    for name, spend, wh in [("PROFITABLE", 4000, 12000), ("LOSING", 4000, 8000), ("SMALL", 1000, 1000)]:
        rows.append({"date": "2026-08-10", "platform": "google", "campaign_name": name, "spend": spend,
                     "platform_revenue": wh * 1.05, "warehouse_revenue": wh, "impressions": 100000,
                     "clicks": 2000, "warehouse_orders": 100, "platform_conversions": 105})
    camp = insights.campaigns_monthly(pd.DataFrame(rows))
    assert abs(camp.loc[camp.campaign_name == "LOSING", "cvr"].iloc[0] - 0.05) < 1e-9
    p = insights.campaign_problems(camp, "2026-08", m)
    assert [x["subject"] for x in p] == ["LOSING"]          # 8000 x 40% = 3200 < 4000 spend
    assert p[0]["impact_usd"] == 800.0 and "break-even 2.50" in p[0]["finding"]


def test_weak_campaign_is_flagged_with_budget_action():
    p = insights.campaign_problems(ads_frame(), "2026-08")
    assert [x["subject"] for x in p] == ["WEAK"]
    assert p[0]["action_id"] == "reduce_campaign_budget"
    assert "platform reports ROAS 4.50" in p[0]["root_cause"]


def test_over_claiming_platform_is_flagged():
    p = insights.attribution_problems(ads_frame(), "2026-08")
    assert [x["subject"] for x in p] == ["Meta"]
    assert p[0]["action_id"] == "judge_on_warehouse_roas"
    assert p[0]["impact_usd"] == 58000 - 36000


def test_every_action_is_in_the_catalog():
    assert set(insights.COST_SHARES.values()) | {"reduce_campaign_budget", "judge_on_warehouse_roas",
                                                 "fix_data_source"} <= set(insights.ACTIONS)


def product_lines(month_mix: dict, margins: dict) -> pd.DataFrame:
    """month -> {sku: net_sales}; margins: (month, sku) or sku -> product margin."""
    rows = []
    for month, mix in month_mix.items():
        for sku, ns in mix.items():
            mg = margins.get((month, sku), margins.get(sku))
            rows.append({"month": month, "channel": "wholesale", "sku": sku,
                         "category": "storage" if sku.startswith("STO") else "textiles",
                         "net_sales": ns, "cogs": ns * (1 - mg)})
    return pd.DataFrame(rows)


def test_mix_rate_adds_up_and_separates_causes():
    base = {mo: {"TEX1": 70, "STO1": 30} for mo in MONTHS[:-1]}
    lines = product_lines({**base, MONTHS[-1]: {"TEX1": 40, "STO1": 60}},
                          {"TEX1": 0.30, "STO1": 0.10, (MONTHS[-1], "TEX1"): 0.28})
    mr = insights.mix_rate(lines, "wholesale", MONTHS[-1], MONTHS[-7:-1])
    assert abs(mr["mix"] + mr["rate"] - (mr["margin_now"] - mr["margin_before"])) < 1e-12
    assert mr["mix"] < mr["rate"] < 0                       # mostly mix, a little unit cost
    assert mr["categories"].index[0] == "storage"


def test_cogs_drop_from_mix_gets_pricing_action():
    rows = [channel_month(mo, "wholesale") for mo in MONTHS[:-1]]
    rows.append(channel_month(MONTHS[-1], "wholesale", cogs=45000))
    base = {mo: {"TEX1": 70, "STO1": 30} for mo in MONTHS[:-1]}
    lines = product_lines({**base, MONTHS[-1]: {"TEX1": 40, "STO1": 60}}, {"TEX1": 0.30, "STO1": 0.10})
    p = insights.margin_problems(insights.monthly(pd.DataFrame(rows)), MONTHS[-1], lines)
    assert p[0]["action_id"] == "review_low_margin_products" and "product mix" in p[0]["root_cause"]
    # same COGS jump caused by unit costs on an unchanged mix -> supplier costs
    lines = product_lines({mo: {"TEX1": 70, "STO1": 30} for mo in MONTHS},
                          {"TEX1": 0.30, "STO1": 0.10, (MONTHS[-1], "TEX1"): 0.22})
    p = insights.margin_problems(insights.monthly(pd.DataFrame(rows)), MONTHS[-1], lines)
    assert p[0]["action_id"] == "review_supplier_costs"


def test_slow_margin_erosion_is_caught_year_over_year():
    # CM2 margin falls 0.25 pp a month: never 1.5 pp below the 6-month average, but 3 pp below last year
    months = [f"{y}-{mo:02d}" for y in (2025, 2026) for mo in range(1, 13)][:13]
    rows = [channel_month(mo, "webshop", cogs=40000 + 250 * i) for i, mo in enumerate(months)]
    m = insights.monthly(pd.DataFrame(rows))
    p = insights.margin_problems(m, "2026-01")
    assert len(p) == 1 and "same month last year" in p[0]["finding"]
    assert p[0]["action_id"] == "review_supplier_costs"


def test_kpis_customers_and_year_ago():
    rows = []
    for mo, nr, new, ret in [("2025-01", 50000, 600, 100), ("2025-12", 90000, 900, 400), ("2026-01", 60000, 600, 300)]:
        r = channel_month(mo, "webshop", nr=nr, ads=6000)
        r |= {"orders": new + ret, "new_customers": new, "returning_orders": ret}
        rows.append(r)
    m = insights.monthly(pd.DataFrame(rows))
    camp = pd.DataFrame(columns=["month", "spend", "warehouse_revenue", "platform_revenue"])
    k = insights.kpis(m, camp, "2026-01")
    assert k["previous_month"] == "2025-12" and k["year_ago_month"] == "2025-01"
    cur = k["current"]
    assert cur["aov"] == 60000 / 900 and cur["ncac"] == 6000 / 600 and cur["returning_share"] == 300 / 900
    assert k["year_ago"]["net_revenue"] == 50000


def test_cohort_value_payback_and_ltv():
    cohorts = pd.DataFrame([
        {"cohort_month": "2025-01-01", "months_since_first_order": k, "cohort_customers": 100,
         "cumulative_cm2_per_customer": v, "ncac": 25.0}
        for k, v in [(0, 10.0), (1, 18.0), (3, 26.0), (6, 30.0)]])
    v = insights.cohort_value(cohorts).iloc[0]
    assert v["payback_month"] == 3 and v["m1"] == 18.0
    assert pd.isna(v["m12"])                                  # the cohort has not reached 12 months yet
    assert v["ltv_cac_horizon"] == 6 and abs(v["ltv_cac"] - 30 / 25) < 1e-9


def test_problem_history_new_ongoing_and_worse():
    # wholesale COGS jumps in the last two months: medium first, then high
    rows = [channel_month(mo, "wholesale") for mo in MONTHS[:-2]]
    rows.append(channel_month(MONTHS[-2], "wholesale", cogs=42000))    # ~2 pp -> medium
    rows.append(channel_month(MONTHS[-1], "wholesale", cogs=45000))    # ~5 pp -> high
    m = insights.monthly(pd.DataFrame(rows))
    camp = pd.DataFrame(columns=["month", "platform", "campaign_name", "spend", "warehouse_revenue",
                                 "platform_revenue", "platform_roas", "roas"])
    first = insights.with_history(insights.problems(m, camp, None, MONTHS[-2]), m, camp, MONTHS[-2])
    assert first.iloc[0]["status"] == "new" and first.iloc[0]["months"] == 1
    last = insights.with_history(insights.problems(m, camp, None, MONTHS[-1]), m, camp, MONTHS[-1])
    r = last.iloc[0]
    assert r["status"] == "worse" and r["since"] == MONTHS[-2] and r["months"] == 2
    assert r["cumulative_impact"] == round(first.iloc[0]["impact_usd"] + r["impact_usd"], 2)


def test_week_periods_and_year_ago():
    k = insights.period_key(["2026-09-07", "2026-09-13", "2026-09-14"], "week").tolist()
    assert k == ["2026-W37", "2026-W37", "2026-W38"]
    assert insights.year_ago("2026-W37") == "2025-W37" and insights.year_ago("2026-09") == "2025-09"
    assert insights.period_label("2026-W37", long=True) == "W37 2026 · Sep 7–13"
    rows = [channel_month("2026-09", "webshop"), channel_month("2026-09", "wholesale")]
    w = insights.monthly(pd.DataFrame(rows), "week")
    assert set(w["month"]) == {"2026-W38"}                     # Tue 15 Sep 2026 is in ISO week 38


def test_totals_use_summed_inputs():
    rows = [channel_month("2026-09", "webshop", nr=100000, cogs=40000, ads=10000),
            channel_month("2026-09", "wholesale", nr=50000, cogs=40000, ads=0)]
    wf = insights.waterfall(insights.monthly(pd.DataFrame(rows)), "2026-09", ["webshop", "wholesale"])
    t = wf.loc["Total"]
    assert t["Net revenue"] == 150000 and abs(t["CM3 %"] - t["CM3"] / 150000) < 1e-12
    camp = insights.campaigns_monthly(pd.DataFrame([
        {"date": "2026-09-10", "platform": "meta", "campaign_name": "A", "spend": 100, "platform_revenue": 500,
         "warehouse_revenue": 400, "impressions": 1000, "clicks": 50, "warehouse_orders": 5, "platform_conversions": 6},
        {"date": "2026-09-10", "platform": "google", "campaign_name": "B", "spend": 300, "platform_revenue": 900,
         "warehouse_revenue": 800, "impressions": 3000, "clicks": 150, "warehouse_orders": 15, "platform_conversions": 16}]))
    total = insights.campaign_table(camp, "2026-09").iloc[-1]
    assert total["campaign_name"] == "Total" and total["roas"] == 1200 / 400 and total["cpa"] == 400 / 20


def test_retention_grid_carries_cumulative_repeat_rate():
    cohorts = pd.DataFrame([
        {"cohort_month": "2025-01", "months_since_first_order": k, "cohort_customers": 100, "repeat_rate": v}
        for k, v in [(0, 0.01), (1, 0.05), (3, 0.09)]])
    r = insights.retention(cohorts).set_index("months_since_first_order")["value"]
    assert list(r.index) == [1, 2, 3] and r[2] == 0.05 and r[3] == 0.09


# ------------------------------------------------------------------------------------------- products
def sku_lines(months, skus):
    """skus: {sku: (net_sales, cogs, refund_rate, category)} repeated every month."""
    rows = []
    for mo in months:
        for sku, (ns, cogs, rr, cat) in skus.items():
            rows.append({"month": mo, "channel": "webshop", "sku": sku, "product_title": f"Item {sku}",
                         "category": cat, "units": 10, "net_sales": ns, "refunds": ns * rr, "cogs": cogs})
    return pd.DataFrame(rows)


def range_of_products(n=30, **special):
    skus = {f"S{i:02d}": (1000 + 100 * i, 0.4 * (1000 + 100 * i), 0.04, "cookware") for i in range(n)}
    skus.update(special)
    return skus


def test_low_margin_bestseller_is_flagged_and_small_one_is_not():
    months = [f"2026-{i:02d}" for i in range(1, 12)]
    skus = range_of_products(BIG=(20000, 15000, 0.04, "storage"),      # top seller, 25% margin
                             TINY=(200, 160, 0.04, "storage"))         # 20% margin but not a bestseller
    p = insights.products(sku_lines(months, skus), "2026-11")
    flagged = set(p.loc[p["low_margin_bestseller"], "sku"])
    assert flagged == {"BIG"}
    probs = insights.product_problems(sku_lines(months, skus), "2026-11")
    big = [x for x in probs if x["rule"] == "product_low_margin"][0]
    assert big["action_id"] == "review_low_margin_products"
    # margin after 4% refunds = 21%; impact = margin gap to the range x net sales
    m_big = float(p.loc[p["sku"] == "BIG", "margin"].iloc[0])
    assert abs(m_big - 0.21) < 1e-9
    assert abs(big["impact_usd"] - (p.attrs["range_margin"] - m_big) * 20000) < 0.01


def test_profit_is_after_refunds():
    p = insights.products(sku_lines(["2026-11"], {"A": (1000, 400, 0.10, "cookware")}), "2026-11")
    assert p.loc[0, "profit"] == 1000 - 100 - 400 and abs(p.loc[0, "margin"] - 0.5) < 1e-9


def test_refund_rate_uses_settled_window_and_flags_outlier():
    assert insights.refund_window("2026-11") == ["2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09"]
    months = [f"2026-{i:02d}" for i in range(1, 12)]
    lines = sku_lines(months, range_of_products(RET=(5000, 2000, 0.20, "textiles")))
    # the selected month itself has almost no refunds yet: must not matter for the rate
    lines.loc[lines["month"] == "2026-11", "refunds"] = 0
    p = insights.products(lines, "2026-11").set_index("sku")
    assert abs(p.loc["RET", "refund_rate"] - 0.20) < 1e-9 and p.loc["RET", "high_refunds"]
    assert not p.drop(index="RET")["high_refunds"].any()
    r = [x for x in insights.product_problems(lines, "2026-11") if x["rule"] == "product_refunds"]
    assert len(r) == 1 and r[0]["action_id"] == "check_product_returns"


def test_categories_total_and_year_ago_change():
    months = ["2025-11", "2026-11"]
    lines = sku_lines(months, {"A": (1000, 400, 0.0, "cookware"), "B": (1000, 600, 0.0, "storage")})
    lines.loc[(lines["month"] == "2026-11") & (lines["sku"] == "B"), "cogs"] = 700
    c = insights.categories(lines, "2026-11")
    assert list(c.index) == ["cookware", "storage", "Total"]
    assert abs(c.loc["Total", "margin"] - 0.45) < 1e-9 and abs(c.loc["storage", "margin_change_pp"] + 10) < 1e-9
    assert abs(c.loc["Total", "sales_share"] - 1) < 1e-9


# ------------------------------------------------------------------------------------ executive summary
def summary_inputs(ya=True):
    months = ["2025-08", "2026-07", "2026-08"] if ya else ["2026-07", "2026-08"]
    rows = []
    for mo in months:
        grow = 1.2 if mo == "2026-08" else 1.0
        rows += [channel_month(mo, "webshop", nr=100000 * grow, cogs=40000 * grow),
                 channel_month(mo, "wholesale", nr=50000, cogs=30000, ads=0)]
    m = insights.monthly(pd.DataFrame(rows))
    camp = insights.campaigns_monthly(pd.DataFrame(columns=["date", "platform", "campaign_name", "spend",
                                                            "platform_revenue", "warehouse_revenue"]))
    return m, camp


def test_summary_compares_with_year_ago_and_names_the_driver():
    m, camp = summary_inputs()
    k = insights.kpis(m, camp, "2026-08", ["webshop", "wholesale"])
    s = insights.summary(k, m, "2026-08", ["webshop", "wholesale"], pd.DataFrame())
    assert len(s) == 3
    assert s[0].startswith("Aug 2026: net revenue $170k, +13% vs a year ago")
    assert s[1].startswith("Webshop drove most of the growth (+$20k)")
    assert s[2] == "No problems above the thresholds in Aug 2026."


def test_summary_falls_back_to_previous_period_and_reports_ongoing_issue():
    m, camp = summary_inputs(ya=False)
    k = insights.kpis(m, camp, "2026-08", ["webshop"])
    probs = pd.DataFrame([{"severity": "high", "area": "campaign", "subject": "YT", "finding": "x", "rule":
                           "campaign_break_even", "impact_usd": 900.0, "status": "ongoing", "since": "2026-01",
                           "months": 8, "cumulative_impact": 7000.0}])
    s = insights.summary(k, m, "2026-08", ["webshop"], probs)
    assert "+20% vs Jul 2026" in s[0]
    assert s[-1] == ("Nothing new needs attention in Aug 2026; the biggest open issue: YT, loses money after margin "
                     "($900 in Aug 2026, $7,000 since Jan 2026).")


# ------------------------------------------------------------------------------------ wholesale accounts
def invoices_frame(spec, months=12, end="2026-11"):
    """spec: {account: (invoices_per_month, revenue_per_invoice, cm2_margin)}; one row per invoice."""
    rows = []
    for acc, (n, rev, margin) in spec.items():
        for i in range(months):
            mo = insights.month_shift(end, -i)
            for j in range(n):
                rows.append({"order_id": f"{acc}-{mo}-{j}", "order_date": f"{mo}-{1 + j * (27 // n):02d}",
                             "account_id": acc, "net_revenue": rev, "cogs": rev * (1 - margin), "shipping_cost": 0.0,
                             "cm2": rev * margin})
    return pd.DataFrame(rows)


NAMES = pd.DataFrame({"account_id": list("ABCDEFGHIJ"), "account_name": [f"Acct {x}" for x in "ABCDEFGHIJ"],
                      "country": "US", "contract_currency": "USD"})


def test_accounts_shares_and_no_concentration_when_spread():
    inv = invoices_frame({x: (2, 1000, 0.20) for x in "ABCDEFGHIJ"})
    a = insights.accounts(inv, NAMES, "2026-11")
    assert abs(a["share"].sum() - 1) < 1e-9 and abs(a.attrs["top3_share"] - 0.3) < 1e-9
    assert not any(p["rule"] == "account_concentration" for p in insights.account_problems(inv, NAMES, "2026-11"))


def test_concentration_is_flagged():
    inv = invoices_frame({"A": (4, 5000, 0.20)} | {x: (1, 1000, 0.20) for x in "BCDE"})
    p = [x for x in insights.account_problems(inv, NAMES, "2026-11") if x["rule"] == "account_concentration"]
    assert len(p) == 1 and p[0]["severity"] == "high" and p[0]["action_id"] == "diversify_wholesale"


def test_quiet_account_is_flagged_from_its_own_rhythm():
    inv = invoices_frame({x: (2, 1000, 0.20) for x in "ABCDE"})
    inv = inv[~((inv["account_id"] == "A") & (inv["order_date"] >= "2026-10-01"))]   # A stops in October
    a = insights.accounts(inv, NAMES, "2026-11").set_index("account_id")
    assert a.loc["A", "quiet"] and a.loc["A", "days_since"] >= 45 and not a.drop(index="A")["quiet"].any()
    p = [x for x in insights.account_problems(inv, NAMES, "2026-11") if x["rule"] == "account_quiet"]
    assert [x["subject"] for x in p] == ["Acct A"] and p[0]["action_id"] == "contact_quiet_account"


def test_low_margin_account_is_flagged_with_gap_in_usd():
    inv = invoices_frame({"A": (2, 1000, 0.10)} | {x: (2, 1000, 0.25) for x in "BCDE"})
    a = insights.accounts(inv, NAMES, "2026-11")
    p = [x for x in insights.account_problems(inv, NAMES, "2026-11") if x["rule"] == "account_low_margin"]
    assert [x["subject"] for x in p] == ["Acct A"]
    assert abs(p[0]["impact_usd"] - (a.attrs["wholesale_margin"] - 0.10) * 24000) < 0.01


def test_wholesale_headline_names_drivers_quiet_accounts_and_margin():
    spec = {x: (2, 1000, 0.20) for x in "ABCDE"}
    inv = invoices_frame(spec, months=24)
    grow = (inv["account_id"] == "B") & (inv["order_date"] >= "2025-12")
    inv.loc[grow, ["net_revenue", "cogs", "cm2"]] *= 2                                           # B doubles
    inv = inv[~((inv["account_id"] == "A") & (inv["order_date"] >= "2026-10-01"))]               # A goes quiet
    h = insights.wholesale_headline(insights.accounts(inv, NAMES, "2026-11"))
    # 120k a year earlier; now +24k from B, -4k from A (no invoices in Oct-Nov)
    assert h.startswith("Wholesale revenue $140k in Dec 2025–Nov 2026, +17% vs a year earlier.")
    assert "Most growth from Acct B (+$24k); biggest declines Acct A (-$4,000)." in h
    assert "1 account has gone quiet ($1,667/month at risk)." in h
    assert h.endswith("Margin 20.0% over 12 months; +0.0 pp in Dec 2025–Nov 2026 vs a year earlier.")
    assert "Concentration" not in h and "top 3" not in h


def test_usd_formats_negative_small_amounts():
    assert insights._usd(-4793) == "-$4,793" and insights._usd(-23000) == "-$23k" and insights._usd(950) == "$950"


def test_frames_with_attrs_survive_pandas_concat():
    """Streamlit's styler concatenates columns; pandas then compares attrs (a Series there used to fail)."""
    inv = invoices_frame({x: (2, 1000, 0.20) for x in "ABCDE"}, months=24)
    a = insights.accounts(inv, NAMES, "2026-11")
    pd.concat([a[c] for c in a.columns], axis=1)
    pd.concat([a[["revenue"]], a[["margin"]]], axis=1).astype(object)
    months = [f"2026-{i:02d}" for i in range(1, 12)]
    p = insights.products(sku_lines(months, range_of_products()), "2026-11")
    pd.concat([p[c] for c in p.columns], axis=1)
