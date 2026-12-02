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
