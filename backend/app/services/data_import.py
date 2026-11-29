"""Import clients, pets and medical history from a clinic's previous system (CSV).

Two files, imported in this order:
  1. clients + pets  (one row per pet; owner columns repeat, or a row can be an owner with no pet)
  2. history         (one row per visit / vaccination / weight)

Re-running an import is safe: owners, pets and history rows that already exist are
skipped, not duplicated. Every import can be previewed first (dry_run), which does
all the work inside a savepoint and rolls it back.
"""

from datetime import date, datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.record import Vaccination, WeightRecord
from app.schemas.catalog import ImportResult, ImportRowError
from app.services.csv_import import normalize_phone, parse_csv, parse_date

_CLIENT_ALIASES = {
    "first_name": "owner_first_name", "firstname": "owner_first_name", "owner_first": "owner_first_name",
    "client_first_name": "owner_first_name", "given_name": "owner_first_name",
    "last_name": "owner_last_name", "lastname": "owner_last_name", "surname": "owner_last_name",
    "owner_last": "owner_last_name", "client_last_name": "owner_last_name", "family_name": "owner_last_name",
    "owner_email": "email", "client_email": "email", "e_mail": "email",
    "owner_phone": "phone", "mobile": "phone", "telephone": "phone", "client_phone": "phone", "phone_number": "phone",
    "pet": "pet_name", "animal_name": "pet_name", "patient": "pet_name", "patient_name": "pet_name",
    "dob": "date_of_birth", "birth_date": "date_of_birth", "birthdate": "date_of_birth",
}

_HISTORY_ALIASES = {
    "pet": "pet_name", "patient": "pet_name", "patient_name": "pet_name", "animal_name": "pet_name",
    "email": "owner_email", "client_email": "owner_email",
    "phone": "owner_phone", "mobile": "owner_phone", "client_phone": "owner_phone",
    "visit_date": "date", "date_given": "date", "administered_on": "date",
    "type": "record_type", "record": "record_type",
    "diagnosis": "notes", "visit_notes": "notes", "comments": "notes", "history": "notes",
    "weight": "weight_kg", "next_due": "next_due_date", "next_due_on": "next_due_date", "due_date": "next_due_date",
    "batch": "batch_number", "lot": "batch_number",
}


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def _noon(day: date) -> datetime:
    """A calendar day from the old system as a stored timestamp: midday, clinic wall-clock time
    (the same form as Appointment.scheduled_at)."""
    return datetime.combine(day, time(12, 0))


class _OwnerIndex:
    """Find an existing owner by email, then phone, then exact full name."""

    def __init__(self, db: Session):
        self.by_email: dict[str, Owner] = {}
        self.by_phone: dict[str, Owner] = {}
        self.by_name: dict[tuple[str, str], Owner] = {}
        for owner in db.execute(select(Owner)).scalars():
            self.add(owner)

    def add(self, owner: Owner) -> None:
        if owner.email:
            self.by_email.setdefault(_norm(owner.email), owner)
        if normalize_phone(owner.phone):
            self.by_phone.setdefault(normalize_phone(owner.phone), owner)
        self.by_name.setdefault((_norm(owner.first_name), _norm(owner.last_name)), owner)

    def find(self, first: str, last: str, email: str, phone: str) -> Owner | None:
        if email and _norm(email) in self.by_email:
            return self.by_email[_norm(email)]
        if normalize_phone(phone) and normalize_phone(phone) in self.by_phone:
            return self.by_phone[normalize_phone(phone)]
        if not email and not normalize_phone(phone):
            return self.by_name.get((_norm(first), _norm(last)))
        return None


def import_clients_and_pets(db: Session, csv_text: str, dry_run: bool) -> ImportResult:
    rows = parse_csv(csv_text, {"owner_first_name", "owner_last_name"}, _CLIENT_ALIASES)
    result = ImportResult(dry_run=dry_run)
    owners_created = pets_created = owners_matched = 0

    savepoint = db.begin_nested()
    index = _OwnerIndex(db)
    pets_by_owner: dict = {}
    for pet in db.execute(select(Pet)).scalars():
        pets_by_owner.setdefault(pet.owner_id, {})[_norm(pet.name)] = pet

    for line_no, row in rows:
        first, last = row.get("owner_first_name", ""), row.get("owner_last_name", "")
        if not first or not last:
            result.errors.append(ImportRowError(row=line_no, message="Owner first and last name are required"))
            continue
        try:
            dob = parse_date(row.get("date_of_birth", ""))
        except ValueError as exc:
            result.errors.append(ImportRowError(row=line_no, message=str(exc)))
            continue
        pet_name = row.get("pet_name", "")
        if pet_name and not row.get("species"):
            result.errors.append(ImportRowError(row=line_no, message=f"Species is required for pet '{pet_name}'"))
            continue

        email, phone = row.get("email", ""), row.get("phone", "")
        owner = index.find(first, last, email, phone)
        if owner is None:
            owner = Owner(first_name=first, last_name=last, email=email or None, phone=phone or None)
            db.add(owner)
            db.flush()
            index.add(owner)
            owners_created += 1
        else:
            owners_matched += 1

        if pet_name:
            known = pets_by_owner.setdefault(owner.id, {})
            if _norm(pet_name) in known:
                result.skipped += 1
                continue
            pet = Pet(
                owner_id=owner.id, name=pet_name, species=row["species"], breed=row.get("breed") or None,
                date_of_birth=dob, allergies=row.get("allergies") or None,
            )
            db.add(pet)
            db.flush()
            known[_norm(pet_name)] = pet
            pets_created += 1

    result.created = owners_created + pets_created
    result.notes = [f"{owners_created} new owner(s), {pets_created} new pet(s); {owners_matched} row(s) matched an existing owner"]
    if dry_run:
        savepoint.rollback()
    else:
        savepoint.commit()
    return result


def _reason_enum(raw: str) -> AppointmentReason | None:
    key = _norm(raw).replace(" ", "_").replace("-", "_")
    try:
        return AppointmentReason(key)
    except ValueError:
        return None


def import_history(db: Session, csv_text: str, dry_run: bool) -> ImportResult:
    rows = parse_csv(csv_text, {"pet_name", "date"}, _HISTORY_ALIASES)
    result = ImportResult(dry_run=dry_run)

    savepoint = db.begin_nested()
    index = _OwnerIndex(db)
    pets = list(db.execute(select(Pet)).scalars())
    owners_by_id = {o.id: o for o in db.execute(select(Owner)).scalars()}
    counts = {"visit": 0, "vaccination": 0, "weight": 0}

    for line_no, row in rows:
        try:
            day = parse_date(row.get("date", ""))
            if day is None:
                raise ValueError("date is empty")
            kind = _norm(row.get("record_type")) or ("vaccination" if row.get("vaccine") else "visit")
            if kind not in counts:
                raise ValueError(f"record_type must be visit, vaccination or weight (got '{kind}')")
            next_due = parse_date(row.get("next_due_date", ""))
            weight = float(row["weight_kg"].replace(",", ".")) if row.get("weight_kg") else None
            if kind == "weight" and weight is None:
                raise ValueError("weight_kg is required for weight rows")
            if kind == "vaccination" and not row.get("vaccine"):
                raise ValueError("vaccine is required for vaccination rows")
        except ValueError as exc:
            result.errors.append(ImportRowError(row=line_no, message=str(exc)))
            continue

        # Which pet? Name, narrowed by the owner's email/phone when the file has them.
        candidates = [p for p in pets if _norm(p.name) == _norm(row["pet_name"])]
        owner_email, owner_phone = row.get("owner_email", ""), row.get("owner_phone", "")
        if owner_email or owner_phone:
            owner = index.find("", "", owner_email, owner_phone)
            candidates = [p for p in candidates if owner is not None and p.owner_id == owner.id]
        if not candidates:
            result.errors.append(ImportRowError(row=line_no, message=f"No pet named '{row['pet_name']}' - import clients and pets first"))
            continue
        if len(candidates) > 1:
            who = ", ".join(f"{owners_by_id[p.owner_id].last_name}" for p in candidates[:3])
            result.errors.append(
                ImportRowError(row=line_no, message=f"Several pets are named '{row['pet_name']}' ({who}); add owner_email or owner_phone")
            )
            continue
        pet = candidates[0]

        if kind == "visit":
            when = _noon(day)
            note_parts = [row.get("reason", "") if _reason_enum(row.get("reason", "")) is None else "", row.get("notes", "")]
            notes = " - ".join(part for part in note_parts if part) or None
            duplicate = db.execute(
                select(Appointment.id).where(
                    Appointment.pet_id == pet.id, Appointment.scheduled_at == when,
                    Appointment.visit_notes.is_not_distinct_from(notes),
                ).limit(1)
            ).first()
            if duplicate:
                result.skipped += 1
                continue
            db.add(
                Appointment(
                    pet_id=pet.id, scheduled_at=when, status=AppointmentStatus.COMPLETED,
                    reason=_reason_enum(row.get("reason", "")), visit_notes=notes, weight_kg=weight,
                )
            )
            db.flush()
        elif kind == "vaccination":
            duplicate = db.execute(
                select(Vaccination.id).where(
                    Vaccination.pet_id == pet.id, Vaccination.vaccine == row["vaccine"], Vaccination.administered_on == day
                ).limit(1)
            ).first()
            if duplicate:
                result.skipped += 1
                continue
            if next_due is not None and next_due < day:
                result.errors.append(ImportRowError(row=line_no, message="next_due_date is before the date given"))
                continue
            db.add(
                Vaccination(
                    pet_id=pet.id, vaccine=row["vaccine"], administered_on=day, next_due_on=next_due,
                    batch_number=row.get("batch_number") or None, notes=row.get("notes") or None,
                )
            )
            db.flush()
        else:
            when = _noon(day)
            duplicate = db.execute(
                select(WeightRecord.id).where(
                    WeightRecord.pet_id == pet.id, WeightRecord.recorded_at == when, WeightRecord.weight_kg == weight
                ).limit(1)
            ).first()
            if duplicate:
                result.skipped += 1
                continue
            db.add(WeightRecord(pet_id=pet.id, weight_kg=weight, recorded_at=when))
            db.flush()
        counts[kind] += 1

    result.created = sum(counts.values())
    result.notes = [f"{counts['visit']} visit(s), {counts['vaccination']} vaccination(s), {counts['weight']} weight(s)"]
    if dry_run:
        savepoint.rollback()
    else:
        savepoint.commit()
    return result
