from datetime import timedelta

import pytest

from app.core.clock import clinic_today
from app.models.appointment import Appointment, AppointmentStatus


def _vac(client, headers, pet, **overrides):
    body = {"vaccine": "Rabies", "administered_on": str(clinic_today() - timedelta(days=300)),
            "next_due_on": str(clinic_today() + timedelta(days=65))}
    body.update(overrides)
    response = client.post(f"/api/pets/{pet.id}/vaccinations", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_records_require_auth(client, pet):
    assert client.get(f"/api/pets/{pet.id}/vaccinations").status_code == 401
    assert client.get(f"/api/pets/{pet.id}/timeline").status_code == 401


def test_vaccination_due_status(client, auth_headers, pet):
    today = clinic_today()
    overdue = _vac(client, auth_headers, pet, vaccine="DHPP", administered_on=str(today - timedelta(days=400)),
                   next_due_on=str(today - timedelta(days=5)))
    soon = _vac(client, auth_headers, pet, vaccine="Bordetella", administered_on=str(today - timedelta(days=300)),
                next_due_on=str(today + timedelta(days=10)))
    fine = _vac(client, auth_headers, pet)
    none = _vac(client, auth_headers, pet, vaccine="Lepto", next_due_on=None)
    assert [v["due_status"] for v in (overdue, soon, fine, none)] == ["overdue", "due_soon", "ok", "none"]


def test_only_the_newest_dose_counts_as_due(client, auth_headers, pet):
    today = clinic_today()
    _vac(client, auth_headers, pet, administered_on=str(today - timedelta(days=700)), next_due_on=str(today - timedelta(days=335)))
    current = _vac(client, auth_headers, pet, administered_on=str(today - timedelta(days=10)), next_due_on=str(today + timedelta(days=355)))
    listed = client.get(f"/api/pets/{pet.id}/vaccinations", headers=auth_headers).json()
    statuses = {v["id"]: v["due_status"] for v in listed}
    assert statuses[current["id"]] == "ok"
    assert sorted(statuses.values()) == ["none", "ok"]  # the superseded dose is plain history
    assert client.get("/api/pets/vaccinations/due", headers=auth_headers).json() == []


def test_due_list_for_recall(client, auth_headers, pet, owner):
    today = clinic_today()
    _vac(client, auth_headers, pet, next_due_on=str(today + timedelta(days=5)))
    due = client.get("/api/pets/vaccinations/due?within_days=30", headers=auth_headers).json()
    assert len(due) == 1
    assert (due[0]["pet_name"], due[0]["owner_name"], due[0]["due_status"]) == ("Rex", "Jane Doe", "due_soon")
    assert client.get("/api/pets/vaccinations/due?within_days=2", headers=auth_headers).json() == []


def test_vaccination_validation_and_ownership(client, auth_headers, pet, db_session):
    today = clinic_today()
    bad = client.post(
        f"/api/pets/{pet.id}/vaccinations",
        json={"vaccine": "Rabies", "administered_on": str(today), "next_due_on": str(today - timedelta(days=1))},
        headers=auth_headers,
    )
    assert bad.status_code == 422
    other_pet_appt = Appointment(pet_id=pet.id, scheduled_at=__import__("datetime").datetime(2030, 1, 1))
    db_session.add(other_pet_appt)
    from app.models.pet import Pet

    other = Pet(owner_id=pet.owner_id, name="Tom", species="cat")
    db_session.add(other)
    db_session.flush()
    wrong = client.post(
        f"/api/pets/{other.id}/vaccinations",
        json={"vaccine": "Rabies", "administered_on": str(today), "appointment_id": str(other_pet_appt.id)},
        headers=auth_headers,
    )
    assert wrong.status_code == 422


def test_update_and_delete_vaccination(client, auth_headers, pet):
    vac = _vac(client, auth_headers, pet)
    patched = client.patch(f"/api/pets/{pet.id}/vaccinations/{vac['id']}", json={"batch_number": "LOT-9"}, headers=auth_headers)
    assert patched.json()["batch_number"] == "LOT-9"
    assert client.delete(f"/api/pets/{pet.id}/vaccinations/{vac['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"/api/pets/{pet.id}/vaccinations", headers=auth_headers).json() == []


def test_precheck_weight_flows_into_weight_history(client, auth_headers, pet, appointment):
    r = client.patch(f"/api/appointments/{appointment.id}/precheck", json={"weight_kg": 12.5}, headers=auth_headers)
    assert r.status_code == 200
    client.patch(f"/api/appointments/{appointment.id}/precheck", json={"weight_kg": 12.9}, headers=auth_headers)
    weights = client.get(f"/api/pets/{pet.id}/weights", headers=auth_headers).json()
    assert [w["weight_kg"] for w in weights] == [12.9]  # one record per appointment, updated in place

    client.patch(f"/api/appointments/{appointment.id}/precheck", json={"weight_kg": None}, headers=auth_headers)
    assert client.get(f"/api/pets/{pet.id}/weights", headers=auth_headers).json() == []


def test_manual_weight(client, auth_headers, pet):
    added = client.post(f"/api/pets/{pet.id}/weights", json={"weight_kg": 8.2}, headers=auth_headers)
    assert added.status_code == 201
    assert client.post(f"/api/pets/{pet.id}/weights", json={"weight_kg": 0}, headers=auth_headers).status_code == 422
    assert client.delete(f"/api/pets/{pet.id}/weights/{added.json()['id']}", headers=auth_headers).status_code == 204


def test_allergies_and_alerts(client, auth_headers, pet):
    r = client.patch(
        f"/api/pets/{pet.id}/medical-summary",
        json={"allergies": "Penicillin", "medical_alerts": "Bites when scared"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    got = client.get(f"/api/pets/{pet.id}", headers=auth_headers).json()
    assert (got["allergies"], got["medical_alerts"]) == ("Penicillin", "Bites when scared")
    cleared = client.patch(f"/api/pets/{pet.id}/medical-summary", json={"allergies": "  "}, headers=auth_headers).json()
    assert cleared["allergies"] is None


# --------------------------------------------------------------- attachments


def _upload(client, headers, pet, content=b"%PDF-1.4 test", content_type="application/pdf", **query):
    params = {"filename": "xray.pdf", "kind": "xray", **query}
    return client.post(
        f"/api/pets/{pet.id}/attachments", params=params, content=content,
        headers={**headers, "Content-Type": content_type},
    )


def test_attachment_roundtrip(client, auth_headers, pet):
    up = _upload(client, auth_headers, pet, notes="Left hind leg")
    assert up.status_code == 201, up.text
    meta = up.json()
    assert (meta["filename"], meta["kind"], meta["size_bytes"], meta["uploaded_by"]) == ("xray.pdf", "xray", 13, "Front Desk")
    assert "data" not in meta

    assert [a["id"] for a in client.get(f"/api/pets/{pet.id}/attachments", headers=auth_headers).json()] == [meta["id"]]
    file = client.get(f"/api/pets/{pet.id}/attachments/{meta['id']}/file", headers=auth_headers)
    assert file.content == b"%PDF-1.4 test" and file.headers["content-type"] == "application/pdf"
    assert file.headers["content-disposition"].startswith("inline")

    assert client.delete(f"/api/pets/{pet.id}/attachments/{meta['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"/api/pets/{pet.id}/attachments", headers=auth_headers).json() == []


@pytest.mark.parametrize("content_type", ["text/html", "image/svg+xml", "application/javascript", "application/x-msdownload"])
def test_attachment_rejects_active_content_types(client, auth_headers, pet, content_type):
    assert _upload(client, auth_headers, pet, content=b"<script>1</script>", content_type=content_type).status_code == 415


def test_attachment_size_and_empty_and_path_stripping(client, auth_headers, pet):
    assert _upload(client, auth_headers, pet, content=b"").status_code == 422
    assert _upload(client, auth_headers, pet, content=b"0" * (15 * 1024 * 1024 + 1)).status_code == 413
    ok = _upload(client, auth_headers, pet, filename="..\\..\\secret/evil.pdf").json()
    assert ok["filename"] == "evil.pdf"
    # Control characters can't reach the download header.
    nasty = _upload(client, auth_headers, pet, filename="a\r\nX-Injected: 1.pdf").json()
    got = client.get(f"/api/pets/{pet.id}/attachments/{nasty['id']}/file", headers=auth_headers)
    assert got.status_code == 200 and "x-injected" not in got.headers


def test_non_inline_types_download_as_attachment(client, auth_headers, pet):
    meta = _upload(client, auth_headers, pet, content=b"a,b\n1,2\n", content_type="text/csv", filename="labs.csv", kind="lab").json()
    file = client.get(f"/api/pets/{pet.id}/attachments/{meta['id']}/file", headers=auth_headers)
    assert file.headers["content-disposition"].startswith("attachment")


def test_consent_kind_and_bad_kind(client, auth_headers, pet):
    assert _upload(client, auth_headers, pet, kind="consent", filename="consent.pdf").json()["kind"] == "consent"
    assert _upload(client, auth_headers, pet, kind="selfie").status_code == 422


# ------------------------------------------------------ timeline + deletion


def test_timeline_merges_everything_newest_first(client, auth_headers, db_session, pet, appointment):
    appointment.status = AppointmentStatus.COMPLETED
    appointment.visit_notes = "Ear infection"
    db_session.flush()
    _vac(client, auth_headers, pet, administered_on=str(clinic_today() - timedelta(days=20)))
    client.post(f"/api/pets/{pet.id}/weights", json={"weight_kg": 9.1}, headers=auth_headers)
    _upload(client, auth_headers, pet)

    events = client.get(f"/api/pets/{pet.id}/timeline", headers=auth_headers).json()
    assert {e["type"] for e in events} == {"visit", "vaccination", "weight", "attachment"}
    assert [e["at"] for e in events] == sorted((e["at"] for e in events), reverse=True)
    visit = next(e for e in events if e["type"] == "visit")
    assert visit["detail"] == "Ear infection" and visit["appointment_id"] == str(appointment.id)


def test_pet_with_records_cannot_be_deleted(client, auth_headers, pet):
    client.post(f"/api/pets/{pet.id}/weights", json={"weight_kg": 9.1}, headers=auth_headers)
    assert client.delete(f"/api/pets/{pet.id}", headers=auth_headers).status_code == 409


def test_unknown_pet_is_404(client, auth_headers):
    import uuid

    assert client.get(f"/api/pets/{uuid.uuid4()}/timeline", headers=auth_headers).status_code == 404
