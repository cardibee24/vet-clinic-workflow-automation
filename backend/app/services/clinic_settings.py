from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.appointment import Appointment, AppointmentStatus
from app.models.clinic import ClinicSettings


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


def day_slots(db: Session, settings: ClinicSettings, day: date) -> tuple[str | None, list[tuple[datetime, bool]]]:
    """(closed_reason, [(slot_start, taken)]) for one clinic-local day.

    Slot starts are naive clinic-local wall-clock times - the same form the schedule
    form submits and `Appointment.scheduled_at` stores."""
    if day.weekday() not in (settings.open_weekdays or []):
        return "Closed on this weekday", []
    label = holiday_on(settings, day)
    if label is not None:
        return f"Closed: {label}", []

    step = timedelta(minutes=settings.slot_minutes)
    start = datetime.combine(day, settings.open_time)
    end = datetime.combine(day, settings.close_time)
    slots: list[datetime] = []
    cursor = start
    while cursor + step <= end:
        slots.append(cursor)
        cursor += step

    if not slots:
        return None, []
    window_start, window_end = slots[0], slots[-1] + step
    booked = db.execute(
        select(Appointment.scheduled_at).where(
            Appointment.scheduled_at >= window_start,
            Appointment.scheduled_at < window_end,
            Appointment.status.notin_([AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW]),
        )
    ).scalars().all()

    return None, [(start, any(start <= b < start + step for b in booked)) for start in slots]

