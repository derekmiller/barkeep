# Analytics contract

`analytics.*` is the public interface for every BI tool. `core.*` is private.
BI tools connect as `metabase_reader`, a login that is a member of the
`analytics_reader` role: it reads the views and cannot read the base tables.
`analytics_reader` itself is `NOLOGIN` and is never the account a tool uses —
using it via `SET ROLE` as the owner would keep the owner's privileges and make
the boundary a convention rather than a restriction.

There are two independent report families, each keyed by
`(venue, business_date)`:

- **daily detailed sales** (`*-DetailedSales-*.csv`) — transaction lines,
  `core.sale_line`.
- **payments detail** (`*-Payments(Detail)-*.csv`) — tender lines,
  `core.payment_line`.

A venue can have both a sales report and a payments report for the same day.
Nothing joins them automatically; the two families are reported separately.

## Assumptions (documented, not modeled)

- **Currency is USD.** Amounts are stored as `numeric(14,2)` with no currency
  column. All figures in one database belong to one bar.
- **Timestamps are naive venue-local wall-clock times.** `paid_at`, `sent_at`,
  and a payment line's `bill_date` are `timestamp without time zone`. A line
  timestamped after midnight on the calendar day following the report's
  business date still belongs to that business date.

## Known data changes

- **Week of 2026-11-15: four modifier items first appear.** `Tall`,
  `Cranberry Juice`, `Sour Mix`, and `Death Wish Coffee` have their first
  non-void modifier lines on 2026-11-20/21 (Sunday-start week of 2026-11-15).
  The loaded history starts in 2024 and none of these items has earlier product
  or modifier lines, so these are new lines rather than a late flagging of
  existing sales. The cause (menu change, POS configuration, or something else)
  is not known from the data. Comparisons spanning this week should account for
  the step in modifier units.

## Row grain and exclusions

The fact table is `core.sale_line`: one row per exported transaction line.
`analytics.v_sale_line` exposes every line, including fee lines
(`sales_category = 'Fees'`) and voided lines (`is_voided`). Those two kinds are
**retained there and nowhere else**.

Every other sales view (`v_daily_*`, `v_hourly_sales`, `v_order`, `v_weekly_*`,
`v_monthly_*`, `v_item_catalog`, `v_item_name_history`) excludes both fee and
voided lines. Aggregate money columns are `pre_tax_amount` and `total_amount`;
`base_price` is list-price metadata, not revenue, and is never summed into a
sales figure.

Modifier lines (`is_modifier = true`) are additive priced add-ons. They are not
duplicates of a parent line and are not rolled up into one, and their revenue is
included in every category, server, order, and total view. The item-grain views
(`v_daily_item`, `v_weekly_item`, `v_monthly_item`) keep totals inclusive and
split them into `product_*` and `modifier_*` columns. Per-item rankings should
use the product-only views (`v_daily_product_item`, `v_weekly_product_item`,
`v_monthly_product_item`) and the product-only week grid
(`v_product_item_week_grid`), which exclude modifier lines by construction rather
than by item name. On `v_item_week_grid`, `quantity` includes modifiers; use
`product_quantity` or the product grid for product averages.

## Payments row grain

The payments fact table is `core.payment_line`: one row per tender line,
including both halves of a split/partial payment. `analytics.v_payment_line`
exposes every line. Card/cash classification is **derived from the transaction
reference, not the display name**:

- `tender_kind = 'cash'` when `payment_method` is `Cash` (case-insensitive);
- `tender_kind = 'card'` when a transaction reference is present (anything other
  than `""` or the export's `-` placeholder);
- otherwise `tender_kind = 'other'`.

This is what makes a row exported as `Unknown Payment Type` count as a card when
it carries an authorisation reference. `is_card` is `tender_kind = 'card'`.

`payment_count` counts tender lines; `distinct_bills` counts distinct bills, so a
bill paid with two partial lines is one bill but two tender lines. Refunds are
not netted into any total.

## Views

| View | Grain | Notes |
|---|---|---|
| `v_sale_line` | one exported line | the only sales view with fees and voids |
| `v_daily_total` | venue + business date | includes days with a report but no sales |
| `v_daily_item` | venue + date + item_id + sales_category | `item_name`/`item_key` are display values; totals include modifiers with `product_*`/`modifier_*` split |
| `v_daily_product_item` | same as `v_daily_item` | excludes modifier lines; use for item rankings |
| `v_daily_category` | venue + date + sales_category | |
| `v_daily_server` | venue + date + server | includes `orders` |
| `v_hourly_sales` | venue + date + service_hour | hours 24–47 are after midnight |
| `v_order` | venue + date + order_id | `bill_number` exposed, not assumed unique |
| `v_weekly_totals` | venue + Sunday week_start | `is_complete_week` = 7 loaded days |
| `v_weekly_item` | venue + week + item_id + sales_category | `days_present`; totals include modifiers with `product_*`/`modifier_*` split |
| `v_weekly_product_item` | same as `v_weekly_item` | excludes modifier lines; use for item rankings |
| `v_item_week_grid` | venue + item_id + week_start | every catalog item × every complete week, zero-filled; `in_sold_window` marks real sale history; totals include modifiers (`product_*` split); category collapsed |
| `v_product_item_week_grid` | venue + item_id + week_start | product-only companion grid: product items × complete weeks, zero-filled, `in_sold_window`; excludes modifiers |
| `v_monthly_totals` | venue + calendar month_start | `is_complete_month` = every day loaded |
| `v_monthly_item` | venue + month + item_id + sales_category | `days_present`; totals include modifiers with `product_*`/`modifier_*` split |
| `v_monthly_product_item` | same as `v_monthly_item` | excludes modifier lines; use for item rankings |
| `v_item_catalog` | venue + item_id | latest display name |
| `v_item_name_history` | venue + item_id + item_name | first/last seen, for rename audits |
| `v_payment_line` | one tender line | `tender_kind` and `is_card` derived |
| `v_daily_payment` | venue + business date | counts and money split into card/cash/other |
| `v_daily_payment_method` | venue + date + payment_method + tender_kind | per-brand counts and money; carries `tender_kind` and `is_card` |

### Completeness flags

`v_weekly_totals.is_complete_week` and `v_monthly_totals.is_complete_month` are
computed from how many business dates have a loaded report, not from the wall
clock. A week or month with a missing report is flagged incomplete rather than
silently under-reported, and the result is deterministic for a given database.
Completeness is based on daily sales reports only; a payments-only day does
not make a sales week complete, and a missing payments report does not make it
incomplete.

### Complete-week grids

`v_item_week_grid` and `v_product_item_week_grid` are rectangular: every item
is crossed with every complete week for its venue, with missing sales coalesced
to zero. That makes fixed-window averages (`AVG` over N complete weeks) correct
even when an item's first or last sale falls inside the window. Weeks before
first sale or after last sale are synthetic zeros; `in_sold_window` is true only
from `first_sold_week` to `last_sold_week` inclusive, so filter on it when you
want actual sale history rather than a fixed-window average. `v_item_week_grid`
includes modifier lines in `quantity` and total amounts (`product_*` and
`modifier_*` split them); `v_product_item_week_grid` excludes modifier lines
from both its item universe and its measures. Category detail is collapsed in
both grids; use `v_weekly_item` / `v_weekly_product_item` for category splits.

### Service hour

`v_hourly_sales.service_hour` is the `paid_at` hour on the business date, or the
hour plus 24 when the line was paid on the following calendar day. A 01:15 paid
time becomes hour 25, so a night's trading sorts continuously.

## Item identity

`item_id` is the POS's stable `Menu Item ID`. Group by it. `item_name` is a
display string that may change over time; `item_key` is a normalised comparison
key (NFC, curly apostrophes folded to ASCII, whitespace collapsed) and never
strips accents. Renames are resolved by humans using `v_item_name_history`;
nothing fuzzy-matches names.
