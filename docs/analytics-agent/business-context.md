# Business context

This file holds deployment-specific facts for the barkeep analytics agent.
Facts under "Contract defaults" come from `docs/analytics-contract.md`.
Facts marked `TODO` should be filled in for the environment the agent serves.

## Scope and sources

- Barkeep ingests daily TouchBistro exports into Postgres and exposes the
  public reporting interface in the `analytics` schema.
- There are two independent report families, each keyed by
  `(venue, business_date)`:
  - **daily detailed sales** — `core.sale_line`, surfaced through the sales views;
  - **payments detail** — `core.payment_line`, surfaced through the payment views.
- A venue can have both report families for the same day. The two families are
  reported separately and have no automatic join key in the analytics views.
- Currency is USD. Money is `numeric(14,2)` with no currency column; all figures
  in one database belong to one bar.
- Timestamps (`paid_at`, `sent_at`, `bill_date`) are naive venue-local
  wall-clock times with no timezone column.

## Venues

- **Default venue:** `Bay_Horse_Tavern` (Bay Horse Tavern). Always assume this
  venue unless the user explicitly names another venue. Do not ask which venue
  to use.
- `venue` values in the analytics views are canonical names after any loader
  alias mapping (`BARKEEP_VENUE_ALIASES`), so analytics should already collapse
  aliases. Check the live values if needed rather than assuming:

  ```sql
  SELECT DISTINCT venue FROM analytics.v_daily_total ORDER BY 1;
  SELECT DISTINCT venue FROM analytics.v_daily_payment ORDER BY 1;
  ```

- If the user explicitly names another venue, use that value. If it does not match a loaded venue, check the distinct venues and report the mismatch rather than silently falling back to the default.
- The default stored value is `Bay_Horse_Tavern` with underscores, not `Bay Horse Tavern` with spaces. Using spaces in a `WHERE venue = ...` filter will match nothing.

## Reporting calendar and freshness

- Business date comes from the report filename; there is no date column in the
  raw exports.
- Weeks are Sunday–Saturday. `week_start` is the Sunday and `week_end` is
  `week_start + 6`.
- Months are calendar months. `month_start` is the first day and `month_end` is
  the last day of the month.
- `v_weekly_totals.is_complete_week` and `v_monthly_totals.is_complete_month`
  are based on loaded **sales** reports, never on the wall clock. A week or
  month with a missing report is flagged incomplete. Completeness ignores
  payment reports: a payments-only day does not make a sales week complete, and
  a missing payments report does not make it incomplete.
- Check the latest loaded business date for each family before relative-date
  questions:

  ```sql
  SELECT 'sales' AS family, venue, min(business_date) AS first_date,
         max(business_date) AS latest_date, count(*) AS days
  FROM analytics.v_daily_total
  GROUP BY venue
  UNION ALL
  SELECT 'payments', venue, min(business_date), max(business_date), count(*)
  FROM analytics.v_daily_payment
  GROUP BY venue
  ORDER BY family, venue;
  ```

- Resolve "yesterday", "last week", "last month", and "recent" against the
  latest loaded business date unless the user explicitly names dates or asks
  about wall-clock today. State the exact window used.
- TODO: expected ingest cadence and the time of day reports usually appear.

## Sales metric conventions

- `pre_tax_amount` and `total_amount` are the reliable sales figures. They are
  not interchangeable if the user has a specific definition in mind: state which
  one you used. Never sum `base_price` as revenue; it is list-price metadata and
  can exceed the charged amount.
- Fees (`sales_category = 'Fees'`) and voided rows (`is_voided = true`) are
  excluded from every sales aggregate view. Only `v_sale_line` retains them;
  use it when the question is explicitly about fees or voids, and say that the
  figure comes from line-level data.
- Modifier lines are additive priced add-ons, not duplicates of their parent.
  They are included in aggregate totals and in the item-grain totals. Use the
  product-only views (`v_daily_product_item`, `v_weekly_product_item`,
  `v_monthly_product_item`, `v_product_item_week_grid`) for per-item rankings
  and product comparisons. On `v_item_week_grid`, use `product_*` columns when
  you need product-only averages.
- Quantity is exported line quantity, gross of refunds and void marks. Do not
  silently net voids into a sales total.
- `orders` in the daily/weekly/monthly/server views is the distinct order count
  excluding fees and voided lines. `line_items` is the count of non-fee,
  non-voided sale lines. `v_order` exposes one row per order with
  `order_id`, `bill_number`, `order_type`, `server`, and line aggregates;
  `bill_number` is not assumed unique.
- TODO: whether this team's everyday word "sales" means `pre_tax_amount` by
  default; if so, state that convention here and still label the column.

## Payments conventions

- Payment grain is one tender line, including each half of a split or partial
  payment. `v_daily_payment.payment_count` counts tender lines;
  `distinct_bills` counts bills.
- Card/cash classification is derived in `v_payment_line`, not stored:
  - `cash` when `lower(payment_method) = 'cash'`;
  - `card` when `transaction_number NOT IN ('', '-')`;
  - otherwise `other`.
- A line whose display name is odd (`Unknown Payment Type`) is still a card if
  it carries a transaction reference. Always use `tender_kind` or `is_card`, not
  the `payment_method` name, to classify.
- `payment_method` is stored verbatim for per-brand breakdowns; it is not a
  closed set.
- Refunds are not netted into any payment total.
- Payments and sales are separate reports. Do not assume the payment total for a
  day reconciles to the sales total for the same day without checking report
  completeness and coverage.

## Item identity and names

- `item_id` is the stable POS `Menu Item ID`. Group by it; never group by
  `item_name` when history spans a rename.
- `item_name` is verbatim display text and can change over time.
  `v_item_catalog` carries the latest display name per `(venue, item_id)`;
  `v_item_name_history` has first/last seen dates for human rename audits.
- `item_key` is a normalized comparison key (Unicode NFC, curly apostrophes
  folded to ASCII, whitespace collapsed); it preserves accents and is not a
  fuzzy-match key. Nothing auto-merges names.
- `menu_group` / `menu_group_raw` reflect how staff rang an item and are not a
  category hierarchy. Do not build rollups on `menu_group`; use `sales_category`.
- `sales_category` is usually `Alcohol`, `NA Drinks`, `Food`, or `Fees`, but it
  is not a closed set. Treat unknown categories as data, not an error.

## Known caveats

- Grid views (`v_item_week_grid`, `v_product_item_week_grid`) contain every
  catalog item crossed with every complete week, zero-filled. Filter
  `in_sold_window` for actual sale history; leave it unfiltered when computing a
  fixed-window average that should include zero weeks outside an item's sold
  window. Category detail is collapsed in grids; use the weekly/monthly item
  views for category splits.
- `actual_cost`, `total_tax`, and `text_modifier_amount` are present and parsed,
  but were `0.00` in observed exports. Do not assume they are always zero; check
  before relying on them.
- `v_sale_line` exposes both `menu_group_raw` (may contain embedded newlines)
  and whitespace-collapsed `menu_group`.
- The views do not expose `ingested_at`; report freshness only from the latest
  loaded `business_date` (and completeness flags), not from ingestion wall time.
