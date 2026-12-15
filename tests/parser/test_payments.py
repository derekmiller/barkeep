"""Acceptance tests for ``barkeep.parser.parse_payments_csv``."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from barkeep.parser import (
    PAYMENT_DETAIL_HEADER,
    FilenameParseError,
    FormatError,
    IntegrityError,
    PaymentsParseResult,
    ReportKind,
    RowParseError,
    is_card_transaction,
    is_payments_filename,
    is_report_filename,
    parse_payments_csv,
    parse_payments_filename,
    parse_report,
    parse_report_filename,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
PAYMENTS_FILENAME = "Example_Venue-Payments(Detail)-2026-11-19-2026-11-19.csv"

FIELD = {name: index for index, name in enumerate(PAYMENT_DETAIL_HEADER)}


def _row(**overrides: str) -> list[str]:
    values = {
        "Name": "Visa",
        "Transaction Number": "9000000001",
        "Auth Number": "8000000001",
        "Applied to Bill": "10.00",
        "Tip": "0.00",
        "Surcharges": "0.00",
        "Payment Amount": "10.00",
        "CC Tip Out to House": "0.00",
        "Cash Rounding": "0.00",
        "Change": "0.00",
        "Type": "Full Payment",
        "Subtotal with Tax": "10.00",
        "Gratuity": "0.00",
        "Bill Date": "2026-11-19 20:00",
        "Bill Number": "1000",
        "Order Number": "2000",
        "Staff": "A, Sam",
    }
    values.update(overrides)
    return [values[name] for name in PAYMENT_DETAIL_HEADER]


def _summary(**overrides: str) -> list[str]:
    values = {
        "Name": "REPORT SUMMARY (1 entries)",
        "Applied to Bill": "10.00",
        "Tip": "0.00",
        "Surcharges": "0.00",
        "Payment Amount": "10.00",
        "CC Tip Out to House": "0.00",
        "Cash Rounding": "0.00",
        "Change": "0.00",
    }
    values.update(overrides)
    return [values.get(name, "") for name in PAYMENT_DETAIL_HEADER]


def _csv(rows: list[list[str]], header: list[str] | None = None) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(list(PAYMENT_DETAIL_HEADER) if header is None else header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _fixture_bytes() -> bytes:
    return (FIXTURES / PAYMENTS_FILENAME).read_bytes()


def test_fixture_parses_with_golden_values() -> None:
    result = parse_payments_csv(_fixture_bytes(), PAYMENTS_FILENAME)

    assert isinstance(result, PaymentsParseResult)
    assert result.venue == "Example_Venue"
    assert result.business_date == date(2026, 11, 19)
    assert len(result.rows) == 6
    assert result.summary is not None
    assert result.summary.entries == 6
    assert sum((row.payment_amount for row in result.rows), Decimal("0")) == (
        Decimal("72.50")
    )
    assert sum((row.tip for row in result.rows), Decimal("0")) == Decimal("5.00")
    assert result.warnings == []


def test_summary_row_is_excluded_from_rows() -> None:
    result = parse_payments_csv(_fixture_bytes(), PAYMENTS_FILENAME)
    assert all(not row.payment_method.startswith("REPORT SUMMARY") for row in result.rows)


def test_weird_name_with_transaction_number_is_a_card() -> None:
    result = parse_payments_csv(_fixture_bytes(), PAYMENTS_FILENAME)
    line = next(row for row in result.rows if row.payment_method == "Unknown Payment Type")
    assert is_card_transaction(line.transaction_number) is True

    cash = next(row for row in result.rows if row.payment_method == "Cash")
    assert is_card_transaction(cash.transaction_number) is False


def test_parse_report_dispatches_on_filename() -> None:
    result = parse_report(_fixture_bytes(), PAYMENTS_FILENAME)
    assert isinstance(result, PaymentsParseResult)


def test_payments_filename_contract() -> None:
    venue, business_date = parse_payments_filename(PAYMENTS_FILENAME)
    assert (venue, business_date) == ("Example_Venue", date(2026, 11, 19))

    assert is_payments_filename(
        "venue-payments(DETAIL)-2026-12-07-2026-12-07.CSV"
    )
    assert is_report_filename(PAYMENTS_FILENAME)
    assert not is_report_filename(
        "Example_Venue-Payments(Summary)-2026-12-14-2026-12-14.csv"
    )

    _, _, kind = parse_report_filename(PAYMENTS_FILENAME)
    assert kind is ReportKind.PAYMENT_DETAIL


@pytest.mark.parametrize(
    "filename",
    [
        "Example_Venue-Payments(Detail)-2026-11-18-2026-11-19.csv",
        "Example_Venue-Payments(Detail)-2026-13-01-2026-13-01.csv",
        "Example_Venue-Payments(Summary)-2026-11-19-2026-11-19.csv",
        "Example_Venue-Payments(Detail)-2026-11-19-2026-11-19.txt",
    ],
)
def test_bad_filenames_raise(filename: str) -> None:
    with pytest.raises(FilenameParseError):
        parse_payments_filename(filename)


def test_reordered_or_missing_header_raises() -> None:
    reordered = list(PAYMENT_DETAIL_HEADER)
    reordered[0], reordered[1] = reordered[1], reordered[0]
    with pytest.raises(FormatError):
        parse_payments_csv(
            _csv([_row(), _summary()], header=reordered), PAYMENTS_FILENAME
        )

    with pytest.raises(FormatError):
        parse_payments_csv(
            _csv([_row(), _summary()], header=list(PAYMENT_DETAIL_HEADER)[:-1]),
            PAYMENTS_FILENAME,
        )


def test_wrong_row_width_raises() -> None:
    raw = _csv([_row()[:-1], _summary()])
    with pytest.raises(RowParseError, match="expected 17 columns"):
        parse_payments_csv(raw, PAYMENTS_FILENAME)


def test_non_finite_money_raises() -> None:
    with pytest.raises(RowParseError, match="finite"):
        parse_payments_csv(
            _csv([_row(**{"Payment Amount": "NaN"}), _summary()]),
            PAYMENTS_FILENAME,
        )


def test_summary_entry_count_mismatch_raises() -> None:
    with pytest.raises(IntegrityError, match="entries"):
        parse_payments_csv(
            _csv([_row(), _summary(**{"Name": "REPORT SUMMARY (2 entries)"})]),
            PAYMENTS_FILENAME,
        )


def test_summary_money_mismatch_raises() -> None:
    with pytest.raises(IntegrityError, match="payment_amount"):
        parse_payments_csv(
            _csv([_row(), _summary(**{"Payment Amount": "10.01"})]),
            PAYMENTS_FILENAME,
        )


def test_duplicate_summary_raises() -> None:
    with pytest.raises(IntegrityError, match="more than one REPORT SUMMARY"):
        parse_payments_csv(
            _csv([_row(), _summary(), _summary()]), PAYMENTS_FILENAME
        )


def test_missing_summary_is_allowed() -> None:
    result = parse_payments_csv(_csv([_row()]), PAYMENTS_FILENAME)
    assert result.summary is None
    assert len(result.rows) == 1


def test_thousands_separators_parse_in_body_and_summary() -> None:
    result = parse_payments_csv(
        _csv(
            [
                _row(
                    **{
                        "Applied to Bill": "1,000.00",
                        "Payment Amount": "1,000.00",
                    }
                ),
                _summary(
                    **{
                        "Applied to Bill": "1,000.00",
                        "Payment Amount": "1,000.00",
                    }
                ),
            ]
        ),
        PAYMENTS_FILENAME,
    )
    assert result.rows[0].payment_amount == Decimal("1000.00")


def test_duplicate_transaction_number_warns_but_parses() -> None:
    result = parse_payments_csv(
        _csv(
            [
                _row(**{"Bill Number": "1", "Order Number": "1"}),
                _row(**{"Bill Number": "2", "Order Number": "2"}),
                _summary(
                    **{
                        "Name": "REPORT SUMMARY (2 entries)",
                        "Applied to Bill": "20.00",
                        "Payment Amount": "20.00",
                    }
                ),
            ]
        ),
        PAYMENTS_FILENAME,
    )
    assert any("transaction number" in warning for warning in result.warnings)


def test_out_of_window_bill_date_warns() -> None:
    result = parse_payments_csv(
        _csv(
            [
                _row(**{"Bill Date": "2026-11-25 20:00"}),
                _summary(),
            ]
        ),
        PAYMENTS_FILENAME,
    )
    assert any("Bill Date" in warning for warning in result.warnings)


def test_post_midnight_bill_date_does_not_warn() -> None:
    result = parse_payments_csv(
        _csv(
            [
                _row(**{"Bill Date": "2026-11-20 00:30"}),
                _summary(),
            ]
        ),
        PAYMENTS_FILENAME,
    )
    assert not any("Bill Date" in warning for warning in result.warnings)


def test_empty_bill_date_is_none() -> None:
    result = parse_payments_csv(
        _csv([_row(**{"Bill Date": ""}), _summary()]), PAYMENTS_FILENAME
    )
    assert result.rows[0].bill_date is None


def test_bill_date_is_parsed_as_naive_datetime() -> None:
    result = parse_payments_csv(_fixture_bytes(), PAYMENTS_FILENAME)
    first = result.rows[0]
    assert first.bill_date == datetime(2026, 11, 19, 18, 0)
