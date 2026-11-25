"""Single source of truth for "now" and "today".

Columns are naive datetimes holding UTC (the existing convention). Everything
that needs the clinic's calendar day goes through here so the day boundary
follows CLINIC_TIMEZONE instead of UTC.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.config import get_settings


def clinic_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().CLINIC_TIMEZONE)


def utc_now() -> datetime:
    """Current time as a naive-UTC datetime, matching how columns are stored."""
    return datetime.now(UTC).replace(tzinfo=None)


def aware_utc(value: datetime) -> datetime:
    """Interpret a stored naive datetime as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def clinic_today() -> date:
    return datetime.now(clinic_tz()).date()


def clinic_day_of(value: datetime) -> date:
    return aware_utc(value).astimezone(clinic_tz()).date()


def clinic_day_start_utc(day: date | None = None) -> datetime:
    """Start of the clinic-local day, as naive UTC for comparing with stored columns."""
    day = day or clinic_today()
    local_midnight = datetime(day.year, day.month, day.day, tzinfo=clinic_tz())
    return local_midnight.astimezone(UTC).replace(tzinfo=None)
