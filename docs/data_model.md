# Data model and metric definitions

## Raw sources

All timestamps ending in `Z` are UTC. Ad platform dates are in the account timezone (`account_timezone`).

| Table | Grain | Columns | Notes |
|---|---|---|---|
| `shopify/orders` | order (may repeat, see E1) | id, name, created_at, customer_id, currency, subtotal_price, total_discounts, total_shipping, total_tax, total_price, financial_status, discount_code, utm_source, utm_campaign, _ingested_at | `subtotal_price` is before discounts; tax is not revenue |
| `shopify/order_lines` | order line | line_item_id, order_id, sku, quantity, price, total_discount | duplicated together with E1 orders |
| `shopify/refunds` | refund | refund_id, order_id, created_at, amount, currency, line_sku | `line_sku` empty = full refund of items; shipping is never refunded |
| `shopify/customers` | customer | id, email, country, created_at, accepts_marketing | e-mail is hashed in staging (`email_hash`), never passed on in clear text |
| `stripe/charges` | charge | charge_id, order_id, created, amount, currency, fee | one charge per order; fees not returned on refunds |
| `amazon/settlements` | settlement line | settlement_id, marketplace, currency, posted_date, order_id, sku, quantity, transaction_type, amount_type, amount | amounts in marketplace currency; fees negative |
| `netsuite/invoice_lines` | invoice line | invoice_id, account_id, account_name, invoice_date, currency, sku, quantity, unit_price, line_amount, status | see E3 for `currency` |
| `netsuite/customers` | wholesale account | account_id, account_name, country, currency | the account's contract currency |
| `erp/products` | product | sku, title, category, list_price_usd, weight_lb, current_unit_cost | see E6 |
| `erp/product_costs` | product × validity period | sku, unit_cost, valid_from, valid_to | historical unit cost in USD |
| `3pl/shipments` | shipment | shipment_id, reference_type, reference_id, ship_date, carrier, cost_usd | webshop parcels and wholesale freight |
| `meta_ads/campaign_daily`, `google_ads/campaign_daily` | campaign × day | date, account_timezone, campaign_id, campaign_name, spend, impressions, clicks, attributed_conversions, attributed_revenue | `attributed_revenue` is what the platform claims |
| `reference/fx_rates` | currency × day | date, currency, usd_per_unit | |

## Recognition rules

- **Currency:** USD, converted at the daily rate of the recognition date.
- **Timezone:** America/Los_Angeles. Convert UTC timestamps before bucketing by day or month.
- **Webshop:** recognised on the order date. Refunds are attributed back to the original order date.
  Refunded items are not restocked, so COGS is not reversed.
- **Amazon:** recognised on the settlement `posted_date` of the order row (the settlement export has
  no order date). Refunds are attributed back to the original order via `order_id`. Marketplace fees =
  commission + FBA fees, net of commission refunds.
- **Wholesale:** recognised on `invoice_date`, in the account's true currency.
- **COGS:** quantity × unit cost valid on the recognition date (`erp/product_costs`).
- **Ad spend:** Meta + Google, allocated to the webshop channel.
- **Attribution (true):** revenue of orders whose `utm_campaign` matches the campaign, on the same
  local date.

## Metrics

| Metric | Definition |
|---|---|
| gross_revenue | item revenue before discounts (webshop `subtotal_price`, Amazon principal, wholesale line amounts) |
| discounts | webshop discount codes |
| refunds | refunded item amounts |
| net_revenue | gross_revenue − discounts − refunds |
| cogs | quantity × historical unit cost |
| cm1 | net_revenue − cogs |
| shipping_income | shipping charged to webshop customers |
| shipping_cost | 3PL parcel cost and wholesale freight |
| payment_fees | Stripe fees |
| marketplace_fees | Amazon commission and FBA fees |
| cm2 | cm1 + shipping_income − shipping_cost − payment_fees − marketplace_fees |
| ad_spend | Meta + Google spend |
| cm3 | cm2 − ad_spend |
| true ROAS | true attributed revenue / spend |

## Ground truth files (`data/ground_truth/`)

| File | Content |
|---|---|
| `daily_by_channel.csv` | every metric per day and channel |
| `monthly_by_channel.csv` | every metric per month and channel |
| `ads_platform_monthly.csv` | spend, true vs platform-reported revenue and ROAS per platform and month |
| `summary.json` | totals by channel and overall |
| `anomalies.json` | each planted problem, where it is and its impact in USD |
