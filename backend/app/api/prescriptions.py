"""Structured prescriptions on an appointment. Mounted under /api/appointments."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.appointment import Appointment, AppointmentStatus
from app.models.catalog import Medication, PrescriptionItem
from app.models.pet import Pet
from app.schemas.catalog import (
    PrescriptionItemCreate,
    PrescriptionItemCreated,
    PrescriptionItemOut,
    PrescriptionItemUpdate,
    SafetyWarningOut,
)
from app.services.audit import diff, record_audit
from app.services.prescriptions import medication_label, remove_prescription_line, sync_prescription_line
from app.services.safety import check_medication, requires_acknowledgement
from app.services.stock import record_movement

router = APIRouter()


def _get_appointment_or_404(db: Session, appointment_id: uuid.UUID) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found")
    return appointment


def _get_item_or_404(db: Session, appointment_id: uuid.UUID, item_id: uuid.UUID) -> PrescriptionItem:
    item = db.execute(
        select(PrescriptionItem).where(PrescriptionItem.id == item_id, PrescriptionItem.appointment_id == appointment_id)
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prescription item not found")
    return item


@router.get("/{appointment_id}/prescription-items", response_model=list[PrescriptionItemOut])
def list_prescription_items(
    appointment_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> list[PrescriptionItem]:
    _get_appointment_or_404(db, appointment_id)
    stmt = select(PrescriptionItem).where(PrescriptionItem.appointment_id == appointment_id).order_by(PrescriptionItem.created_at)
    return list(db.execute(stmt).scalars().all())


@router.post(
    "/{appointment_id}/prescription-items", response_model=PrescriptionItemCreated, status_code=status.HTTP_201_CREATED
)
def add_prescription_item(
    appointment_id: uuid.UUID,
    body: PrescriptionItemCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> PrescriptionItemCreated:
    """Prescribe a formulary drug (`medication_id`; billed at its catalog price) or a
    custom item (`name` + optional `unit_price_cents`). Either way the matching draft
    invoice line is created/updated here, in code.

    Formulary drugs are checked against the pet's allergies, the drug's unsafe species and
    stock. A danger warning (allergy / unsafe species) is refused with 409 and the warnings
    until the caller resends with `acknowledge_warnings`; the acknowledgement is audited.
    Stock is deducted here and restored if the item is removed or reduced."""
    appointment = _get_appointment_or_404(db, appointment_id)
    if appointment.status == AppointmentStatus.CANCELLED:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot prescribe on a cancelled appointment")

    warnings = []
    med: Medication | None = None
    if body.medication_id is not None:
        med = db.get(Medication, body.medication_id)
        if med is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Medication not found")
        if not med.active:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{med.name} is inactive in the formulary")
        if body.unit_price_cents is not None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Formulary drugs are billed at the catalog price; leave unit_price_cents out",
            )
        pet = db.get(Pet, appointment.pet_id)
        warnings = check_medication(db, pet, med, body.quantity)
        if requires_acknowledgement(warnings) and not body.acknowledge_warnings:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail={
                    "message": "Safety warning: review before prescribing",
                    "warnings": [w.__dict__ for w in warnings],
                },
            )
        name, unit_price = medication_label(med), med.price_cents
    else:
        name = (body.name or "").strip()
        if not name:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Custom items need a name")
        unit_price = body.unit_price_cents

    item = PrescriptionItem(
        appointment_id=appointment.id,
        medication_id=body.medication_id,
        name=name,
        dose=body.dose,
        frequency=body.frequency,
        duration=body.duration,
        quantity=body.quantity,
        unit_price_cents=unit_price,
        instructions=body.instructions,
    )
    db.add(item)
    db.flush()
    audit_changes = {"name": name, "quantity": body.quantity, "unit_price_cents": unit_price}
    overridden = [w.message for w in warnings if w.level == "danger"]
    if overridden:
        audit_changes["safety_warnings_acknowledged"] = overridden
    record_audit(db, current_user, "add_prescription_item", "appointment", appointment.id, audit_changes)
    if med is not None:
        record_movement(
            db, med, -body.quantity, "prescribed", current_user.name, appointment_id=appointment.id, note=name
        )
    sync_prescription_line(db, appointment, item)
    created = PrescriptionItemCreated.model_validate(item)
    created.warnings = [SafetyWarningOut(**w.__dict__) for w in warnings]
    return created


@router.patch("/{appointment_id}/prescription-items/{item_id}", response_model=PrescriptionItemOut)
def update_prescription_item(
    appointment_id: uuid.UUID,
    item_id: uuid.UUID,
    body: PrescriptionItemUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> PrescriptionItem:
    appointment = _get_appointment_or_404(db, appointment_id)
    item = _get_item_or_404(db, appointment_id, item_id)
    updates = body.model_dump(exclude_unset=True)
    if updates.get("quantity") is None:
        updates.pop("quantity", None)
    if item.medication_id is not None:
        for locked in ("name", "unit_price_cents"):
            if locked in updates:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Formulary drugs keep their catalog name and price; adjust the invoice line if needed",
                )
    changes = diff(item, updates)
    previous_quantity = item.quantity
    for field, value in updates.items():
        setattr(item, field, value)
    if changes:
        record_audit(db, current_user, "update_prescription_item", "appointment", appointment.id, {"item": item.name, **changes})
    if item.medication_id is not None and item.quantity != previous_quantity:
        med = db.get(Medication, item.medication_id)
        if med is not None:
            record_movement(
                db, med, previous_quantity - item.quantity, "prescribed", current_user.name,
                appointment_id=appointment.id, note=f"{item.name}: quantity {previous_quantity} -> {item.quantity}",
            )
    db.flush()
    sync_prescription_line(db, appointment, item, reprice="unit_price_cents" in updates)
    return item


@router.delete("/{appointment_id}/prescription-items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_prescription_item(
    appointment_id: uuid.UUID,
    item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    appointment = _get_appointment_or_404(db, appointment_id)
    item = _get_item_or_404(db, appointment_id, item_id)
    record_audit(db, current_user, "delete_prescription_item", "appointment", appointment.id, {"name": item.name})
    if item.medication_id is not None:
        med = db.get(Medication, item.medication_id)
        if med is not None:
            record_movement(
                db, med, item.quantity, "prescription_removed", current_user.name,
                appointment_id=appointment.id, note=item.name,
            )
    remove_prescription_line(db, item)
    db.delete(item)
    db.flush()
