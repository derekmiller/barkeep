"""Public entry point for parsing the daily detailed-sales CSV export."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from .errors import FormatError, IntegrityError, RowParseError
from .filename import ReportKind, parse_filename, parse_report_filename
from .models import DailySummary, ParseResult, PaymentsParseResult, SaleLine
from .money import parse_decimal
from .normalise import normalise_key
from .payments import parse_payments_csv

#: The exact 30-column header of the daily export.
HEADER = (
    "Sales Category",
    "Menu Group",
    "Menu Group ID",
    "Menu Item",
    "Short Name (Menu item)",
    "Menu Item ID",
    "UPC",
    "Quantity",
    "Course Number",
    "Default Course Number",
    "Order Item ID",
    "Is Menu Item Modifier",
    "Text Modifier Amount",
    "Pre-tax Amount",
    "Total Amount",
    "Item Discounts",
    "Bill Discounts",
    "Is Voided",
    "Base Price",
    "Actual Cost",
    "Paid Time",
    "Sent Time",
    "Order ID",
    "Bill Number",
    "Total Tax",
    "Server",
    "Table Name",
    "Party Name",
    "Section Name",
    "Order Type",
)

_COLUMN = {name: index for index, name in enumerate(HEADER)}

_NUMERIC_COLUMNS = (
    "Quantity",
    "Text Modifier Amount",
    "Pre-tax Amount",
    "Total Amount",
    "Item Discounts",
    "Bill Discounts",
    "Base Price",
    "Actual Cost",
    "Total Tax",
)

#: Maps a model field to the summary column it totals.
_SUMMARY_TOTALS = (
    ("quantity", "Quantity"),
    ("pre_tax_amount", "Pre-tax Amount"),
    ("total_amount", "Total Amount"),
    ("item_discounts", "Item Discounts"),
    ("bill_discounts", "Bill Discounts"),
    ("base_price", "Base Price"),
    ("actual_cost", "Actual Cost"),
    ("total_tax", "Total Tax"),
    ("text_modifier_amount", "Text Modifier Amount"),
)

_ENTRIES_RE = re.compile(r"\((\d+)\s+entries?\)")


def _cell(row: list[str], name: str, line_number: int) -> str:
    return row[_COLUMN[name]]


def _parse_yes_no(value: str, field: str, line_number: int) -> bool:
    cleaned = value.strip().lower()
    if cleaned == "yes":
        return True
    if cleaned == "no":
        return False
    raise RowParseError(
        f"row {line_number}, {field!r}: expected 'Yes' or 'No', got {value!r}"
    )


def _parse_course(value: str, field: str, line_number: int) -> int | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError as exc:
        raise RowParseError(
            f"row {line_number}, {field!r}: expected an integer, got {value!r}"
        ) from exc


def _parse_timestamp(value: str, field: str, line_number: int) -> datetime | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise RowParseError(
            f"row {line_number}, {field!r}: expected an ISO timestamp, "
            f"got {value!r}"
        ) from exc


def _parse_numeric(
    row: list[str], line_number: int
) -> dict[str, Decimal]:
    values: dict[str, Decimal] = {}
    for name in _NUMERIC_COLUMNS:
        try:
            values[name] = parse_decimal(_cell(row, name, line_number))
        except RowParseError as exc:
            raise RowParseError(f"row {line_number}, {name!r}: {exc}") from exc
    return values


def _is_summary_row(row: list[str]) -> bool:
    return row[0].startswith("REPORT SUMMARY")


def _parse_sale_line(
    row: list[str], line_number: int
) -> SaleLine:
    values = _parse_numeric(row, line_number)

    item_id = _cell(row, "Menu Item ID", line_number).strip()
    if not item_id:
        raise RowParseError(f"row {line_number}: empty Menu Item ID")

    order_item_id = _cell(row, "Order Item ID", line_number).strip()
    if not order_item_id:
        raise RowParseError(f"row {line_number}: empty Order Item ID")

    item_name = _cell(row, "Menu Item", line_number)

    return SaleLine(
        line_number=line_number,
        order_item_id=order_item_id,
        order_id=_cell(row, "Order ID", line_number).strip(),
        bill_number=_cell(row, "Bill Number", line_number).strip(),
        item_id=item_id,
        item_name=item_name,
        item_key=normalise_key(item_name),
        short_name=_cell(row, "Short Name (Menu item)", line_number),
        upc=_cell(row, "UPC", line_number),
        sales_category=_cell(row, "Sales Category", line_number).strip(),
        menu_group=_cell(row, "Menu Group", line_number),
        menu_group_id=_cell(row, "Menu Group ID", line_number).strip(),
        quantity=values["Quantity"],
        pre_tax_amount=values["Pre-tax Amount"],
        total_amount=values["Total Amount"],
        item_discounts=values["Item Discounts"],
        bill_discounts=values["Bill Discounts"],
        base_price=values["Base Price"],
        actual_cost=values["Actual Cost"],
        total_tax=values["Total Tax"],
        text_modifier_amount=values["Text Modifier Amount"],
        is_modifier=_parse_yes_no(
            _cell(row, "Is Menu Item Modifier", line_number),
            "Is Menu Item Modifier",
            line_number,
        ),
        is_voided=_parse_yes_no(
            _cell(row, "Is Voided", line_number), "Is Voided", line_number
        ),
        course_number=_parse_course(
            _cell(row, "Course Number", line_number),
            "Course Number",
            line_number,
        ),
        default_course_number=_parse_course(
            _cell(row, "Default Course Number", line_number),
            "Default Course Number",
            line_number,
        ),
        paid_at=_parse_timestamp(
            _cell(row, "Paid Time", line_number), "Paid Time", line_number
        ),
        sent_at=_parse_timestamp(
            _cell(row, "Sent Time", line_number), "Sent Time", line_number
        ),
        server=_cell(row, "Server", line_number),
        table_name=_cell(row, "Table Name", line_number),
        party_name=_cell(row, "Party Name", line_number),
        section_name=_cell(row, "Section Name", line_number),
        order_type=_cell(row, "Order Type", line_number),
    )


def _parse_summary_row(row: list[str], line_number: int) -> DailySummary:
    values = _parse_numeric(row, line_number)
    label = row[0]
    match = _ENTRIES_RE.search(label)
    if match is None:
        raise FormatError(
            f"row {line_number}: REPORT SUMMARY row does not state an entry count"
        )

    return DailySummary(
        label=label,
        entries=int(match.group(1)),
        quantity=values["Quantity"],
        pre_tax_amount=values["Pre-tax Amount"],
        total_amount=values["Total Amount"],
        item_discounts=values["Item Discounts"],
        bill_discounts=values["Bill Discounts"],
        base_price=values["Base Price"],
        actual_cost=values["Actual Cost"],
        total_tax=values["Total Tax"],
        text_modifier_amount=values["Text Modifier Amount"],
    )


def _check_summary_totals(rows: list[SaleLine], summary: DailySummary) -> None:
    """Raise :class:`IntegrityError` unless every body-row total equals the summary.

    Units alone can agree while money does not, so every totalled column is
    checked. The entry count from the summary label is checked too: it is the
    only thing that notices a row lost between the body and the totals when the
    lost row happens to be zero-valued.
    """
    if summary.entries != len(rows):
        raise IntegrityError(
            f"summary claims {summary.entries} entries, but {len(rows)} "
            "body rows were parsed"
        )

    for field, column in _SUMMARY_TOTALS:
        total = sum((getattr(row, field) for row in rows), Decimal("0"))
        expected = getattr(summary, field)
        if total != expected:
            raise IntegrityError(
                f"summary {field} ({expected}) != sum of body rows ({total})"
            )


def _paid_time_warnings(rows: list[SaleLine], business_date: date) -> list[str]:
    allowed = {business_date, business_date + timedelta(days=1)}
    outside = [
        row
        for row in rows
        if row.paid_at is not None and row.paid_at.date() not in allowed
    ]
    if not outside:
        return []
    return [
        f"{len(outside)} line(s) have Paid Time outside {business_date} "
        f"and the following day"
    ]


def parse_csv(data: bytes, filename: str) -> ParseResult:
    """Parse a daily detailed-sales CSV export into a :class:`ParseResult`.

    Pure function: the same ``data`` and ``filename`` always produce the same
    result, with no I/O, global state, or clock reads.

    The business date comes only from the filename. The trailing
    ``REPORT SUMMARY (N entries)`` row is cross-checked against the body and
    excluded from :attr:`ParseResult.rows`.
    """
    venue, business_date = parse_filename(filename)

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FormatError("CSV is not valid UTF-8") from exc

    reader = csv.reader(io.StringIO(text, newline=""))

    try:
        header = next(reader)
    except StopIteration as exc:
        raise FormatError("CSV is empty") from exc

    if tuple(header) != HEADER:
        raise FormatError(f"CSV header does not match the accepted layout: {header!r}")

    rows: list[SaleLine] = []
    summary: DailySummary | None = None
    seen_order_items: dict[str, int] = {}

    for line_number, raw in enumerate(reader, start=2):
        if not any(cell.strip() for cell in raw):
            # Blank padding lines (e.g. a trailing "\n\n") carry no data.
            continue

        if len(raw) != len(HEADER):
            raise RowParseError(
                f"row {line_number}: expected {len(HEADER)} columns, got {len(raw)}"
            )

        if _is_summary_row(raw):
            if summary is not None:
                raise IntegrityError(
                    f"row {line_number}: more than one REPORT SUMMARY row"
                )
            summary = _parse_summary_row(raw, line_number)
            continue

        row = _parse_sale_line(raw, line_number)
        first_line = seen_order_items.get(row.order_item_id)
        if first_line is not None:
            raise IntegrityError(
                f"row {line_number}: duplicate Order Item ID "
                f"{row.order_item_id!r} (first seen on row {first_line})"
            )
        seen_order_items[row.order_item_id] = line_number
        rows.append(row)

    if summary is not None:
        _check_summary_totals(rows, summary)

    warnings = _paid_time_warnings(rows, business_date)

    return ParseResult(
        venue=venue,
        business_date=business_date,
        rows=rows,
        summary=summary,
        warnings=warnings,
    )


def parse_report(data: bytes, filename: str) -> ParseResult | PaymentsParseResult:
    """Parse a report of any supported family, dispatching on the filename.

    Pure, like the family parsers it calls. Raises :class:`FilenameParseError`
    for a name that matches no supported contract.
    """
    _, _, kind = parse_report_filename(filename)
    if kind is ReportKind.PAYMENT_DETAIL:
        return parse_payments_csv(data, filename)
    return parse_csv(data, filename)
