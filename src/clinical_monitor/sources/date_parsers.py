"""Shared date-parsing utilities for clinical trial sources."""

from __future__ import annotations

from datetime import date


def parse_iso_date(value: str | None) -> date | None:
    """Parse ISO-8601 date string, e.g. '2026-05-20' or '2026-05-20T12:00:00Z'."""
    if not value:
        return None
    value = value.strip()
    return date.fromisoformat(value[:10])


def parse_slash_date(value: str | None) -> date:
    """Parse YYYY/MM/DD format (raises if not exactly 3 parts).

    Used by ChiCTR where the HTML table provides dates like '2026/05/11'.
    """
    if not value:
        raise ValueError("missing date value for slash-date parser")
    parts = value.strip().split("/")
    if len(parts) != 3:
        raise ValueError(f"expected YYYY/MM/DD but got: {value!r}")
    # ChiCTR uses YYYY/MM/DD
    return date(int(parts[0]), int(parts[1]), int(parts[2]))


def parse_us_date(value: str | None) -> date | None:
    """Parse 'Month DD, YYYY' or 'MM/DD/YYYY' English date format used by FDA feeds.

    e.g. 'May 20, 2026' → date(2026, 5, 20)
         '05/20/2026'   → date(2026, 5, 20)
    """
    if not value:
        return None
    value = value.strip()

    # Try MM/DD/YYYY  (FDA table format)
    if "/" in value:
        parts = value.split("/")
        if len(parts) == 3:
            return date(int(parts[2]), int(parts[0]), int(parts[1]))

    # Try "Month DD, YYYY" (FDA content format)
    month_names = {
        "january": 1, "february": 2, "march": 3, "april": 4,
        "may": 5, "june": 6, "july": 7, "august": 8,
        "september": 9, "october": 10, "november": 11, "december": 12,
    }
    parts = value.replace(",", "").split()
    if len(parts) == 3:
        month_str, day_str, year_str = parts
        month = month_names.get(month_str.lower())
        if month is not None:
            return date(int(year_str), month, int(day_str))

    return None