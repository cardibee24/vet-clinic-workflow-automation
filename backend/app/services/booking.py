"""Real booking: turns a requested time into an Appointment on the calendar.

Shared by the public /book page, the staff-facing assistant and the calendar, so every
route into the schedule enforces the same rules: the clinic must be open, the whole visit
must fit before closing, and a vet and room must really be free (SlotUnavailable if not).
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.clock import clinic_now
from app.models.appointment import Appointment, AppointmentReason
from app.models.pet import Pet
from app.services.audit import record_audit
from app.services.clinic_settings import get_clinic_settings
from app.services.reminders import schedule_appointment_reminder
from app.services.scheduling import (
    SlotUnavailable,
    check_available,
    closed_reason,
    day_bounds,
    duration_for,
    lock_calendar,
    validate_resources,
)


def validate_start(db: Session, start: datetime, minutes: int, require_grid: bool) -> None:
    settings = get_clinic_settings(db)
    if start <= clinic_now():
        raise SlotUnavailable("That time has already passed")
    closed = closed_reason(settings, start.date())
    if closed is not None:
        raise SlotUnavailable(f"{closed} on {start.strftime('%a %d %b')}")
    opens, closes = day_bounds(settings, start.date())
    if start < opens or start + timedelta(minutes=minutes) > closes:
        raise SlotUnavailable(
            f"A {minutes}-minute visit at {start.strftime('%H:%M')} falls outside opening hours "
            f"({opens.strftime('%H:%M')}-{closes.strftime('%H:%M')})"
        )
    if require_grid and (start - opens).total_seconds() % (settings.slot_minutes * 60) != 0:
        raise SlotUnavailable("Please pick one of the listed times")


def book_appointment(
    db: Session,
    actor,
    pet: Pet,
    start: datetime,
    reason: AppointmentReason | None,
    *,
    source: str,
    staff_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    require_grid: bool = False,
) -> Appointment:
    """Create a scheduled appointment, assigning the least-busy free vet and room when not named.
    Raises SlotUnavailable (with a message safe to show) if it cannot be booked."""
    settings = get_clinic_settings(db)
    minutes = duration_for(settings, reason)
    start = start.replace(second=0, microsecond=0)
    validate_start(db, start, minutes, require_grid)
    validate_resources(db, staff_id, room_id)

    lock_calendar(db)  # held to the end of the transaction, so the check and the insert are one step
    chosen_staff, chosen_room = check_available(db, start, minutes, staff_id, room_id)
    appointment = Appointment(
        pet_id=pet.id,
        scheduled_at=start,
        reason=reason,
        staff_id=chosen_staff,
        room_id=chosen_room,
        duration_minutes=minutes,
        source=source,
    )
    db.add(appointment)
    db.flush()
    record_audit(
        db, actor, f"{source}_booking" if source != "staff" else "create", "appointment", appointment.id,
        {"pet_id": pet.id, "scheduled_at": start.isoformat(), "staff_id": chosen_staff, "room_id": chosen_room},
    )
    schedule_appointment_reminder(db, appointment)
    return appointment
