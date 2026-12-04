"""Allergy / species / stock warnings for a drug about to be prescribed to a pet.

Decision support from data the clinic itself maintains: the pet's structured
allergies (PetAllergy) and each drug's own safety fields (ingredient, drug class,
unsafe species). A drug with no safety data produces no allergy/species warning,
which is NOT the same as "safe" - the UI says so for drugs not marked verified.

Danger-level warnings (a matching allergy, a species the drug is marked unsafe for)
must be acknowledged by the person prescribing; lesser ones are shown, not blocking.
"""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Medication
from app.models.pet import AllergySeverity, Pet, PetAllergy

# Pets are free-text species; fold the common clinical synonyms onto what drugs are tagged with.
_SPECIES_ALIASES = {
    "canine": "dog", "puppy": "dog", "dogs": "dog",
    "feline": "cat", "kitten": "cat", "cats": "cat",
    "rabbits": "rabbit", "bunny": "rabbit",
}

_MIN_TERM_LENGTH = 4  # "ace" must not match "paracetamol"; shorter substances need an exact match


@dataclass(frozen=True)
class SafetyWarning:
    level: str  # "danger" | "warning" | "info"
    code: str  # "allergy" | "species" | "stock" | "unverified"
    message: str


def normalise(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def normalise_species(value: str | None) -> str:
    text = normalise(value)
    return _SPECIES_ALIASES.get(text, text)


def _drug_terms(med: Medication) -> set[str]:
    terms = {normalise(t) for t in (med.name, med.generic_name, med.ingredient, med.drug_class)}
    return {t for t in terms if t}


def _term_matches(allergen: str, term: str) -> bool:
    if allergen == term:
        return True
    shorter, longer = sorted((allergen, term), key=len)
    if len(shorter) < _MIN_TERM_LENGTH:
        return False
    return re.search(rf"\b{re.escape(shorter)}", longer) is not None


def allergy_matches(allergies: list[PetAllergy], med: Medication) -> list[PetAllergy]:
    terms = _drug_terms(med)
    return [a for a in allergies if any(_term_matches(normalise(a.allergen), t) for t in terms if normalise(a.allergen))]


def check_medication(db: Session, pet: Pet, med: Medication, quantity: int = 1) -> list[SafetyWarning]:
    warnings: list[SafetyWarning] = []

    allergies = list(db.execute(select(PetAllergy).where(PetAllergy.pet_id == pet.id)).scalars())
    for allergy in allergy_matches(allergies, med):
        detail = f"; reaction: {allergy.reaction}" if allergy.reaction else ""
        severity = "" if allergy.severity == AllergySeverity.UNKNOWN else f" ({allergy.severity.value})"
        warnings.append(
            SafetyWarning(
                "danger", "allergy",
                f"{pet.name} has a recorded allergy to {allergy.allergen}{severity}{detail} - matches {med.name}.",
            )
        )

    species = normalise_species(pet.species)
    unsafe = {normalise_species(s) for s in (med.unsafe_species or [])}
    if species and species in unsafe:
        note = f" {med.safety_note}" if med.safety_note else ""
        warnings.append(SafetyWarning("danger", "species", f"{med.name} is marked unsafe for {pet.species}.{note}"))
    elif med.safety_note and not warnings:
        warnings.append(SafetyWarning("info", "species", f"{med.name}: {med.safety_note}"))

    if med.stock_quantity is not None:
        if med.stock_quantity <= 0:
            warnings.append(SafetyWarning("warning", "stock", f"{med.name} is out of stock."))
        elif quantity > med.stock_quantity:
            warnings.append(
                SafetyWarning("warning", "stock", f"Only {med.stock_quantity} of {med.name} in stock; {quantity} requested.")
            )

    if not med.safety_verified and not (med.ingredient or med.drug_class or med.unsafe_species):
        warnings.append(
            SafetyWarning(
                "info", "unverified",
                f"No safety data on file for {med.name}: allergy and species checks could not run for it.",
            )
        )
    return warnings


def requires_acknowledgement(warnings: list[SafetyWarning]) -> bool:
    return any(w.level == "danger" for w in warnings)


# Starter hazards we ship: widely documented, deliberately few. Applied only to formulary
# rows that have no safety data yet, and never marked verified - the clinic reviews them.
STARTER_SAFETY: dict[str, dict] = {
    "permethrin": {"unsafe_species": ["cat"], "safety_note": "Permethrin is highly toxic to cats."},
    "paracetamol": {"unsafe_species": ["cat"], "safety_note": "Paracetamol (acetaminophen) is toxic to cats."},
    "acetaminophen": {"unsafe_species": ["cat"], "safety_note": "Acetaminophen is toxic to cats."},
    "ibuprofen": {"unsafe_species": ["cat", "dog"], "drug_class": "nsaid", "safety_note": "Ibuprofen is toxic to dogs and cats."},
    "naproxen": {"unsafe_species": ["cat", "dog"], "drug_class": "nsaid", "safety_note": "Naproxen is toxic to dogs and cats."},
    "amoxicillin": {"drug_class": "penicillin"},
    "amoxicillin clavulanate": {"drug_class": "penicillin"},
    "meloxicam": {"drug_class": "nsaid"},
    "carprofen": {"drug_class": "nsaid"},
    "robenacoxib": {"drug_class": "nsaid"},
    "cephalexin": {"drug_class": "cephalosporin"},
    "cefovecin": {"drug_class": "cephalosporin"},
    "enrofloxacin": {"drug_class": "fluoroquinolone"},
    "marbofloxacin": {"drug_class": "fluoroquinolone"},
    "doxycycline": {"drug_class": "tetracycline"},
    "prednisolone": {"drug_class": "corticosteroid"},
    "dexamethasone": {"drug_class": "corticosteroid"},
}


def apply_starter_safety_data(db: Session) -> int:
    """Fill safety fields for formulary drugs matching STARTER_SAFETY that have none yet. Returns rows changed."""
    changed = 0
    for med in db.execute(select(Medication)).scalars():
        if med.ingredient or med.drug_class or med.unsafe_species or med.safety_note:
            continue
        data = STARTER_SAFETY.get(normalise(med.generic_name)) or STARTER_SAFETY.get(normalise(med.name))
        if data is None:
            continue
        med.drug_class = data.get("drug_class")
        med.unsafe_species = list(data.get("unsafe_species", []))
        med.safety_note = data.get("safety_note")
        changed += 1
    db.flush()
    return changed
