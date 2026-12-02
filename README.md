# commerce-ai-analyst

**An AI analyst for a multi-channel commerce business that answers from verified numbers, and proves it.**

Most "chat with your data" demos skip the hard part: the data itself is wrong. Orders arrive twice,
refunds land in the wrong month, an ERP mislabels currencies, timezones don't line up, and Meta claims
40% more revenue than it drove. An AI agent on top of that data answers fluently and incorrectly.

This project builds the whole chain on a realistic company and measures the result:

1. **Unify:** raw exports from six source systems become one source of truth for *true margin per order
   and channel*.
2. **Trust:** a reconciliation audit finds the data problems before anyone (or any agent) uses the data.
3. **AI analyst:** an agent answers through a semantic layer and verified queries via MCP, and an
   evaluation suite measures its accuracy against known correct answers.

## The company

**Hearth & Hollow** (fictional) is a US home & kitchen brand selling through its own webshop, Amazon (US, CA,
UK) and wholesale accounts in the US, Canada and the UK. It advertises on Meta and Google.
Reporting currency USD, reporting timezone America/Los_Angeles. Jan 2025 to Nov 2026.

| Source | Mimics | Tables |
|---|---|---|
| Webshop | Shopify | `shopify/orders`, `order_lines`, `refunds`, `customers` |
| Payments | Stripe | `stripe/charges` |
| Marketplace | Amazon settlement report | `amazon/settlements` |
| Wholesale / ERP | NetSuite | `netsuite/invoice_lines`, `netsuite/customers` |
| Product master | ERP | `erp/products`, `erp/product_costs` |
| Fulfilment | 3PL invoices | `3pl/shipments` |
| Advertising | Meta Ads, Google Ads | `meta_ads/campaign_daily`, `google_ads/campaign_daily` |
| Reference | FX rates | `reference/fx_rates` |

## Deliberate data problems

The generator plants six problems that real commerce data has. Each is logged with its exact impact in
`data/ground_truth/anomalies.json`.

| ID | Problem | What goes wrong if you miss it |
|---|---|---|
| E1 | Duplicate webshop orders from webhook retries | Revenue and order counts inflated |
| E2 | Refunds booked weeks after the order | Monthly net revenue shifts between months |
| E3 | CAD/GBP wholesale invoices labelled USD after an ERP change | Wholesale revenue overstated |
| E4 | UTC timestamps vs ad platforms in account timezone | Daily ROAS and spend/revenue joins misaligned |
| E5 | Meta and Google over-claim attributed revenue | Marketing ROI overstated, budget misallocated |
| E6 | Product master shows only the current unit cost | Historical COGS overstated, margin understated |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python generator/generate.py          # ~40 s, writes data/raw and data/ground_truth
pytest tests/                         # raw data processed correctly == ground truth
```

The dataset is deterministic (seed in `generator/config.yaml`). Ground truth is for evaluation only:
it is never loaded where the agent can see it.

### Load to BigQuery and build the warehouse

```bash
gcloud auth application-default login
python scripts/load_bigquery.py --project YOUR_PROJECT_ID     # raw.* tables, all STRING
cp dbt/profiles.yml.example dbt/profiles.yml                  # set your project ID
cd dbt && dbt build --profiles-dir . && cd ..                 # staging -> intermediate -> marts + tests
python scripts/check_against_truth.py --project YOUR_PROJECT_ID
```

| Layer | Dataset | What happens |
|---|---|---|
| Staging | `staging` | typing, deduplication (E1), reporting-timezone dates (E4), contract currency (E3) |
| Intermediate | `intermediate` | one row per order per channel with every margin component in USD (E2, E6) |
| Marts | `marts` | `fct_order_margin`, `fct_channel_margin_daily` (CM3), `fct_ad_attribution_daily` (E5) |

`check_against_truth.py` compares every monthly metric per channel with the ground truth, and checks
that the Data Trust Audit finds every planted problem with the right impact.

### Semantic layer

`dbt/models/semantic/` defines the business vocabulary in the dbt Semantic Layer (MetricFlow) format:
three semantic models (channel margin per day, orders, ad performance) and 22 metrics such as
`net_revenue`, `cm3`, `cm3_margin`, `mer`, `roas` vs `platform_roas` and `attribution_over_claim`,
each with a description and an owner. The AI analyst starts from these definitions instead of
writing SQL against raw tables.

```bash
cd dbt
mf query --metrics net_revenue,cm3 --group-by metric_time__month,channel_day__channel
```

### Data Trust Audit

```bash
python scripts/audit_report.py --project YOUR_PROJECT_ID    # writes reports/data_trust_audit.md
```

dbt models in the `audit` dataset detect each data problem from the raw sources alone and size its
impact in USD and as a share of net revenue. `reports/data_trust_audit.md` is the client-ready output.

## Metric definitions

See [docs/data_model.md](docs/data_model.md). In short:

```
net_revenue = gross_revenue - discounts - refunds
cm1 = net_revenue - cogs
cm2 = cm1 + shipping_income - shipping_cost - payment_fees - marketplace_fees
cm3 = cm2 - ad_spend
```

## Roadmap

- [x] **Week 1:** synthetic data generator with six planted anomalies and ground truth
- [x] **Week 2a:** dbt models (staging → marts) for true margin per order and channel, checked against
      ground truth
- [x] **Week 2b:** Data Trust Audit that detects and sizes every anomaly from raw data
- [x] **Week 2c:** semantic layer (dbt / MetricFlow): 22 approved metrics with owners and descriptions
- [ ] **Week 3:** MCP gateway (`search_semantic`, `run_verified_query`, `guarded_sql`), evaluation suite:
      accuracy of an agent on raw tables vs through the semantic layer
- [ ] **Week 4:** report page with root cause and recommended action, case study write-up and demo video

## Design principles

- **The model orchestrates and explains; tested code computes the numbers.**
- **Agents start from approved metric definitions**, not from raw tables.
- **Deterministic checks decide; AI review only advises.**
- **Every answer is measurable** against a known correct value.
