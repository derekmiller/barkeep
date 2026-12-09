"""Loader-side failures."""

from __future__ import annotations

from datetime import date


class LoaderError(Exception):
    """Base class for ingestion and loading failures."""


class ReportRejected(LoaderError):
    """A report that parsed correctly was rejected by a loading rule.

    Carries the report identity and content hash so callers can record a
    self-describing ``failed`` row in ``core.ingest_log`` rather than a bare
    message.
    """

    def __init__(
        self,
        message: str,
        *,
        venue: str,
        business_date: date,
        content_sha256: str | None = None,
    ) -> None:
        super().__init__(message)
        self.venue = venue
        self.business_date = business_date
        self.content_sha256 = content_sha256
