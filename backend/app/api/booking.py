"""Public online booking (/book). No login: the client proves they are the owner the same way
self check-in does (phone + last name to find the pet, last name again to book), and can only
ADD a visit to an open slot - never see other bookings, edit or cancel. Off until the clinic
turns it on in settings; rate limited per IP."""

import uuid
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import clinic_now
from app.core.rate_limit import public_rate_limit
from app.db.session import get_db
from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.staff import StaffMember
from app.services.booking import book_appointment
from app.services.clinic_settings import get_clinic_settings
from app.services.scheduling import SlotUnavailable, bookable_vets, duration_for, effective_durations, day_availability

router = APIRouter()

# Emergencies are not booked online: they need a person (and a phone call or walk-in).
ONLINE_REASONS = [r for r in AppointmentReason if r != AppointmentReason.EMERGENCY]
MAX_UPCOMING_PER_PET = 2


class BookingVet(BaseModel):
    id: uuid.UUID
    name: str


class BookingReason(BaseModel):
    reason: AppointmentReason
    minutes: int


class BookingConfig(BaseModel):
    enabled: bool
    clinic_name: str
    clinic_phone: str | None
    reasons: list[BookingReason]
    vets: list[BookingVet]
    min_notice_hours: int
    horizon_days: int
    open_weekdays: list[int]


class BookingDay(BaseModel):
    day: date
    closed_reason: str | None
    duration_minutes: int
    times: list[str]  # "HH:MM" clinic-local, open slots only


class BookingRequest(BaseModel):
    pet_id: uuid.UUID
    last_name: str
    reason: AppointmentReason
    scheduled_at: datetime
    staff_id: uuid.UUID | None = None


class BookingConfirmation(BaseModel):
    appointment_id: uuid.UUID
    scheduled_at: datetime
    duration_minutes: int
    reason: AppointmentReason
    pet_name: str
    vet_name: str | None
    clinic_name: str
    clinic_phone: str | None


def _require_enabled(db: Session):
    settings = get_clinic_settings(db)
    if not settings.online_booking_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Online booking is not available")
    return settings


@router.get("/config", response_model=BookingConfig)
def booking_config(db: Session = Depends(get_db), _: None = Depends(public_rate_limit)) -> BookingConfig:
    settings = get_clinic_settings(db)
    if not settings.online_booking_enabled:
        return BookingConfig(
            enabled=False, clinic_name=settings.name, clinic_phone=settings.phone, reasons=[], vets=[],
            min_notice_hours=0, horizon_days=0, open_weekdays=[],
        )
    durations = effective_durations(settings)
    return BookingConfig(
        enabled=True,
        clinic_name=settings.name,
        clinic_phone=settings.phone,
        reasons=[BookingReason(reason=r, minutes=durations[r.value]) for r in ONLINE_REASONS],
        vets=[BookingVet(id=v.id, name=v.name) for v in bookable_vets(db)],
        min_notice_hours=settings.booking_min_notice_hours,
        horizon_days=settings.booking_horizon_days,
        open_weekdays=list(settings.open_weekdays or []),
    )


def _bookable_window(settings) -> tuple[datetime, datetime]:
    now = clinic_now()
    return now + timedelta(hours=settings.booking_min_notice_hours), now + timedelta(days=settings.booking_horizon_days)


@router.get("/availability", response_model=BookingDay)
def booking_availability(
    day: date,
    reason: AppointmentReason,
    staff_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    _: None = Depends(public_rate_limit),
) -> BookingDay:
    settings = _require_enabled(db)
    if reason not in ONLINE_REASONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That visit type cannot be booked online - please call us")
    minutes = duration_for(settings, reason)
    earliest, latest = _bookable_window(settings)
    if day > latest.date():
        return BookingDay(day=day, closed_reason="Too far ahead to book online", duration_minutes=minutes, times=[])
    closed, slots = day_availability(db, settings, day, minutes, staff_id, None)
    return BookingDay(
        day=day,
        closed_reason=closed,
        duration_minutes=minutes,
        times=[start.strftime("%H:%M") for start, taken in slots if not taken and earliest <= start <= latest],
    )


@router.post("", response_model=BookingConfirmation, status_code=status.HTTP_201_CREATED)
def create_booking(
    body: BookingRequest,
    db: Session = Depends(get_db),
    _: None = Depends(public_rate_limit),
) -> BookingConfirmation:
    settings = _require_enabled(db)
    pet = db.get(Pet, body.pet_id)
    owner = db.get(Owner, pet.owner_id) if pet is not None else None
    if owner is None or owner.last_name.strip().lower() != body.last_name.strip().lower():
        # Same answer as a missing pet, so this cannot be used to probe pet IDs.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pet not found")
    if body.reason not in ONLINE_REASONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That visit type cannot be booked online - please call us")

    earliest, latest = _bookable_window(settings)
    start = body.scheduled_at.replace(tzinfo=None)
    if start < earliest:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Online bookings need at least {settings.booking_min_notice_hours} hours' notice - please call us",
        )
    if start > latest:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Online bookings open {settings.booking_horizon_days} days ahead")

    upcoming = db.execute(
        select(func.count(Appointment.id)).where(
            Appointment.pet_id == pet.id,
            Appointment.status == AppointmentStatus.SCHEDULED,
            Appointment.scheduled_at >= clinic_now(),
        )
    ).scalar_one()
    if upcoming >= MAX_UPCOMING_PER_PET:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{pet.name} already has {upcoming} upcoming visits booked - please call us to add another",
        )

    try:
        appointment = book_appointment(
            db, None, pet, start, body.reason, source="online", staff_id=body.staff_id, require_grid=True
        )
    except SlotUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    vet = db.get(StaffMember, appointment.staff_id) if appointment.staff_id else None
    return BookingConfirmation(
        appointment_id=appointment.id,
        scheduled_at=appointment.scheduled_at,
        duration_minutes=appointment.duration_minutes,
        reason=body.reason,
        pet_name=pet.name,
        vet_name=vet.name if vet else None,
        clinic_name=settings.name,
        clinic_phone=settings.phone,
    )
