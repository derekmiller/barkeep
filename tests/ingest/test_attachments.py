"""Tests for attachment extraction (no IMAP or database required)."""

from __future__ import annotations

from email.message import EmailMessage

from barkeep.ingest.attachments import (
    extract_csv_attachments,
    is_report_attachment,
)


def _email_with_attachments(
    attachments: list[tuple[str, bytes]],
) -> bytes:
    message = EmailMessage()
    message["Subject"] = "Scheduled report"
    message.set_content("Attached.")
    for filename, payload in attachments:
        message.add_attachment(
            payload,
            maintype="text",
            subtype="csv",
            filename=filename,
        )
    return message.as_bytes()


def test_is_report_attachment_matches_daily_csv_contract() -> None:
    assert is_report_attachment(
        "Bay_Horse_Tavern-DetailedSales-2026-12-07-2026-12-07.csv"
    )
    assert is_report_attachment("venue-DETAILEDSALES-2026-12-07-2026-12-07.CSV")
    assert is_report_attachment(
        "Bay_Horse_Tavern-Payments(Detail)-2026-12-14-2026-12-14.csv"
    )
    assert not is_report_attachment("notes.csv")
    assert not is_report_attachment(
        "Bay_Horse_Tavern-SalesByMenuItem-2026-11-08-2026-11-14.csv"
    )
    assert not is_report_attachment(
        "Bay_Horse_Tavern-Payments(Summary)-2026-12-14-2026-12-14.csv"
    )
    assert not is_report_attachment("DetailedSales-2026-12-07.txt")


def test_extract_only_daily_report_attachments() -> None:
    wanted = (
        "Example_Venue-DetailedSales-2026-11-17-2026-11-17.csv",
        b"a,b\n1,2\n",
    )
    ignored = ("readme.csv", b"not a report\n")
    retired = (
        "Example_Venue-SalesByMenuItem-2026-11-08-2026-11-14.csv",
        b"old report\n",
    )

    raw = _email_with_attachments([wanted, ignored, retired])

    assert extract_csv_attachments(raw) == [wanted]


def test_email_without_attachments_returns_empty() -> None:
    message = EmailMessage()
    message.set_content("No attachment here.")

    assert extract_csv_attachments(message.as_bytes()) == []
