import datetime as dt
from typing import Any

from sqlalchemy import JSON, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class ClinicSettings(Base, UUIDPKMixin, TimestampMixin):
    """The clinic's one settings row (created on first read): identity/branding for
    printouts, money (currency, tax), opening hours, and reminder behaviour."""

    __tablename__ = "clinic_settings"

    name: Mapped[str] = mapped_column(default="My Veterinary Clinic", server_default="My Veterinary Clinic")
    address: Mapped[str | None] = mapped_column(nullable=True)
    phone: Mapped[str | None] = mapped_column(nullable=True)
    email: Mapped[str | None] = mapped_column(nullable=True)
    tax_id: Mapped[str | None] = mapped_column(nullable=True)
    logo_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    logo_content_type: Mapped[str | None] = mapped_column(nullable=True)

    # ISO 4217 code. Invoices snapshot it at creation so changing it later
    # never relabels money that was already billed.
    currency: Mapped[str] = mapped_column(default="USD", server_default="USD")
    tax_label: Mapped[str] = mapped_column(default="Tax", server_default="Tax")
    # Basis points (825 = 8.25%), integers so tax maths never touches floats.
    default_tax_rate_bps: Mapped[int] = mapped_column(default=0, server_default="0")
    invoice_footer: Mapped[str | None] = mapped_column(nullable=True)

    timezone: Mapped[str | None] = mapped_column(nullable=True)  # None -> CLINIC_TIMEZONE env default
    open_time: Mapped[dt.time] = mapped_column(default=dt.time(9, 0), server_default="09:00")
    close_time: Mapped[dt.time] = mapped_column(default=dt.time(17, 0), server_default="17:00")
    slot_minutes: Mapped[int] = mapped_column(default=30, server_default="30")
    # Weekdays the clinic is open, Monday=0 .. Sunday=6.
    open_weekdays: Mapped[list[int]] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5, 6])
    # [{"date": "2026-12-25", "label": "Christmas"}, ...]
    holidays: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    reminders_enabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    default_reminder_channel: Mapped[str] = mapped_column(default="sms", server_default="sms")
    appointment_reminder_hours: Mapped[int] = mapped_column(default=24, server_default="24")
    vaccination_reminder_days: Mapped[int] = mapped_column(default=7, server_default="7")

    # Minutes a visit takes, by AppointmentReason value; missing reasons use DEFAULT_VISIT_MINUTES
    # in app.services.scheduling.
    visit_durations: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)
    # The public /book page. Off until the clinic turns it on.
    online_booking_enabled: Mapped[bool] = mapped_column(default=False, server_default="false")
    booking_min_notice_hours: Mapped[int] = mapped_column(default=2, server_default="2")
    booking_horizon_days: Mapped[int] = mapped_column(default=60, server_default="60")


class Room(Base, UUIDPKMixin, TimestampMixin):
    """An exam/surgery room with its own calendar column."""

    __tablename__ = "rooms"

    name: Mapped[str] = mapped_column(nullable=False, unique=True)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
