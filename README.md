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

## Results

**Same model, same 30 business questions, two ways to the data:**

| | Agent on raw tables | Agent on the semantic layer |
|---|---:|---:|
| **Correct answers** | **11/30 (37%)** | **30/30 (100%)** |
| Tool calls per question | 14.4 | 2.6 |
| Seconds per question | 42 | 12 |
| Input tokens (all 30 questions) | 1.98M | 0.23M |

| Data problem the question touches | Raw agent | Semantic agent |
|---|---:|---:|
| E1 duplicate orders | 6/20 | 20/20 |
| E2 refunds in a later month | 5/14 | 14/14 |
| E3 wrong currency | 2/7 | 7/7 |
| E4 timezones | 7/17 | 17/17 |
| E5 ad platform over-attribution | 0/3 | 3/3 |
| E6 current vs historical cost | 2/8 | 8/8 |
| none (control) | 2/3 | 3/3 |

A wrong answer is one more than 0.1% off for amounts, any count that is not exact, or more than
0.1 percentage points off for percentages. Model: Claude Haiku for both agents. Full results in
[reports/eval_results.md](reports/eval_results.md).

The raw agent does not fail because the model is weak: a stronger model returned the same wrong numbers
on the same questions. It fails because the data is wrong in ways that look plausible. The fix is the data
layer, not a bigger model.

Also verified:
- **Warehouse vs ground truth:** every monthly metric per channel matches to the cent.
- **Data Trust Audit:** finds all six planted problems with the exact count and USD impact:
  $864k misstated (Meta over-attribution alone $654k) and $2.4M booked in the wrong period.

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
three semantic models (channel margin per day, orders, ad performance) and 27 metrics such as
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

### AI analyst and accuracy evaluation

`analyst/tools.py` gives an agent three ways to the data, and `analyst/mcp_server.py` exposes them over MCP
(see `.mcp.json` for Claude Code):

| Tool | What it does |
|---|---|
| `search_semantic` | finds approved metrics, their definitions, owners and valid group-bys |
| `query_metrics` | answers through MetricFlow, so the SQL comes from the semantic layer |
| `mart_sql` | read-only SQL on the cleaned marts: one statement, dataset allowlist, 2 GB dry-run cap, 200 rows, logged |

`evals/` measures what this is worth. 30 business questions get exact answers from the ground truth, each
tagged with the data problems it touches. The same model answers them twice: once with only the raw tables
(what most "chat with your data" setups provide) and once through the semantic layer.

```bash
python evals/build_eval_set.py                        # 30 questions + correct answers
export ANTHROPIC_API_KEY=...
python evals/run_evals.py                             # 10 core questions covering E1-E6, Haiku
python evals/run_evals.py --set all                   # all 30 questions
```

### Report page: answer, root cause, action

```bash
streamlit run app/report_page.py
```

A month view on the verified marts, read live from BigQuery: net revenue, CM3, CM3 margin, MER and actual
vs platform ROAS, then every problem above the thresholds with its root cause and one action from a fixed
catalog (`app/actions.yml`), plus the Data Trust Audit findings. Rules are deterministic and tested
(`app/insights.py`):

| Problem | Root cause the page shows | Action |
|---|---|---|
| Campaign ROAS below 80% of the account | its orders vs the account average, and what the platform claims | cut or pause budget |
| Platform claims > 120% of warehouse revenue | reported vs actual ROAS | decide on warehouse ROAS |
| Channel CM2 margin > 1.5 pp below its 6-month average | the cost share that grew most: discounts, COGS, shipping, payment or marketplace fees | the matching action (e.g. renegotiate supplier costs) |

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
- [x] **Week 2c:** semantic layer (dbt / MetricFlow): 27 approved metrics with owners and descriptions
- [x] **Week 3a:** analyst tools and MCP server (`search_semantic`, `query_metrics`, `mart_sql`), 30-question
      evaluation set from ground truth, eval runner (raw tables vs semantic layer)
- [x] **Week 3b:** evaluation run: semantic layer 30/30, raw tables 11/30
- [x] **Week 4a:** report page with root cause and recommended action
- [ ] **Week 4b:** case study write-up and demo video

## Design principles

- **The model orchestrates and explains; tested code computes the numbers.**
- **Agents start from approved metric definitions**, not from raw tables.
- **Deterministic checks decide; AI review only advises.**
- **Every answer is measurable** against a known correct value.
