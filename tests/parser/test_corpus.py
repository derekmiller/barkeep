"""Opt-in scan over a corpus of real report exports (sales and payments).

The corpus lives at ``data/raw/`` and is gitignored, so real sales data is never
committed. Put daily exports there with their original filenames and run:

    pytest -m corpus -s -q

Set ``BARKEEP_CORPUS`` to scan a different directory instead.
"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path

import pytest

from barkeep.parser import (
    HEADER,
    PAYMENT_DETAIL_HEADER,
    ParseError,
    ReportKind,
    is_report_filename,
    parse_report,
    parse_report_filename,
)

CORPUS_ENV = "BARKEEP_CORPUS"
DEFAULT_CORPUS_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"

_EXPECTED_WIDTH = {
    ReportKind.DAILY_SALES: len(HEADER),
    ReportKind.PAYMENT_DETAIL: len(PAYMENT_DETAIL_HEADER),
}

_corpus_value = os.environ.get(CORPUS_ENV)
CORPUS_DIR = (
    Path(_corpus_value).expanduser() if _corpus_value else DEFAULT_CORPUS_DIR
)

pytestmark = [pytest.mark.corpus]


def _corpus_files() -> list[Path]:
    if not CORPUS_DIR.is_dir():
        return []
    return sorted(
        path
        for path in CORPUS_DIR.glob("*.csv")
        if is_report_filename(path.name)
    )


CORPUS_FILES = _corpus_files()
_CORPUS_IDS = [path.name for path in CORPUS_FILES]


@pytest.mark.parametrize("path", CORPUS_FILES, ids=_CORPUS_IDS)
def test_corpus_file_parses(path: Path) -> None:
    try:
        result = parse_report(path.read_bytes(), path.name)
    except ParseError as exc:
        pytest.fail(f"{path.name}: {type(exc).__name__}: {exc}", pytrace=False)
    else:
        assert result.summary is not None
        assert result.business_date is not None


def test_corpus_observations() -> None:
    if not CORPUS_FILES:
        pytest.skip("no daily CSV files found in the corpus directory")

    failures: list[str] = []
    observations: list[str] = []

    for path in CORPUS_FILES:
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            observations.append(f"{path.name}: file starts with a UTF-8 BOM")
        if b"\r\n" in raw:
            observations.append(f"{path.name}: file contains CRLF line endings")

        try:
            _, _, kind = parse_report_filename(path.name)
            result = parse_report(raw, path.name)
        except ParseError as exc:
            failures.append(f"{path.name}: {type(exc).__name__}: {exc}")
            continue

        text = raw.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text, newline="")))
        expected = _EXPECTED_WIDTH[kind]
        if rows and len(rows[0]) != expected:
            observations.append(
                f"{path.name}: header has {len(rows[0])} columns, "
                f"expected {expected}"
            )
        if result.summary is None:
            observations.append(f"{path.name}: no REPORT SUMMARY row")
        if result.warnings:
            for warning in result.warnings:
                observations.append(f"{path.name}: {warning}")

    print()
    print(f"Corpus: {CORPUS_DIR} ({len(CORPUS_FILES)} files)")
    print(f"Parsed OK: {len(CORPUS_FILES) - len(failures)}")
    print(f"Parse failures: {len(failures)}")
    for failure in failures:
        print(f"  - {failure}")
    print(f"Observations: {len(observations)}")
    for observation in observations:
        print(f"  - {observation}")
    print()

    assert not failures, "\n".join(failures)
