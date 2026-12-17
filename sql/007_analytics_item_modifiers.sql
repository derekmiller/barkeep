-- 007_analytics_item_modifiers.sql
--
-- Additive only. Surfaces the existing core.sale_line.is_modifier flag in the
-- item-grain views without changing any existing total: existing columns keep
-- including modifier lines, and product_* / modifier_* split them out. Adds
-- product-only item views for rankings, is_card on the per-method payment view,
-- and a zero-filled complete-week item grid.

-- ---------------------------------------------------------------------------
-- Daily item totals: keep totals intact, add product/modifier split columns.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_daily_item AS
SELECT
    r.venue,
    r.business_date,
    s.item_id,
    MAX(s.item_name) AS item_name,
    MAX(s.item_key) AS item_key,
    s.sales_category,
    SUM(s.quantity) AS quantity,
    SUM(s.pre_tax_amount) AS pre_tax_amount,
    SUM(s.total_amount) AS total_amount,
    SUM(s.item_discounts) AS item_discounts,
    SUM(s.bill_discounts) AS bill_discounts,
    COUNT(*) AS line_items,
    COALESCE(SUM(s.quantity) FILTER (
        WHERE NOT s.is_modifier
    ), 0) AS product_quantity,
    COALESCE(SUM(s.pre_tax_amount) FILTER (
        WHERE NOT s.is_modifier
    ), 0) AS product_pre_tax_amount,
    COALESCE(SUM(s.total_amount) FILTER (
        WHERE NOT s.is_modifier
    ), 0) AS product_total_amount,
    COALESCE(SUM(s.quantity) FILTER (
        WHERE s.is_modifier
    ), 0) AS modifier_quantity,
    COALESCE(SUM(s.pre_tax_amount) FILTER (
        WHERE s.is_modifier
    ), 0) AS modifier_pre_tax_amount,
    COALESCE(SUM(s.total_amount) FILTER (
        WHERE s.is_modifier
    ), 0) AS modifier_total_amount
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id
WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
GROUP BY r.venue, r.business_date, s.item_id, s.sales_category;

-- ---------------------------------------------------------------------------
-- Weekly item totals: same append-only split. Existing quantity/totals still
-- include modifiers so they reconcile with v_weekly_totals.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_weekly_item AS
WITH daily AS (
    SELECT
        d.*,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer AS week_start
    FROM analytics.v_daily_item AS d
)
SELECT
    venue,
    week_start,
    week_start + 6 AS week_end,
    item_id,
    MAX(item_name) AS item_name,
    MAX(item_key) AS item_key,
    sales_category,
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
FROM daily
GROUP BY venue, week_start, item_id, sales_category;

-- ---------------------------------------------------------------------------
-- Monthly item totals: same append-only split.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_monthly_item AS
WITH daily AS (
    SELECT
        d.*,
        DATE_TRUNC('month', d.business_date)::date AS month_start,
        (DATE_TRUNC('month', d.business_date)
            + INTERVAL '1 month - 1 day')::date AS month_end
    FROM analytics.v_daily_item AS d
)
SELECT
    venue,
    month_start,
    month_end,
    item_id,
    MAX(item_name) AS item_name,
    MAX(item_key) AS item_key,
    sales_category,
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
FROM daily
GROUP BY venue, month_start, month_end, item_id, sales_category;

-- ---------------------------------------------------------------------------
-- Product-only item views: same grain and columns as the item views, with
-- modifier lines excluded. Use these for per-item rankings and trends.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_daily_product_item AS
SELECT
    r.venue,
    r.business_date,
    s.item_id,
    MAX(s.item_name) AS item_name,
    MAX(s.item_key) AS item_key,
    s.sales_category,
    SUM(s.quantity) AS quantity,
    SUM(s.pre_tax_amount) AS pre_tax_amount,
    SUM(s.total_amount) AS total_amount,
    SUM(s.item_discounts) AS item_discounts,
    SUM(s.bill_discounts) AS bill_discounts,
    COUNT(*) AS line_items
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id
WHERE NOT s.is_voided
  AND s.sales_category <> 'Fees'
  AND NOT s.is_modifier
GROUP BY r.venue, r.business_date, s.item_id, s.sales_category;

CREATE OR REPLACE VIEW analytics.v_weekly_product_item AS
WITH daily AS (
    SELECT
        d.*,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer AS week_start
    FROM analytics.v_daily_product_item AS d
)
SELECT
    venue,
    week_start,
    week_start + 6 AS week_end,
    item_id,
    MAX(item_name) AS item_name,
    MAX(item_key) AS item_key,
    sales_category,
    SUM(quantity) AS quantity,
    SUM(pre_tax_amount) AS pre_tax_amount,
    SUM(total_amount) AS total_amount,
    SUM(item_discounts) AS item_discounts,
    SUM(bill_discounts) AS bill_discounts,
    COUNT(DISTINCT business_date) AS days_present
FROM daily
GROUP BY venue, week_start, item_id, sales_category;

CREATE OR REPLACE VIEW analytics.v_monthly_product_item AS
WITH daily AS (
    SELECT
        d.*,
        DATE_TRUNC('month', d.business_date)::date AS month_start,
        (DATE_TRUNC('month', d.business_date)
            + INTERVAL '1 month - 1 day')::date AS month_end
    FROM analytics.v_daily_product_item AS d
)
SELECT
    venue,
    month_start,
    month_end,
    item_id,
    MAX(item_name) AS item_name,
    MAX(item_key) AS item_key,
    sales_category,
    SUM(quantity) AS quantity,
    SUM(pre_tax_amount) AS pre_tax_amount,
    SUM(total_amount) AS total_amount,
    SUM(item_discounts) AS item_discounts,
    SUM(bill_discounts) AS bill_discounts,
    COUNT(DISTINCT business_date) AS days_present
FROM daily
GROUP BY venue, month_start, month_end, item_id, sales_category;

-- ---------------------------------------------------------------------------
-- Per-method payment view: tender_kind is in the grain, so is_card is well
-- defined here (unlike v_daily_payment, which is one row per day).
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_daily_payment_method AS
SELECT
    venue,
    business_date,
    payment_method,
    tender_kind,
    COUNT(*) AS payment_count,
    COUNT(DISTINCT bill_number) AS distinct_bills,
    SUM(applied_to_bill) AS applied_to_bill,
    SUM(tip) AS tips,
    SUM(surcharges) AS surcharges,
    SUM(payment_amount) AS payment_total,
    SUM(cc_tip_out_to_house) AS cc_tip_out_to_house,
    SUM(cash_rounding) AS cash_rounding,
    SUM(change_amount) AS change_given,
    (tender_kind = 'card') AS is_card
FROM analytics.v_payment_line
GROUP BY venue, business_date, payment_method, tender_kind;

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

GRANT SELECT ON analytics.v_daily_product_item TO analytics_reader;
GRANT SELECT ON analytics.v_weekly_product_item TO analytics_reader;
GRANT SELECT ON analytics.v_monthly_product_item TO analytics_reader;
GRANT SELECT ON analytics.v_item_week_grid TO analytics_reader;
GRANT SELECT ON analytics.v_product_item_week_grid TO analytics_reader;

COMMENT ON VIEW analytics.v_daily_item IS
    'Daily item totals excluding fee and voided lines. Grouped by stable item_id. quantity/total columns include modifiers; product_* and modifier_* split them.';
COMMENT ON VIEW analytics.v_weekly_item IS
    'Sunday-start weekly item totals excluding fee and voided lines. quantity/total columns include modifiers; product_* and modifier_* split them.';
COMMENT ON VIEW analytics.v_monthly_item IS
    'Calendar-month item totals excluding fee and voided lines. quantity/total columns include modifiers; product_* and modifier_* split them.';
COMMENT ON VIEW analytics.v_daily_product_item IS
    'Daily item totals excluding fee, voided and modifier lines. Same grain as v_daily_item; use for item rankings.';
COMMENT ON VIEW analytics.v_weekly_product_item IS
    'Sunday-start weekly item totals excluding fee, voided and modifier lines. Same grain as v_weekly_item; use for item rankings.';
COMMENT ON VIEW analytics.v_monthly_product_item IS
    'Calendar-month item totals excluding fee, voided and modifier lines. Same grain as v_monthly_item; use for item rankings.';
COMMENT ON VIEW analytics.v_item_week_grid IS
    'Every catalog item crossed with every complete week, zero-filled where it did not sell (including before first sale and after last sale; filter in_sold_window to exclude synthetic zeros). quantity/total columns include modifiers; use product_quantity or v_product_item_week_grid for product averages. Category detail is collapsed; use v_weekly_item for it.';
COMMENT ON VIEW analytics.v_product_item_week_grid IS
    'Every product item crossed with every complete week, zero-filled where it did not sell (before first sale and after last sale are synthetic zeros; filter in_sold_window to exclude them). Excludes modifier lines entirely; use this for fixed-window product averages and rankings.';
COMMENT ON VIEW analytics.v_daily_payment_method IS
    'One row per brand per day; carries tender_kind for card-vs-cash rollups and is_card = (tender_kind = card).';

COMMENT ON COLUMN analytics.v_daily_item.product_quantity IS
    'Quantity from non-modifier lines only.';
COMMENT ON COLUMN analytics.v_daily_item.modifier_quantity IS
    'Quantity from modifier lines only. Included in quantity as well.';
COMMENT ON COLUMN analytics.v_weekly_item.product_total_amount IS
    'Total amount from non-modifier lines only.';
COMMENT ON COLUMN analytics.v_weekly_item.modifier_total_amount IS
    'Total amount from modifier lines only. Included in total_amount as well.';
COMMENT ON COLUMN analytics.v_daily_payment_method.is_card IS
    'True when tender_kind = card.';
COMMENT ON COLUMN analytics.v_item_week_grid.days_present IS
    'Distinct business dates with a sale in this week; 0 for a zero-filled week.';
COMMENT ON COLUMN analytics.v_item_week_grid.in_sold_window IS
    'True when week_start is between first_sold_week and last_sold_week inclusive; false rows are synthetic zeros outside the item sale history.';
COMMENT ON COLUMN analytics.v_product_item_week_grid.in_sold_window IS
    'True when week_start is between first_sold_week and last_sold_week inclusive based on product sales; false rows are synthetic zeros outside the item sale history.';
