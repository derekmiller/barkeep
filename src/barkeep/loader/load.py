"""Idempotent loading of parsed daily reports into Postgres."""

from __future__ import annotations

import fnmatch
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import psycopg

from barkeep import __version__ as PARSER_VERSION
from barkeep.parser import (
    ParseError,
    ParseResult,
    PaymentsParseResult,
    ReportKind,
    is_report_filename,
    parse_report,
    parse_report_filename,
)

from .errors import LoaderError, ReportRejected
from .venues import canonical_venue, venue_aliases_from_env

Status = str


@dataclass(frozen=True)
class LoadResult:
    """Outcome of loading one CSV file."""

    filename: str
    status: Status
    venue: str | None = None
    business_date: date | None = None
    message: str | None = None
    report_type: str | None = None


def _log(
    conn: psycopg.Connection,
    *,
    filename: str,
    status: Status,
    venue: str | None,
    business_date: date | None,
    content_sha256: str | None = None,
    message: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO core.ingest_log (
            venue, business_date, filename,
            content_sha256, parser_version, status, message
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            venue,
            business_date,
            filename,
            content_sha256,
            PARSER_VERSION,
            status,
            message,
        ),
    )


def _require_summary(
    result: ParseResult | PaymentsParseResult, filename: str, digest: str
) -> None:
    # The parsers accept a file without its REPORT SUMMARY row, but every real
    # export ends with one. A file cut off cleanly between rows still parses, and
    # only the summary cross-check could notice the missing tail, so loading it
    # would publish a short day as a complete one.
    if result.summary is None:
        raise ReportRejected(
            f"{filename}: no REPORT SUMMARY row; the file may be truncated",
            venue=result.venue,
            business_date=result.business_date,
            content_sha256=digest,
        )


def load_file(
    conn: psycopg.Connection,
    data: bytes,
    filename: str,
    *,
    venue_aliases: Mapping[str, str] | None = None,
) -> LoadResult:
    """Parse and load one daily report, replacing any existing report for its date.

    The report family is taken from the filename: a daily detailed-sales export
    loads into ``core.report``/``core.sale_line``, a payments detail export into
    ``core.payment_report``/``core.payment_line``. Each family is keyed by
    ``(venue, business_date)``, so a sales report and a payments report for one
    day coexist.

    Re-loading identical bytes is a no-op; loading different bytes for the same
    business date replaces that day's facts atomically.

    A report without its ``REPORT SUMMARY`` row is rejected with
    :class:`ReportRejected`: the summary is the only cross-check that can detect
    a file truncated between rows.

    ``venue_aliases`` maps the venue recorded in the filename onto its canonical
    name (see :mod:`barkeep.loader.venues`). It defaults to
    ``BARKEEP_VENUE_ALIASES``; pass an explicit mapping to bypass the environment.
    """
    parsed = parse_report(data, filename)
    aliases = (
        venue_aliases_from_env() if venue_aliases is None else venue_aliases
    )
    canonical = canonical_venue(parsed.venue, aliases)
    if canonical != parsed.venue:
        parsed = replace(parsed, venue=canonical)

    digest = hashlib.sha256(data).hexdigest()
    _require_summary(parsed, filename, digest)

    try:
        if isinstance(parsed, PaymentsParseResult):
            status, message = _apply_payments_report(
                conn, parsed, digest, filename
            )
            report_type = ReportKind.PAYMENT_DETAIL.value
        else:
            status, message = _apply_report(conn, parsed, digest, filename)
            report_type = ReportKind.DAILY_SALES.value
    except psycopg.Error as exc:
        raise LoaderError(f"{filename}: database error: {exc}") from exc

    return LoadResult(
        filename=filename,
        status=status,
        venue=parsed.venue,
        business_date=parsed.business_date,
        message=message,
        report_type=report_type,
    )


_SALE_LINE_COLUMNS = (
    "report_id",
    "line_number",
    "order_item_id",
    "order_id",
    "bill_number",
    "item_id",
    "item_name",
    "item_key",
    "short_name",
    "upc",
    "sales_category",
    "menu_group",
    "menu_group_id",
    "quantity",
    "pre_tax_amount",
    "total_amount",
    "item_discounts",
    "bill_discounts",
    "base_price",
    "actual_cost",
    "total_tax",
    "text_modifier_amount",
    "is_modifier",
    "is_voided",
    "course_number",
    "default_course_number",
    "paid_at",
    "sent_at",
    "server",
    "table_name",
    "party_name",
    "section_name",
    "order_type",
)


def _sale_line_values(report_id: int, row: Any) -> tuple[Any, ...]:
    return (
        report_id,
        row.line_number,
        row.order_item_id,
        row.order_id,
        row.bill_number,
        row.item_id,
        row.item_name,
        row.item_key,
        row.short_name,
        row.upc,
        row.sales_category,
        row.menu_group,
        row.menu_group_id,
        row.quantity,
        row.pre_tax_amount,
        row.total_amount,
        row.item_discounts,
        row.bill_discounts,
        row.base_price,
        row.actual_cost,
        row.total_tax,
        row.text_modifier_amount,
        row.is_modifier,
        row.is_voided,
        row.course_number,
        row.default_course_number,
        row.paid_at,
        row.sent_at,
        row.server,
        row.table_name,
        row.party_name,
        row.section_name,
        row.order_type,
    )


def _apply_report(
    conn: psycopg.Connection,
    parsed: ParseResult,
    digest: str,
    filename: str,
) -> tuple[str, str | None]:
    """Insert, replace, or skip one report; return ``(status, message)``."""
    with conn.transaction():
        # Serialise concurrent loads of the same business date. SELECT ... FOR
        # UPDATE cannot lock a row that does not exist yet, so two concurrent
        # first-loads would otherwise race into report_business_date_unique.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"{parsed.venue}|{parsed.business_date}|daily",),
        )

        existing = conn.execute(
            """
            SELECT id, content_sha256
            FROM core.report
            WHERE venue = %s AND business_date = %s
            FOR UPDATE
            """,
            (parsed.venue, parsed.business_date),
        ).fetchone()

        if existing is not None and existing[1] == digest:
            _log(
                conn,
                filename=filename,
                status="skipped",
                venue=parsed.venue,
                business_date=parsed.business_date,
                content_sha256=digest,
                message="identical report already loaded",
            )
            return "skipped", "identical report already loaded"

        if existing is not None:
            report_id = existing[0]
            conn.execute(
                "DELETE FROM core.sale_line WHERE report_id = %s", (report_id,)
            )
            conn.execute(
                "DELETE FROM core.report_summary WHERE report_id = %s",
                (report_id,),
            )
            conn.execute(
                """
                UPDATE core.report
                SET filename = %s,
                    content_sha256 = %s,
                    parser_version = %s,
                    ingested_at = now()
                WHERE id = %s
                """,
                (filename, digest, PARSER_VERSION, report_id),
            )
            status = "replaced"
        else:
            inserted = conn.execute(
                """
                INSERT INTO core.report (
                    venue, business_date, filename,
                    content_sha256, parser_version
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    parsed.venue,
                    parsed.business_date,
                    filename,
                    digest,
                    PARSER_VERSION,
                ),
            ).fetchone()
            report_id = inserted[0]
            status = "loaded"

        if parsed.summary is not None:
            summary = parsed.summary
            conn.execute(
                """
                INSERT INTO core.report_summary (
                    report_id, label, entries, quantity,
                    pre_tax_amount, total_amount, item_discounts,
                    bill_discounts, base_price, actual_cost,
                    total_tax, text_modifier_amount
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    report_id,
                    summary.label,
                    summary.entries,
                    summary.quantity,
                    summary.pre_tax_amount,
                    summary.total_amount,
                    summary.item_discounts,
                    summary.bill_discounts,
                    summary.base_price,
                    summary.actual_cost,
                    summary.total_tax,
                    summary.text_modifier_amount,
                ),
            )

        placeholders = ", ".join(["%s"] * len(_SALE_LINE_COLUMNS))
        with conn.cursor() as cursor:
            cursor.executemany(
                f"""
                INSERT INTO core.sale_line ({", ".join(_SALE_LINE_COLUMNS)})
                VALUES ({placeholders})
                """,
                [_sale_line_values(report_id, row) for row in parsed.rows],
            )

        _log(
            conn,
            filename=filename,
            status=status,
            venue=parsed.venue,
            business_date=parsed.business_date,
            content_sha256=digest,
        )

    return status, None


_PAYMENT_LINE_COLUMNS = (
    "report_id",
    "line_number",
    "payment_method",
    "transaction_number",
    "auth_number",
    "applied_to_bill",
    "tip",
    "surcharges",
    "payment_amount",
    "cc_tip_out_to_house",
    "cash_rounding",
    "change_amount",
    "payment_type",
    "subtotal_with_tax",
    "gratuity",
    "bill_date",
    "bill_number",
    "order_number",
    "staff",
)


def _payment_line_values(report_id: int, row: Any) -> tuple[Any, ...]:
    return (
        report_id,
        row.line_number,
        row.payment_method,
        row.transaction_number,
        row.auth_number,
        row.applied_to_bill,
        row.tip,
        row.surcharges,
        row.payment_amount,
        row.cc_tip_out_to_house,
        row.cash_rounding,
        row.change_amount,
        row.payment_type,
        row.subtotal_with_tax,
        row.gratuity,
        row.bill_date,
        row.bill_number,
        row.order_number,
        row.staff,
    )


def _apply_payments_report(
    conn: psycopg.Connection,
    parsed: PaymentsParseResult,
    digest: str,
    filename: str,
) -> tuple[str, str | None]:
    """Insert, replace, or skip one payments report; return ``(status, message)``."""
    with conn.transaction():
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"{parsed.venue}|{parsed.business_date}|payments",),
        )

        existing = conn.execute(
            """
            SELECT id, content_sha256
            FROM core.payment_report
            WHERE venue = %s AND business_date = %s
            FOR UPDATE
            """,
            (parsed.venue, parsed.business_date),
        ).fetchone()

        if existing is not None and existing[1] == digest:
            _log(
                conn,
                filename=filename,
                status="skipped",
                venue=parsed.venue,
                business_date=parsed.business_date,
                content_sha256=digest,
                message="identical report already loaded",
            )
            return "skipped", "identical report already loaded"

        if existing is not None:
            report_id = existing[0]
            conn.execute(
                "DELETE FROM core.payment_line WHERE report_id = %s",
                (report_id,),
            )
            conn.execute(
                "DELETE FROM core.payment_report_summary WHERE report_id = %s",
                (report_id,),
            )
            conn.execute(
                """
                UPDATE core.payment_report
                SET filename = %s,
                    content_sha256 = %s,
                    parser_version = %s,
                    ingested_at = now()
                WHERE id = %s
                """,
                (filename, digest, PARSER_VERSION, report_id),
            )
            status = "replaced"
        else:
            inserted = conn.execute(
                """
                INSERT INTO core.payment_report (
                    venue, business_date, filename,
                    content_sha256, parser_version
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    parsed.venue,
                    parsed.business_date,
                    filename,
                    digest,
                    PARSER_VERSION,
                ),
            ).fetchone()
            report_id = inserted[0]
            status = "loaded"

        if parsed.summary is not None:
            summary = parsed.summary
            conn.execute(
                """
                INSERT INTO core.payment_report_summary (
                    report_id, label, entries, applied_to_bill, tip, surcharges,
                    payment_amount, cc_tip_out_to_house, cash_rounding,
                    change_amount
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    report_id,
                    summary.label,
                    summary.entries,
                    summary.applied_to_bill,
                    summary.tip,
                    summary.surcharges,
                    summary.payment_amount,
                    summary.cc_tip_out_to_house,
                    summary.cash_rounding,
                    summary.change_amount,
                ),
            )

        placeholders = ", ".join(["%s"] * len(_PAYMENT_LINE_COLUMNS))
        with conn.cursor() as cursor:
            cursor.executemany(
                f"""
                INSERT INTO core.payment_line (
                    {", ".join(_PAYMENT_LINE_COLUMNS)}
                )
                VALUES ({placeholders})
                """,
                [_payment_line_values(report_id, row) for row in parsed.rows],
            )

        _log(
            conn,
            filename=filename,
            status=status,
            venue=parsed.venue,
            business_date=parsed.business_date,
            content_sha256=digest,
        )

    return status, None


def _failure_details(
    data: bytes,
    filename: str,
    exc: Exception,
    aliases: Mapping[str, str],
) -> dict[str, Any]:
    """Return log columns for a failed attempt, derived from bytes and filename.

    The hash is always available; the report identity is only filled in when a
    :class:`ReportRejected` supplies it (the file parsed but was refused) or when
    the filename itself matches the report contract. The venue is canonicalised
    so the log agrees with what a successful load would have written.
    """
    details: dict[str, Any] = {"content_sha256": hashlib.sha256(data).hexdigest()}

    venue = getattr(exc, "venue", None)
    business_date = getattr(exc, "business_date", None)

    if venue is None:
        try:
            venue, business_date, _ = parse_report_filename(filename)
        except ParseError:
            return details

    details["venue"] = canonical_venue(venue, aliases)
    details["business_date"] = business_date
    return details


def record_failure(
    conn: psycopg.Connection,
    filename: str,
    message: str,
    *,
    venue: str | None = None,
    business_date: date | None = None,
    content_sha256: str | None = None,
) -> None:
    """Record a failed ingest without aborting the rest of a directory load."""
    with conn.transaction():
        _log(
            conn,
            filename=filename,
            status="failed",
            venue=venue,
            business_date=business_date,
            content_sha256=content_sha256,
            message=message,
        )


def record_file_failure(
    conn: psycopg.Connection,
    filename: str,
    data: bytes,
    exc: Exception,
    *,
    venue_aliases: Mapping[str, str] | None = None,
) -> None:
    """Record a failed attempt, deriving the hash and identity from ``data``."""
    aliases = (
        venue_aliases_from_env() if venue_aliases is None else venue_aliases
    )
    record_failure(
        conn,
        filename,
        str(exc),
        **_failure_details(data, filename, exc, aliases),
    )


def _matching_files(directory: Path, pattern: str) -> list[Path]:
    """Return matching files whose names are a supported report contract.

    Only filenames that match a known report family are attempted; anything
    else (``notes.csv``, the retired weekly ``SalesByMenuItem`` format, an
    unneeded ``Payments(Summary)`` export) is ignored rather than logged as a
    failure. Email ingestion accepts ``*.CSV``, so the match is lowercased to
    stay consistent with the case-insensitive filename contract.
    """
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file()
        and fnmatch.fnmatch(path.name.lower(), pattern.lower())
        and is_report_filename(path.name)
    )


def load_directory(
    conn: psycopg.Connection,
    directory: str | Path,
    *,
    pattern: str = "*.csv",
    venue_aliases: Mapping[str, str] | None = None,
) -> list[LoadResult]:
    """Load every supported report CSV in ``directory``, continuing after failures.

    Files whose names match no supported report contract are ignored. Every
    other matching file is attempted; a failure is recorded in
    ``core.ingest_log`` and the batch continues.
    """
    aliases = (
        venue_aliases_from_env() if venue_aliases is None else venue_aliases
    )
    results: list[LoadResult] = []
    for path in _matching_files(Path(directory), pattern):
        data = path.read_bytes()
        try:
            results.append(
                load_file(
                    conn,
                    data,
                    path.name,
                    venue_aliases=aliases,
                )
            )
        except Exception as exc:  # noqa: BLE001 - report and continue
            record_file_failure(
                conn, path.name, data, exc, venue_aliases=aliases
            )
            results.append(
                LoadResult(filename=path.name, status="failed", message=str(exc))
            )
    return results
