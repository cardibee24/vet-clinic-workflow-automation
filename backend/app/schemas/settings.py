import uuid
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.appointment import AppointmentReason


class Holiday(BaseModel):
    date: date
    label: str = ""


class ClinicSettingsOut(BaseModel):
    name: str
    address: str | None
    phone: str | None
    email: str | None
    tax_id: str | None
    has_logo: bool
    currency: str
    tax_label: str
    default_tax_rate_bps: int
    invoice_footer: str | None
    timezone: str  # effective zone (saved value, else the server default)
    open_time: time
    close_time: time
    slot_minutes: int
    open_weekdays: list[int]
    holidays: list[Holiday]
    reminders_enabled: bool
    default_reminder_channel: str
    appointment_reminder_hours: int
    vaccination_reminder_days: int
    visit_durations: dict[str, int]  # effective minutes per reason (clinic overrides over built-in defaults)
    online_booking_enabled: bool
    booking_min_notice_hours: int
    booking_horizon_days: int


class ClinicSettingsUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    tax_id: str | None = None
    currency: str | None = None
    tax_label: str | None = Field(default=None, min_length=1)
    default_tax_rate_bps: int | None = Field(default=None, ge=0, le=10000)
    invoice_footer: str | None = None
    timezone: str | None = None
    open_time: time | None = None
    close_time: time | None = None
    slot_minutes: int | None = Field(default=None, ge=5, le=240)
    open_weekdays: list[int] | None = None
    holidays: list[Holiday] | None = None
    reminders_enabled: bool | None = None
    default_reminder_channel: str | None = None
    appointment_reminder_hours: int | None = Field(default=None, ge=1, le=24 * 14)
    vaccination_reminder_days: int | None = Field(default=None, ge=1, le=90)
    visit_durations: dict[str, int] | None = None
    online_booking_enabled: bool | None = None
    booking_min_notice_hours: int | None = Field(default=None, ge=0, le=24 * 14)
    booking_horizon_days: int | None = Field(default=None, ge=1, le=365)

    @field_validator("visit_durations")
    @classmethod
    def _durations(cls, value: dict[str, int] | None) -> dict[str, int] | None:
        if value is None:
            return value
        valid = {r.value for r in AppointmentReason}
        for reason, minutes in value.items():
            if reason not in valid:
                raise ValueError(f"unknown visit type {reason!r}")
            if not 5 <= minutes <= 480:
                raise ValueError("visit durations must be between 5 and 480 minutes")
        return value

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code, e.g. USD")
        return value

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"{value!r} is not a valid IANA timezone, e.g. Asia/Kuala_Lumpur")
        return value

    @field_validator("open_weekdays")
    @classmethod
    def _weekdays(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return value
        if any(d < 0 or d > 6 for d in value):
            raise ValueError("open_weekdays must be 0 (Monday) to 6 (Sunday)")
        return sorted(set(value))

    @field_validator("default_reminder_channel")
    @classmethod
    def _channel(cls, value: str | None) -> str | None:
        if value is not None and value not in {"sms", "whatsapp", "email"}:
            raise ValueError("channel must be sms, whatsapp or email")
        return value

    @model_validator(mode="after")
    def _hours(self):
        if self.open_time is not None and self.close_time is not None and self.open_time >= self.close_time:
            raise ValueError("open_time must be before close_time")
        return self


class Slot(BaseModel):
    start: datetime  # naive clinic-local time, the same form as Appointment.scheduled_at
    taken: bool


class Availability(BaseModel):
    day: date
    closed_reason: str | None
    slot_minutes: int
    duration_minutes: int  # the visit length the slots were checked for
    slots: list[Slot]
