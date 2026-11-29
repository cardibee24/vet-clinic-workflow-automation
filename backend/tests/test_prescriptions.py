import pytest

from app.models.catalog import Medication


@pytest.fixture(autouse=True)
def _ai_must_not_price(monkeypatch):
    """Prescription billing is plain code. If anything here reached the AI, fail loudly."""

    def boom(*args, **kwargs):
        raise AssertionError("the AI drafting model must not be involved in prescription pricing")

    monkeypatch.setattr("app.services.invoice_drafting.draft_line_items", boom)


@pytest.fixture()
def amox(db_session):
    med = Medication(name="Amoxicillin", generic_name="Amoxicillin", form="tablet", strength="250 mg", price_cents=150)
    db_session.add(med)
    db_session.flush()
    return med


def _items_url(appointment):
    return f"/api/appointments/{appointment.id}/prescription-items"


def _invoice_lines(client, headers, appointment):
    invoice = client.get(f"/api/appointments/{appointment.id}/invoice", headers=headers).json()
    return client.get(f"/api/invoices/{invoice['id']}", headers=headers).json()


def test_requires_auth(client, appointment):
    assert client.get(_items_url(appointment)).status_code == 401


def test_catalog_drug_becomes_invoice_line_at_catalog_price(client, auth_headers, appointment, amox):
    created = client.post(
        _items_url(appointment),
        json={"medication_id": str(amox.id), "dose": "1 tablet", "frequency": "twice daily", "duration": "7 days", "quantity": 14},
        headers=auth_headers,
    )
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "Amoxicillin 250 mg tablet"
    assert body["unit_price_cents"] == 150
    assert (body["dose"], body["frequency"], body["duration"], body["quantity"]) == ("1 tablet", "twice daily", "7 days", 14)

    invoice = _invoice_lines(client, auth_headers, appointment)
    assert len(invoice["line_items"]) == 1
    line = invoice["line_items"][0]
    assert (line["description"], line["quantity"], line["unit_price_cents"]) == ("Amoxicillin 250 mg tablet", 14, 150)
    assert line["prescription_item_id"] == body["id"]
    assert line["price_pending"] is False
    assert invoice["total_cents"] == 14 * 150


def test_price_is_a_snapshot_of_the_catalog_when_prescribed(client, auth_headers, appointment, amox, db_session):
    client.post(_items_url(appointment), json={"medication_id": str(amox.id), "quantity": 2}, headers=auth_headers)
    amox.price_cents = 999  # the formulary changes later
    db_session.flush()
    items = client.get(_items_url(appointment), headers=auth_headers).json()
    assert items[0]["unit_price_cents"] == 150
    assert _invoice_lines(client, auth_headers, appointment)["line_items"][0]["unit_price_cents"] == 150


def test_catalog_drug_price_cannot_be_overridden_on_create(client, auth_headers, appointment, amox):
    response = client.post(
        _items_url(appointment), json={"medication_id": str(amox.id), "unit_price_cents": 1}, headers=auth_headers
    )
    assert response.status_code == 422


def test_custom_item_uses_the_vets_price(client, auth_headers, appointment):
    created = client.post(
        _items_url(appointment),
        json={"name": "Compounded ear drops", "unit_price_cents": 2500, "quantity": 1, "dose": "3 drops"},
        headers=auth_headers,
    )
    assert created.status_code == 201
    assert created.json()["medication_id"] is None
    line = _invoice_lines(client, auth_headers, appointment)["line_items"][0]
    assert (line["description"], line["unit_price_cents"], line["price_pending"]) == ("Compounded ear drops", 2500, False)


def test_custom_item_needs_a_name(client, auth_headers, appointment):
    assert client.post(_items_url(appointment), json={"quantity": 1}, headers=auth_headers).status_code == 422
    assert client.post(_items_url(appointment), json={"name": "  "}, headers=auth_headers).status_code == 422


def test_unpriced_drug_is_flagged_and_blocks_issuing(client, auth_headers, appointment, db_session):
    med = Medication(name="Gabapentin", price_cents=None)  # e.g. seeded by name only
    db_session.add(med)
    db_session.flush()
    client.post(_items_url(appointment), json={"medication_id": str(med.id)}, headers=auth_headers)

    invoice = _invoice_lines(client, auth_headers, appointment)
    line = invoice["line_items"][0]
    assert (line["unit_price_cents"], line["price_pending"]) == (0, True)

    blocked = client.patch(f"/api/invoices/{invoice['id']}/status", json={"status": "issued"}, headers=auth_headers)
    assert blocked.status_code == 422 and "Gabapentin" in blocked.json()["detail"]

    client.patch(f"/api/invoices/{invoice['id']}/line-items/{line['id']}", json={"unit_price_cents": 800}, headers=auth_headers)
    ok = client.patch(f"/api/invoices/{invoice['id']}/status", json={"status": "issued"}, headers=auth_headers)
    assert ok.status_code == 200


def test_changing_quantity_updates_line_but_keeps_manual_price(client, auth_headers, appointment, amox):
    item = client.post(_items_url(appointment), json={"medication_id": str(amox.id), "quantity": 5}, headers=auth_headers).json()
    invoice = _invoice_lines(client, auth_headers, appointment)
    line_id = invoice["line_items"][0]["id"]
    client.patch(f"/api/invoices/{invoice['id']}/line-items/{line_id}", json={"unit_price_cents": 100}, headers=auth_headers)

    patched = client.patch(f"{_items_url(appointment)}/{item['id']}", json={"quantity": 10}, headers=auth_headers)
    assert patched.status_code == 200
    line = _invoice_lines(client, auth_headers, appointment)["line_items"][0]
    assert (line["quantity"], line["unit_price_cents"]) == (10, 100)


def test_formulary_name_and_price_are_locked_but_custom_can_be_repriced(client, auth_headers, appointment, amox):
    catalog_item = client.post(_items_url(appointment), json={"medication_id": str(amox.id)}, headers=auth_headers).json()
    locked = client.patch(f"{_items_url(appointment)}/{catalog_item['id']}", json={"unit_price_cents": 1}, headers=auth_headers)
    assert locked.status_code == 422

    custom = client.post(_items_url(appointment), json={"name": "Special", "unit_price_cents": 100}, headers=auth_headers).json()
    client.patch(f"{_items_url(appointment)}/{custom['id']}", json={"unit_price_cents": 300}, headers=auth_headers)
    lines = {l["description"]: l for l in _invoice_lines(client, auth_headers, appointment)["line_items"]}
    assert lines["Special"]["unit_price_cents"] == 300


def test_deleting_item_removes_its_draft_line(client, auth_headers, appointment, amox):
    item = client.post(_items_url(appointment), json={"medication_id": str(amox.id)}, headers=auth_headers).json()
    assert client.delete(f"{_items_url(appointment)}/{item['id']}", headers=auth_headers).status_code == 204
    assert _invoice_lines(client, auth_headers, appointment)["line_items"] == []
    assert client.get(_items_url(appointment), headers=auth_headers).json() == []


def test_issued_invoice_is_frozen_when_prescription_changes(client, auth_headers, appointment, amox):
    item = client.post(_items_url(appointment), json={"medication_id": str(amox.id), "quantity": 2}, headers=auth_headers).json()
    invoice = _invoice_lines(client, auth_headers, appointment)
    client.patch(f"/api/invoices/{invoice['id']}/status", json={"status": "issued"}, headers=auth_headers)

    client.patch(f"{_items_url(appointment)}/{item['id']}", json={"quantity": 99}, headers=auth_headers)
    client.post(_items_url(appointment), json={"name": "Extra", "unit_price_cents": 5}, headers=auth_headers)
    client.delete(f"{_items_url(appointment)}/{item['id']}", headers=auth_headers)

    frozen = _invoice_lines(client, auth_headers, appointment)
    assert [(l["description"], l["quantity"]) for l in frozen["line_items"]] == [("Amoxicillin 250 mg tablet", 2)]
    assert frozen["total_cents"] == 300


def test_inactive_medication_cannot_be_prescribed(client, auth_headers, appointment, amox, db_session):
    amox.active = False
    db_session.flush()
    response = client.post(_items_url(appointment), json={"medication_id": str(amox.id)}, headers=auth_headers)
    assert response.status_code == 409


def test_cannot_delete_a_medication_that_was_prescribed(client, auth_headers, appointment, amox):
    client.post(_items_url(appointment), json={"medication_id": str(amox.id)}, headers=auth_headers)
    assert client.delete(f"/api/medications/{amox.id}", headers=auth_headers).status_code == 409


def test_prescribing_is_audited(client, auth_headers, appointment, amox):
    client.post(_items_url(appointment), json={"medication_id": str(amox.id)}, headers=auth_headers)
    logs = client.get("/api/audit-logs", headers=auth_headers).json()
    assert any(entry["action"] == "add_prescription_item" for entry in logs)


def test_unknown_appointment_and_medication(client, auth_headers, appointment):
    import uuid

    assert client.get(f"/api/appointments/{uuid.uuid4()}/prescription-items", headers=auth_headers).status_code == 404
    missing = client.post(_items_url(appointment), json={"medication_id": str(uuid.uuid4())}, headers=auth_headers)
    assert missing.status_code == 404
