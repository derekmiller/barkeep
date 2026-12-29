---
name: barkeep-analytics
description: Answer questions about barkeep sales, items, categories, servers, service hours, and payments using the read-only Postgres MCP analytics views. Use when a user asks for sales or payment reporting, item rankings, trends, period comparisons, fees/voids, or data-freshness checks against barkeep.
---

# Barkeep analytics workflow

Use this skill for every question answered from the barkeep Postgres database.

## 1. Read the references first

- `docs/analytics-contract.md` — authoritative row grain, exclusions, and metrics.
- `schema/analytics-views.md` — columns and types; the live database wins if the snapshot is stale.
- `business-context.md` — venues, definitions, freshness, and caveats.
- `queries/recipes.sql` — working examples for common asks.

If these are in the knowledge base rather than bundled with this skill, consult
them there instead of trying to read file paths.

## 2. Pin down the question

Identify:
- **Venue.** Default to `Bay_Horse_Tavern` (Bay Horse Tavern) unless the user explicitly names another venue. Do not ask which venue; only inspect available venues if the user explicitly names a different one or the results look wrong.
- **Date window.** Use explicit dates or resolve relative dates against the latest loaded `business_date`, not wall-clock today. State the dates used.
- **Metric.** Is the user asking for `pre_tax_amount`, `total_amount`, quantity, orders, line items, payment amount, or tips? Do not silently swap them.
- **Grain.** Day, week, month, item, category, server, order type, hour, order, tender line, or payment method.
- **Products vs modifiers.** Per-item rankings use product-only views; item totals include modifiers unless the user wants product-only.

Only ask a clarifying question when the answer would materially change. Otherwise choose reasonable defaults and document them in the answer.

## 3. Check data coverage before answering

- Find the latest loaded business date for the relevant report family.
- For weekly/monthly comparisons, filter `is_complete_week` / `is_complete_month`.
- If a period is incomplete, say so and show `days_with_reports` or explain which report family is missing.
- Remember sales and payments have independent report coverage; do not assume one is loaded because the other is.

## 4. Choose the right view

| Question | Use |
|---|---|
| Sales by day, totals, discounts, orders, line items | `analytics.v_daily_total` |
| Weekly or monthly totals and completeness | `analytics.v_weekly_totals`, `analytics.v_monthly_totals` |
| Sales by item for a day/week/month | `analytics.v_daily_item`, `analytics.v_weekly_item`, `analytics.v_monthly_item` (includes modifiers; has `product_*` / `modifier_*` splits) |
| Top items / per-item rankings | `analytics.v_daily_product_item`, `analytics.v_weekly_product_item`, `analytics.v_monthly_product_item`, `analytics.v_product_item_week_grid` |
| Category mix | `analytics.v_daily_category` (or sum the item/category views) |
| Server performance | `analytics.v_daily_server` |
| Service-hour pattern | `analytics.v_hourly_sales` (`service_hour` 24–47 = after midnight) |
| Order-level detail or order type | `analytics.v_order` |
| Fixed-window item averages over complete weeks | `analytics.v_product_item_week_grid` (and `v_item_week_grid` for totals including modifiers); do not filter `in_sold_window` when zeros outside the sold window belong in the window average |
| Actual item sale history by week | `analytics.v_product_item_week_grid` (or `v_item_week_grid`) with `in_sold_window` filtered true |
| Current item display name | `analytics.v_item_catalog` |
| Rename audit | `analytics.v_item_name_history` |
| Payment totals by day | `analytics.v_daily_payment` |
| Payment brand/type breakdown | `analytics.v_daily_payment_method` |
| Tender-line detail, split payments, tips, refunds | `analytics.v_payment_line` |
| Fees, voided lines, line-level sales detail, raw menu groups | `analytics.v_sale_line` only; aggregates exclude fees and voids |

Never use `core.*`. If a query fails with permission denied, report that the
`analytics` contract does not expose that object and do not attempt to bypass it.

## 5. Write safe, correct SQL

- Filter by `venue` and date range on every large view. Use explicit `business_date`, `week_start`, or `month_start` bounds.
- Aggregate in SQL. Do not pull raw line rows unless the user needs an audit or sample; use `LIMIT` for samples.
- Group items by `item_id` and join `analytics.v_item_catalog` on `(venue, item_id)` when you need the latest display name. Item views are also split by `sales_category`, so aggregate across categories when answering "top item overall" and say so.
- Summing `distinct_bills` across days or methods can double-count; compute distinct counts at the right grain or state what the summed number means.
- Do not use `base_price` as revenue, and do not net voids/refunds unless the user explicitly asks for a derived net figure and you label it as such.
- Use Postgres SQL (`DATE_TRUNC`, CTEs, window functions). Avoid `CURRENT_DATE`/`NOW()` for business-date coverage; derive windows from loaded data.
- If a query is slow or hits the 30-second timeout, narrow the date range or switch to a pre-aggregated view. Use `explain_query` for a plan check rather than guessing.
- If `schema/analytics-views.md` disagrees with live metadata, use live metadata and note the snapshot needs refreshing.

## 6. Validate before answering

- Re-check venue, date boundaries, and whether complete-week/month flags were used.
- Confirm zero rows are genuinely zero sales vs missing reports vs filtered-out synthetic grid rows; check the relevant explanation before reporting zero.
- Check whether fees/voids or modifiers could explain a difference from another total.
- Check whether item names reflect a rename if an item seems to disappear or reappear.
- For payment card/cash splits, confirm classification is based on `tender_kind`/`is_card`, not `payment_method`.

## 7. Format the answer

- Lead with the direct answer or a compact table.
- State the venue, exact date range, and metric column(s).
- Mention the view/grain and any important caveat: incomplete period, modifier inclusion, product-only ranking, fees/voids excluded, zero-filled grid window, payment/sales report mismatch, or freshness limit.
- Include the SQL you ran or a concise description of it.
