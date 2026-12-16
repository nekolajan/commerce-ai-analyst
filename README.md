# commerce-ai-analyst

**An AI analyst for a multi-channel commerce business that answers from verified numbers, and proves it.**

Most "chat with your data" demos skip the hard part: the data itself is wrong. Orders arrive twice,
refunds land in the wrong month, an ERP mislabels currencies, timezones don't line up, and Meta claims
40% more revenue than it drove. An AI agent on top of that data answers fluently and incorrectly.

This project builds the whole chain for a realistic company and measures what each layer is worth:

1. **Unify:** raw exports from eight source systems become one source of truth for *true margin per order
   and channel*, verified to the cent.
2. **Trust:** a Data Trust Audit finds the data problems and sizes them in dollars before anyone, or any
   agent, uses the data.
3. **AI analyst:** an agent answers through a semantic layer over MCP, and an evaluation suite measures its
   accuracy against known correct answers.

https://github.com/user-attachments/assets/8048c28e-c9d3-4175-85f8-27d1741bb94e

## Results


**Same model, same 30 business questions, two ways to the data:**

| | Agent on raw tables | Agent on the semantic layer |
|---|---:|---:|
| **Correct answers** | **10/30 (33%)** | **30/30 (100%)** |
| Tool calls per question | 14.3 | 3.2 |
| Seconds per question | 39 | 12 |
| Input tokens (all 30 questions) | 2.19M | 0.28M |

| Data problem the question touches | Raw agent | Semantic agent |
|---|---:|---:|
| E1 duplicate orders | 5/20 | 20/20 |
| E2 refunds in a later month | 4/14 | 14/14 |
| E3 wrong currency | 1/7 | 7/7 |
| E4 timezones | 7/17 | 17/17 |
| E5 ad platform over-attribution | 0/3 | 3/3 |
| E6 current vs historical cost | 1/8 | 8/8 |
| none (control) | 2/3 | 3/3 |

A wrong answer is one more than 0.1% off for amounts, any count that is not exact, or more than
0.1 percentage points off for percentages. Model: Claude Haiku for both agents. Full results in
[reports/eval_results.md](reports/eval_results.md).

**The raw agent's wrong answers look right.** Most are within a few percent of the truth (revenue $423k
instead of $420k, ROAS 4.65 instead of 4.41), because the data is wrong in ways that look plausible. Nobody
would catch them in a meeting. The fix is the data layer.

Also verified:
- **Warehouse vs ground truth:** every monthly metric per channel matches to the cent.
- **Data Trust Audit:** finds all six planted problems with the exact count and USD impact: $864k misstated
  (Meta over-attribution alone $653k) and $2.4M booked in the wrong period.
  See the client-ready report: [reports/data_trust_audit.md](reports/data_trust_audit.md).

## Architecture

```mermaid
flowchart LR
    subgraph Sources["8 source systems"]
        direction TB
        SH[Shopify] ~~~ ST[Stripe] ~~~ AM[Amazon] ~~~ NS[NetSuite]
        ERP[ERP costs] ~~~ PL[3PL] ~~~ ME[Meta Ads] ~~~ GO[Google Ads]
    end
    Sources -->|load_bigquery.py| RAW[(raw)]
    RAW --> STG["staging<br/>dedupe · timezone · currency"]
    STG --> INT["intermediate<br/>margin per order"]
    INT --> MARTS[(marts<br/>true margin CM1-CM3<br/>per order and product)]
    RAW --> AUDIT["Data Trust Audit<br/>6 problems sized in USD"]
    MARTS --> SEM["semantic layer<br/>53 approved metrics"]
    SEM --> MCP["MCP tools<br/>search · query · guarded SQL"]
    MCP --> AGENT(("AI analyst<br/>Claude Desktop · Claude Code"))
    MARTS --> PAGE["report page<br/>answer · cause · action"]
    AUDIT --> PAGE
    GT[(ground truth)] -. verifies .-> MARTS
    GT -. verifies .-> AUDIT
    GT -. scores .-> AGENT
```

Everything runs on BigQuery with dbt Core; the agent uses Claude through MCP; the report page is Streamlit.

## What's inside

| Part | Where | What it does |
|---|---|---|
| Data generator | [`generator/`](generator) | A US home & kitchen brand, Jan 2025 to Nov 2026: 64k webshop orders, 40k Amazon orders, 650 wholesale invoices, six planted data problems and the ground truth |
| Warehouse | [`dbt/models/`](dbt/models) | staging → intermediate → marts (per order, per product line, per day, per customer cohort); each data problem fixed where it belongs |
| Data Trust Audit | [`dbt/models/audit/`](dbt/models/audit), [`scripts/audit_report.py`](scripts/audit_report.py) | detects every problem from raw data alone and writes a report for the client |
| Semantic layer | [`dbt/models/semantic/`](dbt/models/semantic) | 53 metrics (net revenue, CM1-CM3, MER, ROAS vs platform ROAS, CTR, conversion rate, CPA, product margin, product refund rate, AOV, new customers, repeat share, nCAC...) with descriptions and owners |
| AI analyst | [`analyst/`](analyst) | `search_semantic`, `query_metrics` (MetricFlow), guarded read-only SQL, data quality status and a provenance footer on every answer; MCP server |
| Evaluation | [`evals/`](evals) | 30 questions with computed answers; raw-tables agent vs semantic-layer agent |
| Report page | [`app/`](app) | month or week view: a three-sentence summary, headline numbers vs last year, customers and retention, products, wholesale accounts, and every problem with its root cause and one action from a fixed catalog |
| Proof | [`scripts/check_against_truth.py`](scripts/check_against_truth.py), [`tests/`](tests) | warehouse, audit and rules checked against the ground truth |

![Report page: summary and headline numbers](docs/report_overview_page.png)

<details>
<summary>More of the report page: problems and trends, retention and products, wholesale accounts</summary>

![Needs attention and trends](docs/report_attention_trend_page.png)
![Retention and products](docs/report_retention_product_page.png)
![Wholesale accounts](docs/report_account_page.png)

</details>

## The company and its data problems

**Hearth & Hollow** (fictional) sells through its own webshop, Amazon (US, CA, UK) and wholesale accounts in
the US, Canada and the UK, and advertises on Meta and Google. Reporting currency USD, reporting timezone
America/Los_Angeles.

| ID | Problem | What goes wrong if you miss it | Fixed in |
|---|---|---|---|
| E1 | Duplicate webshop orders from webhook retries | Revenue and order counts inflated | `stg_shopify__orders` |
| E2 | Refunds booked weeks after the order | Monthly net revenue shifts between months | `int_webshop_orders`, `int_amazon_orders` |
| E3 | CAD/GBP wholesale invoices labelled USD after an ERP change | Wholesale revenue overstated | `stg_netsuite__invoice_lines` |
| E4 | UTC timestamps vs ad platforms in account timezone | Daily ROAS and spend/revenue joins misaligned | `to_local_date` macro |
| E5 | Meta and Google over-claim attributed revenue | Marketing ROI overstated, budget misallocated | `fct_ad_attribution_daily` |
| E6 | Product master shows only the current unit cost | Historical COGS overstated, margin understated | cost history joins |

Sources mimic Shopify, Stripe, the Amazon settlement report, NetSuite, an ERP product master, 3PL invoices,
Meta Ads and Google Ads exports. Table-level detail: [docs/data_model.md](docs/data_model.md).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python generator/generate.py                                   # data/raw + data/ground_truth (~40 s)
python -m pytest tests/                                        # generator, guardrails, rules

gcloud auth application-default login
python scripts/load_bigquery.py --project YOUR_PROJECT_ID      # raw.* tables, all STRING
cp dbt/profiles.yml.example dbt/profiles.yml                   # set your project ID
cd dbt && dbt build --profiles-dir . && cd ..                  # staging -> marts, audit, semantic layer
python scripts/check_against_truth.py --project YOUR_PROJECT_ID
python scripts/audit_report.py --project YOUR_PROJECT_ID       # reports/data_trust_audit.md

cd dbt && DBT_PROFILES_DIR=. mf query --metrics net_revenue,cm3 --group-by channel_day__channel && cd ..

python evals/build_eval_set.py                                 # 30 questions + correct answers
export ANTHROPIC_API_KEY=...
python evals/run_evals.py --set all                            # reports/eval_results.md

streamlit run app/report_page.py                               # report page
```

The dataset is deterministic (seed in `generator/config.yaml`). Ground truth is used only for checking: it is
never loaded where the agent can see it.

### Ask it in Claude (MCP)

The analyst is an MCP server ([`analyst/mcp_server.py`](analyst/mcp_server.py)), so any MCP client can use it:
Claude Desktop, Claude Code or Cursor. It exposes four tools: `search_semantic`, `query_metrics`, `mart_sql`
(read-only, logged, 2 GB scan cap) and `data_trust_report`. The client never gets raw tables or write access.

**Claude Desktop:** Settings → Developer → Edit Config, then add (use your own absolute paths):

```json
{
  "mcpServers": {
    "commerce-ai-analyst": {
      "command": "/ABSOLUTE/PATH/commerce-ai-analyst/.venv/bin/python",
      "args": ["/ABSOLUTE/PATH/commerce-ai-analyst/analyst/mcp_server.py"],
      "env": { "COMMERCE_PROJECT": "YOUR_PROJECT_ID", "COMMERCE_LOCATION": "EU" }
    }
  }
}
```

**Claude Code:**

```bash
claude mcp add commerce-ai-analyst \
  -e COMMERCE_PROJECT=YOUR_PROJECT_ID -e COMMERCE_LOCATION=EU \
  -- "$PWD/.venv/bin/python" "$PWD/analyst/mcp_server.py"
```

Then ask in plain language, for example:

- *Why did wholesale margin drop in September 2026?*
- *Meta says our September 2026 ROAS was 6.8. What is the real number per campaign?*
- *Can I trust the wholesale revenue numbers? What is wrong in the sources?*

Claude picks the approved metric, queries it, and says which definition it used. Every answer with numbers
ends with a provenance footer built by the server, not by the model:

```
Source: marts.fct_channel_margin_daily · Data through: 2026-11-30 · Checks: 45/45 passed, last run 2 h ago
```

The tables come from the SQL that actually ran (compiled by MetricFlow, or the guarded SQL), *Data through*
is the latest event date in those tables, and *Checks* are the dbt tests and source freshness from the last
run. Data that end before the period the question asks about, a failed test or a late source turn the
footer into a ⚠ warning with the reason (November figures are complete when the data run through 30 Nov). The SQL
itself comes back with every result, so Claude can show it on request. Every SQL query also lands in
`logs/analyst_queries.jsonl`.

![Claude answering through the MCP server](docs/claude_mcp.png)

### Metric definitions

```
net_revenue = gross_revenue - discounts - refunds          (refunds attributed to the order date)
cm1 = net_revenue - cogs                                    (cost valid on the order date)
cm2 = cm1 + shipping_income - shipping_cost - payment_fees - marketplace_fees
cm3 = cm2 - ad_spend
```

### Report page rules

| Problem | Root cause the page shows | Action |
|---|---|---|
| Campaign ROAS below break-even (1 / webshop CM2 margin), i.e. it loses money after margin | the loss in USD, and the platform's ROAS that hides it | cut or pause budget |
| Platform claims > 120% of warehouse revenue | reported vs actual ROAS | decide on warehouse ROAS |
| Channel CM2 margin > 1.5 pp below its 6-month average, or > 2 pp below the same month last year (slow erosion) | the cost share that grew most: discounts, COGS, shipping, payment or marketplace fees. A COGS-driven drop is split into product mix and unit cost per SKU | the matching action: reprice low-margin products (mix) or renegotiate supplier costs (unit cost) |
| Bestseller (top 20 by net sales) whose margin after refunds is below 80% of the range's | its margin vs the range and the margin gap in USD | reprice or set a minimum margin |
| Product refund rate > 2x the range's (settled 6-month window, at least $300 refunded) | refunds above the range rate | check reviews, listing and packaging |
| Wholesale account above 25% of wholesale revenue, or the top 3 above 50% (last 12 months) | the account's share and revenue | reduce dependence on the largest accounts |
| Wholesale account with 45+ days and more than 3x its usual gap since the last invoice | days since, usual gap, monthly revenue at risk | call the account |
| Wholesale account CM2 margin > 5 pp below the average (at least 2% of revenue) | margin gap in USD | review prices, discounts and freight terms |

The summary at the top of the page is three sentences built from the same numbers and rules (how we did vs a
year ago, which channel and customer group drove it, the biggest open issue), not written by AI, so it is tested.

## Design principles

- **The model orchestrates and explains; tested code computes the numbers.**
- **Agents start from approved metric definitions**, not from raw tables.
- **Deterministic checks decide; AI only advises.** Actions come from a fixed catalog, not free text.
- **Every answer is measurable** against a known correct value.

## What I would do next

- Run the evaluation in CI (GitHub Actions with identity federation) on every change to a model or metric,
  and block merges that lower accuracy.
- A certification step for report pages: only approved metrics, SQL that passes a dry run, values within
  tolerance of a reference.
- A question panel next to the report page, so readers can ask follow-ups through the same semantic layer.
- The same pipeline on Snowflake and on a second business model (B2B SaaS) to show the method transfers.
- A pilot on a real brand's data.

## About

Built by **Jan Nekola**, data and BI consultant (13+ years; Groupon, Amazon, Gen Digital, Medtronic).
I help e-commerce brands make their data trustworthy and ready for AI: a Data Trust Audit of the numbers
you report today, a semantic layer with approved metric definitions, and an AI analyst on top whose answers
you can check.

[LinkedIn](https://www.linkedin.com/in/jan-nekola-02b96468) · [GitHub](https://github.com/nekolajan)
