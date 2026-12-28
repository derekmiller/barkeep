"""Postgres loader tests. Run with ``pytest -m db`` and ``DATABASE_URL`` set."""

from __future__ import annotations

import csv
import hashlib
import io
import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import psycopg
import psycopg.conninfo
import pytest

from barkeep.loader import (
    LoaderError,
    apply_migrations,
    connect,
    load_directory,
    load_file,
)
from barkeep.loader.errors import ReportRejected
from barkeep.parser import HEADER

pytestmark = pytest.mark.db

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CLEAN_FILENAME = "Example_Venue-DetailedSales-2026-11-17-2026-11-17.csv"
EDGE_FILENAME = "Example_Venue-DetailedSales-2026-11-18-2026-11-18.csv"
LEGACY_FILENAME = "Example_Venue-SalesByMenuItem-2026-11-08-2026-11-14.csv"
PAYMENTS_FILENAME = "Example_Venue-Payments(Detail)-2026-11-19-2026-11-19.csv"


@pytest.fixture()
def conn():
    base_dsn = os.environ.get("DATABASE_URL")
    if not base_dsn:
        pytest.skip("DATABASE_URL is not set")

    params = psycopg.conninfo.conninfo_to_dict(base_dsn)
    database = f"barkeep_test_{uuid4().hex[:10]}"
    admin_params = {**params, "dbname": "postgres"}

    admin = psycopg.connect(**admin_params, autocommit=True)
    admin.execute(f'CREATE DATABASE "{database}"')
    test_dsn = psycopg.conninfo.make_conninfo(**{**params, "dbname": database})
    connection = psycopg.connect(test_dsn)

    try:
        apply_migrations(connection)
        yield connection
    finally:
        connection.close()
        admin.execute(f'DROP DATABASE IF EXISTS "{database}"')
        admin.close()


def _clean_bytes() -> bytes:
    return (FIXTURES / CLEAN_FILENAME).read_bytes()


def _edge_bytes() -> bytes:
    return (FIXTURES / EDGE_FILENAME).read_bytes()


def _payments_bytes() -> bytes:
    return (FIXTURES / PAYMENTS_FILENAME).read_bytes()


def test_load_is_idempotent_and_replaces_revisions(conn: psycopg.Connection) -> None:
    data = _clean_bytes()

    first = load_file(conn, data, CLEAN_FILENAME)
    assert first.status == "loaded"

    second = load_file(conn, data, CLEAN_FILENAME)
    assert second.status == "skipped"

    # Different bytes for the same business date replace the report atomically.
    replacement = data.replace(b"Pat", b"Pat2")
    assert replacement != data
    third = load_file(conn, replacement, CLEAN_FILENAME)
    assert third.status == "replaced"

    assert conn.execute("SELECT count(*) FROM core.report").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM core.sale_line").fetchone()[0] == 5
    assert (
        conn.execute("SELECT count(*) FROM core.report_summary").fetchone()[0]
        == 1
    )
    statuses = [
        row[0]
        for row in conn.execute(
            "SELECT status FROM core.ingest_log ORDER BY id"
        ).fetchall()
    ]
    assert statuses == ["loaded", "skipped", "replaced"]


def test_views_expose_totals_and_clean_menu_group(conn: psycopg.Connection) -> None:
    load_file(conn, _edge_bytes(), EDGE_FILENAME)

    quantity, pre_tax, orders = conn.execute(
        """
        SELECT quantity, pre_tax_amount, orders
        FROM analytics.v_daily_total
        """
    ).fetchone()
    # The fee line and the voided line are excluded.
    assert quantity == Decimal("1180.00")
    assert pre_tax == Decimal("1185.66")
    assert orders == 3

    raw_group, clean_group = conn.execute(
        """
        SELECT menu_group_raw, menu_group
        FROM analytics.v_sale_line
        WHERE item_name = 'Gamma Soda' AND menu_group_raw LIKE %s
        """,
        ("%Important%",),
    ).fetchone()
    assert "\n" in raw_group
    assert "\n" not in clean_group
    assert '"Important" Beers & Seltzers' == clean_group


def test_daily_total_view_includes_a_report_with_no_lines(
    conn: psycopg.Connection,
) -> None:
    lines = _clean_bytes().decode("utf-8").splitlines(keepends=True)
    header = lines[0]
    summary = next(csv.reader([lines[-1]]))
    summary[0] = "REPORT SUMMARY (0 entries)"
    for name in (
        "Quantity",
        "Text Modifier Amount",
        "Pre-tax Amount",
        "Total Amount",
        "Item Discounts",
        "Bill Discounts",
        "Base Price",
        "Actual Cost",
        "Total Tax",
    ):
        summary[HEADER.index(name)] = "0.00"
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerow(summary)

    load_file(conn, (header + out.getvalue()).encode("utf-8"), CLEAN_FILENAME)

    row = conn.execute(
        """
        SELECT quantity, pre_tax_amount, total_amount, orders, line_items
        FROM analytics.v_daily_total
        """
    ).fetchone()
    # The report is the spine, so a zero-line report is a zero row, not no row.
    assert row == (Decimal("0"), Decimal("0"), Decimal("0"), 0, 0)


def test_fee_and_void_lines_remain_in_the_line_view(conn: psycopg.Connection) -> None:
    load_file(conn, _edge_bytes(), EDGE_FILENAME)

    assert conn.execute("SELECT count(*) FROM analytics.v_sale_line").fetchone()[0] == 5
    assert (
        conn.execute(
            "SELECT count(*) FROM analytics.v_sale_line WHERE sales_category = 'Fees'"
        ).fetchone()[0]
        == 1
    )
    assert (
        conn.execute(
            "SELECT count(*) FROM analytics.v_sale_line WHERE is_voided"
        ).fetchone()[0]
        == 1
    )


def test_order_server_and_hourly_views(conn: psycopg.Connection) -> None:
    load_file(conn, _edge_bytes(), EDGE_FILENAME)

    assert conn.execute("SELECT count(*) FROM analytics.v_order").fetchone()[0] == 3
    servers = dict(
        conn.execute(
            "SELECT server, orders FROM analytics.v_daily_server ORDER BY server"
        ).fetchall()
    )
    assert servers == {"A, Sam": 1, "B, Jo": 2}

    hours = dict(
        conn.execute(
            "SELECT service_hour, orders FROM analytics.v_hourly_sales ORDER BY service_hour"
        ).fetchall()
    )
    assert hours == {18: 1, 20: 1, 25: 1}


def test_weekly_and_monthly_rollups_report_completeness(
    conn: psycopg.Connection,
) -> None:
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    week = conn.execute(
        "SELECT week_start, week_end, days_with_reports, is_complete_week "
        "FROM analytics.v_weekly_totals"
    ).fetchone()
    assert str(week[0]) == "2026-11-15"
    assert str(week[1]) == "2026-11-21"
    assert week[2] == 1
    assert week[3] is False

    month = conn.execute(
        "SELECT month_start, month_end, days_with_reports, is_complete_month "
        "FROM analytics.v_monthly_totals"
    ).fetchone()
    assert str(month[0]) == "2026-11-01"
    assert str(month[1]) == "2026-11-30"
    assert month[2] == 1
    assert month[3] is False


def test_item_catalog_and_history(conn: psycopg.Connection) -> None:
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    assert conn.execute("SELECT count(*) FROM analytics.v_item_catalog").fetchone()[0] == 5
    name = conn.execute(
        "SELECT item_name FROM analytics.v_item_catalog WHERE item_id = '222'"
    ).fetchone()[0]
    assert name == "Caf\u00e9 Blanco"

    first, last = conn.execute(
        "SELECT first_seen, last_seen FROM analytics.v_item_name_history "
        "WHERE item_id = '222'"
    ).fetchone()
    assert str(first) == "2026-11-17"
    assert str(last) == "2026-11-17"


def test_item_views_split_modifiers_without_changing_totals(
    conn: psycopg.Connection,
) -> None:
    """Product and modifier columns split the existing totals; totals are unchanged."""
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    # Splash Juice is the fixture's modifier line (item_id 333).
    row = conn.execute(
        """
        SELECT quantity, product_quantity, modifier_quantity,
               pre_tax_amount, product_pre_tax_amount, modifier_pre_tax_amount,
               total_amount, product_total_amount, modifier_total_amount
        FROM analytics.v_daily_item
        WHERE item_id = '333'
        """
    ).fetchone()
    assert row == (
        Decimal("1.00"),
        Decimal("0"),
        Decimal("1.00"),
        Decimal("0.75"),
        Decimal("0"),
        Decimal("0.75"),
        Decimal("0.75"),
        Decimal("0"),
        Decimal("0.75"),
    )

    for view in ("v_daily_item", "v_weekly_item", "v_monthly_item"):
        quantity, split_quantity, total, split_total = conn.execute(
            f"""
            SELECT SUM(quantity), SUM(product_quantity + modifier_quantity),
                   SUM(total_amount), SUM(product_total_amount + modifier_total_amount)
            FROM analytics.{view}
            """
        ).fetchone()
        assert quantity == Decimal("8.00"), view
        assert split_quantity == quantity, view
        assert total == Decimal("42.75"), view
        assert split_total == total, view

    # Modifier revenue remains in category and order totals.
    assert conn.execute(
        "SELECT SUM(quantity) FROM analytics.v_daily_category"
    ).fetchone()[0] == Decimal("8.00")
    assert conn.execute(
        "SELECT SUM(total_amount) FROM analytics.v_order"
    ).fetchone()[0] == Decimal("42.75")


def test_product_item_views_exclude_modifiers(conn: psycopg.Connection) -> None:
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    for view in (
        "v_daily_product_item",
        "v_weekly_product_item",
        "v_monthly_product_item",
    ):
        count, quantity, total = conn.execute(
            f"""
            SELECT COUNT(*), SUM(quantity), SUM(total_amount)
            FROM analytics.{view}
            """
        ).fetchone()
        assert count == 4, view
        assert quantity == Decimal("7.00"), view
        assert total == Decimal("42.00"), view
        assert (
            conn.execute(
                f"SELECT COUNT(*) FROM analytics.{view} WHERE item_id = '333'"
            ).fetchone()[0]
            == 0
        ), view


def test_item_week_grid_zero_fills_only_complete_weeks_in_item_window(
    conn: psycopg.Connection,
) -> None:
    week1 = date(2026, 11, 15)
    week2 = date(2026, 11, 22)
    week3 = date(2026, 11, 29)

    def load_week(start: date, data: bytes) -> None:
        for offset in range(7):
            day = start + timedelta(days=offset)
            filename = f"Example_Venue-DetailedSales-{day}-{day}.csv"
            load_file(conn, data, filename)

    # Fixture items sell in weeks 1 and 3. Week 2 has a different item only.
    load_week(week1, _clean_bytes())
    load_week(week2, _single_row_csv("1.00"))
    load_week(week3, _clean_bytes())
    # An incomplete week must not appear in the grid.
    extra = date(2026, 12, 6)
    load_file(
        conn,
        _clean_bytes(),
        f"Example_Venue-DetailedSales-{extra}-{extra}.csv",
    )

    assert conn.execute(
        "SELECT COUNT(*) FROM analytics.v_item_week_grid"
    ).fetchone()[0] == 18  # 6 catalog items x 3 complete weeks

    weeks = {
        str(row[0])
        for row in conn.execute(
            "SELECT DISTINCT week_start FROM analytics.v_item_week_grid"
        ).fetchall()
    }
    assert weeks == {"2026-11-15", "2026-11-22", "2026-11-29"}

    zero_qty, zero_days, zero_window = conn.execute(
        """
        SELECT quantity, days_present, in_sold_window
        FROM analytics.v_item_week_grid
        WHERE item_id = '111' AND week_start = '2026-11-22'
        """
    ).fetchone()
    assert zero_qty == Decimal("0")
    assert zero_days == 0
    assert zero_window is True

    sold_qty, sold_days = conn.execute(
        """
        SELECT quantity, days_present
        FROM analytics.v_item_week_grid
        WHERE item_id = '111' AND week_start = '2026-11-15'
        """
    ).fetchone()
    assert sold_qty == Decimal("14.00")
    assert sold_days == 7

    # The fixture modifier (item 333) is split, not dropped from the grid.
    total, product, modifier = conn.execute(
        """
        SELECT quantity, product_quantity, modifier_quantity
        FROM analytics.v_item_week_grid
        WHERE item_id = '333' AND week_start = '2026-11-15'
        """
    ).fetchone()
    assert total == Decimal("7.00")
    assert product == Decimal("0")
    assert modifier == Decimal("7.00")

    # Overflow Item only sold in week 2; it gets synthetic zero weeks around it.
    overflow_rows = conn.execute(
        """
        SELECT quantity, in_sold_window
        FROM analytics.v_item_week_grid
        WHERE item_id = 'i'
        ORDER BY week_start
        """
    ).fetchall()
    assert overflow_rows == [
        (Decimal("0"), False),
        (Decimal("7.00"), True),
        (Decimal("0"), False),
    ]

    # Product-only grid: product items x complete weeks, excludes modifier item
    # 333 entirely, and zero-fills leading/trailing gaps the same way.
    assert conn.execute(
        "SELECT COUNT(*) FROM analytics.v_product_item_week_grid"
    ).fetchone()[0] == 15  # 5 product items x 3 complete weeks
    assert conn.execute(
        "SELECT COUNT(*) FROM analytics.v_product_item_week_grid WHERE item_id = '333'"
    ).fetchone()[0] == 0
    product_rows = conn.execute(
        """
        SELECT quantity, in_sold_window
        FROM analytics.v_product_item_week_grid
        WHERE item_id = 'i'
        ORDER BY week_start
        """
    ).fetchall()
    assert product_rows == [
        (Decimal("0"), False),
        (Decimal("7.00"), True),
        (Decimal("0"), False),
    ]
    assert conn.execute(
        """
        SELECT quantity FROM analytics.v_product_item_week_grid
        WHERE item_id = '111' AND week_start = '2026-11-15'
        """
    ).fetchone()[0] == Decimal("14.00")


def _without_summary(data: bytes) -> bytes:
    lines = data.decode("utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith("REPORT SUMMARY")]
    assert len(kept) == len(lines) - 1
    return "".join(kept).encode("utf-8")


def test_report_without_summary_is_rejected_and_not_loaded(
    conn: psycopg.Connection,
) -> None:
    data = _without_summary(_clean_bytes())

    with pytest.raises(ReportRejected, match="no REPORT SUMMARY") as excinfo:
        load_file(conn, data, CLEAN_FILENAME)

    assert excinfo.value.content_sha256 == hashlib.sha256(data).hexdigest()
    assert str(excinfo.value.business_date) == "2026-11-17"
    assert conn.execute("SELECT count(*) FROM core.report").fetchone()[0] == 0


def test_summaryless_file_in_a_directory_is_logged_as_failed(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / CLEAN_FILENAME).write_bytes(_without_summary(_clean_bytes()))

    results = load_directory(conn, tmp_path)

    assert [result.status for result in results] == ["failed"]
    status, venue, message = conn.execute(
        "SELECT status, venue, message FROM core.ingest_log"
    ).fetchone()
    assert status == "failed"
    assert venue == "Example_Venue"
    assert "no REPORT SUMMARY" in message


def test_legacy_weekly_files_are_ignored_by_directory_loads(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / LEGACY_FILENAME).write_bytes(_clean_bytes())
    (tmp_path / CLEAN_FILENAME).write_bytes(_clean_bytes())

    results = load_directory(conn, tmp_path)

    assert [result.filename for result in results] == [CLEAN_FILENAME]
    assert [result.status for result in results] == ["loaded"]


def test_directory_scan_accepts_uppercase_suffix(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    # Email ingestion accepts *.CSV; a directory scan must not silently skip it.
    (tmp_path / f"{CLEAN_FILENAME[:-4]}.CSV").write_bytes(_clean_bytes())

    results = load_directory(conn, tmp_path)

    assert [result.status for result in results] == ["loaded"]
    assert results[0].filename.endswith(".CSV")


def test_location_id_and_venue_name_share_one_identity(
    conn: psycopg.Connection,
) -> None:
    # The scheduled email names the TouchBistro location id; a manual web export
    # names the venue. Both describe one bar and must not become two reports.
    data = _clean_bytes()
    aliases = {"54011": "Example_Venue"}
    aliased_filename = CLEAN_FILENAME.replace("Example_Venue", "54011")

    first = load_file(conn, data, aliased_filename, venue_aliases=aliases)
    assert first.status == "loaded"
    assert first.venue == "Example_Venue"

    second = load_file(conn, data, CLEAN_FILENAME, venue_aliases=aliases)
    assert second.status == "skipped"

    venues = [
        row[0] for row in conn.execute("SELECT DISTINCT venue FROM core.report")
    ]
    assert venues == ["Example_Venue"]
    assert conn.execute("SELECT count(*) FROM core.report").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM core.sale_line").fetchone()[0] == 5


def test_venue_aliases_are_read_from_the_environment(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BARKEEP_VENUE_ALIASES", "54011=Example_Venue")
    aliased_filename = CLEAN_FILENAME.replace("Example_Venue", "54011")

    result = load_file(conn, _clean_bytes(), aliased_filename)

    assert result.venue == "Example_Venue"
    assert conn.execute("SELECT venue FROM core.report").fetchone()[0] == (
        "Example_Venue"
    )


def test_directory_load_canonicalises_and_logs_failures_by_canonical_venue(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    aliases = {"54011": "Example_Venue"}
    clean = CLEAN_FILENAME.replace("Example_Venue", "54011")
    broken = EDGE_FILENAME.replace("Example_Venue", "54011")
    (tmp_path / clean).write_bytes(_clean_bytes())
    (tmp_path / broken).write_bytes(_without_summary(_edge_bytes()))

    results = load_directory(conn, tmp_path, venue_aliases=aliases)

    assert {result.filename: result.status for result in results} == {
        clean: "loaded",
        broken: "failed",
    }
    venues, statuses = zip(
        *conn.execute(
            "SELECT venue, status FROM core.ingest_log ORDER BY filename"
        ).fetchall()
    )
    assert set(venues) == {"Example_Venue"}
    assert set(statuses) == {"loaded", "failed"}


def _single_row_csv(quantity: str) -> bytes:
    values = {
        "Sales Category": "Alcohol",
        "Menu Group": "Wells",
        "Menu Group ID": "g",
        "Menu Item": "Overflow Item",
        "Menu Item ID": "i",
        "Quantity": quantity,
        "Order Item ID": "oi",
        "Text Modifier Amount": "0.00",
        "Pre-tax Amount": "10.00",
        "Total Amount": "10.00",
        "Item Discounts": "0.00",
        "Bill Discounts": "0.00",
        "Base Price": "10.00",
        "Actual Cost": "0.00",
        "Total Tax": "0.00",
        "Is Menu Item Modifier": "No",
        "Is Voided": "No",
        "Course Number": "0",
        "Default Course Number": "0",
        "Paid Time": "2026-11-17 20:00",
        "Order ID": "o",
        "Bill Number": "b",
        "Server": "S",
        "Section Name": "No Section",
        "Order Type": "Bar Tab",
    }
    row = [values.get(name, "") for name in HEADER]
    summary_values = {
        "Sales Category": "REPORT SUMMARY (1 entries)",
        "Quantity": quantity,
        "Text Modifier Amount": "0.00",
        "Pre-tax Amount": "10.00",
        "Total Amount": "10.00",
        "Item Discounts": "0.00",
        "Bill Discounts": "0.00",
        "Base Price": "10.00",
        "Actual Cost": "0.00",
        "Total Tax": "0.00",
    }
    summary = [summary_values.get(name, "") for name in HEADER]
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows([list(HEADER), row, summary])
    return buffer.getvalue().encode("utf-8")


def test_database_errors_surface_as_loader_error(conn: psycopg.Connection) -> None:
    # Quantity exceeds numeric(14,2); the driver error must not escape raw.
    with pytest.raises(LoaderError, match="database error"):
        load_file(
            conn,
            _single_row_csv("100000000000000.00"),
            CLEAN_FILENAME,
        )


def test_connect_failure_surfaces_as_loader_error() -> None:
    with pytest.raises(LoaderError, match="cannot connect"):
        connect("postgresql://nobody@127.0.0.1:1/none")


def test_connect_without_a_dsn_explains_the_configuration(
    monkeypatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_FILE", raising=False)

    with pytest.raises(LoaderError, match="no database DSN"):
        connect()


def test_failed_load_logs_hash_and_identity(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / EDGE_FILENAME).write_bytes(_without_summary(_edge_bytes()))

    load_directory(conn, tmp_path)

    venue, business_date, digest, version = conn.execute(
        """
        SELECT venue, business_date, content_sha256, parser_version
        FROM core.ingest_log WHERE status = 'failed'
        """
    ).fetchone()

    assert venue == "Example_Venue"
    assert str(business_date) == "2026-11-18"
    assert digest == hashlib.sha256(
        _without_summary(_edge_bytes())
    ).hexdigest()
    assert version


def test_unparseable_load_still_logs_its_hash(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / CLEAN_FILENAME).write_bytes(b"not,a,report\n")

    load_directory(conn, tmp_path)

    digest, venue = conn.execute(
        "SELECT content_sha256, venue FROM core.ingest_log WHERE status = 'failed'"
    ).fetchone()

    # The bytes are always hashed; the identity falls back to the filename.
    assert digest == hashlib.sha256(b"not,a,report\n").hexdigest()
    assert venue == "Example_Venue"


def test_unrecognised_filenames_are_ignored(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / "garbage.csv").write_bytes(b"not,a,report\n")

    results = load_directory(conn, tmp_path)

    # A file whose name matches no supported report contract is not a report;
    # it is skipped rather than logged as a failed ingest.
    assert results == []
    assert conn.execute("SELECT count(*) FROM core.ingest_log").fetchone()[0] == 0


def test_load_directory_continues_after_failure(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / CLEAN_FILENAME).write_bytes(_clean_bytes())
    (tmp_path / EDGE_FILENAME).write_bytes(_without_summary(_edge_bytes()))

    results = load_directory(conn, tmp_path)
    statuses = {result.filename: result.status for result in results}

    assert statuses[CLEAN_FILENAME] == "loaded"
    assert statuses[EDGE_FILENAME] == "failed"
    assert conn.execute("SELECT count(*) FROM core.sale_line").fetchone()[0] == 5


def test_analytics_reader_can_read_views_but_not_core(
    conn: psycopg.Connection,
) -> None:
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    with conn.transaction():
        conn.execute("SET LOCAL ROLE analytics_reader")
        count = conn.execute(
            "SELECT count(*) FROM analytics.v_sale_line"
        ).fetchone()[0]
        product_count = conn.execute(
            "SELECT count(*) FROM analytics.v_daily_product_item"
        ).fetchone()[0]
        grid_count = conn.execute(
            "SELECT count(*) FROM analytics.v_item_week_grid"
        ).fetchone()[0]
        product_grid_count = conn.execute(
            "SELECT count(*) FROM analytics.v_product_item_week_grid"
        ).fetchone()[0]
    assert count == 5
    assert product_count == 4
    assert grid_count == 0
    assert product_grid_count == 0

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            conn.execute("SET LOCAL ROLE analytics_reader")
            conn.execute("SELECT count(*) FROM core.report")


def test_metabase_reader_is_a_login_limited_to_analytics(
    conn: psycopg.Connection,
) -> None:
    """The BI account exists as a login, not just a membership the owner holds."""
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    can_login, inherits = conn.execute(
        """
        SELECT r.rolcanlogin,
               pg_has_role('metabase_reader', 'analytics_reader', 'MEMBER')
        FROM pg_roles r
        WHERE r.rolname = 'metabase_reader'
        """
    ).fetchone()
    assert can_login is True
    assert inherits is True

    # No password is set by the migration, so this is the privilege boundary a
    # BI tool would have, exercised through SET ROLE.
    with conn.transaction():
        conn.execute("SET LOCAL ROLE metabase_reader")
        count = conn.execute(
            "SELECT count(*) FROM analytics.v_sale_line"
        ).fetchone()[0]
    assert count == 5

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            conn.execute("SET LOCAL ROLE metabase_reader")
            conn.execute("SELECT count(*) FROM core.report")


def test_n8n_reader_is_a_login_limited_to_analytics(
    conn: psycopg.Connection,
) -> None:
    """n8n gets its own analytics-scoped login, separate from metabase_reader."""
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    can_login, inherits = conn.execute(
        """
        SELECT r.rolcanlogin,
               pg_has_role('n8n_reader', 'analytics_reader', 'MEMBER')
        FROM pg_roles r
        WHERE r.rolname = 'n8n_reader'
        """
    ).fetchone()
    assert can_login is True
    assert inherits is True

    with conn.transaction():
        conn.execute("SET LOCAL ROLE n8n_reader")
        count = conn.execute(
            "SELECT count(*) FROM analytics.v_sale_line"
        ).fetchone()[0]
    assert count == 5

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            conn.execute("SET LOCAL ROLE n8n_reader")
            conn.execute("SELECT count(*) FROM core.report")


def test_agent_reader_is_a_login_limited_to_analytics(
    conn: psycopg.Connection,
) -> None:
    """The agent login reads analytics only and is constrained by role defaults."""
    load_file(conn, _clean_bytes(), CLEAN_FILENAME)

    can_login, inherits = conn.execute(
        """
        SELECT r.rolcanlogin,
               pg_has_role('agent_reader', 'analytics_reader', 'MEMBER')
        FROM pg_roles r
        WHERE r.rolname = 'agent_reader'
        """
    ).fetchone()
    assert can_login is True
    assert inherits is True

    settings = {
        row[0].split("=", 1)[0]
        for row in conn.execute(
            """
            SELECT config
            FROM pg_db_role_setting AS s
            JOIN pg_roles AS r ON r.oid = s.setrole
            CROSS JOIN LATERAL unnest(s.setconfig) AS config
            WHERE r.rolname = 'agent_reader' AND s.setdatabase = 0
            """
        ).fetchall()
    }
    assert {
        "default_transaction_read_only",
        "statement_timeout",
        "idle_in_transaction_session_timeout",
    } <= settings

    with conn.transaction():
        conn.execute("SET LOCAL ROLE agent_reader")
        count = conn.execute(
            "SELECT count(*) FROM analytics.v_sale_line"
        ).fetchone()[0]
    assert count == 5

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            conn.execute("SET LOCAL ROLE agent_reader")
            conn.execute("SELECT count(*) FROM core.report")


# ---------------------------------------------------------------------------
# Payments detail report family.
# ---------------------------------------------------------------------------


def test_payments_load_is_idempotent_and_replaces(
    conn: psycopg.Connection,
) -> None:
    data = _payments_bytes()

    first = load_file(conn, data, PAYMENTS_FILENAME)
    assert first.status == "loaded"
    assert first.report_type == "payment_detail"

    second = load_file(conn, data, PAYMENTS_FILENAME)
    assert second.status == "skipped"

    replacement = data.replace(b"Visa", b"Visa ")
    assert replacement != data
    third = load_file(conn, replacement, PAYMENTS_FILENAME)
    assert third.status == "replaced"

    assert conn.execute("SELECT count(*) FROM core.payment_report").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM core.payment_line").fetchone()[0] == 6
    assert (
        conn.execute(
            "SELECT count(*) FROM core.payment_report_summary"
        ).fetchone()[0]
        == 1
    )
    statuses = [
        row[0]
        for row in conn.execute(
            "SELECT status FROM core.ingest_log ORDER BY id"
        ).fetchall()
    ]
    assert statuses == ["loaded", "skipped", "replaced"]


def test_payments_and_sales_reports_coexist_for_one_day(
    conn: psycopg.Connection,
) -> None:
    # The sales CSV has no date column, so the filename supplies the date.
    sales_same_day = "Example_Venue-DetailedSales-2026-11-19-2026-11-19.csv"
    load_file(conn, _clean_bytes(), sales_same_day)
    load_file(conn, _payments_bytes(), PAYMENTS_FILENAME)

    assert conn.execute("SELECT count(*) FROM core.report").fetchone()[0] == 1
    assert (
        conn.execute("SELECT count(*) FROM core.payment_report").fetchone()[0] == 1
    )
    assert conn.execute("SELECT count(*) FROM core.sale_line").fetchone()[0] == 5
    assert conn.execute("SELECT count(*) FROM core.payment_line").fetchone()[0] == 6


def test_payments_without_summary_is_rejected(
    conn: psycopg.Connection,
) -> None:
    lines = _payments_bytes().decode("utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not line.startswith('"REPORT SUMMARY')]
    assert len(kept) == len(lines) - 1

    with pytest.raises(ReportRejected, match="no REPORT SUMMARY"):
        load_file(conn, "".join(kept).encode("utf-8"), PAYMENTS_FILENAME)

    assert conn.execute("SELECT count(*) FROM core.payment_report").fetchone()[0] == 0


def test_daily_payment_view_splits_card_and_cash(
    conn: psycopg.Connection,
) -> None:
    load_file(conn, _payments_bytes(), PAYMENTS_FILENAME)

    row = conn.execute(
        """
        SELECT payment_count, distinct_bills, card_count, cash_count, other_count,
               payment_total, card_payment_total, cash_payment_total,
               applied_to_bill, tips, change_given
        FROM analytics.v_daily_payment
        """
    ).fetchone()

    assert row[0] == 6  # tender lines
    assert row[1] == 5  # bill 1003 is paid with two partial lines
    assert row[2] == 3  # Visa, Mastercard, Unknown Payment Type
    assert row[3] == 3  # three Cash lines
    assert row[4] == 0
    assert row[5] == Decimal("72.50")
    assert row[6] == Decimal("52.50")
    assert row[7] == Decimal("20.00")
    assert row[8] == Decimal("67.50")
    assert row[9] == Decimal("5.00")
    assert row[10] == Decimal("2.00")


def test_payment_line_flags_a_weird_name_as_a_card(
    conn: psycopg.Connection,
) -> None:
    load_file(conn, _payments_bytes(), PAYMENTS_FILENAME)

    tender_kind, is_card = conn.execute(
        """
        SELECT tender_kind, is_card
        FROM analytics.v_payment_line
        WHERE payment_method = 'Unknown Payment Type'
        """
    ).fetchone()
    assert tender_kind == "card"
    assert is_card is True

    kind = conn.execute(
        "SELECT tender_kind FROM analytics.v_payment_line WHERE payment_method = 'Cash'"
    ).fetchone()[0]
    assert kind == "cash"


def test_daily_payment_method_view_reports_each_card(
    conn: psycopg.Connection,
) -> None:
    load_file(conn, _payments_bytes(), PAYMENTS_FILENAME)

    rows = {
        method: (tender_kind, is_card, payment_count, payment_total)
        for method, tender_kind, is_card, payment_count, payment_total in conn.execute(
            """
            SELECT payment_method, tender_kind, is_card, payment_count, payment_total
            FROM analytics.v_daily_payment_method
            """
        ).fetchall()
    }

    assert rows["Visa"] == ("card", True, 1, Decimal("24.00"))
    assert rows["Mastercard"] == ("card", True, 1, Decimal("12.50"))
    assert rows["Unknown Payment Type"] == ("card", True, 1, Decimal("16.00"))
    assert rows["Cash"] == ("cash", False, 3, Decimal("20.00"))


def test_analytics_reader_can_read_payment_views_but_not_core(
    conn: psycopg.Connection,
) -> None:
    load_file(conn, _payments_bytes(), PAYMENTS_FILENAME)

    with conn.transaction():
        conn.execute("SET LOCAL ROLE analytics_reader")
        count = conn.execute(
            "SELECT count(*) FROM analytics.v_payment_line"
        ).fetchone()[0]
    assert count == 6

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            conn.execute("SET LOCAL ROLE analytics_reader")
            conn.execute("SELECT count(*) FROM core.payment_line")


def test_daily_payment_view_includes_a_report_with_no_lines(
    conn: psycopg.Connection,
) -> None:
    header = _payments_bytes().decode("utf-8").splitlines()[0]
    summary = ",".join(
        ['"REPORT SUMMARY (0 entries)"', '""', '""']
        + ['"0.00"'] * 7
        + ['""'] * 7
    )
    load_file(
        conn, f"{header}\n{summary}\n".encode("utf-8"), PAYMENTS_FILENAME
    )

    row = conn.execute(
        """
        SELECT payment_count, distinct_bills, card_count, payment_total,
               applied_to_bill, change_given
        FROM analytics.v_daily_payment
        """
    ).fetchone()

    # The report is the spine, so a zero-line report is a zero row, not no row.
    assert row == (0, 0, 0, Decimal("0"), Decimal("0"), Decimal("0"))


def test_payments_venue_alias_collapses_identity(
    conn: psycopg.Connection,
) -> None:
    aliased = PAYMENTS_FILENAME.replace("Example_Venue", "54011")
    result = load_file(
        conn, _payments_bytes(), aliased, venue_aliases={"54011": "Example_Venue"}
    )

    assert result.venue == "Example_Venue"
    assert (
        conn.execute(
            "SELECT venue FROM core.payment_report"
        ).fetchone()[0]
        == "Example_Venue"
    )
