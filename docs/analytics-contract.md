# Analytics contract

`analytics.*` is the public interface for every BI tool. `core.*` is private.
BI tools connect as `metabase_reader`, a login that is a member of the
`analytics_reader` role: it reads the views and cannot read the base tables.
`analytics_reader` itself is `NOLOGIN` and is never the account a tool uses —
using it via `SET ROLE` as the owner would keep the owner's privileges and make
the boundary a convention rather than a restriction.

## Assumptions (documented, not modeled)

- **Currency is USD.** Amounts are stored as `numeric(14,2)` with no currency
  column. All figures in one database belong to one bar.
- **Timestamps are naive venue-local wall-clock times.** `paid_at` and
  `sent_at` are `timestamp without time zone`. A line paid after midnight on the
  calendar day following the report's business date still belongs to that
  business date.

## Row grain and exclusions

The fact table is `core.sale_line`: one row per exported transaction line.
`analytics.v_sale_line` exposes every line, including fee lines
(`sales_category = 'Fees'`) and voided lines (`is_voided`). Those two kinds are
**retained there and nowhere else**.

Every other view (`v_daily_*`, `v_hourly_sales`, `v_order`, `v_weekly_*`,
`v_monthly_*`, `v_item_catalog`, `v_item_name_history`) excludes both fee and
voided lines. Aggregate money columns are `pre_tax_amount` and `total_amount`;
`base_price` is list-price metadata, not revenue, and is never summed into a
sales figure.

Modifier lines (`is_modifier = true`) are additive priced add-ons. They are not
duplicates of a parent line and are not rolled up into one.

## Views

| View | Grain | Notes |
|---|---|---|
| `v_sale_line` | one exported line | the only view with fees and voids |
| `v_daily_total` | venue + business date | includes days with a report but no sales |
| `v_daily_item` | venue + date + item_id + sales_category | `item_name`/`item_key` are display values |
| `v_daily_category` | venue + date + sales_category | |
| `v_daily_server` | venue + date + server | includes `orders` |
| `v_hourly_sales` | venue + date + service_hour | hours 24–47 are after midnight |
| `v_order` | venue + date + order_id | `bill_number` exposed, not assumed unique |
| `v_weekly_totals` | venue + Sunday week_start | `is_complete_week` = 7 loaded days |
| `v_weekly_item` | venue + week + item_id + sales_category | `days_present` |
| `v_monthly_totals` | venue + calendar month_start | `is_complete_month` = every day loaded |
| `v_monthly_item` | venue + month + item_id + sales_category | `days_present` |
| `v_item_catalog` | venue + item_id | latest display name |
| `v_item_name_history` | venue + item_id + item_name | first/last seen, for rename audits |

### Completeness flags

`v_weekly_totals.is_complete_week` and `v_monthly_totals.is_complete_month` are
computed from how many business dates have a loaded report, not from the wall
clock. A week or month with a missing report is flagged incomplete rather than
silently under-reported, and the result is deterministic for a given database.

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
