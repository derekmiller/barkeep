"""Pure parser for the daily detailed-sales export.

The public entry point is :func:`parse_csv`; everything else here supports it.
This package performs no I/O, database access, or scheduling.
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
    REPORT_NAME,
    is_legacy_report_filename,
    is_report_filename,
    parse_filename,
)
from .models import DailySummary, ParseResult, SaleLine
from .money import parse_decimal, parse_percentage
from .normalise import normalise_key
from .parse import HEADER, parse_csv

__all__ = [
    "HEADER",
    "REPORT_NAME",
    "DailySummary",
    "FilenameParseError",
    "FormatError",
    "IntegrityError",
    "ParseError",
    "ParseResult",
    "RowParseError",
    "SaleLine",
    "is_legacy_report_filename",
    "is_report_filename",
    "normalise_key",
    "parse_csv",
    "parse_decimal",
    "parse_filename",
    "parse_percentage",
]
