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
