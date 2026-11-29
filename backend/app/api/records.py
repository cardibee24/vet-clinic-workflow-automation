"""Structured medical records per pet: vaccinations, weights, allergies, file
attachments (x-rays, labs, signed consent forms) and a merged timeline.
Mounted under /api/pets."""

import re
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import clinic_today, utc_now
from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.appointment import Appointment, AppointmentStatus
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.record import PetAttachment, Vaccination, WeightRecord
from app.schemas.record import (
    AttachmentKind,
    AttachmentOut,
    DueVaccination,
    MedicalSummaryUpdate,
    TimelineEvent,
    VaccinationCreate,
    VaccinationOut,
    VaccinationUpdate,
    WeightCreate,
    WeightOut,
)
from app.schemas.pet import PetOut
from app.services.audit import diff, record_audit
from app.services.records import vaccination_due_status
from app.services.reminders import cancel_vaccination_reminders, schedule_vaccination_reminder

router = APIRouter()

MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
# Allow-list rather than "anything": these are files staff upload, but they get opened
# in a browser, so anything that could run script (html, svg, js) is refused.
_INLINE_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"}
_ATTACHMENT_TYPES = _INLINE_TYPES | {
    "application/dicom",
    "text/plain",
    "text/csv",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _get_pet_or_404(db: Session, pet_id: uuid.UUID) -> Pet:
    pet = db.get(Pet, pet_id)
    if pet is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pet not found")
    return pet


def _check_appointment_belongs(db: Session, appointment_id: uuid.UUID | None, pet_id: uuid.UUID) -> None:
    if appointment_id is None:
        return
    appointment = db.get(Appointment, appointment_id)
    if appointment is None or appointment.pet_id != pet_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Appointment does not belong to this pet")


def _vaccination_out(vac: Vaccination, latest: dict[str, uuid.UUID]) -> VaccinationOut:
    out = VaccinationOut.model_validate(vac)
    if latest.get(vac.vaccine.strip().lower()) == vac.id:
        out.due_status = vaccination_due_status(vac.next_due_on, clinic_today())
    return out


def _pet_vaccinations(db: Session, pet_id: uuid.UUID) -> list[VaccinationOut]:
    rows = list(
        db.execute(
            select(Vaccination)
            .where(Vaccination.pet_id == pet_id)
            .order_by(Vaccination.administered_on.desc(), Vaccination.created_at.desc())
        ).scalars()
    )
    latest: dict[str, uuid.UUID] = {}
    for vac in rows:  # newest first, so the first one seen per vaccine is the current one
        latest.setdefault(vac.vaccine.strip().lower(), vac.id)
    return [_vaccination_out(v, latest) for v in rows]


# ----------------------------------------------------------- clinic-wide due list


@router.get("/vaccinations/due", response_model=list[DueVaccination])
def vaccinations_due(
    within_days: int = Query(default=30, ge=0, le=365),
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[DueVaccination]:
    """Current vaccines that are overdue or due within `within_days` - the recall list."""
    today = clinic_today()
    horizon = today + timedelta(days=within_days)
    rows = db.execute(
        select(Vaccination, Pet, Owner)
        .join(Pet, Pet.id == Vaccination.pet_id)
        .join(Owner, Owner.id == Pet.owner_id)
        .where(Vaccination.next_due_on.is_not(None), Vaccination.next_due_on <= horizon)
        .order_by(Vaccination.next_due_on)
    ).all()
    result: list[DueVaccination] = []
    for vac, pet, owner in rows:
        newer = db.execute(
            select(Vaccination.id).where(
                Vaccination.pet_id == pet.id,
                Vaccination.vaccine.ilike(vac.vaccine.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"), escape="\\"),
                Vaccination.administered_on > vac.administered_on,
            ).limit(1)
        ).first()
        if newer is not None:
            continue  # superseded by a later dose of the same vaccine
        out = VaccinationOut.model_validate(vac)
        out.due_status = vaccination_due_status(vac.next_due_on, today)
        result.append(
            DueVaccination(**out.model_dump(), pet_name=pet.name, owner_id=owner.id, owner_name=f"{owner.first_name} {owner.last_name}")
        )
    return result


# ------------------------------------------------------------------- summary


@router.get("/{pet_id}", response_model=PetOut)
def get_pet(pet_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> Pet:
    return _get_pet_or_404(db, pet_id)


@router.patch("/{pet_id}/medical-summary", response_model=PetOut)
def update_medical_summary(
    pet_id: uuid.UUID,
    body: MedicalSummaryUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Pet:
    pet = _get_pet_or_404(db, pet_id)
    updates = body.model_dump(exclude_unset=True)
    changes = diff(pet, updates)
    for field, value in updates.items():
        setattr(pet, field, (value or "").strip() or None)
    if changes:
        record_audit(db, current_user, "update_medical_summary", "pet", pet.id, changes)
    db.flush()
    return pet


# ------------------------------------------------------------- vaccinations


@router.get("/{pet_id}/vaccinations", response_model=list[VaccinationOut])
def list_vaccinations(
    pet_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> list[VaccinationOut]:
    _get_pet_or_404(db, pet_id)
    return _pet_vaccinations(db, pet_id)


@router.post("/{pet_id}/vaccinations", response_model=VaccinationOut, status_code=status.HTTP_201_CREATED)
def add_vaccination(
    pet_id: uuid.UUID,
    body: VaccinationCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> VaccinationOut:
    _get_pet_or_404(db, pet_id)
    _check_appointment_belongs(db, body.appointment_id, pet_id)
    if body.next_due_on is not None and body.next_due_on < body.administered_on:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Next due date cannot be before the date given")
    vac = Vaccination(pet_id=pet_id, **body.model_dump())
    db.add(vac)
    db.flush()
    record_audit(db, current_user, "add_vaccination", "pet", pet_id, {"vaccine": vac.vaccine, "administered_on": vac.administered_on})
    schedule_vaccination_reminder(db, vac)
    return next(v for v in _pet_vaccinations(db, pet_id) if v.id == vac.id)


@router.patch("/{pet_id}/vaccinations/{vaccination_id}", response_model=VaccinationOut)
def update_vaccination(
    pet_id: uuid.UUID,
    vaccination_id: uuid.UUID,
    body: VaccinationUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> VaccinationOut:
    vac = db.execute(
        select(Vaccination).where(Vaccination.id == vaccination_id, Vaccination.pet_id == pet_id)
    ).scalar_one_or_none()
    if vac is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vaccination not found")
    updates = body.model_dump(exclude_unset=True)
    for required in ("vaccine", "administered_on"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    given = updates.get("administered_on", vac.administered_on)
    due = updates.get("next_due_on", vac.next_due_on)
    if due is not None and due < given:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Next due date cannot be before the date given")
    changes = diff(vac, updates)
    for field, value in updates.items():
        setattr(vac, field, value)
    if changes:
        record_audit(db, current_user, "update_vaccination", "pet", pet_id, {"vaccine": vac.vaccine, **changes})
    db.flush()
    schedule_vaccination_reminder(db, vac)
    return next(v for v in _pet_vaccinations(db, pet_id) if v.id == vac.id)


@router.delete("/{pet_id}/vaccinations/{vaccination_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_vaccination(
    pet_id: uuid.UUID,
    vaccination_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    vac = db.execute(
        select(Vaccination).where(Vaccination.id == vaccination_id, Vaccination.pet_id == pet_id)
    ).scalar_one_or_none()
    if vac is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vaccination not found")
    cancel_vaccination_reminders(db, vac.id, delete_rows=True)
    record_audit(db, current_user, "delete_vaccination", "pet", pet_id, {"vaccine": vac.vaccine})
    db.delete(vac)
    db.flush()


# ------------------------------------------------------------------ weights


@router.get("/{pet_id}/weights", response_model=list[WeightOut])
def list_weights(
    pet_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> list[WeightRecord]:
    _get_pet_or_404(db, pet_id)
    stmt = select(WeightRecord).where(WeightRecord.pet_id == pet_id).order_by(WeightRecord.recorded_at.desc())
    return list(db.execute(stmt).scalars().all())


@router.post("/{pet_id}/weights", response_model=WeightOut, status_code=status.HTTP_201_CREATED)
def add_weight(
    pet_id: uuid.UUID,
    body: WeightCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> WeightRecord:
    _get_pet_or_404(db, pet_id)
    weight = WeightRecord(pet_id=pet_id, weight_kg=body.weight_kg, recorded_at=body.recorded_at or utc_now())
    db.add(weight)
    db.flush()
    record_audit(db, current_user, "add_weight", "pet", pet_id, {"weight_kg": body.weight_kg})
    return weight


@router.delete("/{pet_id}/weights/{weight_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_weight(
    pet_id: uuid.UUID,
    weight_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    weight = db.execute(
        select(WeightRecord).where(WeightRecord.id == weight_id, WeightRecord.pet_id == pet_id)
    ).scalar_one_or_none()
    if weight is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Weight record not found")
    record_audit(db, current_user, "delete_weight", "pet", pet_id, {"weight_kg": weight.weight_kg})
    db.delete(weight)
    db.flush()


# -------------------------------------------------------------- attachments


@router.get("/{pet_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(
    pet_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> list[PetAttachment]:
    _get_pet_or_404(db, pet_id)
    stmt = select(PetAttachment).where(PetAttachment.pet_id == pet_id).order_by(PetAttachment.created_at.desc())
    return list(db.execute(stmt).scalars().all())


@router.post("/{pet_id}/attachments", response_model=AttachmentOut, status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    pet_id: uuid.UUID,
    request: Request,
    filename: str = Query(min_length=1, max_length=255),
    kind: AttachmentKind = "other",
    notes: str | None = Query(default=None, max_length=1000),
    appointment_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> PetAttachment:
    """Raw file bytes in the body; name/kind/notes in the query string. 15 MB max."""
    _get_pet_or_404(db, pet_id)
    _check_appointment_belongs(db, appointment_id, pet_id)
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in _ATTACHMENT_TYPES:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Unsupported file type. Use an image, PDF, DICOM, text/CSV or Word document.",
        )
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File must be 15 MB or smaller")
    data = await request.body()
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Empty file")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File must be 15 MB or smaller")

    # Drop any path and control characters (they would corrupt the download's Content-Disposition header).
    safe_name = re.sub(r"[\x00-\x1f\x7f]", "", filename.replace("\\", "/").split("/")[-1]).strip() or "file"
    attachment = PetAttachment(
        pet_id=pet_id,
        appointment_id=appointment_id,
        kind=kind,
        filename=safe_name,
        content_type=content_type,
        size_bytes=len(data),
        notes=notes,
        uploaded_by=current_user.name,
        data=data,
    )
    db.add(attachment)
    db.flush()
    record_audit(db, current_user, "add_attachment", "pet", pet_id, {"filename": safe_name, "kind": kind})
    return attachment


def _get_attachment_or_404(db: Session, pet_id: uuid.UUID, attachment_id: uuid.UUID) -> PetAttachment:
    attachment = db.execute(
        select(PetAttachment).where(PetAttachment.id == attachment_id, PetAttachment.pet_id == pet_id)
    ).scalar_one_or_none()
    if attachment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")
    return attachment


@router.get("/{pet_id}/attachments/{attachment_id}/file")
def download_attachment(
    pet_id: uuid.UUID,
    attachment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Response:
    attachment = _get_attachment_or_404(db, pet_id, attachment_id)
    disposition = "inline" if attachment.content_type in _INLINE_TYPES else "attachment"
    ascii_name = attachment.filename.encode("ascii", "replace").decode().replace('"', "")
    return Response(
        content=attachment.data,
        media_type=attachment.content_type,
        headers={"Content-Disposition": f'{disposition}; filename="{ascii_name}"', "Cache-Control": "private, no-store"},
    )


@router.delete("/{pet_id}/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(
    pet_id: uuid.UUID,
    attachment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    attachment = _get_attachment_or_404(db, pet_id, attachment_id)
    record_audit(db, current_user, "delete_attachment", "pet", pet_id, {"filename": attachment.filename, "kind": attachment.kind})
    db.delete(attachment)
    db.flush()


# ----------------------------------------------------------------- timeline


@router.get("/{pet_id}/timeline", response_model=list[TimelineEvent])
def pet_timeline(
    pet_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> list[TimelineEvent]:
    """Visits, vaccinations, weights and files in one newest-first history."""
    _get_pet_or_404(db, pet_id)
    events: list[TimelineEvent] = []

    visits = db.execute(
        select(Appointment).where(
            Appointment.pet_id == pet_id,
            Appointment.status.in_([AppointmentStatus.COMPLETED, AppointmentStatus.IN_PROGRESS]),
        )
    ).scalars()
    for visit in visits:
        reason = visit.reason.value.replace("_", " ").title() if visit.reason else "Visit"
        events.append(
            TimelineEvent(
                type="visit", at=visit.scheduled_at, title=reason, detail=visit.visit_notes,
                ref_id=visit.id, appointment_id=visit.id,
            )
        )
    for vac in db.execute(select(Vaccination).where(Vaccination.pet_id == pet_id)).scalars():
        due = f"Next due {vac.next_due_on.isoformat()}" if vac.next_due_on else None
        events.append(
            TimelineEvent(
                type="vaccination", at=datetime.combine(vac.administered_on, datetime.min.time()),
                title=f"Vaccinated: {vac.vaccine}", detail=due, ref_id=vac.id, appointment_id=vac.appointment_id,
            )
        )
    for weight in db.execute(select(WeightRecord).where(WeightRecord.pet_id == pet_id)).scalars():
        events.append(
            TimelineEvent(
                type="weight", at=weight.recorded_at, title=f"Weight {weight.weight_kg:g} kg",
                ref_id=weight.id, appointment_id=weight.appointment_id,
            )
        )
    for att in db.execute(select(PetAttachment).where(PetAttachment.pet_id == pet_id)).scalars():
        events.append(
            TimelineEvent(
                type="attachment", at=att.created_at, title=f"{att.kind.title()}: {att.filename}",
                detail=att.notes, ref_id=att.id, appointment_id=att.appointment_id,
            )
        )
    events.sort(key=lambda e: e.at, reverse=True)
    return events

