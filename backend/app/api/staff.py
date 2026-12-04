"""The clinic's people (the vet and their assistants), used to name who made each change.

Any signed-in device can list and edit the roster; there is no per-person access control.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.staff import StaffMember
from app.schemas.staff import StaffCreate, StaffOut, StaffUpdate
from app.services.audit import diff, record_audit

router = APIRouter()


def _clean_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Name is required")
    return name


@router.get("", response_model=list[StaffOut])
def list_staff(db: Session = Depends(get_db), actor: Actor = Depends(get_actor)) -> list[StaffMember]:
    return list(db.execute(select(StaffMember).order_by(StaffMember.name)).scalars().all())


@router.post("", response_model=StaffOut, status_code=status.HTTP_201_CREATED)
def create_staff(body: StaffCreate, db: Session = Depends(get_db), actor: Actor = Depends(get_actor)) -> StaffMember:
    staff = StaffMember(name=_clean_name(body.name), bookable=body.bookable)
    db.add(staff)
    db.flush()
    record_audit(db, actor, "create", "staff", staff.id, {"name": staff.name})
    return staff


@router.patch("/{staff_id}", response_model=StaffOut)
def update_staff(
    staff_id: uuid.UUID,
    body: StaffUpdate,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> StaffMember:
    staff = db.get(StaffMember, staff_id)
    if staff is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    updates = body.model_dump(exclude_unset=True)
    for required in ("is_active", "bookable"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    if "name" in updates:
        updates["name"] = _clean_name(updates["name"] or "")
    changes = diff(staff, updates)
    for field, value in updates.items():
        setattr(staff, field, value)
    if changes:
        record_audit(db, actor, "update", "staff", staff.id, changes)
    db.flush()
    return staff
