"""Acceptance tests for ``barkeep.parser.parse_csv`` (daily detailed export)."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from barkeep.parser import (
    HEADER,
    FilenameParseError,
    FormatError,
    IntegrityError,
    ParseResult,
    RowParseError,
    SaleLine,
    is_report_filename,
    parse_csv,
    parse_decimal,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

CLEAN_FILENAME = "Example_Venue-DetailedSales-2026-11-17-2026-11-17.csv"
EDGE_FILENAME = "Example_Venue-DetailedSales-2026-11-18-2026-11-18.csv"

FIELD = {name: index for index, name in enumerate(HEADER)}


def _row(**overrides: str) -> list[str]:
    values = {
        "Sales Category": "Alcohol",
        "Menu Group": "Wells",
        "Menu Group ID": "group-1",
        "Menu Item": "Test Item",
        "Short Name (Menu item)": "",
        "Menu Item ID": "item-1",
        "UPC": "",
        "Quantity": "1.00",
        "Course Number": "0",
        "Default Course Number": "0",
        "Order Item ID": "order-item-1",
        "Is Menu Item Modifier": "No",
        "Text Modifier Amount": "0.00",
        "Pre-tax Amount": "10.00",
        "Total Amount": "10.00",
        "Item Discounts": "0.00",
        "Bill Discounts": "0.00",
        "Is Voided": "No",
        "Base Price": "10.00",
        "Actual Cost": "0.00",
        "Paid Time": "2026-11-17 20:00",
        "Sent Time": "",
        "Order ID": "order-1",
        "Bill Number": "bill-1",
        "Total Tax": "0.00",
        "Server": "A, Sam",
        "Table Name": "",
        "Party Name": "",
        "Section Name": "No Section",
        "Order Type": "Bar Tab",
    }
    values.update(overrides)
    return [values[name] for name in HEADER]


def _summary(**overrides: str) -> list[str]:
    values = {
        "Sales Category": "REPORT SUMMARY (1 entries)",
        "Menu Group": "",
        "Menu Group ID": "",
        "Menu Item": "",
        "Short Name (Menu item)": "",
        "Menu Item ID": "",
        "UPC": "",
        "Quantity": "1.00",
        "Course Number": "",
        "Default Course Number": "",
        "Order Item ID": "",
        "Is Menu Item Modifier": "",
        "Text Modifier Amount": "0.00",
        "Pre-tax Amount": "10.00",
        "Total Amount": "10.00",
        "Item Discounts": "0.00",
        "Bill Discounts": "0.00",
        "Is Voided": "",
        "Base Price": "10.00",
        "Actual Cost": "0.00",
        "Paid Time": "",
        "Sent Time": "",
        "Order ID": "",
        "Bill Number": "",
        "Total Tax": "0.00",
        "Server": "",
        "Table Name": "",
        "Party Name": "",
        "Section Name": "",
        "Order Type": "",
    }
    values.update(overrides)
    return [values[name] for name in HEADER]


def _csv_bytes(rows: list[list[str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _parse(filename: str) -> ParseResult:
    data = (FIXTURES / filename).read_bytes()
    return parse_csv(data, filename)


def _named(result: ParseResult, item_name: str) -> list[SaleLine]:
    return [row for row in result.rows if row.item_name == item_name]


def test_clean_fixture_golden_values() -> None:
    result = _parse(CLEAN_FILENAME)

    assert result.venue == "Example_Venue"
    assert result.business_date == date(2026, 11, 17)
    assert len(result.rows) == 5
    assert len({row.item_id for row in result.rows}) == 5

    assert sum(row.quantity for row in result.rows) == Decimal("8.00")
    assert sum(row.pre_tax_amount for row in result.rows) == Decimal("42.75")
    assert sum(row.total_amount for row in result.rows) == Decimal("42.75")
    assert sum(row.item_discounts for row in result.rows) == Decimal("2.00")
    assert sum(row.bill_discounts for row in result.rows) == Decimal("0.00")

    assert result.summary is not None
    assert result.summary.entries == 5
    assert result.summary.quantity == Decimal("8.00")
    assert result.summary.pre_tax_amount == Decimal("42.75")
    assert result.summary.item_discounts == Decimal("2.00")


def test_edge_fixture_golden_values() -> None:
    result = _parse(EDGE_FILENAME)

    assert result.venue == "Example_Venue"
    assert result.business_date == date(2026, 11, 18)
    assert len(result.rows) == 5

    assert sum(row.quantity for row in result.rows) == Decimal("1182.00")
    assert sum(row.pre_tax_amount for row in result.rows) == Decimal("1195.66")
    assert sum(row.item_discounts for row in result.rows) == Decimal("12.00")
    assert result.summary is not None
    assert result.summary.entries == 5
    assert result.summary.quantity == Decimal("1182.00")


def test_summary_row_is_excluded_from_rows() -> None:
    result = _parse(CLEAN_FILENAME)

    assert len(result.rows) == 5
    assert not any(
        row.item_name.startswith("REPORT SUMMARY") for row in result.rows
    )


def test_report_summary_entry_count_mismatch_raises() -> None:
    summary = _summary(**{"Sales Category": "REPORT SUMMARY (2 entries)"})

    with pytest.raises(IntegrityError, match="summary claims 2 entries"):
        parse_csv(
            _csv_bytes([HEADER, _row(), summary]), CLEAN_FILENAME
        )


@pytest.mark.parametrize(
    ("field", "total", "message"),
    [
        ("Quantity", "2.00", "summary quantity"),
        ("Pre-tax Amount", "11.00", "summary pre_tax_amount"),
        ("Total Amount", "11.00", "summary total_amount"),
        ("Item Discounts", "1.00", "summary item_discounts"),
        ("Bill Discounts", "1.00", "summary bill_discounts"),
        ("Base Price", "11.00", "summary base_price"),
        ("Actual Cost", "1.00", "summary actual_cost"),
        ("Total Tax", "1.00", "summary total_tax"),
        ("Text Modifier Amount", "1.00", "summary text_modifier_amount"),
    ],
)
def test_summary_total_mismatch_raises(
    field: str, total: str, message: str
) -> None:
    summary = _summary(**{field: total})

    with pytest.raises(IntegrityError, match=message):
        parse_csv(_csv_bytes([HEADER, _row(), summary]), CLEAN_FILENAME)


def test_duplicate_order_item_id_raises() -> None:
    second = _row(**{"Menu Item": "Other Item", "Menu Item ID": "item-2"})

    with pytest.raises(IntegrityError, match="duplicate Order Item ID"):
        parse_csv(
            _csv_bytes([HEADER, _row(), second, _summary(**{"Sales Category": "REPORT SUMMARY (2 entries)", "Quantity": "2.00", "Pre-tax Amount": "20.00", "Total Amount": "20.00", "Base Price": "20.00"})]),
            CLEAN_FILENAME,
        )


def test_multiple_summary_rows_raise() -> None:
    with pytest.raises(IntegrityError, match="more than one REPORT SUMMARY"):
        parse_csv(
            _csv_bytes([HEADER, _row(), _summary(), _summary()]),
            CLEAN_FILENAME,
        )


def test_filename_suffix_is_case_insensitive() -> None:
    data = _csv_bytes([HEADER, _row(), _summary()])

    upper = parse_csv(data, CLEAN_FILENAME[:-4] + ".CSV")
    mixed = parse_csv(data, CLEAN_FILENAME[:-4] + ".Csv")

    assert upper.business_date == mixed.business_date == date(2026, 11, 17)


def test_malformed_filename_raises() -> None:
    with pytest.raises(FilenameParseError):
        parse_csv(_csv_bytes([HEADER, _row(), _summary()]), "nonsense.csv")


def test_weekly_filename_is_not_a_report() -> None:
    assert not is_report_filename(
        "Example_Venue-SalesByMenuItem-2026-11-08-2026-11-14.csv"
    )


def test_multiday_filename_raises() -> None:
    with pytest.raises(FilenameParseError, match="one business date"):
        parse_csv(
            _csv_bytes([HEADER, _row(), _summary()]),
            "Example_Venue-DetailedSales-2026-11-08-2026-11-14.csv",
        )


def test_invalid_filename_date_raises() -> None:
    with pytest.raises(FilenameParseError):
        parse_csv(
            _csv_bytes([HEADER, _row(), _summary()]),
            "Example_Venue-DetailedSales-2026-13-40-2026-11-17.csv",
        )


def test_missing_summary_row_yields_none() -> None:
    result = parse_csv(_csv_bytes([HEADER, _row()]), CLEAN_FILENAME)

    assert result.summary is None
    assert len(result.rows) == 1


def test_reordered_header_raises_format_error() -> None:
    header = list(HEADER)
    header[0], header[1] = header[1], header[0]

    with pytest.raises(FormatError):
        parse_csv(_csv_bytes([header, _row(), _summary()]), CLEAN_FILENAME)


def test_missing_header_column_raises_format_error() -> None:
    with pytest.raises(FormatError):
        parse_csv(
            _csv_bytes([list(HEADER[:-1]), _row()[:-1], _summary()[:-1]]),
            CLEAN_FILENAME,
        )


def test_empty_csv_raises_format_error() -> None:
    with pytest.raises(FormatError):
        parse_csv(b"", CLEAN_FILENAME)


def test_wrong_row_width_raises_row_parse_error() -> None:
    with pytest.raises(RowParseError):
        parse_csv(
            _csv_bytes([HEADER, _row()[:-1], _summary()]),
            CLEAN_FILENAME,
        )


def test_trailing_blank_lines_are_ignored() -> None:
    data = _csv_bytes([HEADER, _row(), _summary()]) + b"\n\n"

    result = parse_csv(data, CLEAN_FILENAME)

    assert len(result.rows) == 1
    assert result.summary is not None


def test_whitespace_only_padding_line_is_ignored() -> None:
    data = _csv_bytes([HEADER, _row()]) + b"   ,  ,   \n"

    result = parse_csv(data, CLEAN_FILENAME)

    assert len(result.rows) == 1


@pytest.mark.parametrize("value", ["maybe", "Y", "", "true"])
def test_invalid_yes_no_raises(value: str) -> None:
    with pytest.raises(RowParseError, match="expected 'Yes' or 'No'"):
        parse_csv(
            _csv_bytes([HEADER, _row(**{"Is Voided": value}), _summary()]),
            CLEAN_FILENAME,
        )


def test_empty_item_id_raises() -> None:
    with pytest.raises(RowParseError, match="empty Menu Item ID"):
        parse_csv(
            _csv_bytes([HEADER, _row(**{"Menu Item ID": ""}), _summary()]),
            CLEAN_FILENAME,
        )


def test_timestamps_are_parsed() -> None:
    result = _parse(CLEAN_FILENAME)
    row = _named(result, "Alpha Lager - Pint")[0]

    assert row.paid_at == datetime(2026, 11, 17, 19, 10)
    assert row.sent_at is None


def test_paid_time_outside_business_date_warns() -> None:
    far_future = _row(**{"Paid Time": "2026-11-20 12:00"})

    result = parse_csv(
        _csv_bytes([HEADER, far_future, _summary()]), CLEAN_FILENAME
    )

    assert len(result.warnings) == 1
    assert "Paid Time outside" in result.warnings[0]


def test_post_midnight_paid_time_is_not_a_warning() -> None:
    # 00:30 on the following calendar day belongs to the business date.
    result = _parse(CLEAN_FILENAME)

    assert result.warnings == []


def test_embedded_newline_in_menu_group_is_one_field() -> None:
    result = _parse(EDGE_FILENAME)
    rows = _named(result, "Gamma Soda")

    assert rows
    assert any(
        row.menu_group == '"Important" Beers &\nSeltzers' for row in rows
    )


def test_thousands_separators_parse_in_body_and_summary() -> None:
    result = _parse(EDGE_FILENAME)
    row = _named(result, "Gamma Soda")[0]

    assert row.quantity == Decimal("1177.00")
    assert result.summary is not None
    assert result.summary.quantity == Decimal("1182.00")


def test_curly_apostrophe_is_folded_in_item_key() -> None:
    result = _parse(CLEAN_FILENAME)
    row = _named(result, "Rye\u2019s - Pint")[0]

    assert "\u2019" in row.item_name
    assert row.item_key == "Rye's - Pint"


def test_accent_is_preserved_in_item_key() -> None:
    result = _parse(CLEAN_FILENAME)
    row = _named(result, "Caf\u00e9 Blanco")[0]

    assert row.item_key == "Caf\u00e9 Blanco"


def test_sales_category_is_trimmed() -> None:
    result = parse_csv(
        _csv_bytes(
            [
                HEADER,
                _row(**{"Sales Category": "Alcohol "}),
                _summary(),
            ]
        ),
        CLEAN_FILENAME,
    )

    assert result.rows[0].sales_category == "Alcohol"


def test_modifier_and_void_flags_are_parsed() -> None:
    edge = _parse(EDGE_FILENAME)
    clean = _parse(CLEAN_FILENAME)

    assert _named(edge, "Old Fashioned")[0].is_voided is True
    assert _named(clean, "Splash Juice")[0].is_modifier is True
    assert _named(edge, "Credit Card Fee")[0].sales_category == "Fees"


@pytest.mark.parametrize(
    "value",
    ["NaN", "sNaN", "-NaN", "Infinity", "-Infinity", "1_000", "abc", "--5"],
)
def test_parse_decimal_rejects_non_finite_and_separators(value: str) -> None:
    with pytest.raises(RowParseError):
        parse_decimal(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-2.00", Decimal("-2.00")),
        ("-$214.25", Decimal("-214.25")),
        ("1,234.56", Decimal("1234.56")),
        (" 12.50 ", Decimal("12.50")),
        ("0.00", Decimal("0.00")),
    ],
)
def test_parse_decimal_still_accepts_export_values(
    value: str, expected: Decimal
) -> None:
    assert parse_decimal(value) == expected


def test_non_finite_quantity_raises_row_parse_error() -> None:
    with pytest.raises(RowParseError, match="finite"):
        parse_csv(
            _csv_bytes([HEADER, _row(**{"Quantity": "NaN"}), _summary()]),
            CLEAN_FILENAME,
        )
