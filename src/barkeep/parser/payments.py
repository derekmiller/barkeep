"""Pure parser for the payments detail CSV export."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from .errors import FormatError, IntegrityError, RowParseError
from .filename import parse_payments_filename
from .models import PaymentLine, PaymentsParseResult, PaymentSummary
from .money import parse_decimal

#: The exact 17-column header of the payments detail export.
PAYMENT_DETAIL_HEADER = (
    "Name",
    "Transaction Number",
    "Auth Number",
    "Applied to Bill",
    "Tip",
    "Surcharges",
    "Payment Amount",
    "CC Tip Out to House",
    "Cash Rounding",
    "Change",
    "Type",
    "Subtotal with Tax",
    "Gratuity",
    "Bill Date",
    "Bill Number",
    "Order Number",
    "Staff",
)

_COLUMN = {name: index for index, name in enumerate(PAYMENT_DETAIL_HEADER)}

#: Every money column carried on a payment line. All are parsed and stored.
_MONEY_COLUMNS = (
    "Applied to Bill",
    "Tip",
    "Surcharges",
    "Payment Amount",
    "CC Tip Out to House",
    "Cash Rounding",
    "Change",
    "Subtotal with Tax",
    "Gratuity",
)

#: The subset of money columns the trailing REPORT SUMMARY row actually totals.
#: ``Subtotal with Tax`` and ``Gratuity`` are per-line metadata, not totalled.
_SUMMARY_COLUMNS = (
    "Applied to Bill",
    "Tip",
    "Surcharges",
    "Payment Amount",
    "CC Tip Out to House",
    "Cash Rounding",
    "Change",
)

#: Maps a model field to the summary column it totals.
_SUMMARY_TOTALS = (
    ("applied_to_bill", "Applied to Bill"),
    ("tip", "Tip"),
    ("surcharges", "Surcharges"),
    ("payment_amount", "Payment Amount"),
    ("cc_tip_out_to_house", "CC Tip Out to House"),
    ("cash_rounding", "Cash Rounding"),
    ("change_amount", "Change"),
)

#: The placeholder the export writes when a line has no reference.
NO_REFERENCE = "-"

_ENTRIES_RE = re.compile(r"\((\d+)\s+entries?\)")


def is_card_transaction(transaction_number: str) -> bool:
    """Return whether a payment line carries a card transaction reference.

    The export uses ``-`` for cash and leaves the column empty on the summary
    row; anything else is a real authorisation reference. This is deliberately
    independent of the display ``Name``, which can be ``Unknown Payment Type``.
    """
    return transaction_number.strip() not in ("", NO_REFERENCE)


def _cell(row: list[str], name: str) -> str:
    return row[_COLUMN[name]]


def _parse_money(row: list[str], name: str, line_number: int) -> Decimal:
    try:
        return parse_decimal(_cell(row, name))
    except RowParseError as exc:
        raise RowParseError(f"row {line_number}, {name!r}: {exc}") from exc


def _parse_bill_date(value: str, line_number: int) -> datetime | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise RowParseError(
            f"row {line_number}, 'Bill Date': expected an ISO timestamp, "
            f"got {value!r}"
        ) from exc


def _parse_payment_line(row: list[str], line_number: int) -> PaymentLine:
    money = {name: _parse_money(row, name, line_number) for name in _MONEY_COLUMNS}

    return PaymentLine(
        line_number=line_number,
        payment_method=_cell(row, "Name"),
        transaction_number=_cell(row, "Transaction Number").strip(),
        auth_number=_cell(row, "Auth Number").strip(),
        applied_to_bill=money["Applied to Bill"],
        tip=money["Tip"],
        surcharges=money["Surcharges"],
        payment_amount=money["Payment Amount"],
        cc_tip_out_to_house=money["CC Tip Out to House"],
        cash_rounding=money["Cash Rounding"],
        change_amount=money["Change"],
        payment_type=_cell(row, "Type"),
        subtotal_with_tax=money["Subtotal with Tax"],
        gratuity=money["Gratuity"],
        bill_date=_parse_bill_date(_cell(row, "Bill Date"), line_number),
        bill_number=_cell(row, "Bill Number").strip(),
        order_number=_cell(row, "Order Number").strip(),
        staff=_cell(row, "Staff"),
    )


def _is_summary_row(row: list[str]) -> bool:
    return row[0].startswith("REPORT SUMMARY")


def _parse_summary_row(row: list[str], line_number: int) -> PaymentSummary:
    money = {
        name: _parse_money(row, name, line_number) for name in _SUMMARY_COLUMNS
    }
    label = row[0]
    match = _ENTRIES_RE.search(label)
    if match is None:
        raise FormatError(
            f"row {line_number}: REPORT SUMMARY row does not state an entry count"
        )

    return PaymentSummary(
        label=label,
        entries=int(match.group(1)),
        applied_to_bill=money["Applied to Bill"],
        tip=money["Tip"],
        surcharges=money["Surcharges"],
        payment_amount=money["Payment Amount"],
        cc_tip_out_to_house=money["CC Tip Out to House"],
        cash_rounding=money["Cash Rounding"],
        change_amount=money["Change"],
    )


def _check_summary_totals(
    rows: list[PaymentLine], summary: PaymentSummary
) -> None:
    """Raise :class:`IntegrityError` unless every totalled column matches.

    The entry count is checked too: it is the only thing that notices a row
    lost between the body and the totals when the lost row is zero-valued.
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


def _warnings(rows: list[PaymentLine], business_date: date) -> list[str]:
    warnings: list[str] = []

    allowed = {business_date, business_date + timedelta(days=1)}
    outside = [
        row
        for row in rows
        if row.bill_date is not None and row.bill_date.date() not in allowed
    ]
    if outside:
        warnings.append(
            f"{len(outside)} payment line(s) have Bill Date outside "
            f"{business_date} and the following day"
        )

    # A repeated card reference can be legitimate (a split tender on one bill
    # may reuse it), so this is a warning rather than a rejected file.
    seen: dict[str, int] = {}
    repeated: set[str] = set()
    for row in rows:
        if not is_card_transaction(row.transaction_number):
            continue
        if row.transaction_number in seen:
            repeated.add(row.transaction_number)
        else:
            seen[row.transaction_number] = row.line_number
    if repeated:
        warnings.append(
            f"{len(repeated)} transaction number(s) appear on more than one "
            "payment line"
        )

    return warnings


def parse_payments_csv(data: bytes, filename: str) -> PaymentsParseResult:
    """Parse a payments detail CSV export into a :class:`PaymentsParseResult`.

    Pure function: the same ``data`` and ``filename`` always produce the same
    result, with no I/O, global state, or clock reads.

    The business date comes only from the filename. The trailing
    ``REPORT SUMMARY (N entries)`` row is cross-checked against the body and
    excluded from :attr:`PaymentsParseResult.rows`.
    """
    venue, business_date = parse_payments_filename(filename)

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FormatError("CSV is not valid UTF-8") from exc

    reader = csv.reader(io.StringIO(text, newline=""))

    try:
        header = next(reader)
    except StopIteration as exc:
        raise FormatError("CSV is empty") from exc

    if tuple(header) != PAYMENT_DETAIL_HEADER:
        raise FormatError(
            f"CSV header does not match the accepted layout: {header!r}"
        )

    rows: list[PaymentLine] = []
    summary: PaymentSummary | None = None

    for line_number, raw in enumerate(reader, start=2):
        if not any(cell.strip() for cell in raw):
            # Blank padding lines (e.g. a trailing "\n\n") carry no data.
            continue

        if len(raw) != len(PAYMENT_DETAIL_HEADER):
            raise RowParseError(
                f"row {line_number}: expected {len(PAYMENT_DETAIL_HEADER)} "
                f"columns, got {len(raw)}"
            )

        if _is_summary_row(raw):
            if summary is not None:
                raise IntegrityError(
                    f"row {line_number}: more than one REPORT SUMMARY row"
                )
            summary = _parse_summary_row(raw, line_number)
            continue

        rows.append(_parse_payment_line(raw, line_number))

    if summary is not None:
        _check_summary_totals(rows, summary)

    return PaymentsParseResult(
        venue=venue,
        business_date=business_date,
        rows=rows,
        summary=summary,
        warnings=_warnings(rows, business_date),
    )
