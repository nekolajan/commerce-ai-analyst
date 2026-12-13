# Demo video script (about 3.5 minutes)

Record the screen with your voice (QuickTime: File → New Screen Recording, or Loom). One take per scene is
fine; cut them together afterwards. Speak to a founder or head of e-commerce, not to engineers.

Before recording: run `streamlit run app/report_page.py` and select 2026-09; open Claude Desktop with the
`commerce-ai-analyst` MCP server connected (README, "Ask it in Claude"), the README, the eval report and a terminal in the project folder with the virtual environment active; close everything else.

---

## 1. The problem (0:00–0:25) · README, top

> "Every e-commerce brand I talk to wants an AI analyst. The problem is that the AI answers from the same
> data the dashboards use, and that data is quietly wrong. Orders arrive twice, refunds land in the wrong
> month, Meta claims forty percent more revenue than it drove. The AI answers fluently, and incorrectly.
> I built a full example to show how big that problem is and how to fix it."

## 2. The data (0:25–0:50) · README, "The company and its data problems"

> "This is a realistic US brand: own webshop, Amazon in three countries, wholesale, Meta and Google ads.
> Eight source systems. I planted six problems that I've seen in real companies: duplicates, refund timing,
> currencies, timezones, ad attribution and product costs. Because I generated the data, I know the
> correct answer to every question."

## 3. The result (0:50–1:30) · README, "Results"

> "Then I asked an AI agent thirty business questions, twice, with the same model. First with access to the
> raw tables, the way most 'chat with your data' tools work: it got ten right. Then through a semantic
> layer, approved definitions of revenue, margin and ROAS: thirty out of thirty, four times fewer steps and
> three times faster. The wrong answers weren't absurd: a few percent off, the kind nobody catches in a
> meeting. The fix is a better data layer."

Point at the row "E5 ad platform over-attribution: 0/3 vs 3/3".

## 4. The audit (1:30–2:00) · reports/data_trust_audit.md

> "Before any of that, the Data Trust Audit runs on the raw data. It found all six problems and put a dollar
> value on each: eight hundred sixty-four thousand dollars misstated, most of it Meta claiming sales it
> didn't drive. This is the report a client gets in week one."

## 5. Ask Claude (2:00–2:40) · Claude Desktop, new chat

Type: *"Meta says our September 2026 ROAS was 6.8. What is the real number per campaign?"* Let the tool
calls show (search_semantic → query_metrics), then the answer.

> "This is the same analyst inside Claude, through MCP. I ask in plain English. Claude doesn't write SQL
> against raw tables: it finds the approved ROAS definition, queries it, and tells me which one it used.
> Meta claims forty percent more revenue than the orders show, so the real ROAS is about four point nine,
> not six point eight. It can't see raw data and can't change anything, and every query is logged."

Follow up: *"Why did wholesale margin drop in September 2026?"* → it should find higher product costs.
Optional: *"Can I trust the wholesale revenue numbers?"* → data_trust_report, the currency issue.

## 6. The report page (2:40–3:15) · Streamlit, September 2026

> "And this is what management sees. The numbers come from the verified warehouse. Below them, every problem
> with its root cause and one action. Meta reports a ROAS of six point eight, the orders show four point
> nine, so budget decisions should use the real number. And the YouTube campaign brings back about one point
> seven dollars per ad dollar, below the break-even of about two point three, so it loses money after margin. Wholesale margin fell three points, and the page
> shows why: not because suppliers got more expensive, but because the mix moved to storage and cleaning
> products that earn very little. So the action is to reprice those products, not to renegotiate costs."

Scroll to the campaign table: CTR, conversion rate and CPA, then platform ROAS vs actual ROAS side by side.

## 7. Close (3:15–3:35) · README, "Architecture"

> "Raw data to a verified warehouse, an audit, a semantic layer and an AI analyst in Claude that
> you can measure. Built on
> BigQuery, dbt and Claude. If your team wants AI on top of its data and needs to trust the answers, this
> is what I do. Link in the description."

---

**Tips:** keep the browser zoom at 125% so text is readable on a phone; hide bookmarks and notifications;
put the GitHub link and your contact in the video description.
