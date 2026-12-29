# Analytics view schema snapshot

Column names and PostgreSQL types for every view in the `analytics` schema.

Generated from the barkeep migrations through `011_agent_reader.sql` on PostgreSQL 16.

`docs/analytics-contract.md` is the authoritative source for view grain, exclusions, and metric semantics.

The live database is authoritative for columns: after a migration, refresh this file by running the query in [Regenerating this file](#regenerating-this-file).

## Views

| View | Columns |
|---|---|
| [`v_daily_category`](#v_daily_category) | 9 |
| [`v_daily_item`](#v_daily_item) | 18 |
| [`v_daily_payment`](#v_daily_payment) | 17 |
| [`v_daily_payment_method`](#v_daily_payment_method) | 14 |
| [`v_daily_product_item`](#v_daily_product_item) | 12 |
| [`v_daily_server`](#v_daily_server) | 10 |
| [`v_daily_total`](#v_daily_total) | 9 |
| [`v_hourly_sales`](#v_hourly_sales) | 10 |
| [`v_item_catalog`](#v_item_catalog) | 5 |
| [`v_item_name_history`](#v_item_name_history) | 6 |
| [`v_item_week_grid`](#v_item_week_grid) | 20 |
| [`v_monthly_item`](#v_monthly_item) | 19 |
| [`v_monthly_product_item`](#v_monthly_product_item) | 13 |
| [`v_monthly_totals`](#v_monthly_totals) | 12 |
| [`v_order`](#v_order) | 14 |
| [`v_payment_line`](#v_payment_line) | 23 |
| [`v_product_item_week_grid`](#v_product_item_week_grid) | 14 |
| [`v_sale_line`](#v_sale_line) | 36 |
| [`v_weekly_item`](#v_weekly_item) | 19 |
| [`v_weekly_product_item`](#v_weekly_product_item) | 13 |
| [`v_weekly_totals`](#v_weekly_totals) | 12 |

## `v_daily_category`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `line_items` | `bigint` |

## `v_daily_item`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `line_items` | `bigint` |
| `product_quantity` | `numeric` |
| `product_pre_tax_amount` | `numeric` |
| `product_total_amount` | `numeric` |
| `modifier_quantity` | `numeric` |
| `modifier_pre_tax_amount` | `numeric` |
| `modifier_total_amount` | `numeric` |

## `v_daily_payment`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `payment_count` | `bigint` |
| `distinct_bills` | `bigint` |
| `card_count` | `bigint` |
| `cash_count` | `bigint` |
| `other_count` | `bigint` |
| `payment_total` | `numeric` |
| `card_payment_total` | `numeric` |
| `cash_payment_total` | `numeric` |
| `other_payment_total` | `numeric` |
| `applied_to_bill` | `numeric` |
| `tips` | `numeric` |
| `surcharges` | `numeric` |
| `cc_tip_out_to_house` | `numeric` |
| `cash_rounding` | `numeric` |
| `change_given` | `numeric` |

## `v_daily_payment_method`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `payment_method` | `text` |
| `tender_kind` | `text` |
| `payment_count` | `bigint` |
| `distinct_bills` | `bigint` |
| `applied_to_bill` | `numeric` |
| `tips` | `numeric` |
| `surcharges` | `numeric` |
| `payment_total` | `numeric` |
| `cc_tip_out_to_house` | `numeric` |
| `cash_rounding` | `numeric` |
| `change_given` | `numeric` |
| `is_card` | `boolean` |

## `v_daily_product_item`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `line_items` | `bigint` |

## `v_daily_server`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `server` | `text` |
| `orders` | `bigint` |
| `line_items` | `bigint` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |

## `v_daily_total`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `orders` | `bigint` |
| `line_items` | `bigint` |

## `v_hourly_sales`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `service_hour` | `integer` |
| `orders` | `bigint` |
| `line_items` | `bigint` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |

## `v_item_catalog`

| Column | Type |
|---|---|
| `venue` | `text` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |

## `v_item_name_history`

| Column | Type |
|---|---|
| `venue` | `text` |
| `item_id` | `text` |
| `item_name` | `text` |
| `first_seen` | `date` |
| `last_seen` | `date` |
| `line_items` | `bigint` |

## `v_item_week_grid`

| Column | Type |
|---|---|
| `venue` | `text` |
| `week_start` | `date` |
| `week_end` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `days_present` | `bigint` |
| `product_quantity` | `numeric` |
| `product_pre_tax_amount` | `numeric` |
| `product_total_amount` | `numeric` |
| `modifier_quantity` | `numeric` |
| `modifier_pre_tax_amount` | `numeric` |
| `modifier_total_amount` | `numeric` |
| `in_sold_window` | `boolean` |
| `first_sold_week` | `date` |
| `last_sold_week` | `date` |

## `v_monthly_item`

| Column | Type |
|---|---|
| `venue` | `text` |
| `month_start` | `date` |
| `month_end` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `days_present` | `bigint` |
| `product_quantity` | `numeric` |
| `product_pre_tax_amount` | `numeric` |
| `product_total_amount` | `numeric` |
| `modifier_quantity` | `numeric` |
| `modifier_pre_tax_amount` | `numeric` |
| `modifier_total_amount` | `numeric` |

## `v_monthly_product_item`

| Column | Type |
|---|---|
| `venue` | `text` |
| `month_start` | `date` |
| `month_end` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `days_present` | `bigint` |

## `v_monthly_totals`

| Column | Type |
|---|---|
| `venue` | `text` |
| `month_start` | `date` |
| `month_end` | `date` |
| `days_with_reports` | `bigint` |
| `is_complete_month` | `boolean` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `orders` | `numeric` |
| `line_items` | `numeric` |

## `v_order`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `order_id` | `text` |
| `bill_number` | `text` |
| `order_type` | `text` |
| `server` | `text` |
| `first_paid_at` | `timestamp without time zone` |
| `last_paid_at` | `timestamp without time zone` |
| `line_items` | `bigint` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |

## `v_payment_line`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `filename` | `text` |
| `line_number` | `integer` |
| `payment_method` | `text` |
| `transaction_number` | `text` |
| `auth_number` | `text` |
| `applied_to_bill` | `numeric` |
| `tip` | `numeric` |
| `surcharges` | `numeric` |
| `payment_amount` | `numeric` |
| `cc_tip_out_to_house` | `numeric` |
| `cash_rounding` | `numeric` |
| `change_amount` | `numeric` |
| `payment_type` | `text` |
| `subtotal_with_tax` | `numeric` |
| `gratuity` | `numeric` |
| `bill_date` | `timestamp without time zone` |
| `bill_number` | `text` |
| `order_number` | `text` |
| `staff` | `text` |
| `tender_kind` | `text` |
| `is_card` | `boolean` |

## `v_product_item_week_grid`

| Column | Type |
|---|---|
| `venue` | `text` |
| `week_start` | `date` |
| `week_end` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `days_present` | `bigint` |
| `in_sold_window` | `boolean` |
| `first_sold_week` | `date` |
| `last_sold_week` | `date` |

## `v_sale_line`

| Column | Type |
|---|---|
| `venue` | `text` |
| `business_date` | `date` |
| `filename` | `text` |
| `line_number` | `integer` |
| `order_item_id` | `text` |
| `order_id` | `text` |
| `bill_number` | `text` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `short_name` | `text` |
| `upc` | `text` |
| `sales_category` | `text` |
| `menu_group_raw` | `text` |
| `menu_group` | `text` |
| `menu_group_id` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `base_price` | `numeric` |
| `actual_cost` | `numeric` |
| `total_tax` | `numeric` |
| `text_modifier_amount` | `numeric` |
| `is_modifier` | `boolean` |
| `is_voided` | `boolean` |
| `course_number` | `integer` |
| `default_course_number` | `integer` |
| `paid_at` | `timestamp without time zone` |
| `sent_at` | `timestamp without time zone` |
| `server` | `text` |
| `table_name` | `text` |
| `party_name` | `text` |
| `section_name` | `text` |
| `order_type` | `text` |

## `v_weekly_item`

| Column | Type |
|---|---|
| `venue` | `text` |
| `week_start` | `date` |
| `week_end` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `days_present` | `bigint` |
| `product_quantity` | `numeric` |
| `product_pre_tax_amount` | `numeric` |
| `product_total_amount` | `numeric` |
| `modifier_quantity` | `numeric` |
| `modifier_pre_tax_amount` | `numeric` |
| `modifier_total_amount` | `numeric` |

## `v_weekly_product_item`

| Column | Type |
|---|---|
| `venue` | `text` |
| `week_start` | `date` |
| `week_end` | `date` |
| `item_id` | `text` |
| `item_name` | `text` |
| `item_key` | `text` |
| `sales_category` | `text` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `days_present` | `bigint` |

## `v_weekly_totals`

| Column | Type |
|---|---|
| `venue` | `text` |
| `week_start` | `date` |
| `week_end` | `date` |
| `days_with_reports` | `bigint` |
| `is_complete_week` | `boolean` |
| `quantity` | `numeric` |
| `pre_tax_amount` | `numeric` |
| `total_amount` | `numeric` |
| `item_discounts` | `numeric` |
| `bill_discounts` | `numeric` |
| `orders` | `numeric` |
| `line_items` | `numeric` |

## Regenerating this file

Run this against the database (or through the MCP `execute_sql` tool) to get the current column list:

```sql
SELECT table_name, ordinal_position, column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'analytics'
ORDER BY table_name, ordinal_position;
```
