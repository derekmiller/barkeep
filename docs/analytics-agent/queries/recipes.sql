-- Tested starter queries for the barkeep analytics agent workspace.
--
-- The default venue is Bay Horse Tavern, stored as 'Bay_Horse_Tavern'. These
-- examples use that default venue with fixture dates; replace the date literals
-- for the live database. Only change the venue when the user explicitly names
-- another venue. All dates are business dates from the loaded reports, not
-- wall-clock dates.
--
-- Contract reminders:
--   * Every view here excludes fee and voided lines except v_sale_line.
--   * Revenue columns are pre_tax_amount and total_amount; base_price is not revenue.
--   * Item rankings use product-only views; item totals include modifiers.
--   * Payments and sales are independent report families.

-- ---------------------------------------------------------------------------
-- 1. Discovery and freshness
-- ---------------------------------------------------------------------------

-- Available venues and loaded date coverage for each report family.
SELECT 'sales' AS family, venue, min(business_date) AS first_date,
       max(business_date) AS latest_date, count(*) AS days
FROM analytics.v_daily_total
GROUP BY venue
UNION ALL
SELECT 'payments', venue, min(business_date), max(business_date), count(*)
FROM analytics.v_daily_payment
GROUP BY venue
ORDER BY family, venue;

-- Latest loaded sales and payments dates in one row (quick freshness check).
SELECT
    (SELECT max(business_date) FROM analytics.v_daily_total) AS latest_sales_date,
    (SELECT max(business_date) FROM analytics.v_daily_payment) AS latest_payments_date;

-- ---------------------------------------------------------------------------
-- 2. Sales totals
-- ---------------------------------------------------------------------------

-- Daily sales trend.
SELECT business_date, quantity, pre_tax_amount, total_amount,
       item_discounts, bill_discounts, orders, line_items
FROM analytics.v_daily_total
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
ORDER BY business_date;

-- Complete weeks only; incomplete weeks are flagged rather than under-reported.
SELECT venue, week_start, week_end, days_with_reports, is_complete_week,
       quantity, pre_tax_amount, total_amount, orders, line_items
FROM analytics.v_weekly_totals
WHERE venue = 'Bay_Horse_Tavern'
ORDER BY week_start DESC
LIMIT 12;

-- Weekly totals with incomplete periods included but clearly marked.
SELECT venue, week_start, week_end, days_with_reports, is_complete_week,
       quantity, pre_tax_amount, total_amount, orders, line_items
FROM analytics.v_weekly_totals
WHERE venue = 'Bay_Horse_Tavern'
  AND week_start >= DATE '2026-11-01'
ORDER BY week_start;

-- Monthly totals.
SELECT venue, month_start, month_end, days_with_reports, is_complete_month,
       quantity, pre_tax_amount, total_amount, orders, line_items
FROM analytics.v_monthly_totals
WHERE venue = 'Bay_Horse_Tavern'
ORDER BY month_start DESC
LIMIT 12;

-- ---------------------------------------------------------------------------
-- 3. Breakdowns: category, server, service hour, order type
-- ---------------------------------------------------------------------------

-- Category mix over a date range.
SELECT sales_category,
       SUM(quantity) AS quantity,
       SUM(pre_tax_amount) AS pre_tax_amount,
       SUM(total_amount) AS total_amount,
       SUM(item_discounts) AS item_discounts,
       SUM(bill_discounts) AS bill_discounts,
       SUM(line_items) AS line_items
FROM analytics.v_daily_category
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
GROUP BY sales_category
ORDER BY pre_tax_amount DESC;

-- Server performance over a date range.
SELECT server,
       SUM(orders) AS orders,
       SUM(line_items) AS line_items,
       SUM(quantity) AS quantity,
       SUM(pre_tax_amount) AS pre_tax_amount,
       SUM(total_amount) AS total_amount,
       SUM(item_discounts) AS item_discounts
FROM analytics.v_daily_server
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
GROUP BY server
ORDER BY pre_tax_amount DESC;

-- Service-hour pattern. Hours 24-47 are after midnight on the following
-- calendar day and still belong to the business date.
SELECT service_hour,
       SUM(orders) AS orders,
       SUM(line_items) AS line_items,
       SUM(pre_tax_amount) AS pre_tax_amount,
       SUM(total_amount) AS total_amount
FROM analytics.v_hourly_sales
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
GROUP BY service_hour
ORDER BY service_hour;

-- Order-type mix from order-grain data.
SELECT order_type,
       COUNT(*) AS orders,
       SUM(line_items) AS line_items,
       SUM(quantity) AS quantity,
       SUM(pre_tax_amount) AS pre_tax_amount,
       SUM(total_amount) AS total_amount
FROM analytics.v_order
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
GROUP BY order_type
ORDER BY pre_tax_amount DESC;

-- ---------------------------------------------------------------------------
-- 4. Items
-- ---------------------------------------------------------------------------

-- Top product items by pre-tax revenue over a date range. Product-only view
-- excludes modifiers; group across categories by item_id and show the latest
-- catalog display name.
SELECT p.item_id,
       c.item_name,
       SUM(p.quantity) AS quantity,
       SUM(p.pre_tax_amount) AS pre_tax_amount,
       SUM(p.total_amount) AS total_amount,
       SUM(p.line_items) AS line_items
FROM analytics.v_daily_product_item AS p
JOIN analytics.v_item_catalog AS c
  ON c.venue = p.venue AND c.item_id = p.item_id
WHERE p.venue = 'Bay_Horse_Tavern'
  AND p.business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
GROUP BY p.item_id, c.item_name
ORDER BY pre_tax_amount DESC
LIMIT 10;

-- Top product items for one complete week.
SELECT p.item_id,
       c.item_name,
       p.sales_category,
       SUM(p.quantity) AS quantity,
       SUM(p.pre_tax_amount) AS pre_tax_amount,
       SUM(p.total_amount) AS total_amount
FROM analytics.v_weekly_product_item AS p
JOIN analytics.v_item_catalog AS c
  ON c.venue = p.venue AND c.item_id = p.item_id
WHERE p.venue = 'Bay_Horse_Tavern'
  AND p.week_start = DATE '2026-11-15'
GROUP BY p.item_id, c.item_name, p.sales_category
ORDER BY pre_tax_amount DESC
LIMIT 10;

-- Top product items for one calendar month.
SELECT p.item_id,
       c.item_name,
       SUM(p.quantity) AS quantity,
       SUM(p.pre_tax_amount) AS pre_tax_amount,
       SUM(p.total_amount) AS total_amount,
       SUM(p.days_present) AS days_present
FROM analytics.v_monthly_product_item AS p
JOIN analytics.v_item_catalog AS c
  ON c.venue = p.venue AND c.item_id = p.item_id
WHERE p.venue = 'Bay_Horse_Tavern'
  AND p.month_start = DATE '2026-11-01'
GROUP BY p.item_id, c.item_name
ORDER BY pre_tax_amount DESC
LIMIT 10;

-- Item totals with product/modifier split (totals include modifiers).
SELECT item_id,
       max(item_name) AS item_name,
       sales_category,
       SUM(quantity) AS quantity,
       SUM(product_quantity) AS product_quantity,
       SUM(modifier_quantity) AS modifier_quantity,
       SUM(pre_tax_amount) AS pre_tax_amount,
       SUM(product_pre_tax_amount) AS product_pre_tax_amount,
       SUM(modifier_pre_tax_amount) AS modifier_pre_tax_amount,
       SUM(total_amount) AS total_amount
FROM analytics.v_daily_item
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
GROUP BY item_id, sales_category
ORDER BY pre_tax_amount DESC
LIMIT 20;

-- Item display-name history (renames). Show items with more than one name, or
-- filter one item_id directly.
SELECT item_id, item_name, first_seen, last_seen, line_items
FROM analytics.v_item_name_history
WHERE venue = 'Bay_Horse_Tavern'
ORDER BY item_id, first_seen, item_name;

-- ---------------------------------------------------------------------------
-- 5. Complete-week grids
-- ---------------------------------------------------------------------------

-- Fixed-window average over the last 4 complete weeks of product-only revenue.
-- Deliberately does NOT filter in_sold_window: weeks before first sale or after
-- last sale are synthetic zeros that belong in the fixed window average.
-- v_product_item_week_grid is already product-only, so its measure columns are
-- unprefixed. Add/remove the HAVING clause to include or exclude all-zero
-- catalog items.
WITH recent_complete_weeks AS (
    SELECT week_start
    FROM analytics.v_weekly_totals
    WHERE venue = 'Bay_Horse_Tavern'
      AND is_complete_week
    ORDER BY week_start DESC
    LIMIT 4
),
window_weeks AS (
    SELECT count(*) AS week_count, min(week_start) AS first_week,
           max(week_start) AS last_week
    FROM recent_complete_weeks
)
SELECT g.item_id,
       max(g.item_name) AS item_name,
       (SELECT week_count FROM window_weeks) AS weeks_in_window,
       AVG(g.pre_tax_amount) AS avg_weekly_product_pre_tax,
       SUM(g.pre_tax_amount) AS total_product_pre_tax,
       SUM(g.quantity) AS total_product_quantity,
       SUM(g.days_present) AS days_present
FROM analytics.v_product_item_week_grid AS g
JOIN recent_complete_weeks AS w
  ON w.week_start = g.week_start
WHERE g.venue = 'Bay_Horse_Tavern'
GROUP BY g.item_id
HAVING SUM(g.pre_tax_amount) > 0
ORDER BY avg_weekly_product_pre_tax DESC
LIMIT 20;

-- Actual sale history for one item: filter in_sold_window so synthetic zero
-- weeks before first sale / after last sale are excluded.
SELECT week_start, week_end, item_name, quantity, pre_tax_amount, total_amount,
       days_present, in_sold_window, first_sold_week, last_sold_week
FROM analytics.v_product_item_week_grid
WHERE venue = 'Bay_Horse_Tavern'
  AND item_id = '111'
  AND in_sold_window
ORDER BY week_start;

-- Same fixed-window trend for totals including modifiers.
SELECT week_start, week_end, item_name,
       quantity, product_quantity, modifier_quantity,
       pre_tax_amount, product_pre_tax_amount, modifier_pre_tax_amount,
       days_present, in_sold_window
FROM analytics.v_item_week_grid
WHERE venue = 'Bay_Horse_Tavern'
  AND item_id = '333'
  AND in_sold_window
ORDER BY week_start;

-- ---------------------------------------------------------------------------
-- 6. Payments
-- ---------------------------------------------------------------------------

-- Daily payment totals with card/cash/other split.
SELECT business_date, payment_count, distinct_bills,
       card_count, cash_count, other_count,
       payment_total, card_payment_total, cash_payment_total, other_payment_total,
       applied_to_bill, tips, surcharges, cc_tip_out_to_house,
       cash_rounding, change_given
FROM analytics.v_daily_payment
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-19' AND DATE '2026-11-19'
ORDER BY business_date;

-- Payment brand/type breakdown. tender_kind is the classification boundary;
-- payment_method is verbatim display text. Do not sum distinct_bills across
-- days/methods as a unique-bill total.
SELECT tender_kind,
       is_card,
       payment_method,
       SUM(payment_count) AS payment_count,
       SUM(applied_to_bill) AS applied_to_bill,
       SUM(tips) AS tips,
       SUM(surcharges) AS surcharges,
       SUM(payment_total) AS payment_total,
       SUM(cc_tip_out_to_house) AS cc_tip_out_to_house,
       SUM(cash_rounding) AS cash_rounding,
       SUM(change_given) AS change_given
FROM analytics.v_daily_payment_method
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-19' AND DATE '2026-11-19'
GROUP BY tender_kind, is_card, payment_method
ORDER BY tender_kind, payment_method;

-- Tender-line detail sample (split/partial payments appear as separate rows).
SELECT business_date, bill_number, order_number, payment_method, tender_kind,
       transaction_number, auth_number, payment_type,
       applied_to_bill, tip, payment_amount, change_amount, bill_date, staff
FROM analytics.v_payment_line
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date = DATE '2026-11-19'
ORDER BY bill_number, line_number
LIMIT 100;

-- ---------------------------------------------------------------------------
-- 7. Line-level audit: fees, voids, modifiers, raw menu groups
-- ---------------------------------------------------------------------------

-- Fees and voided lines. This is the only sales view that retains them.
SELECT is_voided, sales_category,
       COUNT(*) AS line_count,
       SUM(quantity) AS quantity,
       SUM(pre_tax_amount) AS pre_tax_amount,
       SUM(total_amount) AS total_amount,
       SUM(item_discounts) AS item_discounts,
       SUM(bill_discounts) AS bill_discounts
FROM analytics.v_sale_line
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date BETWEEN DATE '2026-11-17' AND DATE '2026-11-18'
  AND (is_voided OR sales_category = 'Fees')
GROUP BY is_voided, sales_category
ORDER BY is_voided, sales_category;

-- Modifier lines in line detail, including raw and cleaned menu group.
SELECT business_date, order_id, item_id, item_name, item_key,
       quantity, pre_tax_amount, total_amount,
       menu_group_raw, menu_group, is_modifier, is_voided
FROM analytics.v_sale_line
WHERE venue = 'Bay_Horse_Tavern'
  AND business_date = DATE '2026-11-17'
  AND is_modifier
ORDER BY line_number
LIMIT 100;

-- ---------------------------------------------------------------------------
-- 8. Metadata checks
-- ---------------------------------------------------------------------------

-- Verify live columns if the schema snapshot looks stale.
SELECT table_name, ordinal_position, column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'analytics'
ORDER BY table_name, ordinal_position;

-- Verify the role boundary: analytics member, no core usage privilege.
SELECT current_user AS role,
       pg_has_role(current_user, 'analytics_reader', 'MEMBER') AS analytics_member,
       has_schema_privilege(current_user, 'core', 'USAGE') AS can_use_core;
