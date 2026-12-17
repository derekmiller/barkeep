-- 008_analytics_week_grids.sql
--
-- Replaces the bounded v_item_week_grid from 007 with rectangular zero-filled
-- complete-week grids and adds the product-only companion grid. Migration 007
-- is already applied, so the view changes live here rather than being edited
-- into it.

-- ---------------------------------------------------------------------------
-- Zero-filled item/week grids. One row per (venue, item_id, week_start) for
-- every catalog item crossed with every complete week. Weeks before first sale
-- or after last sale are synthetic zeros; in_sold_window distinguishes them.
-- Category is intentionally collapsed; use v_weekly_item for category detail.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_item_week_grid AS
WITH daily_item AS (
    SELECT
        d.venue,
        d.business_date,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer AS week_start,
        d.item_id,
        MAX(d.item_name) AS item_name,
        SUM(d.quantity) AS quantity,
        SUM(d.pre_tax_amount) AS pre_tax_amount,
        SUM(d.total_amount) AS total_amount,
        SUM(d.item_discounts) AS item_discounts,
        SUM(d.bill_discounts) AS bill_discounts,
        SUM(d.product_quantity) AS product_quantity,
        SUM(d.product_pre_tax_amount) AS product_pre_tax_amount,
        SUM(d.product_total_amount) AS product_total_amount,
        SUM(d.modifier_quantity) AS modifier_quantity,
        SUM(d.modifier_pre_tax_amount) AS modifier_pre_tax_amount,
        SUM(d.modifier_total_amount) AS modifier_total_amount
    FROM analytics.v_daily_item AS d
    GROUP BY
        d.venue,
        d.business_date,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer,
        d.item_id
),
weekly_item AS (
    SELECT
        venue,
        week_start,
        item_id,
        MAX(item_name) AS item_name,
        SUM(quantity) AS quantity,
        SUM(pre_tax_amount) AS pre_tax_amount,
        SUM(total_amount) AS total_amount,
        SUM(item_discounts) AS item_discounts,
        SUM(bill_discounts) AS bill_discounts,
        COUNT(DISTINCT business_date) AS days_present,
        SUM(product_quantity) AS product_quantity,
        SUM(product_pre_tax_amount) AS product_pre_tax_amount,
        SUM(product_total_amount) AS product_total_amount,
        SUM(modifier_quantity) AS modifier_quantity,
        SUM(modifier_pre_tax_amount) AS modifier_pre_tax_amount,
        SUM(modifier_total_amount) AS modifier_total_amount
    FROM daily_item
    GROUP BY venue, week_start, item_id
),
item_bounds AS (
    SELECT
        venue,
        item_id,
        MIN(week_start) AS first_week,
        MAX(week_start) AS last_week
    FROM weekly_item
    GROUP BY venue, item_id
),
complete_weeks AS (
    SELECT venue, week_start
    FROM analytics.v_weekly_totals
    WHERE is_complete_week
)
SELECT
    w.venue,
    w.week_start,
    w.week_start + 6 AS week_end,
    c.item_id,
    c.item_name,
    COALESCE(s.quantity, 0) AS quantity,
    COALESCE(s.pre_tax_amount, 0) AS pre_tax_amount,
    COALESCE(s.total_amount, 0) AS total_amount,
    COALESCE(s.item_discounts, 0) AS item_discounts,
    COALESCE(s.bill_discounts, 0) AS bill_discounts,
    COALESCE(s.days_present, 0) AS days_present,
    COALESCE(s.product_quantity, 0) AS product_quantity,
    COALESCE(s.product_pre_tax_amount, 0) AS product_pre_tax_amount,
    COALESCE(s.product_total_amount, 0) AS product_total_amount,
    COALESCE(s.modifier_quantity, 0) AS modifier_quantity,
    COALESCE(s.modifier_pre_tax_amount, 0) AS modifier_pre_tax_amount,
    COALESCE(s.modifier_total_amount, 0) AS modifier_total_amount,
    (w.week_start BETWEEN b.first_week AND b.last_week) AS in_sold_window,
    b.first_week AS first_sold_week,
    b.last_week AS last_sold_week
FROM complete_weeks AS w
JOIN analytics.v_item_catalog AS c
    ON c.venue = w.venue
JOIN item_bounds AS b
    ON b.venue = c.venue AND b.item_id = c.item_id
LEFT JOIN weekly_item AS s
    ON s.venue = w.venue
    AND s.week_start = w.week_start
    AND s.item_id = c.item_id;

-- Product-only companion grid: excludes modifier lines from the universe and
-- the measures. Use this (or product_quantity on v_item_week_grid) for product
-- averages and rankings.

CREATE OR REPLACE VIEW analytics.v_product_item_week_grid AS
WITH daily_item AS (
    SELECT
        d.venue,
        d.business_date,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer AS week_start,
        d.item_id,
        MAX(d.item_name) AS item_name,
        SUM(d.quantity) AS quantity,
        SUM(d.pre_tax_amount) AS pre_tax_amount,
        SUM(d.total_amount) AS total_amount,
        SUM(d.item_discounts) AS item_discounts,
        SUM(d.bill_discounts) AS bill_discounts
    FROM analytics.v_daily_product_item AS d
    GROUP BY
        d.venue,
        d.business_date,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer,
        d.item_id
),
weekly_item AS (
    SELECT
        venue,
        week_start,
        item_id,
        MAX(item_name) AS item_name,
        SUM(quantity) AS quantity,
        SUM(pre_tax_amount) AS pre_tax_amount,
        SUM(total_amount) AS total_amount,
        SUM(item_discounts) AS item_discounts,
        SUM(bill_discounts) AS bill_discounts,
        COUNT(DISTINCT business_date) AS days_present
    FROM daily_item
    GROUP BY venue, week_start, item_id
),
item_bounds AS (
    SELECT
        venue,
        item_id,
        MIN(week_start) AS first_week,
        MAX(week_start) AS last_week
    FROM weekly_item
    GROUP BY venue, item_id
),
complete_weeks AS (
    SELECT venue, week_start
    FROM analytics.v_weekly_totals
    WHERE is_complete_week
)
SELECT
    w.venue,
    w.week_start,
    w.week_start + 6 AS week_end,
    c.item_id,
    c.item_name,
    COALESCE(s.quantity, 0) AS quantity,
    COALESCE(s.pre_tax_amount, 0) AS pre_tax_amount,
    COALESCE(s.total_amount, 0) AS total_amount,
    COALESCE(s.item_discounts, 0) AS item_discounts,
    COALESCE(s.bill_discounts, 0) AS bill_discounts,
    COALESCE(s.days_present, 0) AS days_present,
    (w.week_start BETWEEN b.first_week AND b.last_week) AS in_sold_window,
    b.first_week AS first_sold_week,
    b.last_week AS last_sold_week
FROM complete_weeks AS w
JOIN analytics.v_item_catalog AS c
    ON c.venue = w.venue
JOIN item_bounds AS b
    ON b.venue = c.venue AND b.item_id = c.item_id
LEFT JOIN weekly_item AS s
    ON s.venue = w.venue
    AND s.week_start = w.week_start
    AND s.item_id = c.item_id;

-- ---------------------------------------------------------------------------
-- Read-only access for any BI tool.
-- ---------------------------------------------------------------------------

GRANT SELECT ON analytics.v_product_item_week_grid TO analytics_reader;

COMMENT ON VIEW analytics.v_item_week_grid IS
    'Every catalog item crossed with every complete week, zero-filled where it did not sell (including before first sale and after last sale; filter in_sold_window to exclude synthetic zeros). quantity/total columns include modifiers; use product_quantity or v_product_item_week_grid for product averages. Category detail is collapsed; use v_weekly_item for it.';
COMMENT ON VIEW analytics.v_product_item_week_grid IS
    'Every product item crossed with every complete week, zero-filled where it did not sell (before first sale and after last sale are synthetic zeros; filter in_sold_window to exclude them). Excludes modifier lines entirely; use this for fixed-window product averages and rankings.';

COMMENT ON COLUMN analytics.v_item_week_grid.in_sold_window IS
    'True when week_start is between first_sold_week and last_sold_week inclusive; false rows are synthetic zeros outside the item sale history.';
COMMENT ON COLUMN analytics.v_product_item_week_grid.in_sold_window IS
    'True when week_start is between first_sold_week and last_sold_week inclusive based on product sales; false rows are synthetic zeros outside the item sale history.';
