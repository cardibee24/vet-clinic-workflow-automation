import enum
import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Enum, ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class AppointmentStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    CHECKED_IN = "checked_in"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class AppointmentReason(str, enum.Enum):
    CHECKUP = "checkup"
    VACCINATION = "vaccination"
    SURGERY = "surgery"
    DENTAL = "dental"
    FOLLOW_UP = "follow_up"
    EMERGENCY = "emergency"
    DIAGNOSTIC = "diagnostic"


class Appointment(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "appointments"

    __table_args__ = (
        Index(
            "uq_appointments_ticket_day_number",
            "ticket_day",
            "ticket_number",
            unique=True,
            postgresql_where=text("ticket_number IS NOT NULL"),
        ),
    )

    pet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pets.id"), nullable=False, index=True)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    scheduled_at: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[AppointmentStatus] = mapped_column(
        Enum(
            AppointmentStatus,
            name="appointment_status",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=False,
        default=AppointmentStatus.SCHEDULED,
        server_default=AppointmentStatus.SCHEDULED.value,
    )
    reason: Mapped[AppointmentReason | None] = mapped_column(
        Enum(
            AppointmentReason,
            name="appointment_reason",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=True,
    )
    checked_in_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # Short per-day queue ticket (e.g. "Q-042"), assigned at check-in - lets a client
    # look up their status by typing a few digits instead of pasting a UUID. Resets
    # each day (see _assign_ticket_number in api/appointments.py), so it's only
    # meaningful together with checked_in_at's date, not unique on its own.
    ticket_number: Mapped[int | None] = mapped_column(nullable=True)
    # Clinic-local calendar day of check-in. (ticket_day, ticket_number) is unique,
    # so two simultaneous check-ins can never share a ticket number.
    ticket_day: Mapped[date | None] = mapped_column(nullable=True)
    # Assistant pre-check, separate from the vet's visit notes.
    temperature_c: Mapped[float | None] = mapped_column(nullable=True)
    weight_kg: Mapped[float | None] = mapped_column(nullable=True)
    precheck_notes: Mapped[str | None] = mapped_column(nullable=True)
    visit_notes: Mapped[str | None] = mapped_column(nullable=True)
    prescription: Mapped[str | None] = mapped_column(nullable=True)

    # Who sees the patient (a StaffMember with bookable=True) and where. Both optional;
    # conflicts are checked per vet and per room (app.services.scheduling).
    staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("staff_members.id"), nullable=True, index=True)
    room_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("rooms.id"), nullable=True, index=True)
    duration_minutes: Mapped[int] = mapped_column(nullable=False, default=30, server_default="30")
    # How it got on the calendar: staff | online | assistant | walk_in
    source: Mapped[str] = mapped_column(nullable=False, default="staff", server_default="staff")
    # Consult timing (UTC, like checked_in_at): wait = started_at - checked_in_at,
    # consult = completed_at - started_at.
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # Symptoms the client typed at the kiosk and the urgency assessed from them.
    symptoms: Mapped[str | None] = mapped_column(nullable=True)
    triage_tier: Mapped[int | None] = mapped_column(nullable=True)
    triage_source: Mapped[str | None] = mapped_column(nullable=True)  # rules | ai | staff
    triage_red_flags: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    triage_reasoning: Mapped[str | None] = mapped_column(nullable=True)
    # A Tier 1 check-in stays an open front-desk alert until someone acknowledges it.
    triage_acknowledged_at: Mapped[datetime | None] = mapped_column(nullable=True)
    triage_acknowledged_by: Mapped[str | None] = mapped_column(nullable=True)
