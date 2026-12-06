"""Simulate a multi-channel commerce business and render it as raw source exports.

The simulation runs in two layers:

1. A clean "canonical" world: every sale, refund, fee and ad dollar as it really
   happened, in true currencies and timestamps.
2. Source renderers that turn the canonical world into the messy exports a real
   company gets from Shopify, Amazon, its ERP, Stripe, its 3PL and ad platforms,
   including the deliberate data problems (anomalies) listed in config.yaml.

Ground truth is computed from layer 1, so every number an analyst or an AI agent
produces from layer 2 can be checked against it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

LA = "America/Los_Angeles"
CHANNELS = ["webshop", "amazon_us", "amazon_ca", "amazon_uk", "wholesale"]
WEEKDAY_FACTOR = np.array([0.95, 0.95, 0.97, 1.00, 1.05, 1.12, 1.08])  # Mon..Sun
MONTH_FACTOR = np.array([0.80, 0.85, 0.95, 1.00, 1.00, 0.98, 1.00, 1.00, 1.00, 1.05, 1.25, 1.35])
# Hour-of-day order distribution (local time), evening-heavy.
HOUR_WEIGHTS = np.array([2, 1, 1, 1, 1, 1, 2, 3, 4, 5, 6, 6, 6, 6, 6, 6, 7, 8, 9, 10, 10, 9, 6, 4], float)
HOUR_WEIGHTS /= HOUR_WEIGHTS.sum()


@dataclass
class World:
    """Everything the simulation produced: canonical facts plus rendered sources."""
    cfg: dict
    dates: pd.DatetimeIndex
    products: pd.DataFrame = None
    product_costs: pd.DataFrame = None
    fx: pd.DataFrame = None
    sources: dict = field(default_factory=dict)      # table name -> DataFrame (raw exports)
    canon: dict = field(default_factory=dict)        # canonical facts used for ground truth
    anomalies: dict = field(default_factory=dict)    # anomaly log


# --------------------------------------------------------------------------- helpers
def round_99(x):
    """Retail-style price ending in .99."""
    return np.maximum(np.ceil(x) - 0.01, 0.99)


def black_friday(year: int) -> pd.Timestamp:
    nov1 = pd.Timestamp(year=year, month=11, day=1)
    first_thu = nov1 + pd.Timedelta(days=(3 - nov1.weekday()) % 7)
    return first_thu + pd.Timedelta(days=22)  # 4th Thursday + 1 day


PRIME_DAYS = {2025: ("2025-07-08", "2025-07-09"), 2026: ("2026-07-14", "2026-07-15")}


def demand_multiplier(dates: pd.DatetimeIndex, growth: float, amazon: bool) -> np.ndarray:
    days = (dates - dates[0]).days.values
    m = (1 + growth) ** (days / 365.0)
    m = m * WEEKDAY_FACTOR[dates.weekday] * MONTH_FACTOR[dates.month - 1]
    for y in sorted(set(dates.year)):
        bf = black_friday(y)
        bfcm = (dates >= bf) & (dates <= bf + pd.Timedelta(days=3))
        m = np.where(bfcm, m * 2.2, m)
        if amazon and y in PRIME_DAYS:
            a, b = PRIME_DAYS[y]
            m = np.where((dates >= a) & (dates <= b), m * 2.5, m)
    return m


def local_to_utc(local_naive: pd.Series) -> pd.Series:
    loc = pd.DatetimeIndex(local_naive).tz_localize(
        LA, ambiguous=np.zeros(len(local_naive), dtype=bool), nonexistent="shift_forward")
    return pd.Series(loc.tz_convert("UTC"), index=local_naive.index)


def random_local_times(rng, day: pd.Timestamp, n: int) -> pd.Series:
    hours = rng.choice(24, size=n, p=HOUR_WEIGHTS)
    secs = rng.integers(0, 3600, size=n)
    return pd.Series(day + pd.to_timedelta(hours * 3600 + secs, unit="s"))


def iso_z(ts: pd.Series) -> pd.Series:
    return ts.dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- catalog & fx
def build_catalog(w: World, rng):
    c = w.cfg["catalog"]
    n = c["n_products"]
    cats = rng.choice(c["categories"], size=n)
    price = np.exp(rng.uniform(np.log(c["price_min"]), np.log(c["price_max"]), size=n))
    price = round_99(price)
    cost0 = np.round(price * rng.uniform(c["cost_ratio_min"], c["cost_ratio_max"], size=n), 2)
    pop = 1.0 / np.arange(1, n + 1) ** 0.9
    rng.shuffle(pop)
    skus = [f"HH-{cat[:3].upper()}-{i + 1:04d}" for i, cat in enumerate(cats)]

    # Cost history: ~70% of products get one supplier price increase.
    start, end = w.dates[0], w.dates[-1]
    span = (end - start).days
    has_change = rng.random(n) < 0.7
    change_offset = rng.integers(int(span * 0.2), int(span * 0.85), size=n)
    change_date = np.where(has_change, (start + pd.to_timedelta(change_offset, unit="D")).values,
                           np.datetime64("NaT"))
    cost1 = np.where(has_change, np.round(cost0 * (1 + rng.uniform(0.03, 0.15, size=n)), 2), cost0)

    w.products = pd.DataFrame({
        "sku": skus, "title": [f"{cat.replace('_', ' ').title()} item {i + 1}" for i, cat in enumerate(cats)],
        "category": cats, "list_price_usd": price, "weight_lb": np.round(rng.uniform(0.3, 6.0, size=n), 2),
        "popularity": pop / pop.sum(),
        # E6 trap: the ERP product master only shows the *current* cost.
        "current_unit_cost": cost1,
    })
    w.canon["cost0"], w.canon["cost1"] = cost0, cost1
    w.canon["change_date"] = pd.to_datetime(change_date)

    rows = []
    for i, sku in enumerate(skus):
        if has_change[i]:
            cd = pd.Timestamp(change_date[i]).date()
            rows.append((sku, cost0[i], start.date(), cd - pd.Timedelta(days=1).to_pytimedelta()))
            rows.append((sku, cost1[i], cd, None))
        else:
            rows.append((sku, cost0[i], start.date(), None))
    w.product_costs = pd.DataFrame(rows, columns=["sku", "unit_cost", "valid_from", "valid_to"])


def cost_at(w: World, sku_idx: np.ndarray, dates) -> np.ndarray:
    """Historical unit cost (USD) for each sku index at each (naive, local) date."""
    d = pd.DatetimeIndex(dates).normalize().values
    cd = w.canon["change_date"].values[sku_idx]
    after = (~np.isnat(cd)) & (d >= cd)
    return np.where(after, w.canon["cost1"][sku_idx], w.canon["cost0"][sku_idx])


def build_fx(w: World, rng):
    n = len(w.dates)
    cad = 0.73 + np.cumsum(rng.normal(0, 0.0018, n))
    gbp = 1.27 + np.cumsum(rng.normal(0, 0.0035, n))
    w.fx = pd.concat([
        pd.DataFrame({"date": w.dates.date, "currency": "CAD", "usd_per_unit": np.round(np.clip(cad, 0.68, 0.78), 5)}),
        pd.DataFrame({"date": w.dates.date, "currency": "GBP", "usd_per_unit": np.round(np.clip(gbp, 1.18, 1.38), 5)}),
        pd.DataFrame({"date": w.dates.date, "currency": "USD", "usd_per_unit": 1.0}),
    ], ignore_index=True)
    w.canon["fx_lookup"] = {(r.date, r.currency): r.usd_per_unit for r in w.fx.itertuples()}


def usd_rate(w: World, dates, currencies) -> np.ndarray:
    lk = w.canon["fx_lookup"]
    return np.array([lk[(pd.Timestamp(d).date(), c)] for d, c in zip(dates, currencies)])


# --------------------------------------------------------------------------- webshop
def simulate_webshop(w: World, rng):
    c = w.cfg["webshop"]
    mult = demand_multiplier(w.dates, c["annual_growth"], amazon=False)
    n_per_day = rng.poisson(c["base_orders_per_day"] * mult)
    pop = w.products["popularity"].values
    prices = w.products["list_price_usd"].values
    weights = w.products["weight_lb"].values

    camps = pd.DataFrame(w.cfg["ads"]["campaigns"])
    camps["start"] = pd.to_datetime(camps["start"])
    camps["end"] = pd.to_datetime(camps["end"]).fillna(w.dates[-1])
    utm_sources = list(c["utm_mix"].keys())
    utm_p = np.array(list(c["utm_mix"].values()), float)
    utm_p /= utm_p.sum()

    bf_days = set()
    for y in sorted(set(w.dates.year)):
        bf = black_friday(y)
        bf_days |= {(bf + pd.Timedelta(days=k)).normalize() for k in range(4)}

    orders, lines, customers = [], [], []
    n_days = len(w.dates)
    oid = 5_000_000_000_000
    for di, day in enumerate(w.dates):
        n = n_per_day[di]
        if n == 0:
            continue
        local_ts = random_local_times(rng, day, n)
        utc_ts = local_to_utc(local_ts)
        p_return = min(0.45, 0.10 + 0.35 * di / n_days)
        is_bf = day in bf_days
        active = camps[(camps["start"] <= day) & (camps["end"] >= day)]
        for k in range(n):
            oid += 1
            # customer
            if customers and rng.random() < p_return:
                cust = customers[rng.integers(len(customers))]["customer_id"]
            else:
                cust = 7_000_000_000 + len(customers) + 1
                customers.append({"customer_id": cust, "created_at": utc_ts.iloc[k],
                                  "country": "US" if rng.random() < 0.92 else "CA",
                                  "accepts_marketing": bool(rng.random() < 0.55)})
            # lines
            n_lines = min(1 + rng.poisson(0.6), 5)
            sku_idx = rng.choice(len(pop), size=n_lines, replace=False, p=pop)
            qty = rng.choice([1, 2, 3], size=n_lines, p=[0.85, 0.12, 0.03])
            line_gross = prices[sku_idx] * qty
            subtotal = round(float(line_gross.sum()), 2)
            disc_share, code = 0.0, None
            if rng.random() < (0.6 if is_bf else c["discount_order_share"]):
                disc_share = 0.25 if is_bf else float(rng.choice([0.10, 0.15, 0.20]))
                code = "BFCM25" if is_bf else f"SAVE{int(disc_share * 100)}"
            line_disc = np.round(line_gross * disc_share, 2)
            discount = round(float(line_disc.sum()), 2)
            items_net = subtotal - discount
            shipping = 0.0 if items_net >= c["free_shipping_threshold"] else c["shipping_fee"]
            tax = round(items_net * c["sales_tax_rate"], 2)
            # attribution
            src = rng.choice(utm_sources, p=utm_p)
            camp = None
            if src in ("meta", "google"):
                pool = active[active["platform"] == src]
                if len(pool):
                    share = pool["weight"] * pool["efficiency"]          # better campaigns win more orders
                    camp = rng.choice(pool["name"].values, p=(share / share.sum()).values)
            orders.append({
                "order_id": oid, "order_number": f"#{oid - 5_000_000_000_000 + 1000}",
                "created_at_utc": utc_ts.iloc[k], "local_ts": local_ts.iloc[k], "customer_id": cust,
                "subtotal": subtotal, "discount": discount, "shipping": shipping, "tax": tax,
                "discount_code": code, "utm_source": src, "utm_campaign": camp,
                "weight_lb": float((weights[sku_idx] * qty).sum()),
            })
            for j in range(n_lines):
                lines.append({"order_id": oid, "sku_idx": int(sku_idx[j]), "qty": int(qty[j]),
                              "price": float(prices[sku_idx[j]]), "discount": float(line_disc[j])})

    o = pd.DataFrame(orders)
    l = pd.DataFrame(lines)
    o["local_date"] = o["local_ts"].dt.normalize()
    l = l.merge(o[["order_id", "local_date"]], on="order_id")
    l["unit_cost"] = cost_at(w, l["sku_idx"].values, l["local_date"])
    l["sku"] = w.products["sku"].values[l["sku_idx"]]

    # refunds: refunded items are not restocked (COGS is not reversed)
    c_ref = c["refund_order_share"]
    ref_rows = []
    rid = 9_000_000_000
    for r in o.sample(frac=c_ref, random_state=int(rng.integers(1e9))).itertuples():
        delay = int(rng.integers(3, 46))
        ref_local = r.local_ts + pd.Timedelta(days=delay)
        if ref_local.normalize() > w.dates[-1]:
            continue
        ol = l[l["order_id"] == r.order_id]
        if rng.random() < 0.7 or len(ol) == 1:
            amt, sku = round(r.subtotal - r.discount, 2), None
        else:
            line = ol.iloc[int(rng.integers(len(ol)))]
            amt, sku = round(line["price"] * line["qty"] - line["discount"], 2), line["sku"]
        rid += 1
        ref_rows.append({"refund_id": rid, "order_id": r.order_id, "local_ts": ref_local,
                         "amount": amt, "sku": sku})
    refunds = pd.DataFrame(ref_rows)
    refunds["created_at_utc"] = local_to_utc(refunds["local_ts"])

    o["payment_fee"] = np.round((o["subtotal"] - o["discount"] + o["shipping"] + o["tax"]) * c["payment_fee_pct"]
                                + c["payment_fee_fixed"], 2)
    o["shipping_cost"] = np.round(5.5 + 0.9 * o["weight_lb"], 2)

    w.canon["web_orders"], w.canon["web_lines"], w.canon["web_refunds"] = o, l, refunds
    w.canon["customers"] = pd.DataFrame(customers)


def render_webshop(w: World, rng):
    o, l, refunds = w.canon["web_orders"], w.canon["web_lines"], w.canon["web_refunds"]
    ref_sum = refunds.groupby("order_id")["amount"].sum()
    items_net = o["subtotal"] - o["discount"]
    refunded = o["order_id"].map(ref_sum).fillna(0)
    status = np.where(refunded == 0, "paid", np.where(refunded >= items_net - 0.01, "refunded", "partially_refunded"))

    shop_orders = pd.DataFrame({
        "id": o["order_id"], "name": o["order_number"], "created_at": iso_z(o["created_at_utc"]),
        "customer_id": o["customer_id"], "currency": "USD",
        "subtotal_price": o["subtotal"], "total_discounts": o["discount"], "total_shipping": o["shipping"],
        "total_tax": o["tax"], "total_price": np.round(items_net + o["shipping"] + o["tax"], 2),
        "financial_status": status, "discount_code": o["discount_code"],
        "utm_source": o["utm_source"], "utm_campaign": o["utm_campaign"],
        "_ingested_at": iso_z(o["created_at_utc"] + pd.to_timedelta(rng.integers(2, 30, len(o)), unit="s")),
    })
    shop_lines = pd.DataFrame({
        "line_item_id": np.arange(len(l)) + 12_000_000_000, "order_id": l["order_id"], "sku": l["sku"],
        "quantity": l["qty"], "price": l["price"], "total_discount": l["discount"],
    })

    # E1: duplicate order rows from webhook retries (same id, later _ingested_at).
    share = w.cfg["anomalies"]["duplicate_order_share"]
    dup_ids = o["order_id"].sample(frac=share, random_state=int(rng.integers(1e9))).values
    dup_o = shop_orders[shop_orders["id"].isin(dup_ids)].copy()
    dup_o["_ingested_at"] = iso_z(pd.to_datetime(dup_o["_ingested_at"]) + pd.Timedelta(minutes=3))
    dup_l = shop_lines[shop_lines["order_id"].isin(dup_ids)].copy()
    dup_l["line_item_id"] = dup_l["line_item_id"] + 900_000_000
    shop_orders = pd.concat([shop_orders, dup_o]).sort_values(["created_at", "_ingested_at"]).reset_index(drop=True)
    shop_lines = pd.concat([shop_lines, dup_l]).sort_values(["order_id", "line_item_id"]).reset_index(drop=True)
    dup_val = float((items_net[o["order_id"].isin(dup_ids)]).sum())
    w.anomalies["E1_duplicate_orders"] = {
        "description": "Webshop orders delivered twice by webhook retries: same id, different _ingested_at. "
                       "Line items are duplicated too.",
        "tables": ["shopify/orders", "shopify/order_lines"],
        "duplicated_orders": int(len(dup_ids)),
        "inflated_item_revenue_usd_if_not_deduplicated": round(dup_val, 2),
        "example_ids": [int(x) for x in dup_ids[:5]],
    }

    shop_refunds = pd.DataFrame({
        "refund_id": refunds["refund_id"], "order_id": refunds["order_id"],
        "created_at": iso_z(refunds["created_at_utc"]), "amount": refunds["amount"],
        "currency": "USD", "line_sku": refunds["sku"],
    })
    cust = w.canon["customers"]
    shop_customers = pd.DataFrame({
        "id": cust["customer_id"], "email": [f"customer{i}@example.com" for i in cust["customer_id"]],
        "country": cust["country"], "created_at": iso_z(cust["created_at"]),
        "accepts_marketing": cust["accepts_marketing"],
    })
    stripe = pd.DataFrame({
        "charge_id": [f"ch_{i:012d}" for i in range(len(o))], "order_id": o["order_id"],
        "created": iso_z(o["created_at_utc"]), "amount": np.round(items_net + o["shipping"] + o["tax"], 2),
        "currency": "usd", "fee": o["payment_fee"],
    })
    ship = pd.DataFrame({
        "shipment_id": [f"SH{i:08d}" for i in range(len(o))], "reference_type": "webshop_order",
        "reference_id": o["order_id"].astype(str), "ship_date": (o["local_date"] + pd.Timedelta(days=1)).dt.date,
        "carrier": rng.choice(["UPS", "USPS", "FedEx"], size=len(o), p=[0.5, 0.35, 0.15]),
        "cost_usd": o["shipping_cost"],
    })
    w.sources.update({"shopify/orders": shop_orders, "shopify/order_lines": shop_lines,
                      "shopify/refunds": shop_refunds, "shopify/customers": shop_customers,
                      "stripe/charges": stripe, "3pl/shipments": ship})


# --------------------------------------------------------------------------- amazon
def simulate_amazon(w: World, rng):
    c = w.cfg["amazon"]
    pop = w.products["popularity"].values
    prices = w.products["list_price_usd"].values
    weights = w.products["weight_lb"].values
    mult = demand_multiplier(w.dates, w.cfg["webshop"]["annual_growth"], amazon=True)
    rows, canon = [], []
    for mk, mc in c["marketplaces"].items():
        cur = mc["currency"]
        n_per_day = rng.poisson(mc["base_orders_per_day"] * mult)
        for di, day in enumerate(w.dates):
            n = n_per_day[di]
            if n == 0:
                continue
            rate = w.canon["fx_lookup"][(day.date(), cur)]
            local_ts = random_local_times(rng, day, n)
            sku_idx = rng.choice(len(pop), size=n, p=pop)
            qty = rng.choice([1, 2], size=n, p=[0.9, 0.1])
            price_loc = round_99(prices[sku_idx] / rate)
            fba_loc = np.round((3.0 + 0.4 * weights[sku_idx]) / rate, 2)
            post_lag = rng.integers(0, 3, size=n)
            for k in range(n):
                order_id = f"{rng.integers(100, 999)}-{rng.integers(1e6, 1e7 - 1)}-{rng.integers(1e6, 1e7 - 1)}"
                posted_local = local_ts.iloc[k] + pd.Timedelta(days=int(post_lag[k]))
                if posted_local.normalize() > w.dates[-1]:
                    continue
                principal = round(float(price_loc[k] * qty[k]), 2)
                commission = round(-c["referral_fee_pct"] * principal, 2)
                fba = round(float(-fba_loc[k] * qty[k]), 2)
                sku = w.products["sku"].values[sku_idx[k]]
                base = {"marketplace": mk, "currency": cur, "order_id": order_id, "sku": sku,
                        "quantity": int(qty[k]), "posted_local": posted_local}
                rows += [{**base, "transaction_type": "Order", "amount_type": "Principal", "amount": principal},
                         {**base, "transaction_type": "Order", "amount_type": "Commission", "amount": commission},
                         {**base, "transaction_type": "Order", "amount_type": "FBAPerUnitFulfillmentFee", "amount": fba}]
                canon.append({"channel": f"amazon_{mk.lower()}", "date": posted_local.normalize(), "currency": cur,
                              "gross": principal, "refund": 0.0, "fees": -(commission + fba),
                              "cogs_usd": float(cost_at(w, np.array([sku_idx[k]]), [posted_local])[0] * qty[k]),
                              "cogs_current_usd": float(w.canon["cost1"][sku_idx[k]] * qty[k]),
                              "orders": 1})
                if rng.random() < c["refund_order_share"]:
                    ref_local = posted_local + pd.Timedelta(days=int(rng.integers(5, 31)))
                    if ref_local.normalize() <= w.dates[-1]:
                        rb = {**base, "posted_local": ref_local, "transaction_type": "Refund"}
                        # Amazon keeps 20% of the referral fee as a refund administration fee.
                        rows += [{**rb, "amount_type": "Principal", "amount": -principal},
                                 {**rb, "amount_type": "Commission", "amount": round(-commission * 0.8, 2)}]
                        # Truth attributes the refund back to the original order (same order_id).
                        canon.append({"channel": f"amazon_{mk.lower()}", "date": posted_local.normalize(),
                                      "currency": cur, "gross": 0.0, "refund": principal,
                                      "fees": round(commission * 0.8, 2), "cogs_usd": 0.0,
                                      "cogs_current_usd": 0.0, "orders": 0})
    s = pd.DataFrame(rows)
    posted_utc = local_to_utc(s["posted_local"])
    period = ((s["posted_local"] - w.dates[0]).dt.days // 14).astype(int)
    s.insert(0, "settlement_id", (period + 11_000_000).astype(str) + "-" + s["marketplace"])
    s["posted_date"] = iso_z(posted_utc)
    s = s.drop(columns=["posted_local"])[["settlement_id", "marketplace", "currency", "posted_date", "order_id",
                                          "sku", "quantity", "transaction_type", "amount_type", "amount"]]
    w.sources["amazon/settlements"] = s.sort_values(["posted_date", "order_id"]).reset_index(drop=True)
    w.canon["amazon"] = pd.DataFrame(canon)


# --------------------------------------------------------------------------- wholesale
def simulate_wholesale(w: World, rng):
    c = w.cfg["wholesale"]
    prices = w.products["list_price_usd"].values
    accounts = []
    names = ["Pantry & Co", "Maple Home", "Copper Kettle", "Lakeside Living", "Urban Nest", "Harbor Goods",
             "Oak Street Supply", "Field & Table", "Northline Retail", "Sunday Kitchen", "Willow Market",
             "Pinecone Stores", "Blue Door Home", "Hearthside Outlet", "True North Kitchens", "Prairie Pantry",
             "Maplewood Shops", "Thames Home", "Camden Kitchen", "Bristol Living"]
    i = 0
    for country, n in c["accounts"].items():
        for _ in range(n):
            cur = {"US": "USD", "CA": "CAD", "UK": "GBP"}[country]
            accounts.append({"account_id": f"CUST-{1001 + i}", "account_name": names[i], "country": country,
                             "currency": cur})
            i += 1
    rows, canon = [], []
    inv_no = 50_000
    for a in accounts:
        day = w.dates[0] + pd.Timedelta(days=int(rng.integers(0, 60)))
        while day <= w.dates[-1]:
            inv_no += 1
            rate = w.canon["fx_lookup"][(day.date(), a["currency"])]
            n_lines = int(rng.integers(c["lines_min"], c["lines_max"] + 1))
            sku_idx = rng.choice(len(prices), size=n_lines, replace=False)
            qty = rng.choice(c["case_quantities"], size=n_lines)
            unit = np.round(prices[sku_idx] * c["wholesale_price_ratio"] / rate, 2)
            open_ = day > w.dates[-1] - pd.Timedelta(days=30) and rng.random() < 0.5
            for j in range(n_lines):
                rows.append({"invoice_id": f"INV{inv_no}", "account_id": a["account_id"],
                             "account_name": a["account_name"], "invoice_date": day.date(),
                             "currency": a["currency"], "sku": w.products["sku"].values[sku_idx[j]],
                             "quantity": int(qty[j]), "unit_price": float(unit[j]),
                             "line_amount": round(float(unit[j] * qty[j]), 2),
                             "status": "open" if open_ else "paid"})
            value_loc = float((unit * qty).sum())
            canon.append({"channel": "wholesale", "date": day, "currency": a["currency"], "invoice_id": f"INV{inv_no}",
                          "gross": round(value_loc, 2), "refund": 0.0, "fees": 0.0,
                          "cogs_usd": float((cost_at(w, sku_idx, [day] * n_lines) * qty).sum()),
                          "cogs_current_usd": float((w.canon["cost1"][sku_idx] * qty).sum()), "orders": 1})
            day = day + pd.Timedelta(days=int(max(7, rng.exponential(c["avg_days_between_orders"]))))
    inv = pd.DataFrame(rows)
    can = pd.DataFrame(canon)
    can["rate"] = usd_rate(w, can["date"], can["currency"])
    can["freight_usd"] = np.round(can["gross"] * can["rate"] * c["freight_cost_pct"], 2)

    # E3: after an ERP integration change, many CAD/GBP invoices are exported with currency = USD,
    # while the amounts stay in the local currency.
    an = w.cfg["anomalies"]
    cand = can[(can["currency"] != "USD") & (can["date"] >= pd.Timestamp(an["currency_mislabel_from"]))]
    bad = cand.sample(frac=an["currency_mislabel_share"], random_state=int(rng.integers(1e9)))
    inv.loc[inv["invoice_id"].isin(bad["invoice_id"]), "currency"] = "USD"
    true_usd = float((bad["gross"] * bad["rate"]).sum())
    naive_usd = float(bad["gross"].sum())
    w.anomalies["E3_currency_mislabel"] = {
        "description": f"From {an['currency_mislabel_from']} an ERP integration change exports many CAD and GBP "
                       "wholesale invoices with currency 'USD'; amounts remain in the original currency.",
        "tables": ["netsuite/invoice_lines"],
        "affected_invoices": int(len(bad)),
        "true_revenue_usd": round(true_usd, 2),
        "revenue_usd_if_taken_at_face_value": round(naive_usd, 2),
        "error_usd": round(naive_usd - true_usd, 2),
        "hint_columns": ["account_id (country of the account)"],
        "example_invoice_ids": bad["invoice_id"].head(5).tolist(),
    }
    w.sources["netsuite/invoice_lines"] = inv
    w.sources["netsuite/customers"] = pd.DataFrame(accounts)
    ship = pd.DataFrame({
        "shipment_id": [f"FR{i:07d}" for i in range(len(can))], "reference_type": "wholesale_invoice",
        "reference_id": can["invoice_id"], "ship_date": (can["date"] + pd.Timedelta(days=2)).dt.date,
        "carrier": "LTL Freight", "cost_usd": can["freight_usd"],
    })
    w.sources["3pl/shipments"] = pd.concat([w.sources["3pl/shipments"], ship], ignore_index=True)
    w.canon["wholesale"] = can


# --------------------------------------------------------------------------- ads
def simulate_ads(w: World, rng):
    a = w.cfg["ads"]
    o = w.canon["web_orders"].copy()
    o["items_net"] = o["subtotal"] - o["discount"]
    daily_rev = o.groupby("local_date")["items_net"].sum().reindex(w.dates, fill_value=0)
    camps = pd.DataFrame(a["campaigns"])
    camps["start"] = pd.to_datetime(camps["start"])
    camps["end"] = pd.to_datetime(camps["end"]).fillna(w.dates[-1])
    camps["campaign_id"] = [f"{'23' if p == 'meta' else '18'}{100000 + i}" for i, p in enumerate(camps["platform"])]

    utm = o[o["utm_campaign"].notna()].groupby(["local_date", "utm_campaign"]).agg(
        rev=("items_net", "sum"), conv=("order_id", "count"))
    rows = []
    for day in w.dates:
        active = camps[(camps["start"] <= day) & (camps["end"] >= day)]
        total = daily_rev[day] * a["ad_spend_share_of_webshop_revenue"] * rng.uniform(0.9, 1.1)
        wts = active["weight"].values / active["weight"].sum()
        for (_, cp), wt in zip(active.iterrows(), wts):
            spend = round(float(total * wt * rng.uniform(0.85, 1.15)), 2)   # campaigns pace differently
            clicks = int(spend / cp["cpc"] * rng.uniform(0.9, 1.1))
            true_rev, true_conv = 0.0, 0
            if (day, cp["name"]) in utm.index:
                true_rev, true_conv = utm.loc[(day, cp["name"])]
            infl = a["attribution_inflation"][cp["platform"]] * rng.uniform(0.95, 1.05)
            rows.append({"date": day.date(), "platform": cp["platform"], "account_timezone": LA,
                         "campaign_id": cp["campaign_id"], "campaign_name": cp["name"], "spend": spend,
                         "impressions": int(clicks / (cp["ctr"] * rng.uniform(0.85, 1.15))), "clicks": clicks,
                         "attributed_conversions": int(round(true_conv * infl)),
                         "attributed_revenue": round(float(true_rev * infl), 2),
                         "_true_utm_revenue": round(float(true_rev), 2)})
    ads = pd.DataFrame(rows)
    w.canon["ads"] = ads
    out = ads.drop(columns=["_true_utm_revenue"])
    w.sources["meta_ads/campaign_daily"] = out[out["platform"] == "meta"].drop(columns=["platform"])
    w.sources["google_ads/campaign_daily"] = out[out["platform"] == "google"].drop(columns=["platform"])


# --------------------------------------------------------------------------- run
def run(cfg: dict) -> World:
    rng = np.random.default_rng(cfg["seed"])
    w = World(cfg=cfg, dates=pd.date_range(cfg["start_date"], cfg["end_date"], freq="D"))
    build_catalog(w, rng)
    build_fx(w, rng)
    simulate_webshop(w, rng)
    render_webshop(w, rng)
    simulate_amazon(w, rng)
    simulate_wholesale(w, rng)
    simulate_ads(w, rng)
    w.sources["erp/products"] = w.products.drop(columns=["popularity"])
    w.sources["erp/product_costs"] = w.product_costs
    w.sources["reference/fx_rates"] = w.fx
    return w
