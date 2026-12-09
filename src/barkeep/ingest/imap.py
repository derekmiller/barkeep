"""IMAP polling for scheduled TouchBistro report emails."""

from __future__ import annotations

import imaplib
import os
import re
import ssl
import sys
from dataclasses import dataclass
from datetime import date, timedelta

import psycopg

from barkeep.loader import (
    LoadResult,
    load_file,
    record_failure,
    record_file_failure,
)
from barkeep.loader.db import connect
from barkeep.loader.errors import LoaderError
from barkeep.loader.secrets import read_secret_file

from .attachments import extract_csv_attachments, sender_matches

# Fail fast instead of hanging the scheduled run on a dead server.
_IMAP_TIMEOUT_SECONDS = 60

#: Mailbox names made only of these characters need no quoting.
_MAILBOX_ATOM_RE = re.compile(r"^[A-Za-z0-9._/-]+$")

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def _imap_date(value: date) -> str:
    """Format a date the way IMAP ``SINCE`` expects (e.g. ``08-Nov-2026``)."""
    return f"{value.day:02d}-{_MONTHS[value.month - 1]}-{value.year}"


def _imap_quote(value: str) -> str:
    """Quote an IMAP search value, escaping backslashes and double quotes."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _imap_mailbox(value: str) -> str:
    """Return a mailbox name as an IMAP astring.

    Bare atom names pass through unchanged; anything containing a space or a
    special character is quoted, otherwise ``SELECT Sales Reports`` would be
    sent as two arguments and rejected.
    """
    if _MAILBOX_ATOM_RE.match(value):
        return value
    return _imap_quote(value)


def build_search_criteria(
    *,
    sender: str | None = None,
    subject: str | None = None,
    since: date | None = None,
) -> list[str]:
    """Build IMAP search tokens for report email discovery.

    Read state is deliberately not part of the criteria: a report must still be
    found after someone opens it in a mail client. Duplicate protection comes
    from the loader's content hash, not from the ``\\Seen`` flag.
    """
    criteria: list[str] = []
    if sender:
        criteria.extend(["FROM", _imap_quote(sender)])
    if subject:
        criteria.extend(["SUBJECT", _imap_quote(subject)])
    if since is not None:
        criteria.extend(["SINCE", _imap_date(since)])
    if not criteria:
        criteria.append("ALL")
    return criteria


@dataclass(frozen=True)
class ImapConfig:
    """Connection settings for the report mailbox."""

    host: str
    user: str
    password: str
    mailbox: str = "INBOX"
    sender: str | None = None
    subject: str | None = None
    since_days: int = 21

    @classmethod
    def from_env(cls) -> "ImapConfig":
        values = {
            "host": os.environ.get("IMAP_HOST"),
            "user": os.environ.get("IMAP_USER"),
            "password": os.environ.get("IMAP_PASSWORD"),
            "mailbox": os.environ.get("IMAP_MAILBOX", "INBOX"),
            "sender": os.environ.get("IMAP_SENDER"),
            "subject": os.environ.get("IMAP_SUBJECT"),
            "since_days": os.environ.get("IMAP_SINCE_DAYS", "21"),
        }
        missing = [
            key.upper() for key in ("host", "user") if not values[key]
        ]
        if missing:
            raise LoaderError(f"missing IMAP configuration: {', '.join(missing)}")

        password = values["password"]
        if not password:
            password_file = os.environ.get("IMAP_PASSWORD_FILE")
            if password_file:
                password = read_secret_file(password_file)
        if not password:
            raise LoaderError(
                "missing IMAP configuration: IMAP_PASSWORD or IMAP_PASSWORD_FILE"
            )

        sender = (values["sender"] or "").strip()
        if not sender:
            raise LoaderError(
                "missing IMAP configuration: IMAP_SENDER is required to "
                "restrict which mail may be ingested"
            )

        try:
            since_days = int(values["since_days"] or "21")
        except ValueError as exc:
            raise LoaderError(
                f"IMAP_SINCE_DAYS must be an integer, got {values['since_days']!r}"
            ) from exc
        if since_days < 0:
            raise LoaderError("IMAP_SINCE_DAYS must be zero or positive")

        return cls(
            host=values["host"] or "",
            user=values["user"] or "",
            password=password,
            mailbox=values["mailbox"] or "INBOX",
            sender=sender,
            subject=values["subject"] or None,
            since_days=since_days,
        )


def run_once(
    conn: psycopg.Connection,
    config: ImapConfig,
    *,
    limit: int | None = None,
    today: date | None = None,
) -> list[LoadResult]:
    """Process matching report emails once.

    Only messages carrying a report attachment are touched; unmatched messages
    are left exactly as they were, including their read/unread state. A report
    message is marked ``\\Seen`` only after all of its attachments load
    successfully, so a failure stays visible for retry.
    """
    since = None
    if config.since_days > 0:
        since = (today or date.today()) - timedelta(days=config.since_days)

    sender = (config.sender or "").strip()
    if not sender:
        raise LoaderError(
            "IMAP_SENDER is required; refusing to ingest without a sender allowlist"
        )

    criteria = build_search_criteria(
        sender=sender,
        subject=config.subject,
        since=since,
    )

    results: list[LoadResult] = []
    try:
        client = imaplib.IMAP4_SSL(
            config.host,
            ssl_context=ssl.create_default_context(),
            timeout=_IMAP_TIMEOUT_SECONDS,
        )
    except (OSError, imaplib.IMAP4.error) as exc:
        raise LoaderError(
            f"cannot connect to IMAP host {config.host!r}: {exc}"
        ) from exc

    try:
        try:
            client.login(config.user, config.password)
        except imaplib.IMAP4.error as exc:
            raise LoaderError(
                f"IMAP login failed for {config.user!r} on {config.host!r}: {exc}"
            ) from exc
        status, _ = client.select(_imap_mailbox(config.mailbox))
        if status != "OK":
            raise LoaderError(
                f"IMAP SELECT {config.mailbox!r} failed: {status}"
            )

        # UID commands, not sequence numbers: sequence numbers shift when the
        # mailbox changes between SEARCH and STORE, which could mark an
        # unrelated message \Seen.
        status, data = client.uid("SEARCH", *criteria)
        if status != "OK":
            raise LoaderError(f"IMAP search failed: {status}")

        uids = data[0].split() if data and data[0] else []
        if limit is not None:
            uids = uids[:limit]

        for uid in uids:
            # BODY.PEEK[] rather than RFC822: a plain BODY[]/RFC822 fetch sets
            # \Seen server-side, which would mark unrelated mail as read before
            # the From allowlist and attachment checks ever run.
            status, message_data = client.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK":
                continue

            raw_email = next(
                (part[1] for part in message_data if isinstance(part, tuple)),
                None,
            )
            if raw_email is None:
                continue

            if not sender_matches(raw_email, sender):
                # Spoofed or unexpected sender: leave the message untouched.
                continue

            try:
                attachments = extract_csv_attachments(raw_email)
            except Exception as exc:  # noqa: BLE001 - one message must not abort the run
                label = f"message-{uid.decode('ascii', errors='replace')}"
                record_failure(conn, label, f"attachment extraction failed: {exc}")
                results.append(
                    LoadResult(
                        filename=label,
                        status="failed",
                        message=f"attachment extraction failed: {exc}",
                    )
                )
                continue

            if not attachments:
                # Not a report email: never change its flags.
                continue

            failed = False
            for filename, payload in attachments:
                try:
                    results.append(load_file(conn, payload, filename))
                except Exception as exc:  # noqa: BLE001 - record and continue
                    record_file_failure(conn, filename, payload, exc)
                    results.append(
                        LoadResult(
                            filename=filename,
                            status="failed",
                            message=str(exc),
                        )
                    )
                    failed = True

            if not failed:
                client.uid("STORE", uid, "+FLAGS", "\\Seen")
    finally:
        try:
            client.logout()
        except imaplib.IMAP4.error:
            pass

    return results


#: Warn when the newest loaded report is older than this. Daily reports arrive
#: within a day or two of the business date, so a few days of silence means mail
#: is not being found — a label that did not apply, a changed sender — rather
#: than a quiet bar.
_STALE_AFTER_DAYS = 3


def _newest_report_age(
    conn: psycopg.Connection, *, today: date | None = None
) -> int | None:
    """Return days since the newest loaded business date, or ``None``.

    ``None`` means the question could not be answered — an empty database or a
    connection that no longer works. Callers treat it as unknown, never fresh.
    """
    try:
        row = conn.execute("SELECT max(business_date) FROM core.report").fetchone()
    except Exception:  # noqa: BLE001 - reporting must not mask the real error
        return None
    if row is None or row[0] is None:
        return None
    return ((today or date.today()) - row[0]).days


def main() -> None:
    """CLI entry point: ``python -m barkeep.ingest``."""
    try:
        config = ImapConfig.from_env()
        with connect() as conn:
            results = run_once(conn, config)
            age = _newest_report_age(conn)
    except LoaderError as exc:
        # A scheduled run wants one line in the journal, not a traceback. The
        # exit status still tells systemd to retry.
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    if not results:
        # An empty search is legal, but silence is exactly how a Gmail label
        # that stopped applying goes unnoticed for a month.
        print(
            f"note: no report mail matched in {config.mailbox!r} within "
            f"{config.since_days} days",
            file=sys.stderr,
        )
    if age is not None and age > _STALE_AFTER_DAYS:
        print(
            f"warning: newest loaded report is {age} days old; "
            "check the mailbox, the label, and IMAP_SENDER",
            file=sys.stderr,
        )

    for result in results:
        detail = f" ({result.message})" if result.message else ""
        print(f"{result.status}: {result.filename}{detail}")
    if any(result.status == "failed" for result in results):
        # Surface failures to systemd/the calling shell instead of looking green.
        raise SystemExit(1)
