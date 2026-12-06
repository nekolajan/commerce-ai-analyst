# Data Trust Audit: Hearth & Hollow

Period 2025-01-01 to 2026-11-30 · 104,915 orders · net revenue $7,750,923 · generated 2026-12-06

## Summary

**7 data problems found** (1 high, 6 medium, 0 low severity).

- **$864,768 misstated:** totals that are wrong if the problems are ignored (inflated revenue, over-claimed ad revenue, overstated cost).
- **$2,425,069 in the wrong period:** totals are right, but revenue lands on the wrong day or month, which distorts monthly results and daily ROAS.

Each one changes a number that management uses to decide: revenue, margin or marketing budget.

| ID | Problem | Type | Records affected | Impact (USD) | % of net revenue | Severity |
|---|---|---|---:|---:|---:|---|
| E1 | Duplicate webshop orders | misstatement | 320 (0.5%) | 24,602 | 0.32% | medium |
| E2 | Refunds booked in a later month | timing | 2,529 (70.0%) | 166,014 | 2.14% | medium |
| E3 | Wholesale invoices in the wrong currency | misstatement | 50 (7.7%) | 22,594 | 0.29% | medium |
| E4 | UTC timestamps vs reporting timezone | timing | 30,732 (48.1%) | 2,259,054 | 29.15% | medium |
| E5 | Ad platform over-attribution: Google | misstatement | 2,463 | 58,733 | 0.76% | medium |
| E5 | Ad platform over-attribution: Meta | misstatement | 2,394 | 652,584 | 8.42% | high |
| E6 | Current cost used for historical sales | misstatement | 48,465 (33.2%) | 106,255 | 1.37% | medium |

## Findings

### E1: Duplicate webshop orders

Webhook retries deliver the same order twice (same id, later _ingested_at) and duplicate its line items. Without deduplication, revenue and order counts are inflated.

**Fix:** Deduplicate on order id (keep the latest ingested copy) before any revenue metric.

### E2: Refunds booked in a later month

Refunds arrive days or weeks after the order. Booking them by refund date instead of order date moves monthly net revenue by up to $11,063.

**Fix:** Attribute refunds to the original order date for margin reporting; keep refund date for cash views.

### E3: Wholesale invoices in the wrong currency

CAD and GBP invoices are exported with currency USD while amounts stay in the local currency. Taken at face value, CAD invoices overstate wholesale revenue by $30,042 and GBP invoices understate it by $7,448 (a pound is worth more than a dollar); impact_usd is the net overstatement.

**Fix:** Use the account contract currency for conversion and fix the ERP export mapping.

### E4: UTC timestamps vs reporting timezone

Shop, payment and Amazon timestamps are UTC; ad platforms report in America/Los_Angeles. Bucketing orders by UTC date puts this revenue on the wrong day and misaligns daily ROAS.

**Fix:** Convert every timestamp to the reporting timezone before aggregating by day.

### E5: Ad platform over-attribution: Google

Google claims 1.05x the revenue of the orders it drove (platform ROAS 4.05 vs actual 3.85).

**Fix:** Judge campaigns on warehouse revenue (UTM-matched orders), not on platform-reported conversions.

### E5: Ad platform over-attribution: Meta

Meta claims 1.40x the revenue of the orders it drove (platform ROAS 6.43 vs actual 4.59).

**Fix:** Judge campaigns on warehouse revenue (UTM-matched orders), not on platform-reported conversions.

### E6: Current cost used for historical sales

The product master only holds today's unit cost. Most products had a supplier price increase, so using it for past sales overstates COGS and understates margin.

**Fix:** Join sales to the cost valid on the sale date (product cost history).

## Method

The audit runs as dbt models directly on the raw source exports (webshop, payments, Amazon, ERP, 3PL, ad platforms), so it can be re-run on every load. Impacts are in USD at the daily rate of the transaction date; dates are in the company reporting timezone.
