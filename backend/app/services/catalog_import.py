"""CSV import for the formulary and the service price list, plus the names-only drug seed."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Medication, Service
from app.schemas.catalog import ImportResult, ImportRowError
from app.services.csv_import import parse_bool, parse_csv, parse_price_cents
from app.services.stock import set_stock

# Drug NAMES only. Deliberately no doses, strengths or prices: those are the clinic's
# and the vet's call, and a wrong number here could end up on a prescription or a bill.
COMMON_DRUG_NAMES: tuple[str, ...] = (
    "Amoxicillin", "Amoxicillin-clavulanate", "Cephalexin", "Cefovecin", "Clindamycin", "Doxycycline",
    "Enrofloxacin", "Metronidazole", "Marbofloxacin", "Meloxicam", "Carprofen", "Robenacoxib",
    "Prednisolone", "Dexamethasone", "Gabapentin", "Tramadol", "Buprenorphine", "Butorphanol",
    "Maropitant", "Ondansetron", "Metoclopramide", "Famotidine", "Omeprazole", "Sucralfate",
    "Furosemide", "Pimobendan", "Enalapril", "Benazepril", "Fenbendazole", "Praziquantel",
    "Pyrantel", "Ivermectin", "Selamectin", "Milbemycin oxime", "Fipronil", "Oclacitinib",
    "Cetirizine", "Diphenhydramine", "Ketoconazole", "Terbinafine", "Itraconazole", "Methimazole",
    "Levothyroxine", "Phenobarbital", "Levetiracetam", "Cyclosporine", "Mirtazapine", "Lactulose",
    "Tobramycin", "Ofloxacin", "Chloramphenicol", "Atropine",
)


def seed_common_drug_names(db: Session) -> int:
    """Insert the common drug names that are not in the formulary yet. Returns how many were added."""
    existing = {n.lower() for n in db.execute(select(Medication.name)).scalars()}
    added = 0
    for name in COMMON_DRUG_NAMES:
        if name.lower() in existing:
            continue
        db.add(Medication(name=name, generic_name=name, price_cents=None))
        added += 1
    db.flush()
    return added


_MED_ALIASES = {
    "drug": "name", "drug_name": "name", "medication": "name", "medicine": "name", "item": "name",
    "generic": "generic_name", "generic_name": "generic_name", "dosage_form": "form",
    "unit_price": "price", "selling_price": "price", "price_per_unit": "price",
    "status": "active",
    "active_ingredient": "ingredient", "class": "drug_class", "drug_group": "drug_class",
    "unsafe_for": "unsafe_species", "not_for": "unsafe_species", "contraindicated_species": "unsafe_species",
    "qty": "stock", "quantity": "stock", "on_hand": "stock", "stock_quantity": "stock",
    "reorder": "reorder_level", "min_stock": "reorder_level", "reorder_point": "reorder_level",
}


def _parse_count(value: str, label: str) -> int | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        count = int(float(value))
    except ValueError:
        raise ValueError(f"{label} must be a whole number, got {value!r}") from None
    if count < 0:
        raise ValueError(f"{label} cannot be negative")
    return count


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def import_medications(db: Session, csv_text: str, dry_run: bool) -> ImportResult:
    rows = parse_csv(csv_text, {"name"}, _MED_ALIASES)
    result = ImportResult(dry_run=dry_run)

    savepoint = db.begin_nested()
    existing = {
        (_norm(m.name), _norm(m.strength), _norm(m.form)): m for m in db.execute(select(Medication)).scalars()
    }
    for line_no, row in rows:
        try:
            name = row.get("name", "")
            if not name:
                raise ValueError("name is empty")
            price = parse_price_cents(row.get("price", "")) if "price" in row else None
            active = parse_bool(row.get("active", ""), default=True)
            stock = _parse_count(row.get("stock", ""), "stock")
            reorder = _parse_count(row.get("reorder_level", ""), "reorder_level")
        except ValueError as exc:
            result.errors.append(ImportRowError(row=line_no, message=str(exc)))
            continue

        fields = {
            "generic_name": row.get("generic_name") or None,
            "form": row.get("form") or None,
            "strength": row.get("strength") or None,
        }
        safety = {
            "ingredient": row.get("ingredient") or None,
            "drug_class": row.get("drug_class") or None,
            "safety_note": row.get("safety_note") or None,
        }
        unsafe = sorted({sp.strip().lower() for sp in re.split(r"[;,|]", row.get("unsafe_species", "")) if sp.strip()})
        key = (_norm(name), _norm(fields["strength"]), _norm(fields["form"]))
        current = existing.get(key)
        if current is None:
            med = Medication(
                name=name, price_cents=price, active=active, reorder_level=reorder,
                unsafe_species=unsafe, **fields, **safety,
            )
            db.add(med)
            db.flush()
            if stock is not None:
                set_stock(db, med, stock, "CSV import", "Starting stock (import)")
            existing[key] = med
            result.created += 1
        else:
            # Re-importing an updated formulary refreshes price/status but never blanks a value the file left empty.
            if fields["generic_name"]:
                current.generic_name = fields["generic_name"]
            if price is not None:
                current.price_cents = price
            if "active" in row:
                current.active = active
            for field, value in safety.items():
                if value:
                    setattr(current, field, value)
            if unsafe:
                current.unsafe_species = unsafe
            if reorder is not None:
                current.reorder_level = reorder
            if stock is not None:
                set_stock(db, current, stock, "CSV import", "Recount (import)")
            result.updated += 1
    db.flush()
    if dry_run:
        savepoint.rollback()
    else:
        savepoint.commit()
    return result


_SERVICE_ALIASES = {
    "service": "name", "service_name": "name", "description": "name", "item": "name",
    "unit_price": "price", "fee": "price", "amount": "price", "cost": "price", "status": "active",
}


def import_services(db: Session, csv_text: str, dry_run: bool) -> ImportResult:
    rows = parse_csv(csv_text, {"name", "price"}, _SERVICE_ALIASES)
    result = ImportResult(dry_run=dry_run)

    savepoint = db.begin_nested()
    existing = {_norm(s.name): s for s in db.execute(select(Service)).scalars()}
    for line_no, row in rows:
        try:
            name = row.get("name", "")
            if not name:
                raise ValueError("name is empty")
            price = parse_price_cents(row.get("price", ""))
            if price is None:
                raise ValueError("price is empty")
            active = parse_bool(row.get("active", ""), default=True)
        except ValueError as exc:
            result.errors.append(ImportRowError(row=line_no, message=str(exc)))
            continue

        current = existing.get(_norm(name))
        if current is None:
            svc = Service(name=name, category=row.get("category") or None, price_cents=price, active=active)
            db.add(svc)
            existing[_norm(name)] = svc
            result.created += 1
        else:
            current.price_cents = price
            if row.get("category"):
                current.category = row["category"]
            if "active" in row:
                current.active = active
            result.updated += 1
    db.flush()
    if dry_run:
        savepoint.rollback()
    else:
        savepoint.commit()
    return result

