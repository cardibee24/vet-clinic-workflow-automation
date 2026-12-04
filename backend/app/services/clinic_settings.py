import uuid
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.clinic import ClinicSettings
from app.services.scheduling import day_availability


def get_clinic_settings(db: Session) -> ClinicSettings:
    """The clinic's single settings row, created with defaults on first use."""
    row = db.execute(select(ClinicSettings).limit(1)).scalar_one_or_none()
    if row is None:
        row = ClinicSettings(open_weekdays=[0, 1, 2, 3, 4, 5, 6], holidays=[])
        db.add(row)
        db.flush()
    return row


def holiday_on(settings: ClinicSettings, day: date) -> str | None:
    for entry in settings.holidays or []:
        if entry.get("date") == day.isoformat():
            return entry.get("label") or "Holiday"
    return None


def day_slots(
    db: Session,
    settings: ClinicSettings,
    day: date,
    minutes: int | None = None,
    staff_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
) -> tuple[str | None, list[tuple[datetime, bool]]]:
    """(closed_reason, [(slot_start, taken)]) for one clinic-local day.

    Slot starts are naive clinic-local wall-clock times - the same form the schedule
    form submits and `Appointment.scheduled_at` stores. `minutes` is the visit length
    (default: one slot); `staff_id` / `room_id` narrow the check to one vet or room,
    otherwise a slot is open when some vet and some room are free."""
    return day_availability(db, settings, day, minutes or settings.slot_minutes, staff_id, room_id)
