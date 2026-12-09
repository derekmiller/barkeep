"""Email ingestion for the scheduled daily report."""

from __future__ import annotations

from .attachments import (
    extract_csv_attachments,
    is_report_attachment,
    sender_matches,
)
from .imap import ImapConfig, build_search_criteria, run_once

__all__ = [
    "ImapConfig",
    "build_search_criteria",
    "extract_csv_attachments",
    "is_report_attachment",
    "run_once",
    "sender_matches",
]
