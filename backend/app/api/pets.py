import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor, get_current_user
from app.db.session import get_db
from app.models.appointment import Appointment
from app.models.catalog import Medication
from app.models.pet import Pet, PetAllergy
from app.models.record import PetAttachment, Vaccination, WeightRecord
from app.models.user import User
from app.schemas.catalog import SafetyWarningOut
from app.schemas.pet import AllergyCreate, AllergyOut, AllergyUpdate, MedicationCheck, PetOut, PetUpdate
from app.services.audit import diff, record_audit
from app.services.safety import check_medication, requires_acknowledgement

router = APIRouter()


def _get_pet_or_404(db: Session, pet_id: uuid.UUID) -> Pet:
    pet = db.execute(select(Pet).where(Pet.id == pet_id)).scalar_one_or_none()
    if pet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pet not found")
    return pet


@router.get("", response_model=list[PetOut])
def list_pets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[Pet]:
    stmt = select(Pet).order_by(Pet.name)
    return list(db.execute(stmt).scalars().all())


@router.patch("/{pet_id}", response_model=PetOut)
def update_pet(
    pet_id: uuid.UUID,
    body: PetUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Pet:
    pet = _get_pet_or_404(db, pet_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(pet, field, value)
    db.flush()
    return pet


@router.get("/{pet_id}/allergies", response_model=list[AllergyOut])
def list_allergies(
    pet_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> list[PetAllergy]:
    _get_pet_or_404(db, pet_id)
    stmt = select(PetAllergy).where(PetAllergy.pet_id == pet_id).order_by(PetAllergy.created_at, PetAllergy.allergen)
    return list(db.execute(stmt).scalars().all())


@router.post("/{pet_id}/allergies", response_model=AllergyOut, status_code=status.HTTP_201_CREATED)
def add_allergy(
    pet_id: uuid.UUID, body: AllergyCreate, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> PetAllergy:
    _get_pet_or_404(db, pet_id)
    duplicate = db.execute(
        select(PetAllergy.id).where(PetAllergy.pet_id == pet_id, func.lower(PetAllergy.allergen) == body.allergen.lower())
    ).first()
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"'{body.allergen}' is already on this pet's allergy list")
    allergy = PetAllergy(pet_id=pet_id, **body.model_dump())
    db.add(allergy)
    db.flush()
    record_audit(db, current_user, "add_allergy", "pet", pet_id, {"allergen": allergy.allergen, "severity": allergy.severity})
    return allergy


def _get_allergy_or_404(db: Session, pet_id: uuid.UUID, allergy_id: uuid.UUID) -> PetAllergy:
    allergy = db.execute(
        select(PetAllergy).where(PetAllergy.id == allergy_id, PetAllergy.pet_id == pet_id)
    ).scalar_one_or_none()
    if allergy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Allergy not found")
    return allergy


@router.patch("/{pet_id}/allergies/{allergy_id}", response_model=AllergyOut)
def update_allergy(
    pet_id: uuid.UUID,
    allergy_id: uuid.UUID,
    body: AllergyUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> PetAllergy:
    allergy = _get_allergy_or_404(db, pet_id, allergy_id)
    updates = body.model_dump(exclude_unset=True)
    for required in ("allergen", "kind", "severity"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    if "allergen" in updates:
        updates["allergen"] = updates["allergen"].strip()
    changes = diff(allergy, updates)
    for field, value in updates.items():
        setattr(allergy, field, value)
    if changes:
        record_audit(db, current_user, "update_allergy", "pet", pet_id, {"allergen": allergy.allergen, **changes})
    db.flush()
    return allergy


@router.delete("/{pet_id}/allergies/{allergy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_allergy(
    pet_id: uuid.UUID, allergy_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> None:
    allergy = _get_allergy_or_404(db, pet_id, allergy_id)
    record_audit(db, current_user, "remove_allergy", "pet", pet_id, {"allergen": allergy.allergen})
    db.delete(allergy)
    db.flush()


@router.get("/{pet_id}/medication-check", response_model=MedicationCheck)
def medication_check(
    pet_id: uuid.UUID,
    medication_id: uuid.UUID,
    quantity: int = 1,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> MedicationCheck:
    """Safety warnings for prescribing this drug to this pet - what the prescribe button would hit."""
    pet = _get_pet_or_404(db, pet_id)
    med = db.get(Medication, medication_id)
    if med is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medication not found")
    warnings = check_medication(db, pet, med, max(quantity, 1))
    return MedicationCheck(
        medication_id=med.id,
        requires_acknowledgement=requires_acknowledgement(warnings),
        warnings=[SafetyWarningOut(**w.__dict__) for w in warnings],
    )


@router.delete("/{pet_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pet(
    pet_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    pet = _get_pet_or_404(db, pet_id)

    has_appointments = (
        db.execute(select(Appointment.id).where(Appointment.pet_id == pet.id).limit(1)).first() is not None
    )
    if has_appointments:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a pet with existing appointments",
        )

    has_records = any(
        db.execute(select(model.id).where(model.pet_id == pet.id).limit(1)).first() is not None
        for model in (Vaccination, WeightRecord, PetAttachment)
    )
    if has_records:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a pet with vaccination, weight or file records",
        )

    db.delete(pet)
    db.flush()
