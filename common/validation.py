"""Shared input primitives. Services choose the ticker syntax and date policy."""

import re
from datetime import date

from common.errors import InputValidationError

US_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,19}", re.ASCII)
GLOBAL_TICKER = re.compile(r"[A-Z0-9^][A-Z0-9.^_-]{0,63}", re.ASCII | re.IGNORECASE)


def iso_date(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Expected YYYY-MM-DD")
    return parsed


def validate_exchange_dates(start_date: str, end_date: str, symbol: str | None = None) -> None:
    values = {}
    today = date.today()
    for field, value in (("start_date", start_date), ("end_date", end_date)):
        try:
            values[field] = iso_date(value)
        except (TypeError, ValueError):
            raise InputValidationError(f"{field} must be a valid date in YYYY-MM-DD format.", field, symbol) from None
        if values[field] > today:
            raise InputValidationError(f"{field} must not be later than the request date.", field, symbol)
    if values["start_date"] > values["end_date"]:
        raise InputValidationError("end_date must be on or after start_date.", "end_date", symbol)


def calendar_name(value: str, field: str = "exchange", symbol: str | None = None) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 64:
        raise InputValidationError("Provide a calendar name of 1–64 characters.", field, symbol)
    return value.strip()
