# barkeep

Turns TouchBistro `DetailedSales` and `Payments(Detail)` daily CSV exports into
queryable Postgres, so a bar's sales and tender history can be charted in any BI
tool without anyone touching a spreadsheet. Metabase is the recommended tool; it
is a separate stack in the homelab repository, not part of this one.

```
TouchBistro scheduled reports (email, CSV attachments)
    -> barkeep.ingest      IMAP poller
    -> barkeep.parser      pure CSV -> typed sale lines / payment lines
    -> barkeep.loader      idempotent Postgres replace
    -> analytics.* views   BI contract
    -> Metabase / any other BI tool
```

Three packages, one direction of dependency:

- **`barkeep.parser`** is a pure function. Same bytes in, same objects out — no
  database, no network, no clock, no filesystem. Zero third-party dependencies.
- **`barkeep.loader`** owns Postgres: migrations, the transactional replace, the
  ingest log. It needs `psycopg`.
- **`barkeep.ingest`** owns IMAP. It knows nothing about parsing beyond handing
  bytes to the loader.

The TouchBistro format is confined to the parser's behaviour. It does not appear
in package names, module names, or the public API.

## Report families

The retired weekly `SalesByMenuItem` report is gone. Migration `003` drops its
tables and views. Two daily report families are supported, each keyed by
`(venue, business_date)`:

- **`DetailedSales`** — one row per transaction line: item, quantity, pre-tax and
  total amounts, discounts, void flag, server, order, and timestamps. That line
  grain is the source of every sales view.
- **`Payments(Detail)`** — one row per tender line: payment method, transaction
  and auth references, amounts, tips, change, bill/order numbers, staff, and
  time. Card/cash classification is derived from the transaction reference, not
  the display name.

A business date comes **only** from the filename. Post-midnight times belong to
the previous business date; the parsers bound transactions to the business date
and the following calendar day and warn about anything further out.

## Project layout

```
sql/                      001/002 (historical weekly), 003 daily sales,
                          004/005 BI plumbing, 006 payment detail
src/barkeep/
  parser/                 filename.py money.py normalise.py models.py
                          parse.py payments.py
  loader/                 db.py load.py migrate.py secrets.py venues.py
  ingest/                 imap.py attachments.py __main__.py
scripts/                  backfill.py backup.sh compose.sh preflight.sh
deploy/                   runbook, systemd units, n8n network override
docs/                     analytics-contract.md
tests/                    parser/, loader/, ingest/ + fixtures
compose.yaml              db + migrate/ingest/backfill (ingest profile)
```

## Quick start

The parser runs on its own, with nothing installed but Python 3.11:

```python
from pathlib import Path

from barkeep.parser import parse_csv

name = "Example_Venue-DetailedSales-2026-11-17-2026-11-17.csv"
result = parse_csv(Path(name).read_bytes(), name)

result.venue          # "Example_Venue"
result.business_date  # date(2026, 11, 17) — from the filename, not the rows
result.rows[0].item_id
sum(row.quantity for row in result.rows)      # == result.summary.quantity
```

Money and quantities are `decimal.Decimal` throughout. Never `float`.

Use `parse_report(data, filename)` to dispatch on the filename, or call
`parse_csv` / `parse_payments_csv` directly for one report family.

Install for development, including the database and test extras:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest
```

`pytest` deselects two opt-in markers by default:

```bash
pytest -m corpus       # scans data/raw (or BARKEEP_CORPUS) for real-export shapes
pytest -m db           # needs a running Postgres and DATABASE_URL
```

## Loading and ingesting

With a database up — see [With Docker](#with-docker) below — apply migrations,
then load files:

```bash
python -m barkeep.loader.migrate
python scripts/backfill.py data/raw        # every supported report CSV in a directory
```

Poll the report mailbox once and exit:

```bash
python -m barkeep.ingest
```

That is the whole ingest contract: it is a single pass with no loop and no
scheduler. Something external runs it daily.

### What the loader guarantees

- Report identity is `(venue, business_date)` within each report family, **not**
  the filename. A sales report and a payments report may share one day.
- Identical bytes for a known day are a `skipped` no-op.
- Different bytes for a known day replace that day atomically, in one
  transaction. A failure never leaves half a day behind.
- A report with no `REPORT SUMMARY` row is refused: a file truncated cleanly
  between rows still parses, and the summary is the only thing that reveals the
  missing tail.
- Files whose names match no supported report contract (the retired weekly
  format, a `Payments(Summary)` export, an arbitrary CSV) are ignored.
- Every attempt on a recognised report is appended to `core.ingest_log` as
  `loaded`, `replaced`, `skipped`, or `failed`.

### With Docker

```bash
cp .env.example .env
docker compose -f compose.yaml -f compose.dev.yaml up -d db
docker compose -f compose.yaml -f compose.dev.yaml --profile ingest run --rm migrate
docker compose -f compose.yaml -f compose.dev.yaml --profile ingest run --rm backfill
```

`compose.dev.yaml` publishes Postgres for host-run tools. Production is
`compose.yaml` alone, where the database publishes nothing.

Those commands run from the built image, which bakes in `sql/`. After changing
`sql/` or pulling a new migration, rebuild the ingest image first
(`docker compose ... --profile ingest build`) and then run `migrate`; otherwise
the container is still using the previous image's SQL files and reports
`No migrations to apply`.

## Database

`core.*` is private. It holds the facts (`report`, `sale_line`,
`report_summary`, `payment_report`, `payment_line`,
`payment_report_summary`, `ingest_log`) and enforces the invariants — one line
per `order_item_id` within a sales report, one payment line per position, one
report per `(venue, business_date)` within each family.

`analytics.*` is the public BI contract. Grant the `analytics_reader` role to a
BI login; it can read views and has no access to `core.*`.

| View | Grain |
|---|---|
| `v_sale_line` | every exported line, including fee and voided lines |
| `v_daily_total` | one row per venue per business date |
| `v_daily_item` | item totals per day, keyed by stable `item_id` |
| `v_daily_category` | category totals per day |
| `v_daily_server` | sales and order counts per server per day |
| `v_hourly_sales` | sales by business date and service hour (24–47 after midnight) |
| `v_order` | order totals, keyed by `order_id` |
| `v_weekly_totals` | Sunday-start weekly totals + completeness flag |
| `v_weekly_item` | item totals per Sunday-start week |
| `v_monthly_totals` | calendar-month totals + completeness flag |
| `v_monthly_item` | item totals per calendar month |
| `v_item_catalog` | latest display name per stable `item_id` |
| `v_item_name_history` | every `item_id`/name pair with first/last seen dates |
| `v_payment_line` | every tender line, with `tender_kind` and `is_card` derived |
| `v_daily_payment` | per-day payment counts and money split into card/cash/other |
| `v_daily_payment_method` | per-day, per-method counts and money |

Fee lines (`sales_category = 'Fees'`) and voided lines are kept in
`v_sale_line` but excluded from every sales aggregate. Modifier lines are
additive priced add-ons, not duplicates. A payment line is a card when it carries
a transaction reference, so a mislabelled `Unknown Payment Type` row still counts
as a card. See [`docs/analytics-contract.md`](docs/analytics-contract.md).

Data assumptions are documented, not modeled: amounts are **USD** and timestamps
are naive **venue-local** wall-clock times. There is no currency or timezone
column.

Schema changes are numbered SQL files in `sql/`, applied in filename order and
recorded in `public.schema_migrations`. No Alembic. An applied migration is
never edited.

## Configuration

Copy `.env.example` to `.env`. The values that matter:

| Variable | Notes |
|---|---|
| `DATABASE_URL` | or `DATABASE_URL_FILE`; containers use the `db` service name |
| `IMAP_HOST`, `IMAP_USER` | the real account, never an alias |
| `IMAP_PASSWORD` / `IMAP_PASSWORD_FILE` | a 16-character app password; prefer the file form in Docker |
| `IMAP_MAILBOX` | a dedicated label such as `SalesReports`, never `INBOX` |
| `IMAP_SENDER` | **required**; both the server-side search filter and a post-fetch From allowlist |
| `IMAP_SUBJECT`, `IMAP_SINCE_DAYS` | optional subject filter and lookback window |
| `BARKEEP_VENUE_ALIASES` | `54011=Bay_Horse_Tavern` — maps the location id in scheduled exports onto the venue name a manual export uses |

## What it deliberately does not do

- **Rename detection or fuzzy item matching.** The POS exports a stable
  `Menu Item ID`, so grouping is by `item_id`; the display name may change
  without breaking history. `v_item_name_history` surfaces renames for humans.
- **Fee-specific views.** Fees are stored and visible in `v_sale_line` only;
  they are not a sales category with its own rollup.
- **BI dashboards or tool-specific query logic.** Views are the shared layer.
- **A long-running ingest daemon.** Use a host timer.

## Deployment

Production is an always-on Linux host running Docker Compose with two systemd
timers (ingest, backup):
[`deploy/README.md`](deploy/README.md) is the runbook — host provisioning, the
secret file's exact ownership and length, backups, and upgrades.

## Where the rules live

- [`AGENTS.md`](AGENTS.md) — the specification: the filename contracts, both CSV
  headers, the summary-row trap, fee/void semantics, item identity, payment
  classification, testing requirements. Read it before changing parser behaviour.
- [`docs/analytics-contract.md`](docs/analytics-contract.md) — the BI view
  contract, grain, and exclusions.
- [`deploy/README.md`](deploy/README.md) — how it runs in production.
- This file — the overview, for anyone arriving cold.
