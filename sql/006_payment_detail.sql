-- 006_payment_detail.sql
--
-- Adds the payments detail report family. This is additive: the daily
-- detailed-sales tables (core.report, core.sale_line) and every sales view are
-- untouched, so a sales report and a payments report may coexist for one
-- (venue, business_date).
--
-- The export's "Name" column is a display label and may be odd ("Unknown
-- Payment Type"). Card/cash classification is therefore derived in the views
-- from whether a transaction reference is present, not from the label.

CREATE TABLE core.payment_report (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    venue text NOT NULL,
    business_date date NOT NULL,
    filename text NOT NULL,
    content_sha256 text NOT NULL,
    parser_version text NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT payment_report_unique UNIQUE (venue, business_date)
);

CREATE TABLE core.payment_line (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_id bigint NOT NULL
        REFERENCES core.payment_report (id) ON DELETE CASCADE,
    line_number integer NOT NULL,
    payment_method text NOT NULL,
    transaction_number text NOT NULL,
    auth_number text NOT NULL,
    applied_to_bill numeric(14, 2) NOT NULL,
    tip numeric(14, 2) NOT NULL,
    surcharges numeric(14, 2) NOT NULL,
    payment_amount numeric(14, 2) NOT NULL,
    cc_tip_out_to_house numeric(14, 2) NOT NULL,
    cash_rounding numeric(14, 2) NOT NULL,
    change_amount numeric(14, 2) NOT NULL,
    payment_type text NOT NULL,
    subtotal_with_tax numeric(14, 2) NOT NULL,
    gratuity numeric(14, 2) NOT NULL,
    bill_date timestamp,
    bill_number text NOT NULL,
    order_number text NOT NULL,
    staff text NOT NULL,
    CONSTRAINT payment_line_number_unique UNIQUE (report_id, line_number)
);

CREATE INDEX payment_line_report_idx
    ON core.payment_line (report_id);
CREATE INDEX payment_line_method_idx
    ON core.payment_line (payment_method);
CREATE INDEX payment_line_bill_date_idx
    ON core.payment_line (bill_date);
CREATE INDEX payment_line_bill_idx
    ON core.payment_line (bill_number);
CREATE INDEX payment_line_staff_idx
    ON core.payment_line (staff);
CREATE INDEX payment_line_transaction_idx
    ON core.payment_line (transaction_number)
    WHERE transaction_number NOT IN ('', '-');

CREATE TABLE core.payment_report_summary (
    report_id bigint PRIMARY KEY
        REFERENCES core.payment_report (id) ON DELETE CASCADE,
    label text NOT NULL,
    entries integer NOT NULL,
    applied_to_bill numeric(14, 2) NOT NULL,
    tip numeric(14, 2) NOT NULL,
    surcharges numeric(14, 2) NOT NULL,
    payment_amount numeric(14, 2) NOT NULL,
    cc_tip_out_to_house numeric(14, 2) NOT NULL,
    cash_rounding numeric(14, 2) NOT NULL,
    change_amount numeric(14, 2) NOT NULL
);

-- ---------------------------------------------------------------------------
-- Line grain: every payment (tender) line, including partial payments.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW analytics.v_payment_line AS
WITH classified AS (
    SELECT
        r.venue,
        r.business_date,
        r.filename,
        p.line_number,
        p.payment_method,
        p.transaction_number,
        p.auth_number,
        p.applied_to_bill,
        p.tip,
        p.surcharges,
        p.payment_amount,
        p.cc_tip_out_to_house,
        p.cash_rounding,
        p.change_amount,
        p.payment_type,
        p.subtotal_with_tax,
        p.gratuity,
        p.bill_date,
        p.bill_number,
        p.order_number,
        p.staff,
        CASE
            -- A cash payment may carry a weird label but is named Cash; keep it
            -- cash even if it somehow also has a reference.
            WHEN lower(p.payment_method) = 'cash' THEN 'cash'
            -- A transaction reference means an electronic/card tender. This is
            -- what makes "Unknown Payment Type" count as a card.
            WHEN p.transaction_number NOT IN ('', '-') THEN 'card'
            ELSE 'other'
        END AS tender_kind
    FROM core.payment_line AS p
    JOIN core.payment_report AS r ON r.id = p.report_id
)
SELECT classified.*, (tender_kind = 'card') AS is_card
FROM classified;

-- ---------------------------------------------------------------------------
-- Daily payment totals: one row per venue + business date.
-- ---------------------------------------------------------------------------

-- The report table is the spine, so a day with a payments report but no tender
-- lines still appears with zero counts rather than vanishing, matching
-- v_daily_total on the sales side.
CREATE OR REPLACE VIEW analytics.v_daily_payment AS
SELECT
    r.venue,
    r.business_date,
    COUNT(l.line_number) AS payment_count,
    COUNT(DISTINCT l.bill_number) AS distinct_bills,
    COUNT(l.line_number) FILTER (WHERE l.tender_kind = 'card') AS card_count,
    COUNT(l.line_number) FILTER (WHERE l.tender_kind = 'cash') AS cash_count,
    COUNT(l.line_number) FILTER (WHERE l.tender_kind = 'other') AS other_count,
    COALESCE(SUM(l.payment_amount), 0) AS payment_total,
    COALESCE(SUM(l.payment_amount) FILTER (
        WHERE l.tender_kind = 'card'
    ), 0) AS card_payment_total,
    COALESCE(SUM(l.payment_amount) FILTER (
        WHERE l.tender_kind = 'cash'
    ), 0) AS cash_payment_total,
    COALESCE(SUM(l.payment_amount) FILTER (
        WHERE l.tender_kind = 'other'
    ), 0) AS other_payment_total,
    COALESCE(SUM(l.applied_to_bill), 0) AS applied_to_bill,
    COALESCE(SUM(l.tip), 0) AS tips,
    COALESCE(SUM(l.surcharges), 0) AS surcharges,
    COALESCE(SUM(l.cc_tip_out_to_house), 0) AS cc_tip_out_to_house,
    COALESCE(SUM(l.cash_rounding), 0) AS cash_rounding,
    COALESCE(SUM(l.change_amount), 0) AS change_given
FROM core.payment_report AS r
LEFT JOIN analytics.v_payment_line AS l
    ON l.venue = r.venue AND l.business_date = r.business_date
GROUP BY r.venue, r.business_date;

-- ---------------------------------------------------------------------------
-- Per-method totals: answers "which cards were used and how much each took".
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
    SUM(change_amount) AS change_given
FROM analytics.v_payment_line
GROUP BY venue, business_date, payment_method, tender_kind;

-- ---------------------------------------------------------------------------
-- Read-only access for any BI tool.
-- ---------------------------------------------------------------------------

GRANT SELECT ON analytics.v_payment_line TO analytics_reader;
GRANT SELECT ON analytics.v_daily_payment TO analytics_reader;
GRANT SELECT ON analytics.v_daily_payment_method TO analytics_reader;

COMMENT ON VIEW analytics.v_payment_line IS
    'Every payments-detail line. tender_kind is derived from the transaction reference, not the display name.';
COMMENT ON VIEW analytics.v_daily_payment IS
    'Per-day payment counts and money, split into card/cash/other. payment_count counts tender lines; distinct_bills counts bills.';
COMMENT ON VIEW analytics.v_daily_payment_method IS
    'Per-day, per-payment-method counts and money. Use this to see which cards were used.';

COMMENT ON COLUMN analytics.v_payment_line.tender_kind IS
    'cash when the method is named Cash, card when a transaction reference is present, otherwise other.';
COMMENT ON COLUMN analytics.v_payment_line.is_card IS
    'True when tender_kind = card. Derived from the transaction reference so a mislabelled card still counts.';
COMMENT ON COLUMN analytics.v_payment_line.payment_amount IS
    'Tendered amount. Not assumed to equal applied_to_bill + tip + surcharges; cash rounding and change are separate.';
COMMENT ON COLUMN analytics.v_daily_payment.payment_count IS
    'Number of tender lines, so a split/partial payment counts once per line.';
COMMENT ON COLUMN analytics.v_daily_payment.distinct_bills IS
    'Number of distinct bills paid that day, regardless of how many tender lines each used.';
