"""Staff calendar: appointments by day with a column per vet and per room."""

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import clinic_today
from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.owner import Owner
from app.models.pet import Pet
from app.services.clinic_settings import get_clinic_settings
from app.services.scheduling import active_rooms, bookable_vets, closed_reason

router = APIRouter()


class CalendarColumn(BaseModel):
    id: uuid.UUID
    name: str


class CalendarEntry(BaseModel):
    id: uuid.UUID
    pet_id: uuid.UUID
    pet_name: str
    owner_name: str
    start: datetime
    end: datetime
    status: AppointmentStatus
    reason: AppointmentReason | None
    staff_id: uuid.UUID | None
    room_id: uuid.UUID | None
    source: str
    triage_tier: int | None


class CalendarDay(BaseModel):
    day: date
    closed_reason: str | None


class CalendarOut(BaseModel):
    start: date
    days: list[CalendarDay]
    open_time: str
    close_time: str
    vets: list[CalendarColumn]
    rooms: list[CalendarColumn]
    entries: list[CalendarEntry]


@router.get("", response_model=CalendarOut)
def get_calendar(
    start: date | None = None,
    days: int = Query(default=1, ge=1, le=7),
    include_cancelled: bool = False,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> CalendarOut:
    """Appointments for `days` clinic-local days from `start`. Unassigned ones come back with
    null staff_id / room_id - the page shows them in an 'Unassigned' column."""
    settings = get_clinic_settings(db)
    start = start or clinic_today()
    window_start = datetime.combine(start, datetime.min.time())
    window_end = window_start + timedelta(days=days)

    stmt = (
        select(Appointment, Pet, Owner)
        .join(Pet, Pet.id == Appointment.pet_id)
        .join(Owner, Owner.id == Pet.owner_id)
        .where(Appointment.scheduled_at >= window_start, Appointment.scheduled_at < window_end)
        .order_by(Appointment.scheduled_at)
    )
    if not include_cancelled:
        stmt = stmt.where(Appointment.status.notin_([AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW]))

    entries = [
        CalendarEntry(
            id=a.id,
            pet_id=pet.id,
            pet_name=pet.name,
            owner_name=f"{owner.first_name} {owner.last_name}",
            start=a.scheduled_at,
            end=a.scheduled_at + timedelta(minutes=a.duration_minutes),
            status=a.status,
            reason=a.reason,
            staff_id=a.staff_id,
            room_id=a.room_id,
            source=a.source,
            triage_tier=a.triage_tier,
        )
        for a, pet, owner in db.execute(stmt).all()
    ]
    return CalendarOut(
        start=start,
        days=[
            CalendarDay(day=start + timedelta(days=i), closed_reason=closed_reason(settings, start + timedelta(days=i)))
            for i in range(days)
        ],
        open_time=settings.open_time.strftime("%H:%M"),
        close_time=settings.close_time.strftime("%H:%M"),
        vets=[CalendarColumn(id=v.id, name=v.name) for v in bookable_vets(db)],
        rooms=[CalendarColumn(id=r.id, name=r.name) for r in active_rooms(db)],
        entries=entries,
    )
