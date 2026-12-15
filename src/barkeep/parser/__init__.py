"""Pure parser for the supported TouchBistro CSV exports.

The public entry points are :func:`parse_csv` (daily detailed sales),
:func:`parse_payments_csv` (payments detail), and :func:`parse_report` (dispatch
on the filename). Everything else here supports them. This package performs no
I/O, database access, or scheduling.
"""

from __future__ import annotations

from .errors import (
    FilenameParseError,
    FormatError,
    IntegrityError,
    ParseError,
    RowParseError,
)
from .filename import (
    PAYMENT_DETAIL_REPORT_NAME,
    REPORT_NAME,
    ReportKind,
    is_legacy_report_filename,
    is_payments_filename,
    is_report_filename,
    parse_filename,
    parse_payments_filename,
    parse_report_filename,
)
from .models import (
    DailySummary,
    ParseResult,
    PaymentLine,
    PaymentsParseResult,
    PaymentSummary,
    SaleLine,
)
from .money import parse_decimal, parse_percentage
from .normalise import normalise_key
from .parse import HEADER, parse_csv, parse_report
from .payments import (
    PAYMENT_DETAIL_HEADER,
    is_card_transaction,
    parse_payments_csv,
)

__all__ = [
    "HEADER",
    "PAYMENT_DETAIL_HEADER",
    "PAYMENT_DETAIL_REPORT_NAME",
    "REPORT_NAME",
    "DailySummary",
    "FilenameParseError",
    "FormatError",
    "IntegrityError",
    "ParseError",
    "ParseResult",
    "PaymentLine",
    "PaymentSummary",
    "PaymentsParseResult",
    "ReportKind",
    "RowParseError",
    "SaleLine",
    "is_card_transaction",
    "is_legacy_report_filename",
    "is_payments_filename",
    "is_report_filename",
    "normalise_key",
    "parse_csv",
    "parse_decimal",
    "parse_filename",
    "parse_payments_csv",
    "parse_payments_filename",
    "parse_percentage",
    "parse_report",
    "parse_report_filename",
]
