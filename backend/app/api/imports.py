"""CSV data import from a previous system. Always preview (dry_run=true) before committing."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.schemas.catalog import CsvImportRequest, ImportResult
from app.services.audit import record_audit
from app.services.data_import import import_clients_and_pets, import_history

router = APIRouter()


@router.post("/clients-pets", response_model=ImportResult)
def import_clients_pets_csv(
    body: CsvImportRequest, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> ImportResult:
    """Columns: owner_first_name, owner_last_name (required); email, phone, pet_name, species, breed,
    date_of_birth, allergies. One row per pet; owners repeated across rows are merged by email/phone/name."""
    result = import_clients_and_pets(db, body.csv, body.dry_run)
    if not body.dry_run:
        record_audit(db, current_user, "import", "clients_pets", None, {"created": result.created, "skipped": result.skipped})
    return result


@router.post("/history", response_model=ImportResult)
def import_history_csv(
    body: CsvImportRequest, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> ImportResult:
    """Columns: pet_name, date (required); record_type (visit|vaccination|weight), owner_email, owner_phone,
    reason, notes, weight_kg, vaccine, next_due_date, batch_number."""
    result = import_history(db, body.csv, body.dry_run)
    if not body.dry_run:
        record_audit(db, current_user, "import", "history", None, {"created": result.created, "skipped": result.skipped})
    return result
