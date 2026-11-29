"""Single source of truth for "now" and "today".

Columns are naive datetimes holding UTC (the existing convention). Everything
that needs the clinic's calendar day goes through here so the day boundary
follows CLINIC_TIMEZONE instead of UTC.
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.config import get_settings


# The Clinic settings page can change the timezone at runtime. It lives in the
# process (like the rate limiter), loaded at startup and refreshed on save.
_timezone_override: ZoneInfo | None = None


def set_clinic_timezone(name: str | None) -> None:
    """Apply the timezone saved in clinic settings (None -> fall back to CLINIC_TIMEZONE)."""
    global _timezone_override
    _timezone_override = ZoneInfo(name) if name else None


def clinic_tz() -> ZoneInfo:
    return _timezone_override or ZoneInfo(get_settings().CLINIC_TIMEZONE)


def utc_now() -> datetime:
    """Current time as a naive-UTC datetime, matching how columns are stored."""
    return datetime.now(UTC).replace(tzinfo=None)


def aware_utc(value: datetime) -> datetime:
    """Interpret a stored naive datetime as UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def clinic_today() -> date:
    return datetime.now(clinic_tz()).date()


def clinic_now() -> datetime:
    """Current clinic-local wall-clock time, naive. `Appointment.scheduled_at` is stored
    in this form (the time as typed into the schedule form), unlike the UTC audit/check-in
    timestamps - compare it with this, not with utc_now()."""
    return datetime.now(clinic_tz()).replace(tzinfo=None)


def local_naive_to_utc(value: datetime) -> datetime:
    """A naive clinic-local wall-clock time as naive UTC."""
    return value.replace(tzinfo=clinic_tz()).astimezone(UTC).replace(tzinfo=None)


def clinic_day_of(value: datetime) -> date:
    return aware_utc(value).astimezone(clinic_tz()).date()


def clinic_day_start_utc(day: date | None = None) -> datetime:
    """Start of the clinic-local day, as naive UTC for comparing with stored columns."""
    day = day or clinic_today()
    local_midnight = datetime(day.year, day.month, day.day, tzinfo=clinic_tz())
    return local_midnight.astimezone(UTC).replace(tzinfo=None)
