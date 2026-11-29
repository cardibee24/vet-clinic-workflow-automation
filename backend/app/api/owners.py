import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.core.rate_limit import public_rate_limit
from app.db.session import get_db
from app.models.invoice import Invoice
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.user import User
from app.schemas.owner import (
    OwnerCreate,
    OwnerOut,
    OwnerUpdate,
    OwnerWithPets,
    PublicOwnerLookupResult,
    PublicPetSummary,
)
from app.schemas.pet import PetCreate, PetOut
from app.services.audit import diff, record_audit

router = APIRouter()


def _get_owner_or_404(db: Session, owner_id: uuid.UUID) -> Owner:
    owner = db.execute(select(Owner).where(Owner.id == owner_id)).scalar_one_or_none()
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Owner not found")
    return owner


@router.post("", response_model=OwnerOut, status_code=status.HTTP_201_CREATED)
def create_owner(
    body: OwnerCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Owner:
    owner = Owner(**body.model_dump())
    db.add(owner)
    db.flush()
    return owner


@router.get("", response_model=list[OwnerOut])
def list_owners(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[Owner]:
    stmt = select(Owner).order_by(Owner.last_name, Owner.first_name)
    return list(db.execute(stmt).scalars().all())


@router.get("/lookup", response_model=list[PublicOwnerLookupResult])
def lookup_owners_by_phone(
    phone: str,
    last_name: str,
    db: Session = Depends(get_db),
    _: None = Depends(public_rate_limit),
) -> list[PublicOwnerLookupResult]:
    """Public: lets a client find themselves for self-check-in.

    Needs BOTH the exact phone number and the owner's last name (case-insensitive),
    so knowing a phone number alone doesn't reveal who lives there or their pets'
    names. Rate limited per IP. Exact match only - no partial/fuzzy search.
    """
    phone = phone.strip()
    last_name = last_name.strip().lower()
    if not phone or not last_name:
        return []

    owners = db.execute(
        select(Owner).where(Owner.phone == phone, func.lower(Owner.last_name) == last_name)
    ).scalars().all()
    results = []
    for owner in owners:
        pets = db.execute(select(Pet).where(Pet.owner_id == owner.id)).scalars().all()
        results.append(
            PublicOwnerLookupResult(
                owner_id=owner.id,
                first_name=owner.first_name,
                last_name=owner.last_name,
                pets=[PublicPetSummary(id=pet.id, name=pet.name, species=pet.species) for pet in pets],
            )
        )
    return results


@router.get("/{owner_id}", response_model=OwnerWithPets)
def get_owner(
    owner_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> OwnerWithPets:
    owner = _get_owner_or_404(db, owner_id)
    pets = db.execute(select(Pet).where(Pet.owner_id == owner.id)).scalars().all()
    return OwnerWithPets(pets=list(pets), **OwnerOut.model_validate(owner).model_dump())


@router.post("/{owner_id}/pets", response_model=PetOut, status_code=status.HTTP_201_CREATED)
def add_pet(
    owner_id: uuid.UUID,
    body: PetCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Pet:
    owner = _get_owner_or_404(db, owner_id)
    pet = Pet(owner_id=owner.id, **body.model_dump())
    db.add(pet)
    db.flush()
    return pet


@router.patch("/{owner_id}", response_model=OwnerOut)
def update_owner(
    owner_id: uuid.UUID,
    body: OwnerUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Owner:
    owner = _get_owner_or_404(db, owner_id)
    updates = body.model_dump(exclude_unset=True)
    if updates.get("reminders_opt_out", False) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reminders_opt_out cannot be empty")
    changes = diff(owner, updates)
    for field, value in updates.items():
        setattr(owner, field, value)
    if changes:
        record_audit(db, current_user, "update", "owner", owner.id, changes)
    db.flush()
    return owner


@router.delete("/{owner_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_owner(
    owner_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    owner = _get_owner_or_404(db, owner_id)

    has_pets = db.execute(select(Pet.id).where(Pet.owner_id == owner.id).limit(1)).first() is not None
    has_invoices = db.execute(select(Invoice.id).where(Invoice.owner_id == owner.id).limit(1)).first() is not None
    if has_pets or has_invoices:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an owner with existing pets or invoices",
        )

    record_audit(
        db, current_user, "delete", "owner", owner.id,
        {"name": f"{owner.first_name} {owner.last_name}"},
    )
    db.delete(owner)
    db.flush()
