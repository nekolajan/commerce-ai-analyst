"""Checks that the raw exports, processed correctly, reproduce the ground truth exactly,
and that each anomaly is really present in the raw data.

Run:  pytest tests/   (generates a 3-month dataset into a temp folder)
"""
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
LA = "America/Los_Angeles"


@pytest.fixture(scope="session")
def data(tmp_path_factory):
    out = tmp_path_factory.mktemp("data")
    cfg = yaml.safe_load((ROOT / "generator/config.yaml").read_text())
    cfg.update(start_date="2026-01-01", end_date="2026-04-30")
    cfg_path = out / "config.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg))
    subprocess.run([sys.executable, str(ROOT / "generator/generate.py"), "--config", str(cfg_path),
                    "--out", str(out)], check=True, capture_output=True)
    return out


def raw(data, name):
    return pd.read_csv(data / "raw" / f"{name}.csv")


def gt(data, name):
    return pd.read_csv(data / "ground_truth" / name)


def la_month(utc_str):
    return pd.to_datetime(utc_str, utc=True).dt.tz_convert(LA).dt.strftime("%Y-%m")


def test_webshop_net_revenue_matches_truth(data):
    o = raw(data, "shopify/orders").sort_values("_ingested_at").drop_duplicates("id")  # E1
    r = raw(data, "shopify/refunds")
    o["month"] = la_month(o["created_at"])                                              # E4
    ref = r.groupby("order_id")["amount"].sum()                                         # E2: by order
    o["refunds"] = o["id"].map(ref).fillna(0)
    got = (o["subtotal_price"] - o["total_discounts"] - o["refunds"]).groupby(o["month"]).sum()
    t = gt(data, "monthly_by_channel.csv").query("channel == 'webshop'").set_index("month")["net_revenue"]
    pd.testing.assert_series_equal(got.round(2), t.round(2), check_names=False, atol=0.05)


def test_duplicates_present(data):
    o = raw(data, "shopify/orders")
    a = json.loads((data / "ground_truth/anomalies.json").read_text())["E1_duplicate_orders"]
    assert o["id"].duplicated().sum() == a["duplicated_orders"] > 0


def test_wholesale_revenue_with_true_currency(data):
    inv = raw(data, "netsuite/invoice_lines")
    cust = raw(data, "netsuite/customers").set_index("account_id")["currency"]
    fx = raw(data, "reference/fx_rates")
    inv["true_currency"] = inv["account_id"].map(cust)                                  # E3
    assert (inv["true_currency"] != inv["currency"]).any()
    inv = inv.merge(fx, left_on=["invoice_date", "true_currency"], right_on=["date", "currency"],
                    suffixes=("", "_fx"))
    inv["usd"] = inv["line_amount"] * inv["usd_per_unit"]
    got = inv.groupby(inv["invoice_date"].str[:7])["usd"].sum().round(2)
    t = gt(data, "monthly_by_channel.csv").query("channel == 'wholesale'").set_index("month")["gross_revenue"]
    pd.testing.assert_series_equal(got, t.round(2), check_names=False, atol=0.5)


def test_meta_over_claims(data):
    a = json.loads((data / "ground_truth/anomalies.json").read_text())["E5_platform_attribution"]["by_platform"]
    assert a["meta"]["over_claim_ratio"] > 1.25 > a["google"]["over_claim_ratio"]


def test_deterministic(data, tmp_path):
    cfg_path = data / "config.yaml"
    subprocess.run([sys.executable, str(ROOT / "generator/generate.py"), "--config", str(cfg_path),
                    "--out", str(tmp_path)], check=True, capture_output=True)
    a = (data / "ground_truth/summary.json").read_text()
    b = (tmp_path / "ground_truth/summary.json").read_text()
    assert a == b


def test_amazon_net_revenue_matches_truth(data):
    s = raw(data, "amazon/settlements")
    fx = raw(data, "reference/fx_rates")
    s["posted_date"] = pd.to_datetime(s["posted_date"], utc=True).dt.tz_convert(LA).dt.strftime("%Y-%m-%d")
    orders = s[(s["transaction_type"] == "Order") & (s["amount_type"] == "Principal")]
    order_date = orders.set_index("order_id")["posted_date"]
    s["order_date"] = s["order_id"].map(order_date)                        # refunds -> order date
    s = s.merge(fx, left_on=["order_date", "currency"], right_on=["date", "currency"])
    s["usd"] = s["amount"] * s["usd_per_unit"]
    principal = s[s["amount_type"] == "Principal"]
    got = principal.groupby(principal["order_date"].str[:7] + "|amazon_" + principal["marketplace"].str.lower())["usd"].sum()
    t = gt(data, "monthly_by_channel.csv")
    t = t[t["channel"].str.startswith("amazon")]
    t = t.set_index(t["month"] + "|" + t["channel"])["net_revenue"]
    pd.testing.assert_series_equal(got.sort_index().round(2), t.sort_index().round(2), check_names=False, atol=0.05)
