"""Filename contract for the daily detailed-sales export.

    {venue}-DetailedSales-{YYYY-MM-DD}-{YYYY-MM-DD}.csv

The two dates are the same business date. The report contains transaction rows
whose paid times may run past midnight, so the business date comes only from the
filename, never from a row timestamp.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .errors import FilenameParseError, ParseError

#: The vendor's report name, confined to this module.
REPORT_NAME = "DetailedSales"

_FILENAME_RE = re.compile(
    rf"^(?P<venue>.+)-(?i:{REPORT_NAME})-"
    r"(?P<start>\d{4}-\d{2}-\d{2})-"
    r"(?P<end>\d{4}-\d{2}-\d{2})"
    r"(?i:\.csv)$"
)


def parse_filename(filename: str) -> tuple[str, date]:
    """Extract ``(venue, business_date)`` from a report filename.

    The CSV carries no date column, so the business date comes only from the
    filename. Both filename dates must agree; a range is not a daily report.
    Any name that does not match the contract raises
    :class:`FilenameParseError`; nothing is guessed.
    """
    match = _FILENAME_RE.match(Path(filename).name)
    if match is None:
        raise FilenameParseError(
            f"filename does not match the daily report contract: {filename!r}"
        )

    try:
        period_start = date.fromisoformat(match.group("start"))
        period_end = date.fromisoformat(match.group("end"))
    except ValueError as exc:
        raise FilenameParseError(
            f"filename contains an invalid date: {filename!r}"
        ) from exc

    if period_start != period_end:
        raise FilenameParseError(
            f"daily report filename must name one business date: {filename!r}"
        )

    return match.group("venue"), period_start


def is_report_filename(filename: str) -> bool:
    """Return whether ``filename`` matches the daily report contract."""
    try:
        parse_filename(filename)
    except ParseError:
        return False
    return True


def is_legacy_report_filename(filename: str) -> bool:
    """Return whether ``filename`` is the retired weekly report format."""
    return "salesbymenuitem" in Path(filename).name.lower()
