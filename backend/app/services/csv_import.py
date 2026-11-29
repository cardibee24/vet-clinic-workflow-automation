"""Shared helpers for CSV imports (formulary, price list, clients/pets/history).

Imports are forgiving about what clinics' old systems export: a UTF-8 BOM,
comma / semicolon / tab delimiters, header names in any case with spaces, and
prices written like "$1,250.50" or "12,5".
"""

import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException, status

MAX_CSV_CHARS = 5_000_000
MAX_CSV_ROWS = 20_000


def parse_csv(text: str, required: set[str], aliases: dict[str, str] | None = None) -> list[tuple[int, dict[str, str]]]:
    """Parse into [(spreadsheet_row_number, {normalised_header: stripped_value})].

    `aliases` maps alternative header spellings to the canonical column name.
    Raises a 422 if the file is empty, too big, or lacks a required column.
    """
    if len(text) > MAX_CSV_CHARS:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "CSV is too large (5 MB max)")
    text = text.lstrip("﻿")
    if not text.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The CSV is empty")

    first_line = text.splitlines()[0]
    delimiter = max([",", ";", "\t"], key=first_line.count)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        header_row = next(reader)
    except StopIteration:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The CSV is empty")

    aliases = aliases or {}
    headers = []
    for raw in header_row:
        key = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
        headers.append(aliases.get(key, key))

    missing = required - set(headers)
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Missing required column(s): {', '.join(sorted(missing))}. Found: {', '.join(h for h in headers if h)}",
        )

    rows: list[tuple[int, dict[str, str]]] = []
    for line_no, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        rows.append((line_no, {h: (values[i].strip() if i < len(values) else "") for i, h in enumerate(headers) if h}))
        if len(rows) > MAX_CSV_ROWS:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"Too many rows (max {MAX_CSV_ROWS})")
    return rows


def parse_price_cents(raw: str) -> int | None:
    """"12.50" / "$1,250.50" / "12,5" -> cents. Empty -> None. Raises ValueError if unreadable."""
    value = re.sub(r"[^\d.,-]", "", raw or "")
    if not value:
        if (raw or "").strip():
            raise ValueError(f"'{raw}' is not a valid price")
        return None
    if "," in value and "." in value:
        # Whichever separator comes last is the decimal point.
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        head, _, tail = value.rpartition(",")
        value = f"{head}.{tail}" if len(tail) in (1, 2) else value.replace(",", "")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"'{raw}' is not a valid price")
    if amount < 0:
        raise ValueError("price cannot be negative")
    return int((amount * 100).quantize(Decimal(1)))


_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%d.%m.%Y", "%Y/%m/%d")


def parse_date(raw: str) -> date | None:
    """ISO dates first, then day-first (the common non-US export); empty -> None."""
    raw = (raw or "").strip()
    if not raw:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{raw}' is not a recognised date (use YYYY-MM-DD)")


def parse_bool(raw: str, default: bool = True) -> bool:
    raw = (raw or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "y", "active"}:
        return True
    if raw in {"0", "false", "no", "n", "inactive"}:
        return False
    raise ValueError(f"'{raw}' is not yes/no")


def normalize_phone(raw: str | None) -> str:
    """Digits only, so '+60 12-345 6789' and '0123456789' style variants of a number can match."""
    return re.sub(r"\D", "", raw or "")
