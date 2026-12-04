"""Structured allergies, drug safety warnings and stock levels."""

import uuid
from datetime import datetime

import pytest

from app.models.appointment import Appointment
from app.models.catalog import Medication, StockMovement
from app.models.pet import AllergyKind, AllergySeverity, Pet, PetAllergy
from app.services.safety import apply_starter_safety_data, check_medication, normalise_species


@pytest.fixture()
def cat(db_session, owner):
    obj = Pet(owner_id=owner.id, name="Mittens", species="Feline")
    db_session.add(obj)
    db_session.flush()
    return obj


def _med(db_session, **kwargs) -> Medication:
    kwargs.setdefault("name", f"Drug-{uuid.uuid4().hex[:6]}")
    med = Medication(**kwargs)
    db_session.add(med)
    db_session.flush()
    return med


def _appt(db_session, pet) -> Appointment:
    obj = Appointment(pet_id=pet.id, scheduled_at=datetime(2030, 1, 7, 10, 0))
    db_session.add(obj)
    db_session.flush()
    return obj


def _allergy(db_session, pet, allergen, severity=AllergySeverity.SEVERE, **kw) -> PetAllergy:
    obj = PetAllergy(pet_id=pet.id, allergen=allergen, kind=AllergyKind.DRUG, severity=severity, **kw)
    db_session.add(obj)
    db_session.flush()
    return obj


# ---------------------------------------------------------------- allergies API


def test_allergy_crud_and_duplicate_guard(client, auth_headers, pet):
    created = client.post(
        f"/api/pets/{pet.id}/allergies",
        json={"allergen": "  Penicillin ", "kind": "drug", "severity": "severe", "reaction": "hives"},
        headers=auth_headers,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["allergen"] == "Penicillin" and body["severity"] == "severe"

    dup = client.post(f"/api/pets/{pet.id}/allergies", json={"allergen": "penicillin"}, headers=auth_headers)
    assert dup.status_code == 409

    patched = client.patch(
        f"/api/pets/{pet.id}/allergies/{body['id']}", json={"severity": "mild"}, headers=auth_headers
    )
    assert patched.json()["severity"] == "mild"
    assert client.get(f"/api/pets/{pet.id}/allergies", headers=auth_headers).json()[0]["severity"] == "mild"

    assert client.delete(f"/api/pets/{pet.id}/allergies/{body['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"/api/pets/{pet.id}/allergies", headers=auth_headers).json() == []


def test_allergies_require_login(client, pet):
    assert client.get(f"/api/pets/{pet.id}/allergies").status_code == 401


# ---------------------------------------------------------------- safety checks


def test_allergy_matches_drug_class_and_generic_name(db_session, pet):
    _allergy(db_session, pet, "penicillin", reaction="anaphylaxis")
    amox = _med(db_session, name="Amoxil", generic_name="Amoxicillin", drug_class="penicillin")
    warnings = check_medication(db_session, pet, amox)
    assert [w.code for w in warnings if w.level == "danger"] == ["allergy"]
    assert "anaphylaxis" in warnings[0].message

    other = _med(db_session, name="Metronidazole", generic_name="Metronidazole")
    assert not [w for w in check_medication(db_session, pet, other) if w.level == "danger"]


def test_short_allergen_does_not_match_inside_other_words(db_session, pet):
    _allergy(db_session, pet, "ace")
    med = _med(db_session, name="Paracetamol", generic_name="Paracetamol")
    assert not [w for w in check_medication(db_session, pet, med) if w.code == "allergy"]


def test_unsafe_species_warning_uses_species_synonyms(db_session, cat):
    assert normalise_species("Feline") == "cat"
    med = _med(db_session, name="Permethrin spot-on", unsafe_species=["cat"], safety_note="Toxic to cats.")
    warnings = check_medication(db_session, cat, med)
    assert [w.code for w in warnings if w.level == "danger"] == ["species"]


def test_drug_without_safety_data_says_checks_could_not_run(db_session, pet):
    med = _med(db_session, name="Mystery tablet")
    warnings = check_medication(db_session, pet, med)
    assert [w.code for w in warnings] == ["unverified"]
    assert warnings[0].level == "info"


def test_prescribing_past_a_danger_warning_needs_acknowledgement(client, auth_headers, db_session, pet):
    _allergy(db_session, pet, "penicillin")
    amox = _med(db_session, name="Amoxil", drug_class="penicillin", price_cents=500)
    appt = _appt(db_session, pet)
    url = f"/api/appointments/{appt.id}/prescription-items"

    refused = client.post(url, json={"medication_id": str(amox.id), "quantity": 2}, headers=auth_headers)
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["warnings"][0]["code"] == "allergy"

    ok = client.post(
        url, json={"medication_id": str(amox.id), "quantity": 2, "acknowledge_warnings": True}, headers=auth_headers
    )
    assert ok.status_code == 201
    assert ok.json()["warnings"][0]["level"] == "danger"

    audit = client.get("/api/audit-logs", params={"entity_type": "appointment"}, headers=auth_headers).json()
    acknowledged = [e for e in audit if e["action"] == "add_prescription_item"]
    assert acknowledged and "safety_warnings_acknowledged" in acknowledged[0]["changes"]


def test_medication_check_endpoint_previews_warnings(client, auth_headers, db_session, cat):
    med = _med(db_session, name="Ibuprofen", unsafe_species=["cat", "dog"])
    r = client.get(f"/api/pets/{cat.id}/medication-check", params={"medication_id": str(med.id)}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["requires_acknowledgement"] is True


def test_starter_safety_data_is_never_verified(db_session):
    permethrin = _med(db_session, name="Permethrin", generic_name="Permethrin")
    curated = _med(db_session, name="Meloxicam", generic_name="Meloxicam", drug_class="custom class")
    apply_starter_safety_data(db_session)
    db_session.refresh(permethrin)
    assert permethrin.unsafe_species == ["cat"] and permethrin.safety_verified is False
    assert curated.drug_class == "custom class"  # a clinic's own data is never overwritten


# ---------------------------------------------------------------- stock


def test_stock_tracking_restock_and_low_stock_list(client, auth_headers, db_session):
    created = client.post(
        "/api/medications",
        json={"name": "Stock-test-drug", "stock_quantity": 10, "reorder_level": 5, "unsafe_species": ["Cat "]},
        headers=auth_headers,
    ).json()
    assert created["stock_quantity"] == 10 and created["low_stock"] is False
    assert created["unsafe_species"] == ["cat"]

    low = client.post(f"/api/medications/{created['id']}/stock", json={"delta": -6, "reason": "waste"}, headers=auth_headers)
    assert low.json()["stock_quantity"] == 4 and low.json()["low_stock"] is True
    assert created["id"] in [m["id"] for m in client.get("/api/medications/low-stock", headers=auth_headers).json()]

    restocked = client.post(f"/api/medications/{created['id']}/stock", json={"delta": 20}, headers=auth_headers)
    assert restocked.json()["stock_quantity"] == 24 and restocked.json()["low_stock"] is False

    below = client.post(f"/api/medications/{created['id']}/stock", json={"delta": -100, "reason": "waste"}, headers=auth_headers)
    assert below.status_code == 409

    moves = client.get(f"/api/medications/{created['id']}/stock-movements", headers=auth_headers).json()
    assert [m["reason"] for m in moves][:2] == ["restock", "waste"]
    assert moves[0]["quantity_after"] == 24


def test_untracked_drugs_never_alert_or_deduct(client, auth_headers, db_session, pet):
    med = _med(db_session, name="Untracked", price_cents=100)
    assert med.low_stock is False
    appt = _appt(db_session, pet)
    r = client.post(
        f"/api/appointments/{appt.id}/prescription-items",
        json={"medication_id": str(med.id), "quantity": 3, "acknowledge_warnings": True},
        headers=auth_headers,
    )
    assert r.status_code == 201
    db_session.refresh(med)
    assert med.stock_quantity is None
    assert db_session.query(StockMovement).filter_by(medication_id=med.id).count() == 0
    bad = client.post(f"/api/medications/{med.id}/stock", json={"delta": 5}, headers=auth_headers)
    assert bad.status_code == 409  # must set a starting quantity first


def test_prescribing_deducts_stock_and_removing_restores_it(client, auth_headers, db_session, pet):
    med = _med(db_session, name="Tracked", price_cents=100, stock_quantity=10, reorder_level=3, safety_verified=True)
    appt = _appt(db_session, pet)
    url = f"/api/appointments/{appt.id}/prescription-items"

    item = client.post(url, json={"medication_id": str(med.id), "quantity": 4}, headers=auth_headers).json()
    db_session.refresh(med)
    assert med.stock_quantity == 6

    client.patch(f"{url}/{item['id']}", json={"quantity": 7}, headers=auth_headers)
    db_session.refresh(med)
    assert med.stock_quantity == 3 and med.low_stock is True

    assert client.delete(f"{url}/{item['id']}", headers=auth_headers).status_code == 204
    db_session.refresh(med)
    assert med.stock_quantity == 10


def test_prescribing_more_than_stock_warns_but_does_not_block(client, auth_headers, db_session, pet):
    med = _med(db_session, name="Scarce", price_cents=100, stock_quantity=2, safety_verified=True)
    appt = _appt(db_session, pet)
    r = client.post(
        f"/api/appointments/{appt.id}/prescription-items", json={"medication_id": str(med.id), "quantity": 5}, headers=auth_headers
    )
    assert r.status_code == 201
    assert [w["code"] for w in r.json()["warnings"]] == ["stock"]


def test_medication_csv_import_reads_stock_and_safety_columns(client, auth_headers, db_session):
    csv_text = "name,stock,reorder,unsafe for,class\nImportDrug,12,4,cat; Dog,nsaid\n"
    result = client.post("/api/medications/import", json={"csv": csv_text, "dry_run": False}, headers=auth_headers).json()
    assert result["created"] == 1 and result["errors"] == []
    med = db_session.query(Medication).filter_by(name="ImportDrug").one()
    assert (med.stock_quantity, med.reorder_level, med.drug_class) == (12, 4, "nsaid")
    assert med.unsafe_species == ["cat", "dog"]
