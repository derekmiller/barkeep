-- 003_daily_sales.sql
--
-- DESTRUCTIVE: replaces the retired weekly model with the daily detailed-sales
-- model. The weekly tables and their rows are dropped. Take a backup first.
--
-- Supersedes 001_schema.sql and 002_views.sql; those remain as historical
-- migrations so an existing database and a fresh one follow the same path.

-- The old weekly views must go before their base tables.
-- v_item_catalog is built on v_sales_current, so it must go first.
DROP VIEW IF EXISTS analytics.v_item_catalog;
DROP VIEW IF EXISTS analytics.v_weekly_totals;
DROP VIEW IF EXISTS analytics.v_weekly_item;
DROP VIEW IF EXISTS analytics.v_weekly_category;
DROP VIEW IF EXISTS analytics.v_sales_current;

DROP TABLE IF EXISTS core.report_summary;
DROP TABLE IF EXISTS core.sales_row;
DROP TABLE IF EXISTS core.report;

CREATE TABLE core.report (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    venue text NOT NULL,
    business_date date NOT NULL,
    filename text NOT NULL,
    content_sha256 text NOT NULL,
    parser_version text NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT report_business_date_unique UNIQUE (venue, business_date)
);

CREATE TABLE core.sale_line (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id bigint NOT NULL REFERENCES core.report (id) ON DELETE CASCADE,
    line_number integer NOT NULL,
    order_item_id text NOT NULL,
    order_id text NOT NULL,
    bill_number text NOT NULL,
    item_id text NOT NULL,
    item_name text NOT NULL,
    item_key text NOT NULL,
    short_name text NOT NULL,
    upc text NOT NULL,
    sales_category text NOT NULL,
    menu_group text NOT NULL,
    menu_group_id text NOT NULL,
    quantity numeric(14, 2) NOT NULL,
    pre_tax_amount numeric(14, 2) NOT NULL,
    total_amount numeric(14, 2) NOT NULL,
    item_discounts numeric(14, 2) NOT NULL,
    bill_discounts numeric(14, 2) NOT NULL,
    base_price numeric(14, 2) NOT NULL,
    actual_cost numeric(14, 2) NOT NULL,
    total_tax numeric(14, 2) NOT NULL,
    text_modifier_amount numeric(14, 2) NOT NULL,
    is_modifier boolean NOT NULL,
    is_voided boolean NOT NULL,
    course_number integer,
    default_course_number integer,
    paid_at timestamp,
    sent_at timestamp,
    server text NOT NULL,
    table_name text NOT NULL,
    party_name text NOT NULL,
    section_name text NOT NULL,
    order_type text NOT NULL,
    CONSTRAINT sale_line_order_item_unique UNIQUE (report_id, order_item_id)
);

CREATE INDEX sale_line_report_idx
    ON core.sale_line (report_id);
CREATE INDEX sale_line_item_idx
    ON core.sale_line (item_id);
CREATE INDEX sale_line_category_idx
    ON core.sale_line (sales_category);
CREATE INDEX sale_line_order_idx
    ON core.sale_line (report_id, order_id);
CREATE INDEX sale_line_server_idx
    ON core.sale_line (server);
CREATE INDEX sale_line_paid_at_idx
    ON core.sale_line (paid_at);
CREATE INDEX sale_line_nonvoid_idx
    ON core.sale_line (report_id) WHERE NOT is_voided;

CREATE TABLE core.report_summary (
    report_id bigint PRIMARY KEY REFERENCES core.report (id) ON DELETE CASCADE,
    label text NOT NULL,
    entries integer NOT NULL,
    quantity numeric(14, 2) NOT NULL,
    pre_tax_amount numeric(14, 2) NOT NULL,
    total_amount numeric(14, 2) NOT NULL,
    item_discounts numeric(14, 2) NOT NULL,
    bill_discounts numeric(14, 2) NOT NULL,
    base_price numeric(14, 2) NOT NULL,
    actual_cost numeric(14, 2) NOT NULL,
    total_tax numeric(14, 2) NOT NULL,
    text_modifier_amount numeric(14, 2) NOT NULL
);

-- Operational log: one date concept now replaces the weekly period columns.
ALTER TABLE core.ingest_log ADD COLUMN IF NOT EXISTS business_date date;
UPDATE core.ingest_log
SET business_date = period_start
WHERE business_date IS NULL AND period_start IS NOT NULL;
ALTER TABLE core.ingest_log DROP COLUMN IF EXISTS period_start;
ALTER TABLE core.ingest_log DROP COLUMN IF EXISTS period_end;

-- The public contract is the analytics schema. A BI login is added to this
-- group, which can read views but has no access to core.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_reader') THEN
        CREATE ROLE analytics_reader NOLOGIN;
    END IF;
    EXECUTE format('GRANT analytics_reader TO %I', current_user);
END
$$;

GRANT USAGE ON SCHEMA analytics TO analytics_reader;
REVOKE ALL ON SCHEMA core FROM analytics_reader;

-- ---------------------------------------------------------------------------
-- Line grain: every exported line, including fee and voided lines.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_sale_line AS
SELECT
    r.venue,
    r.business_date,
    r.filename,
    s.line_number,
    s.order_item_id,
    s.order_id,
    s.bill_number,
    s.item_id,
    s.item_name,
    s.item_key,
    s.short_name,
    s.upc,
    s.sales_category,
    s.menu_group AS menu_group_raw,
    regexp_replace(s.menu_group, '[[:space:]]+', ' ', 'g') AS menu_group,
    s.menu_group_id,
    s.quantity,
    s.pre_tax_amount,
    s.total_amount,
    s.item_discounts,
    s.bill_discounts,
    s.base_price,
    s.actual_cost,
    s.total_tax,
    s.text_modifier_amount,
    s.is_modifier,
    s.is_voided,
    s.course_number,
    s.default_course_number,
    s.paid_at,
    s.sent_at,
    s.server,
    s.table_name,
    s.party_name,
    s.section_name,
    s.order_type
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id;

-- ---------------------------------------------------------------------------
-- Daily sales views. Fees and voided lines are excluded from every aggregate,
-- but remain visible in v_sale_line.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_daily_total AS
SELECT
    r.venue,
    r.business_date,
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
    COUNT(DISTINCT s.order_id) FILTER (
        WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
    ) AS orders,
    COUNT(*) FILTER (
        WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
    ) AS line_items
FROM core.report AS r
LEFT JOIN core.sale_line AS s ON s.report_id = r.id
GROUP BY r.venue, r.business_date;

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
    COUNT(*) AS line_items
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id
WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
GROUP BY r.venue, r.business_date, s.item_id, s.sales_category;

CREATE OR REPLACE VIEW analytics.v_daily_category AS
SELECT
    r.venue,
    r.business_date,
    s.sales_category,
    SUM(s.quantity) AS quantity,
    SUM(s.pre_tax_amount) AS pre_tax_amount,
    SUM(s.total_amount) AS total_amount,
    SUM(s.item_discounts) AS item_discounts,
    SUM(s.bill_discounts) AS bill_discounts,
    COUNT(*) AS line_items
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id
WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
GROUP BY r.venue, r.business_date, s.sales_category;

CREATE OR REPLACE VIEW analytics.v_daily_server AS
SELECT
    r.venue,
    r.business_date,
    s.server,
    COUNT(DISTINCT s.order_id) AS orders,
    COUNT(*) AS line_items,
    SUM(s.quantity) AS quantity,
    SUM(s.pre_tax_amount) AS pre_tax_amount,
    SUM(s.total_amount) AS total_amount,
    SUM(s.item_discounts) AS item_discounts,
    SUM(s.bill_discounts) AS bill_discounts
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id
WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
GROUP BY r.venue, r.business_date, s.server;

CREATE OR REPLACE VIEW analytics.v_hourly_sales AS
WITH hourly AS (
    SELECT
        r.venue,
        r.business_date,
        CASE
            WHEN s.paid_at IS NULL THEN NULL
            WHEN s.paid_at::date > r.business_date
                THEN EXTRACT(HOUR FROM s.paid_at)::integer + 24
            ELSE EXTRACT(HOUR FROM s.paid_at)::integer
        END AS service_hour,
        s.order_id,
        s.quantity,
        s.pre_tax_amount,
        s.total_amount,
        s.item_discounts,
        s.bill_discounts
    FROM core.sale_line AS s
    JOIN core.report AS r ON r.id = s.report_id
    WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
)
SELECT
    venue,
    business_date,
    service_hour,
    COUNT(DISTINCT order_id) AS orders,
    COUNT(*) AS line_items,
    SUM(quantity) AS quantity,
    SUM(pre_tax_amount) AS pre_tax_amount,
    SUM(total_amount) AS total_amount,
    SUM(item_discounts) AS item_discounts,
    SUM(bill_discounts) AS bill_discounts
FROM hourly
GROUP BY venue, business_date, service_hour;

CREATE OR REPLACE VIEW analytics.v_order AS
SELECT
    r.venue,
    r.business_date,
    s.order_id,
    MAX(s.bill_number) AS bill_number,
    MAX(s.order_type) AS order_type,
    MAX(s.server) AS server,
    MIN(s.paid_at) AS first_paid_at,
    MAX(s.paid_at) AS last_paid_at,
    COUNT(*) AS line_items,
    SUM(s.quantity) AS quantity,
    SUM(s.pre_tax_amount) AS pre_tax_amount,
    SUM(s.total_amount) AS total_amount,
    SUM(s.item_discounts) AS item_discounts,
    SUM(s.bill_discounts) AS bill_discounts
FROM core.sale_line AS s
JOIN core.report AS r ON r.id = s.report_id
WHERE NOT s.is_voided AND s.sales_category <> 'Fees'
GROUP BY r.venue, r.business_date, s.order_id;

-- ---------------------------------------------------------------------------
-- Weekly and monthly rollups. Weeks start on Sunday to match the venue's
-- operations (and the retired weekly report). Completeness comes from loaded
-- reports, not the wall clock, so results are deterministic.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_weekly_totals AS
WITH daily AS (
    SELECT
        d.*,
        d.business_date - EXTRACT(DOW FROM d.business_date)::integer AS week_start
    FROM analytics.v_daily_total AS d
)
SELECT
    venue,
    week_start,
    week_start + 6 AS week_end,
    COUNT(*) AS days_with_reports,
    COUNT(*) = 7 AS is_complete_week,
    SUM(quantity) AS quantity,
    SUM(pre_tax_amount) AS pre_tax_amount,
    SUM(total_amount) AS total_amount,
    SUM(item_discounts) AS item_discounts,
    SUM(bill_discounts) AS bill_discounts,
    SUM(orders) AS orders,
    SUM(line_items) AS line_items
FROM daily
GROUP BY venue, week_start;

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
    COUNT(DISTINCT business_date) AS days_present
FROM daily
GROUP BY venue, week_start, item_id, sales_category;

CREATE OR REPLACE VIEW analytics.v_monthly_totals AS
WITH daily AS (
    SELECT
        d.*,
        DATE_TRUNC('month', d.business_date)::date AS month_start,
        (DATE_TRUNC('month', d.business_date)
            + INTERVAL '1 month - 1 day')::date AS month_end
    FROM analytics.v_daily_total AS d
)
SELECT
    venue,
    month_start,
    month_end,
    COUNT(*) AS days_with_reports,
    COUNT(*) = (month_end - month_start + 1) AS is_complete_month,
    SUM(quantity) AS quantity,
    SUM(pre_tax_amount) AS pre_tax_amount,
    SUM(total_amount) AS total_amount,
    SUM(item_discounts) AS item_discounts,
    SUM(bill_discounts) AS bill_discounts,
    SUM(orders) AS orders,
    SUM(line_items) AS line_items
FROM daily
GROUP BY venue, month_start, month_end;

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
    COUNT(DISTINCT business_date) AS days_present
FROM daily
GROUP BY venue, month_start, month_end, item_id, sales_category;

-- ---------------------------------------------------------------------------
-- Catalogs and item name history.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_item_catalog AS
WITH ranked AS (
    SELECT
        venue,
        item_id,
        item_name,
        item_key,
        sales_category,
        ROW_NUMBER() OVER (
            PARTITION BY venue, item_id
            ORDER BY business_date DESC, item_name
        ) AS row_number
    FROM analytics.v_sale_line
    WHERE NOT is_voided AND sales_category <> 'Fees'
)
SELECT venue, item_id, item_name, item_key, sales_category
FROM ranked
WHERE row_number = 1;

CREATE OR REPLACE VIEW analytics.v_item_name_history AS
SELECT
    venue,
    item_id,
    item_name,
    MIN(business_date) AS first_seen,
    MAX(business_date) AS last_seen,
    COUNT(*) AS line_items
FROM analytics.v_sale_line
WHERE NOT is_voided AND sales_category <> 'Fees'
GROUP BY venue, item_id, item_name;

-- ---------------------------------------------------------------------------
-- Read-only access for any BI tool.
-- ---------------------------------------------------------------------------

GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO analytics_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics
    GRANT SELECT ON TABLES TO analytics_reader;

COMMENT ON VIEW analytics.v_sale_line IS
    'Every exported line, including fee and voided lines. Fee/void detail lives here only.';
COMMENT ON VIEW analytics.v_daily_total IS
    'Daily sales totals excluding fee and voided lines. Includes zero-sales report days.';
COMMENT ON VIEW analytics.v_daily_item IS
    'Daily item totals excluding fee and voided lines. Grouped by stable item_id.';
COMMENT ON VIEW analytics.v_daily_category IS
    'Daily sales-category totals excluding fee and voided lines.';
COMMENT ON VIEW analytics.v_daily_server IS
    'Daily sales and order counts per server, excluding fee and voided lines.';
COMMENT ON VIEW analytics.v_hourly_sales IS
    'Sales by business date and service hour; post-midnight hours run 24-47.';
COMMENT ON VIEW analytics.v_order IS
    'Order-grain totals excluding fee and voided lines, keyed by order_id.';
COMMENT ON VIEW analytics.v_weekly_totals IS
    'Sunday-start weekly totals. is_complete_week is based on loaded reports.';
COMMENT ON VIEW analytics.v_weekly_item IS
    'Sunday-start weekly item totals excluding fee and voided lines.';
COMMENT ON VIEW analytics.v_monthly_totals IS
    'Calendar-month totals. is_complete_month is based on loaded reports.';
COMMENT ON VIEW analytics.v_monthly_item IS
    'Calendar-month item totals excluding fee and voided lines.';
COMMENT ON VIEW analytics.v_item_catalog IS
    'Latest display name per stable item_id, excluding fee and voided lines.';
COMMENT ON VIEW analytics.v_item_name_history IS
    'Every item_id/name pair with first/last seen dates, for rename auditing.';

COMMENT ON COLUMN analytics.v_sale_line.menu_group_raw IS
    'Raw menu group, including embedded newlines.';
COMMENT ON COLUMN analytics.v_sale_line.menu_group IS
    'Menu group with whitespace runs collapsed to single spaces, for display.';
COMMENT ON COLUMN analytics.v_sale_line.pre_tax_amount IS
    'Revenue before tax. This is the reliable sales figure, not base_price.';
COMMENT ON COLUMN analytics.v_sale_line.base_price IS
    'Exported list-price metadata. Not a line total; do not derive revenue from it.';
COMMENT ON COLUMN analytics.v_sale_line.quantity IS
    'Exported line quantity. Void and refund semantics are not netted here.';
COMMENT ON COLUMN analytics.v_sale_line.is_voided IS
    'Voided line. Retained in v_sale_line and excluded from every aggregate view.';
COMMENT ON COLUMN analytics.v_sale_line.is_modifier IS
    'Priced modifier/add-on line. These are additive, not duplicates of a parent.';
