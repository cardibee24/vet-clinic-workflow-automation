"""Service price list and medication formulary (admin + search)."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.catalog import Medication, PrescriptionItem, Service
from app.schemas.catalog import (
    CsvImportRequest,
    ImportResult,
    MedicationCreate,
    MedicationOut,
    MedicationUpdate,
    ServiceCreate,
    ServiceOut,
    ServiceUpdate,
)
from app.services.audit import diff, record_audit
from app.services.catalog_import import import_medications, import_services, seed_common_drug_names

services_router = APIRouter()
medications_router = APIRouter()


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------------------------------------------------------- services


def _get_service_or_404(db: Session, service_id: uuid.UUID) -> Service:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Service not found")
    return service


@services_router.get("", response_model=list[ServiceOut])
def list_services(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[Service]:
    stmt = select(Service).order_by(Service.category, Service.name)
    if not include_inactive:
        stmt = stmt.where(Service.active.is_(True))
    return list(db.execute(stmt).scalars().all())


@services_router.post("", response_model=ServiceOut, status_code=status.HTTP_201_CREATED)
def create_service(
    body: ServiceCreate, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> Service:
    duplicate = db.execute(select(Service.id).where(Service.name.ilike(_escape_like(body.name), escape="\\"))).first()
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A service named '{body.name}' already exists")
    service = Service(**body.model_dump())
    db.add(service)
    db.flush()
    record_audit(db, current_user, "create", "service", service.id, {"name": service.name, "price_cents": service.price_cents})
    return service


@services_router.post("/import", response_model=ImportResult)
def import_services_csv(
    body: CsvImportRequest, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> ImportResult:
    """CSV columns: name, price (required); category, active (optional). Preview first (dry_run=true)."""
    result = import_services(db, body.csv, body.dry_run)
    if not body.dry_run:
        record_audit(db, current_user, "import", "service", None, {"created": result.created, "updated": result.updated})
    return result


@services_router.patch("/{service_id}", response_model=ServiceOut)
def update_service(
    service_id: uuid.UUID,
    body: ServiceUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Service:
    service = _get_service_or_404(db, service_id)
    updates = body.model_dump(exclude_unset=True)
    for required in ("name", "price_cents", "active"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    if "name" in updates:
        updates["name"] = updates["name"].strip()
        clash = db.execute(
            select(Service.id).where(Service.name.ilike(_escape_like(updates["name"]), escape="\\"), Service.id != service.id)
        ).first()
        if clash is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, f"A service named '{updates['name']}' already exists")
    changes = diff(service, updates)
    for field, value in updates.items():
        setattr(service, field, value)
    if changes:
        record_audit(db, current_user, "update", "service", service.id, changes)
    db.flush()
    return service


@services_router.delete("/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_service(
    service_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> None:
    service = _get_service_or_404(db, service_id)
    record_audit(db, current_user, "delete", "service", service.id, {"name": service.name})
    db.delete(service)
    db.flush()


# ------------------------------------------------------------- medications


def _get_medication_or_404(db: Session, medication_id: uuid.UUID) -> Medication:
    med = db.get(Medication, medication_id)
    if med is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medication not found")
    return med


@medications_router.get("", response_model=list[MedicationOut])
def search_medications(
    q: str | None = Query(default=None, max_length=100),
    include_inactive: bool = False,
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[Medication]:
    """Type-ahead search over brand and generic name. Without `q`, lists the formulary."""
    stmt = select(Medication)
    if not include_inactive:
        stmt = stmt.where(Medication.active.is_(True))
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(Medication.name.ilike(pattern, escape="\\"), Medication.generic_name.ilike(pattern, escape="\\"))
        )
    stmt = stmt.order_by(Medication.name, Medication.strength).limit(limit)
    return list(db.execute(stmt).scalars().all())


@medications_router.post("", response_model=MedicationOut, status_code=status.HTTP_201_CREATED)
def create_medication(
    body: MedicationCreate, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> Medication:
    med = Medication(**body.model_dump())
    db.add(med)
    db.flush()
    record_audit(db, current_user, "create", "medication", med.id, {"name": med.name, "price_cents": med.price_cents})
    return med


@medications_router.post("/import", response_model=ImportResult)
def import_medications_csv(
    body: CsvImportRequest, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> ImportResult:
    """CSV columns: name (required); generic_name, form, strength, price, active (optional)."""
    result = import_medications(db, body.csv, body.dry_run)
    if not body.dry_run:
        record_audit(db, current_user, "import", "medication", None, {"created": result.created, "updated": result.updated})
    return result


@medications_router.post("/seed-common-names")
def seed_common_names(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> dict[str, int]:
    """Add common veterinary drug names (names only - no doses, no prices) to the formulary."""
    added = seed_common_drug_names(db)
    record_audit(db, current_user, "seed", "medication", None, {"added": added})
    return {"added": added}


@medications_router.patch("/{medication_id}", response_model=MedicationOut)
def update_medication(
    medication_id: uuid.UUID,
    body: MedicationUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Medication:
    med = _get_medication_or_404(db, medication_id)
    updates = body.model_dump(exclude_unset=True)
    for required in ("name", "active"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    changes = diff(med, updates)
    for field, value in updates.items():
        setattr(med, field, value)
    if changes:
        record_audit(db, current_user, "update", "medication", med.id, changes)
    db.flush()
    return med


@medications_router.delete("/{medication_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_medication(
    medication_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> None:
    med = _get_medication_or_404(db, medication_id)
    used = db.execute(select(PrescriptionItem.id).where(PrescriptionItem.medication_id == med.id).limit(1)).first()
    if used is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This medication was prescribed before - mark it inactive instead of deleting it",
        )
    record_audit(db, current_user, "delete", "medication", med.id, {"name": med.name})
    db.delete(med)
    db.flush()
