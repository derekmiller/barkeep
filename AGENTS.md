# AGENTS.md — barkeep

## 1. What this project is

A pipeline library that turns TouchBistro daily CSV exports into queryable
Postgres data. Two report families are supported: the daily `DetailedSales`
line export and the `Payments(Detail)` tender export.

    TouchBistro scheduled report (email, CSV attachment)
        -> barkeep.ingest      IMAP poller
        -> barkeep.parser      pure CSV -> typed sale lines / payment lines
        -> barkeep.loader      idempotent Postgres replace
        -> analytics views
        -> Metabase / any other BI tool

The parser remains a pure function. Database, email, and scheduling concerns live
in separate packages and never leak into `barkeep.parser`.

The retired weekly `SalesByMenuItem` report is gone. Migration `003` drops its
tables and views permanently; weekly and monthly **analytics rollups** are now
derived from the daily line grain.

### Naming and layout

The project is called **`barkeep`**. The TouchBistro format is confined to the
parsing modules; it must not leak into package names, module names, or public API
names. The literal report names `DetailedSales` and `Payments(Detail)` appear
only in the filename matcher (and the corresponding header constants).

```
barkeep/
├── AGENTS.md
├── pyproject.toml
├── compose.yaml
├── compose.metabase.yaml
├── compose.dev.yaml
├── .env.example
├── docs/
│   └── analytics-contract.md
├── sql/
│   ├── 001_schema.sql       # historical weekly (do not edit)
│   ├── 002_views.sql        # historical weekly (do not edit)
│   ├── 003_daily_sales.sql  # drops weekly, defines daily model + views
│   ├── 004_prune_weekly_ingest_log.sql
│   ├── 005_bi_login.sql
│   └── 006_payment_detail.sql  # payments detail model + views
├── src/barkeep/
│   ├── __init__.py
│   ├── parser/
│   │   ├── __init__.py      # public API
│   │   ├── errors.py        # exception hierarchy
│   │   ├── models.py        # ParseResult, SaleLine, PaymentLine, ...
│   │   ├── filename.py      # filename contracts -> venue + business_date
│   │   ├── money.py         # Decimal parsing (comma-safe)
│   │   ├── normalise.py     # item_key normalisation
│   │   ├── parse.py         # parse_csv(), parse_report() dispatcher
│   │   └── payments.py      # parse_payments_csv()
│   ├── loader/
│   │   ├── __init__.py
│   │   ├── db.py
│   │   ├── errors.py        # LoaderError, ReportRejected
│   │   ├── load.py
│   │   ├── migrate.py
│   │   ├── secrets.py
│   │   └── venues.py
│   └── ingest/
│       ├── __init__.py
│       ├── __main__.py
│       ├── attachments.py
│       └── imap.py
└── tests/
    ├── fixtures/
    │   ├── Example_Venue-DetailedSales-2026-11-17-2026-11-17.csv
    │   ├── Example_Venue-DetailedSales-2026-11-18-2026-11-18.csv
    │   └── Example_Venue-Payments(Detail)-2026-11-19-2026-11-19.csv
    ├── parser/
    │   ├── test_parse.py
    │   ├── test_payments.py
    │   └── test_corpus.py
    ├── loader/
    │   └── test_load.py
    └── ingest/
        ├── test_attachments.py
        └── test_imap.py
```

Rules that follow from this:
- Parser import path is `from barkeep.parser import parse_csv`.
- `barkeep.parser` must not import `psycopg`, `barkeep.loader`, or
  `barkeep.ingest`. Dependencies flow one way: parser <- loader <- ingest.
- Do not name anything `touchbistro_*`. Vendor-specific knowledge lives in the
  parser's behaviour, documented in this file — not in identifiers.
- `pyproject.toml` project name is `barkeep`, package directory `src/barkeep/`.
- Database dependencies belong in the `loader` optional extra. The parser keeps
  zero third-party dependencies.

## 2. Non-negotiable architecture rules

- `parse_csv(data: bytes, filename: str) -> ParseResult` — pure. Same input,
  same output, no side effects, no I/O, no global state, no clock reads.
- `parse_payments_csv(data: bytes, filename: str) -> PaymentsParseResult` —
  pure, with the same rules for the payments detail export.
  `parse_report(data, filename)` dispatches on the filename and is the loader's
  single entry point.
- `is_report_filename` / `parse_report_filename` cover **both** report families.
  A filename that matches neither is not a report and is ignored by directory
  scans.
- `barkeep.parser` must not import `psycopg`, `barkeep.loader`,
  `barkeep.ingest`, any network library, or any scheduler.
- Do **not** call `datetime.date.today()` or `datetime.now()` anywhere in the
  parser. The business date comes only from the filename; timestamps are read
  verbatim from the file.
- Money and quantities are `decimal.Decimal`. **Never `float`**, anywhere.
- Return results; do not mutate inputs.
- Raise a specific exception subclass on bad input. Never return `None` to
  signal failure. Never silently skip a row that fails to parse.
- Loading must be idempotent and transactional: identical bytes are skipped,
  changed bytes for an existing day replace that day atomically, and a failed
  load never leaves a partial report behind.

## 3. Filename contracts

Two report families are supported, each a daily report with one business date:

    {venue}-DetailedSales-{YYYY-MM-DD}-{YYYY-MM-DD}.csv
    {venue}-Payments(Detail)-{YYYY-MM-DD}-{YYYY-MM-DD}.csv

Examples:

    Bay_Horse_Tavern-DetailedSales-2026-12-07-2026-12-07.csv
    -> venue = "Bay_Horse_Tavern", business_date = 2026-12-07

    Bay_Horse_Tavern-Payments(Detail)-2026-12-14-2026-12-14.csv
    -> venue = "Bay_Horse_Tavern", business_date = 2026-12-14

Rules:
- Neither CSV contains a date column. The business date comes only from the
  filename.
- Both filename dates must be equal. A range is not a daily report; raise
  `FilenameParseError`.
- If the filename does not match either contract, raise `FilenameParseError`.
  Do not guess.
- The report name is matched case-insensitively and the `.csv` suffix too; the
  scheduled export names the location id (`54011-DetailedSales-…`) and a manual
  web export names the venue.
- Only the `Payments(Detail)` variant is supported. A `Payments(Summary)` export
  is a different grain and is **not** accepted; it matches no contract and is
  ignored by directory scans.
- `parse_report_filename` returns `(venue, business_date, kind)`;
  `is_report_filename` accepts either family; `is_payments_filename` accepts the
  payments family. `is_legacy_report_filename` detects the retired
  `SalesByMenuItem` name.

## 4. CSV formats

### 4.1 Daily detailed-sales CSV format

- UTF-8, comma-delimited, fields quoted as needed. One header: exactly 30
  columns, matched positionally by name in `HEADER` (`parse.py`):

  ```
  Sales Category, Menu Group, Menu Group ID, Menu Item,
  Short Name (Menu item), Menu Item ID, UPC, Quantity,
  Course Number, Default Course Number, Order Item ID,
  Is Menu Item Modifier, Text Modifier Amount, Pre-tax Amount,
  Total Amount, Item Discounts, Bill Discounts, Is Voided,
  Base Price, Actual Cost, Paid Time, Sent Time, Order ID,
  Bill Number, Total Tax, Server, Table Name, Party Name,
  Section Name, Order Type
  ```

- The header must match `HEADER` exactly; reordered, missing, or extra columns
  raise `FormatError`.
- `Menu Group` can contain an embedded newline inside its quoted field. Read with
  the `csv` module. Never `split(",")` or `splitlines()` on raw text.
- `Sales Category` is trimmed. `item_name`, `menu_group`, and other display
  fields stay verbatim.
- Blank padding lines (e.g. a trailing `\n\n`) are ignored; a row with the wrong
  width raises `RowParseError`.

### 4.2 Payments detail CSV format

- UTF-8, comma-delimited, one header: exactly 17 columns, matched positionally
  by name in `PAYMENT_DETAIL_HEADER` (`payments.py`):

  ```
  Name, Transaction Number, Auth Number, Applied to Bill, Tip,
  Surcharges, Payment Amount, CC Tip Out to House, Cash Rounding,
  Change, Type, Subtotal with Tax, Gratuity, Bill Date,
  Bill Number, Order Number, Staff
  ```

- Grain is one **tender line**, including each half of a split/partial payment.
  `Bill Number` and `Order Number` are therefore not unique within a file.
- `Name` is stored verbatim. It is a display label and can be odd or wrong
  (`Unknown Payment Type` appears in real exports); never classify a line as a
  card from it.
- `Transaction Number` and `Auth Number` are stored verbatim, including the
  export's `-` placeholder used for cash.
- All money columns are `Decimal` (comma- and `$`-safe). There is **no** per-row
  arithmetic identity: `Payment Amount` is the tendered amount and `Change` /
  `Cash Rounding` are separate columns.
- `Type` is stored verbatim and is not a closed set (`Full Payment`,
  `Partial Payment`, …).
- `Bill Date` is a naive venue-local timestamp; empty is allowed. A bill date
  outside the business date and the following calendar day emits a warning.
- The trailing `REPORT SUMMARY (N entries)` row is cross-checked and excluded
  from rows. `N` must equal `len(rows)`, and these seven columns must equal the
  body sums exactly: `Applied to Bill`, `Tip`, `Surcharges`, `Payment Amount`,
  `CC Tip Out to House`, `Cash Rounding`, `Change`. `Subtotal with Tax` and
  `Gratuity` are **not** totalled by the export and are not summary-checked.
- A repeated non-`-` transaction number emits a warning (a split tender may
  legitimately reuse one) rather than rejecting the file.

Card/cash classification is **not** a parser decision. The views derive it from
the presence of a transaction reference (see §14.1).

## 5. Hard invariants

### 5.1 The summary row must be excluded
The final row is a totals row labelled `REPORT SUMMARY (N entries)` in the
`Sales Category` column. Its numeric columns are totals of every row above it.
Keep it in `ParseResult.summary`; never put it in `ParseResult.rows`.

Every body-row total is checked against the summary: `quantity`,
`pre_tax_amount`, `total_amount`, `item_discounts`, `bill_discounts`,
`base_price`, `actual_cost`, `total_tax`, and `text_modifier_amount`. The
`entries` count stated in the label is checked against `len(rows)` too, because
it is the only thing that notices a zero-valued row lost between body and
totals. Any mismatch raises `IntegrityError`.

The parser accepts a file with no summary row (`summary is None`); the loader
rejects it (`ReportRejected`).

### 5.2 Thousands separators
Body-row numbers (`Quantity`, `Pre-tax Amount`, `Base Price`, …) and summary
totals can contain commas: `1,177.00`, `1,502.56`. Strip commas and `$`
unconditionally before `Decimal`.

### 5.3 There is no arithmetic identity
Unlike the weekly report, daily detail does **not** satisfy
`base_price * quantity - discounts = pre_tax_amount`. `Base Price` is list-price
metadata and is inherited from the parent for modifier lines; the charged
amount can differ (e.g. a well drink with a discount). Do **not** assert any
per-row money identity. Store `base_price` and never derive revenue from it.

### 5.4 Revenue columns
`pre_tax_amount` and `total_amount` are the reliable sales figures. `Base Price`
is **not** gross revenue. `Total Tax`, `Actual Cost`, and `Text Modifier Amount`
are parsed and stored but are `0.00` in observed exports; do not assume they are
always zero.

### 5.5 Fees and voids
- `Sales Category = 'Fees'` rows (e.g. `Credit Card Fee`) are real lines. Store
  them. They appear only in `v_sale_line`.
- `Is Voided = Yes` rows are retained. They appear only in `v_sale_line`.
- Every aggregate view excludes both fee and voided lines.

### 5.6 Modifiers
`Is Menu Item Modifier = Yes` rows are additive priced add-ons, **not**
duplicates of their parent. Store and include them; do not roll them up.

## 6. Quantity semantics

`Quantity` is the exported line quantity, gross of refunds and void marks.
Voided lines keep their quantity; do not net them into a sold total. If a net
figure is ever needed it must be derived and labelled, never silently.

## 7. Item identity and renaming

### 7.1 `Menu Item ID` is the stable identifier
The export carries a `Menu Item ID`. Group by it, never by display name.
`item_name` is a display string that can be renamed mid-history; a rename does
not change history because the ID is stable.

### 7.2 The same item appears on many lines
An item is reported once per line rung, so one `item_id` has many rows per day.
The natural key of a line is `order_item_id`, which is unique within a report;
the loader enforces `(report_id, order_item_id)` uniqueness.

### 7.3 Do NOT auto-merge or fuzzy-match names
Different products can look similar (`Alpha Lager` vs `Alpha Lager - Pint`,
`Rye's Bitter` vs `Rye’s - Pint`). The parser does not merge names and does not
strip size suffixes. Rename resolution is out of scope; `v_item_name_history`
lets a human audit it.

### 7.4 What the parser MUST do
Emit both:
- `item_name` — verbatim, no case changes.
- `item_key` — normalised comparison key: Unicode **NFC**; curly apostrophes
  (U+2019, U+2018) mapped to ASCII `'`; whitespace collapsed and trimmed;
  otherwise unchanged. Do not lowercase; do not strip accents.

Apply the same whitespace-collapsing key normalisation to `menu_group` only in
the view; keep the raw value in `menu_group`.

### 7.5 Non-ASCII names are expected
`Café Blanco` keeps its é in `item_key`. `item_key` is a comparison key, not an
ASCII slug.

## 8. `menu_group` is unreliable

`menu_group` reflects how staff rang an item, not what it is. Do not validate
category against it, do not derive a hierarchy, and do not build a rollup on it.
Store it raw (it may contain a newline); `v_sale_line` exposes both
`menu_group_raw` and a whitespace-collapsed `menu_group` for display.

`sales_category` is usually `Alcohol`, `NA Drinks`, `Food`, or `Fees`, but it is
not a closed set. Trim and store as-is; do not reject or remap unknown values.

## 9. Data model

`src/barkeep/parser/models.py`:

```python
@dataclass(frozen=True)
class SaleLine:
    line_number: int
    order_item_id: str
    order_id: str
    bill_number: str
    item_id: str          # stable Menu Item ID
    item_name: str        # verbatim display string
    item_key: str         # normalised comparison key
    short_name: str
    upc: str
    sales_category: str   # trimmed; Fees lines included
    menu_group: str       # raw, may contain newline
    menu_group_id: str
    quantity: Decimal
    pre_tax_amount: Decimal
    total_amount: Decimal
    item_discounts: Decimal
    bill_discounts: Decimal
    base_price: Decimal   # metadata only, not revenue
    actual_cost: Decimal
    total_tax: Decimal
    text_modifier_amount: Decimal
    is_modifier: bool
    is_voided: bool
    course_number: int | None
    default_course_number: int | None
    paid_at: datetime | None
    sent_at: datetime | None
    server: str
    table_name: str
    party_name: str
    section_name: str
    order_type: str

@dataclass(frozen=True)
class DailySummary:
    label: str
    entries: int
    quantity: Decimal
    pre_tax_amount: Decimal
    total_amount: Decimal
    item_discounts: Decimal
    bill_discounts: Decimal
    base_price: Decimal
    actual_cost: Decimal
    total_tax: Decimal
    text_modifier_amount: Decimal

@dataclass(frozen=True)
class ParseResult:
    venue: str
    business_date: date
    rows: list[SaleLine]
    summary: DailySummary | None
    warnings: list[str]
```

`parse_csv` emits a warning when a line's `Paid Time` is outside the business
date and the following calendar day. Post-midnight paid times are valid and do
not warn.

Payments detail models (`src/barkeep/parser/models.py`):

```python
@dataclass(frozen=True)
class PaymentLine:
    line_number: int
    payment_method: str        # export "Name", verbatim
    transaction_number: str    # verbatim, "-" for cash
    auth_number: str           # verbatim, "-" for cash
    applied_to_bill: Decimal
    tip: Decimal
    surcharges: Decimal
    payment_amount: Decimal
    cc_tip_out_to_house: Decimal
    cash_rounding: Decimal
    change_amount: Decimal
    payment_type: str          # export "Type", verbatim
    subtotal_with_tax: Decimal
    gratuity: Decimal
    bill_date: datetime | None
    bill_number: str
    order_number: str
    staff: str

@dataclass(frozen=True)
class PaymentSummary:
    label: str
    entries: int
    applied_to_bill: Decimal
    tip: Decimal
    surcharges: Decimal
    payment_amount: Decimal
    cc_tip_out_to_house: Decimal
    cash_rounding: Decimal
    change_amount: Decimal

@dataclass(frozen=True)
class PaymentsParseResult:
    venue: str
    business_date: date
    rows: list[PaymentLine]
    summary: PaymentSummary | None
    warnings: list[str]
```

`is_card_transaction(transaction_number)` is the shared rule: true when the
value is neither empty nor `-`. The parser does not store a card flag; the
views derive it so the rule lives in one place.

## 10. Fixtures and golden values

Three synthetic fixtures live in `tests/fixtures/`. Every name, date, and amount
is fabricated.

### Fixture A — `Example_Venue-DetailedSales-2026-11-17-2026-11-17.csv`

| Field | Value |
|---|---|
| venue | `Example_Venue` |
| business_date | `2026-11-17` |
| body rows | `5` |
| distinct item IDs | `5` |
| sum(quantity) | `8.00` |
| sum(pre_tax_amount) | `42.75` |
| sum(total_amount) | `42.75` |
| sum(item_discounts) | `2.00` |
| summary entries | `5` |

Rows exercise: two lines sharing one order, a modifier line with a
post-midnight `Paid Time` (`00:30`), a curly-apostrophe name, and an accented
name.

### Fixture B — `Example_Venue-DetailedSales-2026-11-18-2026-11-18.csv`

| Field | Value |
|---|---|
| venue | `Example_Venue` |
| business_date | `2026-11-18` |
| body rows | `5` |
| sum(quantity) | `1,182.00` |
| sum(pre_tax_amount) | `1,195.66` |
| sum(item_discounts) | `12.00` |

Rows exercise: a fee line (`Credit Card Fee`), a voided line (`Old Fashioned`),
a fully discounted zero-net line, a discounted line whose `base_price` exceeds
`pre_tax_amount`, a `menu_group` with an embedded newline, a thousands separator
in a body-row quantity (`1,177.00`), and a post-midnight paid time (`01:15`).

### Fixture C — `Example_Venue-Payments(Detail)-2026-11-19-2026-11-19.csv`

| Field | Value |
|---|---|
| venue | `Example_Venue` |
| business_date | `2026-11-19` |
| body rows | `6` |
| sum(applied_to_bill) | `67.50` |
| sum(tip) | `5.00` |
| sum(payment_amount) | `72.50` |
| sum(change) | `2.00` |
| summary entries | `6` |
| card lines | `3` |
| cash lines | `3` |
| distinct bills | `5` |

Rows exercise: a full card payment, a cash payment with change, a bill paid with
two partial cash lines, an `Unknown Payment Type` line carrying a transaction
number (so it classifies as a card), a second card brand, and a post-midnight
`Bill Date` (`00:30`). No warnings.

## 11. Testing requirements

- Use `pytest`. Use `Decimal`, never `float`, in assertions.
- Cover at minimum:
  1. Both fixtures parse; golden values match.
  2. Summary row excluded; entry-count and every totalled column mismatch raise
     `IntegrityError`.
  3. Duplicate `Order Item ID` within a file raises `IntegrityError`.
  4. Embedded newline in `menu_group` parses as one field.
  5. Thousands separators parse in body and summary.
  6. `is_modifier` and `is_voided` are parsed; fee category is preserved.
  7. `item_key` folds U+2019 but preserves accents in `item_name`.
  8. Malformed, multi-day, and invalid-date filenames raise
     `FilenameParseError`.
  9. Reordered/missing header raises `FormatError`; wrong row width raises
     `RowParseError`; non-finite numbers raise `RowParseError`.
  10. Post-midnight paid time does not warn; a far-out date does.
  11. Loader: idempotent skip, atomic replace, summaryless rejection, weekly
      files ignored, uppercase suffix accepted, venue aliases collapse identity,
      DB errors surface as `LoaderError`, `analytics_reader` reads views but not
      `core`, `metabase_reader` is a login with that same boundary, aggregate
      views exclude fees and voids, hourly hours run 24–47,
      weekly/monthly completeness flags derive from loaded days.
  12. Payments: fixture parses with golden values; summary entry-count and every
      totalled column mismatch raise `IntegrityError`; duplicate summary raises;
      a weirdly named line with a transaction reference is classified as a card;
      a repeated transaction number and an out-of-window bill date warn but do
      not fail; a `Payments(Summary)` filename is not a report; a payments
      report and a sales report coexist for one day; payments views split
      card/cash/other and per-method totals; the analytics boundary covers the
      payment views.

- Run both suites after every change and report actual output. Do not claim
  passing tests without pasting the run. The `-m db` suite needs a Postgres
  container and `DATABASE_URL`.

## 12. Style

- Python 3.11+. Type hints everywhere. `from __future__ import annotations`.
- `dataclasses` frozen where given.
- Docstrings on public functions and dataclasses.
- Parser exceptions in `parser/errors.py`: `ParseError` (base),
  `FilenameParseError`, `FormatError`, `IntegrityError`, `RowParseError`.
  Loader failures: `loader.errors.LoaderError`, `ReportRejected`.
- Parser helpers are small and pure under `src/barkeep/parser/`.
- The parser has no third-party dependencies. `psycopg[binary]` is only in the
  `loader`/`dev` extras and must never be imported by the parser.
- Dependency direction is one-way: `parser <- loader <- ingest`.

## 13. Loader and idempotency

### 13.1 Daily ingestion
- The parser parses any valid report; the loader owns policy.
- `load_file` dispatches on the report family: a daily detailed-sales export
  loads into `core.report`/`core.sale_line`, a payments detail export into
  `core.payment_report`/`core.payment_line`.
- `load_file` always rejects a report with no `REPORT SUMMARY` row with
  `ReportRejected`, recorded as `failed` in `core.ingest_log` with its identity
  and hash; nothing is loaded.

### 13.2 Report identity and replacement
- Report identity is `(venue, business_date)` within **each family** — **not**
  the filename. A sales report and a payments report may share one day.
- SHA-256 the raw bytes. Same identity + same hash = `skipped` no-op.
- Same identity + different hash = `replaced`: delete that report's line rows
  and summary row, update the report metadata, insert the new rows, in one
  transaction.
- A new identity is a `loaded` insert.
- The whole load runs inside `with conn.transaction():`. A failure rolls back.
- Concurrent loads of one date are serialised with an advisory xact lock whose
  key includes the family.
- `BARKEEP_VENUE_ALIASES` (`"54011=Bay_Horse_Tavern[,from=to]"`) is applied after
  parsing and before identity: a manual web export names the venue, the
  scheduled attachment names the location id. Explicit configuration only; the
  parser still reports the filename venue verbatim. Malformed aliases,
  self-maps, and cycles raise `LoaderError`.

### 13.3 Row identity
- A sales line's natural key is `order_item_id` within one report, enforced by
  `core.sale_line` and by the parser, which raises `IntegrityError` on
  duplicates.
- A payment line's stored key is `(report_id, line_number)`; `Bill Number` and
  `Order Number` are **not** unique because a bill can be paid with two partial
  lines.

### 13.4 Ingest log
- `core.ingest_log` is append-only: `loaded`, `replaced`, `skipped`, `failed`,
  plus filename, hash, parser version, and optional message.
- `load_directory` continues after a failure, recording each via
  `record_failure`. It attempts only filenames matching a supported report
  contract; anything else (the retired weekly format, a `Payments(Summary)`
  export, an arbitrary CSV) is ignored rather than logged.

### 13.5 Migrations
- Numbered SQL files in `sql/`, applied in filename order by
  `barkeep.loader.migrate`. Applied filenames are recorded in
  `public.schema_migrations`; each file runs in its own transaction.
- No Alembic. Add a new numbered file per change.
- A migration is frozen the moment it is merged to `main`, whether or not this
  database has run it. Never edit a migration file that is already on `main`;
  put the change in the next numbered migration (use `CREATE OR REPLACE VIEW`,
  `DROP`/`CREATE`, etc. as needed so both fresh and existing databases converge).
- Before editing any numbered migration, verify it is not on `main`:
  `git log origin/main -- sql/NNN_name.sql`. If it is there, add a new file.
- `BARKEEP_SQL_DIR` overrides the SQL directory in a non-editable install.

## 14. Schema and analytics views

- `sql/003_daily_sales.sql` drops the weekly views/tables and creates
  `core.report`, `core.sale_line`, `core.report_summary`, aligns
  `core.ingest_log` on `business_date`, creates the `analytics_reader` role, and
  defines the analytics views.
- `sql/004_prune_weekly_ingest_log.sql` deletes the retired weekly report's
  `core.ingest_log` rows: 003 carried them over with `business_date =
  period_start`, so they read as one-day loads of dates that have no report.
- `sql/005_bi_login.sql` creates `metabase_reader`, a `LOGIN` that is a member of
  `analytics_reader`; the password is set out of band (`\password`), never in a
  committed migration.
- `sql/006_payment_detail.sql` adds the payments detail family:
  `core.payment_report`, `core.payment_line`, `core.payment_report_summary`, and
  the payment views. It is additive and does not change the sales tables.
- Constraints: `report_business_date_unique (venue, business_date)`;
  `sale_line_order_item_unique (report_id, order_item_id)`;
  `payment_report_unique (venue, business_date)`;
  `payment_line_number_unique (report_id, line_number)`.
- `analytics` is the public contract; `core` is private. `analytics_reader` gets
  `USAGE` on `analytics` and `SELECT` on all its tables, and no access to
  `core`. It is `NOLOGIN`; BI tools connect as `metabase_reader`, so the
  boundary is enforced by Postgres rather than by the tool obeying it.
- Sales views: `v_sale_line`, `v_daily_total`, `v_daily_item`,
  `v_daily_product_item`, `v_daily_category`, `v_daily_server`,
  `v_hourly_sales`, `v_order`, `v_weekly_totals`, `v_weekly_item`,
  `v_weekly_product_item`, `v_item_week_grid`, `v_product_item_week_grid`,
  `v_monthly_totals`,
  `v_monthly_item`, `v_monthly_product_item`, `v_item_catalog`,
  `v_item_name_history`.
- Payment views: `v_payment_line`, `v_daily_payment`,
  `v_daily_payment_method`. See `docs/analytics-contract.md`.
- Only `v_sale_line` includes fee and voided lines. Every sales aggregate
  excludes both. Modifier lines stay in totals; item views split
  `product_*`/`modifier_*`, and the `*_product_item` views exclude them for
  per-item rankings.
- Weekly rollups use Sunday–Saturday weeks; completeness is based on loaded
  **sales** reports, never `current_date`. Monthly rollups use calendar months
  and the same rule. A payments-only day does not make a sales week complete.
- Dashboard logic worth reusing belongs in a view, not in a BI tool.

### 14.1 Payment classification
- `tender_kind` is derived in `analytics.v_payment_line`, never stored:
  `cash` when `lower(payment_method) = 'cash'`; `card` when
  `transaction_number NOT IN ('', '-')`; otherwise `other`.
- `is_card` is `tender_kind = 'card'`, so a mislabelled `Unknown Payment Type`
  line with a transaction reference counts as a card.
- `v_daily_payment` exposes both `payment_count` (tender lines) and
  `distinct_bills`, so a split/partial payment is two lines but one bill.
  `v_daily_payment_method` carries `tender_kind` and `is_card`; `v_daily_payment`
  is one row per day, so it has split money/count columns rather than one
  `tender_kind`.

## 15. Email ingestion

- `src/barkeep/ingest/` polls the report mailbox over IMAP and loads CSV
  attachments through the loader.
- `attachments.is_report_attachment` accepts filenames matching either report
  contract; other attachments are ignored.
- `imap.run_once` selects the configured mailbox/label and searches by
  sender/subject/`SINCE` — **never** by read state.
- Connections use `ssl.create_default_context()`.
- `IMAP_SENDER` is required; it is both a server-side filter and a post-fetch
  From allowlist. Non-matching mail is skipped untouched.
- Messages without a report attachment are left untouched.
- A report message is marked `\Seen` only after all attachments load without
  failure; failures are logged and left unread.
- Use a dedicated label (`IMAP_MAILBOX`), not `INBOX`.
- Config: `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD` or `IMAP_PASSWORD_FILE`,
  `IMAP_MAILBOX`, required `IMAP_SENDER`, optional `IMAP_SUBJECT`,
  `IMAP_SINCE_DAYS`.
- Single pass (`run_once`); schedule externally, daily recommended.
- Silence is not success: an empty search prints a `note:`; the CLI warns when
  the newest loaded business date is more than three days old. Neither changes
  the exit status.

## 16. Deployment

- Target: always-on Linux host running Docker Compose.
- `Dockerfile` installs the `loader` extra, copies `sql/` and `scripts/`, sets
  `BARKEEP_SQL_DIR=/app/sql`, runs unprivileged.
- `compose.yaml` is the data platform: `db` publishes no port; `migrate`,
  `ingest`, and `backfill` sit behind the `ingest` profile, so `up -d` starts
  only the database.
- `compose.metabase.yaml` is the **optional** BI stack (`metabase-db-init` +
  `metabase`). Start it alongside `compose.yaml` only when Metabase is wanted.
  Switching BI tools means not starting this file, not changing the schema.
- Metabase is pinned to an exact version tag, never `latest`; a new version
  migrates its application database in place. Upgrade deliberately after a
  backup.
- `MB_LLM_ALLOWED_NETWORKS` is passed through from `.env`, empty by default. Use
  `allow-private`, never `allow-all`.
- `compose.dev.yaml` publishes Postgres for host tools and tests.
- `deploy/compose.metabase.lan.yaml` attaches `metabase` to the external `edge`
  network for a reverse proxy in another Compose project. It publishes nothing
  new; loopback stays for SSH tunnels. The proxy and the related inference proxy
  live in `derekmiller/homelab`, not here.
- `deploy/compose.n8n.lan.yaml` attaches `db` to the external `barkeep_data`
  network so n8n (its own Compose project on `edge`) can reach Postgres without
  putting the database on `edge`. n8n logs in as `n8n_reader`, an
  analytics-scoped `LOGIN` created by migration `009`, with its password set out
  of band like `metabase_reader`.
- `scripts/compose.sh` is the production entry point. It runs
  `docker compose -f compose.yaml -f compose.metabase.yaml
  -f deploy/compose.metabase.lan.yaml -f deploy/compose.n8n.lan.yaml`, cds to
  the checkout so it works from any directory, and passes arguments and exit
  status through unchanged.
  `barkeep-ingest.service` calls it directly and `scripts/backup.sh` goes
  through it, so "the production stack" is defined once. Workstation commands
  keep naming `compose.yaml` and `compose.dev.yaml` explicitly: there are no
  `edge` or `barkeep_data` networks on a laptop.
- `ingest` runs migrations then one poll pass and exits; trigger daily from a
  host timer (`deploy/barkeep-ingest.service`/`.timer`). No in-container loop.
- `scripts/backup.sh` dumps only the `barkeep` database, verifies the gzip and
  pg_dump completion marker before rotating; a failed backup never deletes the
  last good copy. Off-box rsync is optional.
- `scripts/preflight.sh` is the read-only host check.
- `backfill` mounts `data/raw` read-only and runs `scripts/backfill.py` after
  migrations; weekly files are skipped.
- Secrets: the IMAP app password is a Compose secret at
  `/run/secrets/imap_password` read via `IMAP_PASSWORD_FILE`. The DSN via
  `DATABASE_URL` or `DATABASE_URL_FILE`. Secret files are gitignored and never
  passed on the command line. The image runs as UID 10001, so a file secret must
  be `10001:10001` mode `400`. The app password is exactly 16 bytes.
- Container `DATABASE_URL` uses the Compose service name `db`.

## 17. Explicitly out of scope

Do not write, suggest, or scaffold any of:
- rename detection, fuzzy matching, or automatic alias tables (the stable
  `item_id` makes them unnecessary; `v_item_name_history` is for humans)
- fee-specific analytics views; fees live only in `v_sale_line`
- Metabase dashboard definitions checked into this repo, or any BI-tool-specific
  query logic that belongs in a view
- always-running ingest daemons or in-process schedulers
- backfilling via HTTP calls to TouchBistro itself
- vendor-prefixed identifiers (`touchbistro_*`, `pos_parser`)
- currency or timezone columns; the assumptions are documented, not modeled

If a task seems to need one of these, stop and ask.

## 18. Git workflow

Every code or docs change lands through a pull request, never directly on
`main`. Create a feature branch, commit, push it, and open a PR with a
descriptive body covering what changed, why, test results, and any deployment
or migration steps. Pushing the branch and opening the PR are part of finishing
the change, not optional follow-ups.

**Before pushing or making a follow-up, check PR state.** Run:

```bash
git fetch origin
gh pr view <number> --repo derekmiller/barkeep --json state,headRefName
```

- If the PR is `OPEN`, push follow-up commits to its branch; the PR updates in
  place.
- If the PR is `MERGED` or `CLOSED`, never push to its branch. A push does not
  reopen a merged PR and those commits will not reach `main`. Instead create a
  new branch from updated `main` (`git checkout -b <new-name> origin/main`),
  cherry-pick or reapply the work, push, and open a new PR with its own
  description.
- Do not assume the PR is still open because the local branch exists or because
  a push succeeded. Check its state first.
- The same check applies before editing migrations or other files touched by a
  prior PR: if that prior PR is merged, the work is a new change on a new branch
  and new migration number where applicable.
