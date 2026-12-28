-- 010_analytics_view_performance.sql
--
-- Performance-only rewrites of hot analytics views. Columns, types, and row
-- semantics are unchanged from 003, 006, and 008; downstream views continue to
-- select from these names.
--
-- The daily views used COUNT(DISTINCT text) inside a grouped aggregate, which
-- forces a sort of the entire fact table on every query. Split the distinct
-- count into its own GROUP BY so the planner can hash-aggregate instead of
-- sorting text keys.
--
-- The week grids referenced v_item_catalog inline. With a LIMIT, PostgreSQL
-- estimated a tiny row count and nested-looped over the window-function
-- subquery, recomputing a full-history sort once per output row (a 2000-row
-- browse took tens of seconds). Marking the catalog and the intermediate
-- rollups MATERIALIZED computes each once.

CREATE OR REPLACE VIEW analytics.v_daily_total AS
WITH line_totals AS (
    SELECT
        s.report_id,
        COALESCE(SUM(s.quantity) FILTER (
            WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
        ), 0) AS quantity,
        COALESCE(SUM(s.pre_tax_amount) FILTER (
            WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
        ), 0) AS pre_tax_amount,
        COALESCE(SUM(s.total_amount) FILTER (
            WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
        ), 0) AS total_amount,
        COALESCE(SUM(s.item_discounts) FILTER (
            WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
        ), 0) AS item_discounts,
        COALESCE(SUM(s.bill_discounts) FILTER (
            WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
        ), 0) AS bill_discounts,
        COUNT(*) FILTER (
            WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
        ) AS line_items
    FROM core.sale_line AS s
    GROUP BY s.report_id
),
order_totals AS (
    SELECT report_id, COUNT(*) AS orders
    FROM (
        SELECT DISTINCT s.report_id, s.order_id
        FROM core.sale_line AS s
        WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
    ) AS order_lines
    GROUP BY report_id
)
SELECT
    r.venue,
    r.business_date,
    COALESCE(lt.quantity, 0) AS quantity,
    COALESCE(lt.pre_tax_amount, 0) AS pre_tax_amount,
    COALESCE(lt.total_amount, 0) AS total_amount,
    COALESCE(lt.item_discounts, 0) AS item_discounts,
    COALESCE(lt.bill_discounts, 0) AS bill_discounts,
    COALESCE(ot.orders, 0) AS orders,
    COALESCE(lt.line_items, 0) AS line_items
FROM core.report AS r
LEFT JOIN line_totals AS lt ON lt.report_id = r.id
LEFT JOIN order_totals AS ot ON ot.report_id = r.id;

CREATE OR REPLACE VIEW analytics.v_daily_payment AS
WITH classified AS (
    SELECT
        p.report_id,
        p.line_number,
        p.bill_number,
        CASE
            WHEN lower(p.payment_method) = 'cash' THEN 'cash'
            WHEN p.transaction_number NOT IN ('', '-') THEN 'card'
            ELSE 'other'
        END AS tender_kind,
        p.applied_to_bill,
        p.tip,
        p.surcharges,
        p.payment_amount,
        p.cc_tip_out_to_house,
        p.cash_rounding,
        p.change_amount
    FROM core.payment_line AS p
),
line_totals AS (
    SELECT
        report_id,
        COUNT(line_number) AS payment_count,
        COUNT(*) FILTER (WHERE tender_kind = 'card') AS card_count,
        COUNT(*) FILTER (WHERE tender_kind = 'cash') AS cash_count,
        COUNT(*) FILTER (WHERE tender_kind = 'other') AS other_count,
        COALESCE(SUM(payment_amount), 0) AS payment_total,
        COALESCE(SUM(payment_amount) FILTER (
            WHERE tender_kind = 'card'
        ), 0) AS card_payment_total,
        COALESCE(SUM(payment_amount) FILTER (
            WHERE tender_kind = 'cash'
        ), 0) AS cash_payment_total,
        COALESCE(SUM(payment_amount) FILTER (
            WHERE tender_kind = 'other'
        ), 0) AS other_payment_total,
        COALESCE(SUM(applied_to_bill), 0) AS applied_to_bill,
        COALESCE(SUM(tip), 0) AS tips,
        COALESCE(SUM(surcharges), 0) AS surcharges,
        COALESCE(SUM(cc_tip_out_to_house), 0) AS cc_tip_out_to_house,
        COALESCE(SUM(cash_rounding), 0) AS cash_rounding,
        COALESCE(SUM(change_amount), 0) AS change_given
    FROM classified
    GROUP BY report_id
),
bill_totals AS (
    SELECT report_id, COUNT(*) AS distinct_bills
    FROM (
        SELECT DISTINCT p.report_id, p.bill_number
        FROM core.payment_line AS p
    ) AS bills
    GROUP BY report_id
)
SELECT
    r.venue,
    r.business_date,
    COALESCE(lt.payment_count, 0) AS payment_count,
    COALESCE(bt.distinct_bills, 0) AS distinct_bills,
    COALESCE(lt.card_count, 0) AS card_count,
    COALESCE(lt.cash_count, 0) AS cash_count,
    COALESCE(lt.other_count, 0) AS other_count,
    COALESCE(lt.payment_total, 0) AS payment_total,
    COALESCE(lt.card_payment_total, 0) AS card_payment_total,
    COALESCE(lt.cash_payment_total, 0) AS cash_payment_total,
    COALESCE(lt.other_payment_total, 0) AS other_payment_total,
    COALESCE(lt.applied_to_bill, 0) AS applied_to_bill,
    COALESCE(lt.tips, 0) AS tips,
    COALESCE(lt.surcharges, 0) AS surcharges,
    COALESCE(lt.cc_tip_out_to_house, 0) AS cc_tip_out_to_house,
    COALESCE(lt.cash_rounding, 0) AS cash_rounding,
    COALESCE(lt.change_given, 0) AS change_given
FROM core.payment_report AS r
LEFT JOIN line_totals AS lt ON lt.report_id = r.id
LEFT JOIN bill_totals AS bt ON bt.report_id = r.id;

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
weekly_item AS MATERIALIZED (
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
complete_weeks AS MATERIALIZED (
    SELECT venue, week_start
    FROM analytics.v_weekly_totals
    WHERE is_complete_week
),
item_catalog AS MATERIALIZED (
    SELECT venue, item_id, item_name
    FROM analytics.v_item_catalog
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
JOIN item_catalog AS c
    ON c.venue = w.venue
JOIN item_bounds AS b
    ON b.venue = c.venue AND b.item_id = c.item_id
LEFT JOIN weekly_item AS s
    ON s.venue = w.venue
    AND s.week_start = w.week_start
    AND s.item_id = c.item_id;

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
weekly_item AS MATERIALIZED (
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
complete_weeks AS MATERIALIZED (
    SELECT venue, week_start
    FROM analytics.v_weekly_totals
    WHERE is_complete_week
),
item_catalog AS MATERIALIZED (
    SELECT venue, item_id, item_name
    FROM analytics.v_item_catalog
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
JOIN item_catalog AS c
    ON c.venue = w.venue
JOIN item_bounds AS b
    ON b.venue = c.venue AND b.item_id = c.item_id
LEFT JOIN weekly_item AS s
    ON s.venue = w.venue
    AND s.week_start = w.week_start
    AND s.item_id = c.item_id;
