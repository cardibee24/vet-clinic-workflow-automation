import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from app.core.clock import clinic_now, clinic_today, utc_now
from app.core.deps import Actor, get_actor
from app.core.rate_limit import public_rate_limit
from app.db.session import get_db
from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.invoice import Invoice, InvoiceStatus
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.user import User
from app.schemas.appointment import (
    AlertAcknowledge,
    AppointmentCreate,
    AppointmentNotesUpdate,
    AppointmentPrecheckUpdate,
    AppointmentOut,
    AppointmentQueueStatus,
    AppointmentStatusUpdate,
    AppointmentUpdate,
    QueueEntry,
    QueueSummary,
    SelfCheckInOut,
    SelfCheckInRequest,
    TriageAlert,
)
from app.schemas.invoice import InvoiceOut
from app.services.audit import diff, record_audit
from app.services.clinic_settings import get_clinic_settings
from app.services.scheduling import (
    SlotUnavailable,
    check_available,
    duration_for,
    lock_calendar,
    validate_resources,
)
from app.services.triage_intake import apply_assessment, assess_symptoms
from app.services.records import sync_weight_record
from app.services.reminders import cancel_appointment_reminders, schedule_appointment_reminder
from app.services.invoice_drafting import (
    appointment_notes_text,
    auto_draft_line_items,
    get_or_create_invoice_for_appointment,
)

router = APIRouter()

# Legal next states per current status; empty set means terminal.
_ALLOWED_TRANSITIONS: dict[AppointmentStatus, set[AppointmentStatus]] = {
    AppointmentStatus.SCHEDULED: {
        AppointmentStatus.CHECKED_IN,
        AppointmentStatus.CANCELLED,
        AppointmentStatus.NO_SHOW,
    },
    AppointmentStatus.CHECKED_IN: {AppointmentStatus.IN_PROGRESS, AppointmentStatus.CANCELLED},
    AppointmentStatus.IN_PROGRESS: {AppointmentStatus.COMPLETED, AppointmentStatus.CANCELLED},
    AppointmentStatus.COMPLETED: set(),
    AppointmentStatus.CANCELLED: set(),
    AppointmentStatus.NO_SHOW: set(),
}

_TERMINAL_STATUSES = {status_ for status_, next_states in _ALLOWED_TRANSITIONS.items() if not next_states}


def _get_appointment_or_404(db: Session, appointment_id: uuid.UUID) -> Appointment:
    appointment = db.execute(select(Appointment).where(Appointment.id == appointment_id)).scalar_one_or_none()
    if appointment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
    return appointment


def _require_pet(db: Session, pet_id: uuid.UUID) -> Pet:
    pet = db.execute(select(Pet).where(Pet.id == pet_id)).scalar_one_or_none()
    if pet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pet not found")
    return pet


def _require_assigned_user(db: Session, user_id: uuid.UUID) -> User:
    assigned = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if assigned is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned user not found")
    return assigned


def _get_waiting_appointments(db: Session) -> list[Appointment]:
    """Checked-in appointments not yet in progress: Tier 1 first, then oldest check-in."""
    stmt = (
        select(Appointment)
        .where(Appointment.status == AppointmentStatus.CHECKED_IN)
        .order_by(case((Appointment.triage_tier == 1, 0), else_=1), Appointment.checked_in_at)
    )
    return list(db.execute(stmt).scalars().all())


def _assign_ticket(db: Session, appointment: Appointment) -> None:
    """Give `appointment` the next ticket number for today's (clinic-local) queue.

    A transaction-scoped advisory lock keyed on the day serialises concurrent
    check-ins, so the max()+1 read can't race; the unique index on
    (ticket_day, ticket_number) is the backstop if anything bypasses this.
    """
    day = clinic_today()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int(day.strftime("%Y%m%d"))})
    highest = db.execute(
        select(func.max(Appointment.ticket_number)).where(Appointment.ticket_day == day)
    ).scalar_one_or_none()
    appointment.ticket_day = day
    appointment.ticket_number = (highest or 0) + 1


def _claim_calendar(
    db: Session,
    start,
    minutes: int,
    staff_id: uuid.UUID | None,
    room_id: uuid.UUID | None,
    exclude_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """Staff-entered bookings only conflict-check what staff actually named (a vet and/or a
    room); with neither named it stays a plain unassigned entry. 409 when the named vet/room is busy."""
    if staff_id is None and room_id is None:
        return None, None
    try:
        validate_resources(db, staff_id, room_id)
        return check_available(db, start, minutes, staff_id, room_id, exclude_id)
    except SlotUnavailable as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def create_appointment(
    body: AppointmentCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    _require_pet(db, body.pet_id)
    if body.assigned_user_id is not None:
        _require_assigned_user(db, body.assigned_user_id)

    data = body.model_dump()
    minutes = data.pop("duration_minutes") or duration_for(get_clinic_settings(db), body.reason)
    lock_calendar(db)
    staff_id, room_id = _claim_calendar(db, body.scheduled_at, minutes, data.pop("staff_id"), data.pop("room_id"))
    appointment = Appointment(**data, staff_id=staff_id, room_id=room_id, duration_minutes=minutes)
    db.add(appointment)
    db.flush()
    record_audit(db, current_user, "create", "appointment", appointment.id, {"pet_id": body.pet_id})
    schedule_appointment_reminder(db, appointment)
    return appointment


@router.post("/self-check-in", response_model=SelfCheckInOut, status_code=status.HTTP_201_CREATED)
def self_check_in(
    body: SelfCheckInRequest,
    db: Session = Depends(get_db),
    _: None = Depends(public_rate_limit),
) -> SelfCheckInOut:
    """Public: lets a client check themselves in for a walk-in, no login required.

    Creates the appointment already checked in, scheduled for right now -
    there is no prior booking to attach to. Symptoms typed at the kiosk are triaged
    on the spot (red-flag rules first, then AI); a Tier 1 result raises a front-desk
    alert (GET /appointments/alerts) and moves the visit to the head of the queue.
    """
    pet = _require_pet(db, body.pet_id)
    owner = db.execute(select(Owner).where(Owner.id == pet.owner_id)).scalar_one_or_none()
    if owner is None or owner.last_name.strip().lower() != body.last_name.strip().lower():
        # Same response as a missing pet so this can't be used to probe pet IDs.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pet not found")

    now = utc_now()
    reason = body.reason
    symptoms = (body.symptoms or "").strip()
    assessment = assess_symptoms(db, symptoms) if symptoms else None
    if assessment is not None and assessment.tier == 1 and reason is None:
        reason = AppointmentReason.EMERGENCY
    appointment = Appointment(
        pet_id=body.pet_id,
        reason=reason,
        scheduled_at=clinic_now(),
        duration_minutes=duration_for(get_clinic_settings(db), reason),
        source="walk_in",
        status=AppointmentStatus.CHECKED_IN,
        checked_in_at=now,
    )
    if assessment is not None:
        apply_assessment(appointment, symptoms, assessment)
    _assign_ticket(db, appointment)
    db.add(appointment)
    db.flush()
    audit = {"pet_id": body.pet_id}
    if assessment is not None and assessment.tier is not None:
        audit["triage_tier"] = assessment.tier
    record_audit(db, None, "self_check_in", "appointment", appointment.id, audit)
    return SelfCheckInOut.model_validate(appointment).model_copy(update={"urgent": appointment.triage_tier == 1})


@router.get("", response_model=list[AppointmentOut])
def list_appointments(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[Appointment]:
    stmt = select(Appointment).order_by(Appointment.scheduled_at)
    return list(db.execute(stmt).scalars().all())


@router.get("/queue", response_model=QueueSummary)
def get_queue(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> QueueSummary:
    waiting = _get_waiting_appointments(db)
    now = utc_now()
    entries = [
        QueueEntry(
            position=index + 1,
            appointment_id=appointment.id,
            pet_id=appointment.pet_id,
            checked_in_at=appointment.checked_in_at,
            ticket_number=appointment.ticket_number,
            reason=appointment.reason,
            triage_tier=appointment.triage_tier,
            symptoms=appointment.symptoms,
            red_flags=appointment.triage_red_flags or [],
            waiting_minutes=(
                max(int((now - appointment.checked_in_at).total_seconds() // 60), 0) if appointment.checked_in_at else None
            ),
        )
        for index, appointment in enumerate(waiting)
    ]
    return QueueSummary(total_waiting=len(entries), entries=entries)


@router.get("/alerts", response_model=list[TriageAlert])
def list_triage_alerts(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[TriageAlert]:
    """Open front-desk alerts: checked-in Tier 1 visits nobody has acknowledged yet, oldest first.
    The app polls this every few seconds from every staff screen."""
    stmt = (
        select(Appointment, Pet, Owner)
        .join(Pet, Pet.id == Appointment.pet_id)
        .join(Owner, Owner.id == Pet.owner_id)
        .where(
            Appointment.status == AppointmentStatus.CHECKED_IN,
            Appointment.triage_tier == 1,
            Appointment.triage_acknowledged_at.is_(None),
        )
        .order_by(Appointment.checked_in_at)
    )
    return [
        TriageAlert(
            appointment_id=appointment.id,
            ticket_number=appointment.ticket_number,
            pet_id=pet.id,
            pet_name=pet.name,
            species=pet.species,
            owner_name=f"{owner.first_name} {owner.last_name}",
            owner_phone=owner.phone,
            symptoms=appointment.symptoms,
            red_flags=appointment.triage_red_flags or [],
            reasoning=appointment.triage_reasoning,
            triage_tier=appointment.triage_tier,
            checked_in_at=appointment.checked_in_at,
        )
        for appointment, pet, owner in db.execute(stmt).all()
    ]


@router.post("/{appointment_id}/acknowledge-alert", response_model=AppointmentOut)
def acknowledge_triage_alert(
    appointment_id: uuid.UUID,
    body: AlertAcknowledge,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    """Front desk has seen the alert. Optionally re-triage (`confirmed_tier` 2 or 3) once the
    animal has been looked at - that also drops it from the head of the queue."""
    appointment = _get_appointment_or_404(db, appointment_id)
    if appointment.triage_tier is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This visit has no triage result to acknowledge")
    changes: dict = {}
    if body.confirmed_tier is not None and body.confirmed_tier != appointment.triage_tier:
        changes["triage_tier"] = {"from": appointment.triage_tier, "to": body.confirmed_tier}
        appointment.triage_tier = body.confirmed_tier
        appointment.triage_source = "staff"
    if appointment.triage_acknowledged_at is None:
        appointment.triage_acknowledged_at = utc_now()
        appointment.triage_acknowledged_by = current_user.name
    record_audit(db, current_user, "acknowledge_triage_alert", "appointment", appointment.id, changes or None)
    db.flush()
    return appointment


@router.get("/{appointment_id}", response_model=AppointmentOut)
def get_appointment(
    appointment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    return _get_appointment_or_404(db, appointment_id)


@router.get("/{appointment_id}/queue", response_model=AppointmentQueueStatus)
def get_appointment_queue_status(
    appointment_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: None = Depends(public_rate_limit),
) -> AppointmentQueueStatus:
    """Public: lets a client check their own queue position by appointment ID, no login required."""
    appointment = db.execute(select(Appointment).where(Appointment.id == appointment_id)).scalar_one_or_none()
    if appointment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")

    waiting = _get_waiting_appointments(db)
    position = next((i + 1 for i, a in enumerate(waiting) if a.id == appointment.id), None)
    return AppointmentQueueStatus(
        appointment_id=appointment.id,
        status=appointment.status,
        ticket_number=appointment.ticket_number,
        position=position,
        total_waiting=len(waiting),
        urgent=appointment.status == AppointmentStatus.CHECKED_IN and appointment.triage_tier == 1,
    )


@router.get("/ticket/{ticket_number}", response_model=AppointmentQueueStatus)
def get_queue_status_by_ticket(
    ticket_number: int,
    db: Session = Depends(get_db),
    _: None = Depends(public_rate_limit),
) -> AppointmentQueueStatus:
    """Public: lets a client check their status with today's short ticket number
    (e.g. "042") instead of pasting the full appointment ID - easier to type on a
    phone. Ticket numbers reset daily, so this only searches today's check-ins."""
    appointment = db.execute(
        select(Appointment).where(
            Appointment.ticket_number == ticket_number,
            Appointment.ticket_day == clinic_today(),
        )
    ).scalar_one_or_none()
    if appointment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No appointment found for that ticket number today")

    waiting = _get_waiting_appointments(db)
    position = next((i + 1 for i, a in enumerate(waiting) if a.id == appointment.id), None)
    return AppointmentQueueStatus(
        appointment_id=appointment.id,
        status=appointment.status,
        ticket_number=appointment.ticket_number,
        position=position,
        total_waiting=len(waiting),
        urgent=appointment.status == AppointmentStatus.CHECKED_IN and appointment.triage_tier == 1,
    )


@router.patch("/{appointment_id}", response_model=AppointmentOut)
def update_appointment(
    appointment_id: uuid.UUID,
    body: AppointmentUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    appointment = _get_appointment_or_404(db, appointment_id)
    if appointment.status in _TERMINAL_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot edit an appointment that is '{appointment.status.value}'",
        )

    updates = body.model_dump(exclude_unset=True)
    if "assigned_user_id" in updates and updates["assigned_user_id"] is not None:
        _require_assigned_user(db, updates["assigned_user_id"])
    for required in ("scheduled_at", "duration_minutes"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")

    # Moving, resizing or re-assigning an appointment re-checks the vet's and room's calendars.
    if {"scheduled_at", "duration_minutes", "staff_id", "room_id"} & updates.keys():
        new_start = updates.get("scheduled_at", appointment.scheduled_at)
        new_minutes = updates.get("duration_minutes", appointment.duration_minutes)
        new_staff = updates.get("staff_id", appointment.staff_id)
        new_room = updates.get("room_id", appointment.room_id)
        lock_calendar(db)
        claimed_staff, claimed_room = _claim_calendar(db, new_start, new_minutes, new_staff, new_room, appointment.id)
        if "staff_id" in updates or claimed_staff is not None:
            updates["staff_id"] = claimed_staff
        if "room_id" in updates or claimed_room is not None:
            updates["room_id"] = claimed_room

    changes = diff(appointment, updates)
    for field, value in updates.items():
        setattr(appointment, field, value)
    if changes:
        record_audit(db, current_user, "update", "appointment", appointment.id, changes)
    db.flush()
    if "scheduled_at" in changes:
        schedule_appointment_reminder(db, appointment)  # moved: replace the old reminder
    return appointment


@router.patch("/{appointment_id}/notes", response_model=AppointmentOut)
def update_appointment_notes(
    appointment_id: uuid.UUID,
    body: AppointmentNotesUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    """Visit notes are clinical documentation, not scheduling metadata - editable regardless of status.

    Saving notes is also what starts billing for the visit: as soon as there's
    something to describe, get-or-create the invoice for this appointment and
    (re)draft its line items from the notes, rather than waiting for a
    separate "create invoice" step.
    """
    appointment = _get_appointment_or_404(db, appointment_id)
    # Only fields actually sent are touched, so saving visit notes alone never
    # clears the prescription (and vice versa).
    updates = body.model_dump(exclude_unset=True)
    changes = diff(appointment, updates)
    for field, value in updates.items():
        setattr(appointment, field, value)
    if changes:
        record_audit(db, current_user, "update_notes", "appointment", appointment.id, changes)
    db.flush()

    if appointment_notes_text(appointment) is not None:
        invoice = get_or_create_invoice_for_appointment(db, appointment)
        if invoice.status == InvoiceStatus.DRAFT:
            auto_draft_line_items(db, invoice, appointment)

    return appointment


@router.patch("/{appointment_id}/precheck", response_model=AppointmentOut)
def update_appointment_precheck(
    appointment_id: uuid.UUID,
    body: AppointmentPrecheckUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    """Assistant's pre-check (temperature, weight, what the owner reports). Kept
    apart from the vet's visit notes so the audit log shows who recorded what."""
    appointment = _get_appointment_or_404(db, appointment_id)
    updates = body.model_dump(exclude_unset=True)
    changes = diff(appointment, updates)
    for field, value in updates.items():
        setattr(appointment, field, value)
    if changes:
        record_audit(db, current_user, "update_precheck", "appointment", appointment.id, changes)
    db.flush()
    if "weight_kg" in updates:
        sync_weight_record(db, appointment)
    return appointment


@router.get("/{appointment_id}/invoice", response_model=InvoiceOut)
def get_appointment_invoice(
    appointment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Invoice:
    """The invoice already created for this appointment (via saving vet notes), if any."""
    _get_appointment_or_404(db, appointment_id)
    invoice = db.execute(select(Invoice).where(Invoice.appointment_id == appointment_id)).scalars().first()
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No invoice for this appointment yet")
    return invoice


@router.patch("/{appointment_id}/status", response_model=AppointmentOut)
def update_appointment_status(
    appointment_id: uuid.UUID,
    body: AppointmentStatusUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Appointment:
    appointment = _get_appointment_or_404(db, appointment_id)
    if body.status not in _ALLOWED_TRANSITIONS[appointment.status]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition appointment from '{appointment.status.value}' to '{body.status.value}'",
        )
    if body.status == AppointmentStatus.CHECKED_IN:
        appointment.checked_in_at = utc_now()
        _assign_ticket(db, appointment)
    elif body.status == AppointmentStatus.IN_PROGRESS:
        appointment.started_at = utc_now()
    elif body.status == AppointmentStatus.COMPLETED:
        appointment.completed_at = utc_now()
    record_audit(
        db, current_user, "status_change", "appointment", appointment.id,
        {"status": {"from": appointment.status.value, "to": body.status.value}},
    )
    appointment.status = body.status
    db.flush()
    cancel_appointment_reminders(db, appointment.id)  # no longer 'scheduled': nothing to remind about
    return appointment


@router.delete("/{appointment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_appointment(
    appointment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    appointment = _get_appointment_or_404(db, appointment_id)

    has_invoices = (
        db.execute(select(Invoice.id).where(Invoice.appointment_id == appointment.id).limit(1)).first()
        is not None
    )
    if has_invoices:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an appointment with existing invoices",
        )

    record_audit(db, current_user, "delete", "appointment", appointment.id, {"pet_id": appointment.pet_id})
    cancel_appointment_reminders(db, appointment.id, delete_rows=True)
    db.delete(appointment)
    db.flush()
