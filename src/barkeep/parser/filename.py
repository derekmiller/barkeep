"""Filename contracts for the supported report families.

Daily detailed sales::

    {venue}-DetailedSales-{YYYY-MM-DD}-{YYYY-MM-DD}.csv

Payments detail::

    {venue}-Payments(Detail)-{YYYY-MM-DD}-{YYYY-MM-DD}.csv

In both families the two dates are the same business date. The reports contain
transactions whose times may run past midnight, so the business date comes only
from the filename, never from a row timestamp.
"""

from __future__ import annotations

import re
from datetime import date
from enum import Enum
from pathlib import Path

from .errors import FilenameParseError, ParseError


class ReportKind(str, Enum):
    """The report family a filename belongs to."""

    DAILY_SALES = "daily_sales"
    PAYMENT_DETAIL = "payment_detail"


#: The vendor's daily detailed-sales report name, confined to this module.
REPORT_NAME = "DetailedSales"

#: The vendor's payments detail report name, confined to this module.
PAYMENT_DETAIL_REPORT_NAME = "Payments(Detail)"

_DAILY_SALES_RE = re.compile(
    rf"^(?P<venue>.+)-(?i:{re.escape(REPORT_NAME)})-"
    r"(?P<start>\d{4}-\d{2}-\d{2})-"
    r"(?P<end>\d{4}-\d{2}-\d{2})"
    r"(?i:\.csv)$"
)

_PAYMENT_DETAIL_RE = re.compile(
    rf"^(?P<venue>.+)-(?i:{re.escape(PAYMENT_DETAIL_REPORT_NAME)})-"
    r"(?P<start>\d{4}-\d{2}-\d{2})-"
    r"(?P<end>\d{4}-\d{2}-\d{2})"
    r"(?i:\.csv)$"
)


def _single_business_date(
    match: re.Match[str], filename: str, report_label: str
) -> tuple[str, date]:
    try:
        period_start = date.fromisoformat(match.group("start"))
        period_end = date.fromisoformat(match.group("end"))
    except ValueError as exc:
        raise FilenameParseError(
            f"filename contains an invalid date: {filename!r}"
        ) from exc

    if period_start != period_end:
        raise FilenameParseError(
            f"{report_label} filename must name one business date: {filename!r}"
        )

    return match.group("venue"), period_start


def parse_filename(filename: str) -> tuple[str, date]:
    """Extract ``(venue, business_date)`` from a daily detailed-sales filename.

    The CSV carries no date column, so the business date comes only from the
    filename. Both filename dates must agree; a range is not a daily report.
    Any name that does not match the contract raises
    :class:`FilenameParseError`; nothing is guessed.
    """
    match = _DAILY_SALES_RE.match(Path(filename).name)
    if match is None:
        raise FilenameParseError(
            f"filename does not match the daily report contract: {filename!r}"
        )
    return _single_business_date(match, filename, "daily report")


def parse_payments_filename(filename: str) -> tuple[str, date]:
    """Extract ``(venue, business_date)`` from a payments detail filename.

    Same rules as :func:`parse_filename`: one business date, matched exactly,
    nothing guessed.
    """
    match = _PAYMENT_DETAIL_RE.match(Path(filename).name)
    if match is None:
        raise FilenameParseError(
            f"filename does not match the payments report contract: {filename!r}"
        )
    return _single_business_date(match, filename, "payments report")


def parse_report_filename(filename: str) -> tuple[str, date, ReportKind]:
    """Extract ``(venue, business_date, kind)`` from any supported filename.

    Raises :class:`FilenameParseError` when the name matches no supported
    report family.
    """
    if _DAILY_SALES_RE.match(Path(filename).name):
        venue, business_date = parse_filename(filename)
        return venue, business_date, ReportKind.DAILY_SALES
    if _PAYMENT_DETAIL_RE.match(Path(filename).name):
        venue, business_date = parse_payments_filename(filename)
        return venue, business_date, ReportKind.PAYMENT_DETAIL
    raise FilenameParseError(
        f"filename does not match a supported report contract: {filename!r}"
    )


def is_report_filename(filename: str) -> bool:
    """Return whether ``filename`` matches a supported report contract."""
    try:
        parse_report_filename(filename)
    except ParseError:
        return False
    return True


def is_payments_filename(filename: str) -> bool:
    """Return whether ``filename`` matches the payments detail contract."""
    try:
        parse_payments_filename(filename)
    except ParseError:
        return False
    return True


def is_legacy_report_filename(filename: str) -> bool:
    """Return whether ``filename`` is the retired weekly report format."""
    return "salesbymenuitem" in Path(filename).name.lower()
