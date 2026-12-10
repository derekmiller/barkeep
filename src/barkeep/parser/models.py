"""Typed data model produced by :func:`barkeep.parser.parse_csv`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class SaleLine:
    """One transaction line from a daily detailed-sales export.

    ``item_id`` is the stable product identity exported by the POS. ``item_name``
    is the display string exactly as exported and may change over time, so
    analytics group by ``item_id`` and use the name only for display. ``item_key``
    is a normalised comparison key (NFC, curly apostrophes folded to ASCII,
    whitespace collapsed).

    ``pre_tax_amount`` and ``total_amount`` are the reliable revenue figures.
    ``base_price`` is list price metadata and is **not** a line total: it is
    inherited from the parent item for modifier lines and can disagree with the
    amount actually charged. Never derive revenue or an arithmetic identity from
    it.

    ``quantity`` is the exported line quantity, gross of refunds and void marks.
    ``is_modifier`` marks a priced add-on line; modifier lines are additive, not
    duplicates of their parent. ``is_voided`` marks a line that was voided; the
    line is retained and the sales views exclude it.

    ``menu_group`` is stored raw, including any embedded newline. It describes
    how staff rang the item and is unreliable for classification.
    """

    line_number: int
    order_item_id: str
    order_id: str
    bill_number: str
    item_id: str
    item_name: str
    item_key: str
    short_name: str
    upc: str
    sales_category: str
    menu_group: str
    menu_group_id: str
    quantity: Decimal
    pre_tax_amount: Decimal
    total_amount: Decimal
    item_discounts: Decimal
    bill_discounts: Decimal
    base_price: Decimal
    actual_cost: Decimal
    total_tax: Decimal
    text_modifier_amount: Decimal
    is_modifier: bool
    is_voided: bool
    course_number: int | None
    default_course_number: int | None
    paid_at: datetime | None
    sent_at: datetime | None
    server: str
    table_name: str
    party_name: str
    section_name: str
    order_type: str


@dataclass(frozen=True)
class DailySummary:
    """The trailing ``REPORT SUMMARY (N entries)`` totals row.

    Kept for cross-checking only. It must never be included in
    :attr:`ParseResult.rows`.
    """

    label: str
    entries: int
    quantity: Decimal
    pre_tax_amount: Decimal
    total_amount: Decimal
    item_discounts: Decimal
    bill_discounts: Decimal
    base_price: Decimal
    actual_cost: Decimal
    total_tax: Decimal
    text_modifier_amount: Decimal


@dataclass(frozen=True)
class ParseResult:
    """The complete parsed daily report."""

    venue: str
    business_date: date
    rows: list[SaleLine]
    summary: DailySummary | None
    warnings: list[str]
