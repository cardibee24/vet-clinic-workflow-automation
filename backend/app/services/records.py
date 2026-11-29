from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models.appointment import Appointment
from app.models.record import WeightRecord

DUE_SOON_DAYS = 30


def vaccination_due_status(next_due_on: date | None, today: date) -> str:
    if next_due_on is None:
        return "none"
    if next_due_on < today:
        return "overdue"
    if next_due_on <= today + timedelta(days=DUE_SOON_DAYS):
        return "due_soon"
    return "ok"


def sync_weight_record(db: Session, appointment: Appointment) -> None:
    """Mirror an appointment's pre-check weight into the pet's weight history
    (one record per appointment; clearing the weight removes it)."""
    existing = db.execute(
        select(WeightRecord).where(WeightRecord.appointment_id == appointment.id)
    ).scalar_one_or_none()
    if appointment.weight_kg is None:
        if existing is not None:
            db.delete(existing)
            db.flush()
        return
    if existing is None:
        db.add(
            WeightRecord(
                pet_id=appointment.pet_id,
                appointment_id=appointment.id,
                weight_kg=appointment.weight_kg,
                recorded_at=appointment.checked_in_at or utc_now(),
            )
        )
    else:
        existing.weight_kg = appointment.weight_kg
    db.flush()
