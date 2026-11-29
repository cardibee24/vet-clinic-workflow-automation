import pytest

from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.record import Vaccination

CLIENTS_CSV = """First Name,Last Name,Email,Mobile,Pet,Species,Breed,DOB,Allergies
Ann,Lee,ann@example.com,012-111 2222,Milo,cat,Siamese,2019-05-01,Fish
Ann,Lee,ANN@example.com,,Bella,dog,Poodle,03/04/2018,
Bob,Tan,,013-333 4444,Rocky,dog,,,
Bob,Tan,,013-333 4444,,,,,
Cy,Ng,,,Ghost,,,,
"""


def _post(client, headers, path, csv_text, dry_run=False):
    response = client.post(f"/api/import/{path}", json={"csv": csv_text, "dry_run": dry_run}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_import_requires_auth(client):
    assert client.post("/api/import/clients-pets", json={"csv": "x"}).status_code == 401


def test_clients_pets_preview_saves_nothing(client, auth_headers, db_session):
    result = _post(client, auth_headers, "clients-pets", CLIENTS_CSV, dry_run=True)
    assert result["dry_run"] is True and result["created"] > 0
    assert db_session.query(Owner).filter(Owner.last_name.in_(["Lee", "Tan"])).count() == 0


def test_clients_pets_import_merges_owners_and_reports_bad_rows(client, auth_headers, db_session):
    result = _post(client, auth_headers, "clients-pets", CLIENTS_CSV)
    assert [e["row"] for e in result["errors"]] == [6]  # Ghost has no species
    assert "2 new owner(s), 3 new pet(s)" in result["notes"][0]

    ann = db_session.query(Owner).filter(Owner.last_name == "Lee").one()  # one owner despite two rows
    pets = {p.name: p for p in db_session.query(Pet).filter(Pet.owner_id == ann.id)}
    assert set(pets) == {"Milo", "Bella"}
    assert str(pets["Bella"].date_of_birth) == "2018-04-03"  # 03/04/2018 read day-first
    assert pets["Milo"].allergies == "Fish"


def test_clients_pets_import_is_idempotent(client, auth_headers, db_session):
    _post(client, auth_headers, "clients-pets", CLIENTS_CSV)
    again = _post(client, auth_headers, "clients-pets", CLIENTS_CSV)
    assert again["created"] == 0 and again["skipped"] == 3
    assert db_session.query(Owner).filter(Owner.last_name.in_(["Lee", "Tan"])).count() == 2


def test_existing_owner_is_matched_by_phone_format(client, auth_headers, db_session):
    existing = Owner(first_name="Bobby", last_name="Tan", phone="+60 13-333 4444")
    db_session.add(existing)
    db_session.flush()
    _post(client, auth_headers, "clients-pets", "owner_first_name,owner_last_name,phone,pet_name,species\nBob,Tan,60133334444,Rocky,dog\n")
    assert db_session.query(Owner).filter(Owner.last_name == "Tan").count() == 1
    assert db_session.query(Pet).filter(Pet.owner_id == existing.id).count() == 1


def test_missing_required_columns(client, auth_headers):
    response = client.post("/api/import/clients-pets", json={"csv": "name,phone\nA,1\n"}, headers=auth_headers)
    assert response.status_code == 422 and "owner_first_name" in response.json()["detail"]
    assert client.post("/api/import/history", json={"csv": ""}, headers=auth_headers).status_code == 422


HISTORY_CSV = """Pet,Owner Email,Date,Type,Reason,Notes,Weight,Vaccine,Next Due,Batch
Milo,ann@example.com,2024-01-10,visit,checkup,Healthy,4.2,,,
Milo,ann@example.com,2024-02-01,vaccination,,,,Rabies,2025-02-01,B12
Milo,ann@example.com,2024-02-02,weight,,,4.4,,,
Milo,ann@example.com,not-a-date,visit,,,,,,
Nobody,,2024-01-01,visit,,x,,,,
Milo,ann@example.com,2024-03-01,vaccination,,,,,,
"""


def test_history_import(client, auth_headers, db_session):
    _post(client, auth_headers, "clients-pets", CLIENTS_CSV)
    preview = _post(client, auth_headers, "history", HISTORY_CSV, dry_run=True)
    assert db_session.query(Vaccination).count() == 0
    assert preview["created"] == 3

    result = _post(client, auth_headers, "history", HISTORY_CSV)
    assert result["created"] == 3
    assert [e["row"] for e in result["errors"]] == [5, 6, 7]

    milo = db_session.query(Pet).filter(Pet.name == "Milo").one()
    visit = db_session.query(Appointment).filter(Appointment.pet_id == milo.id).one()
    assert (visit.status, visit.reason, visit.visit_notes, visit.weight_kg) == (
        AppointmentStatus.COMPLETED, AppointmentReason.CHECKUP, "Healthy", 4.2,
    )
    vac = db_session.query(Vaccination).filter(Vaccination.pet_id == milo.id).one()
    assert (vac.vaccine, str(vac.next_due_on), vac.batch_number) == ("Rabies", "2025-02-01", "B12")

    timeline = client.get(f"/api/pets/{milo.id}/timeline", headers=auth_headers).json()
    assert {e["type"] for e in timeline} == {"visit", "vaccination", "weight"}


def test_history_import_is_idempotent(client, auth_headers, db_session):
    _post(client, auth_headers, "clients-pets", CLIENTS_CSV)
    _post(client, auth_headers, "history", HISTORY_CSV)
    again = _post(client, auth_headers, "history", HISTORY_CSV)
    assert again["created"] == 0 and again["skipped"] == 3
    assert db_session.query(Vaccination).count() == 1


def test_history_ambiguous_pet_name_needs_owner_hint(client, auth_headers, db_session):
    for last in ("A", "B"):
        owner = Owner(first_name="X", last_name=last, email=f"{last}@example.com")
        db_session.add(owner)
        db_session.flush()
        db_session.add(Pet(owner_id=owner.id, name="Max", species="dog"))
    db_session.flush()
    csv_text = "pet_name,date,notes\nMax,2024-01-01,hello\n"
    result = _post(client, auth_headers, "history", csv_text)
    assert result["created"] == 0 and "Several pets" in result["errors"][0]["message"]
    fixed = _post(client, auth_headers, "history", "pet_name,owner_email,date,notes\nMax,A@example.com,2024-01-01,hello\n")
    assert fixed["created"] == 1


# ------------------------------------------------------------ knowledge base


@pytest.fixture()
def fake_index(monkeypatch):
    calls = []

    def fake(db, name, content):
        calls.append((name, content))
        db.query(KnowledgeChunk).filter(KnowledgeChunk.document == name).delete()
        db.add(KnowledgeChunk(document=name, chunk_index=0, content=content[:50], embedding=[0.0] * 384))
        db.flush()
        return 1

    monkeypatch.setattr("app.api.knowledge.index_document", fake)
    return calls


def test_knowledge_admin_requires_auth(client):
    assert client.get("/api/knowledge/documents").status_code == 401
    assert client.put("/api/knowledge/documents/x", json={"title": "x", "content": "y"}).status_code == 401


def test_first_visit_seeds_starter_documents(client, auth_headers, db_session):
    db_session.query(KnowledgeDocument).delete()
    docs = client.get("/api/knowledge/documents", headers=auth_headers).json()
    names = {d["name"] for d in docs}
    assert {"cancellation_policy", "triage_protocol"} <= names
    assert next(d for d in docs if d["name"] == "triage_protocol")["protected"] is True


def test_create_edit_and_reindex_on_save(client, auth_headers, fake_index):
    created = client.put(
        "/api/knowledge/documents/boarding-policy",
        json={"title": "Boarding policy", "content": "# Boarding\nDogs must be vaccinated."},
        headers=auth_headers,
    )
    assert created.status_code == 200 and created.json()["chunk_count"] == 1 and created.json()["index_warning"] is None
    assert fake_index == [("boarding-policy", "# Boarding\nDogs must be vaccinated.")]

    client.put(
        "/api/knowledge/documents/boarding-policy",
        json={"title": "Boarding policy", "content": "Updated text"},
        headers=auth_headers,
    )
    assert fake_index[-1] == ("boarding-policy", "Updated text")  # re-indexed on every save
    assert client.get("/api/knowledge/documents/boarding-policy", headers=auth_headers).json()["content"] == "Updated text"


def test_save_keeps_text_when_indexing_fails(client, auth_headers, monkeypatch):
    def boom(db, name, content):
        raise RuntimeError("embedding model unavailable")

    monkeypatch.setattr("app.api.knowledge.index_document", boom)
    response = client.put(
        "/api/knowledge/documents/policy-x", json={"title": "X", "content": "some text"}, headers=auth_headers
    )
    assert response.status_code == 200 and "Re-index" in response.json()["index_warning"]
    assert client.get("/api/knowledge/documents/policy-x", headers=auth_headers).json()["content"] == "some text"


@pytest.mark.parametrize("name", ["Has Spaces", "UPPER", "../etc", "-leading", "x" * 65])
def test_document_names_are_validated(client, auth_headers, fake_index, name):
    response = client.put(f"/api/knowledge/documents/{name}", json={"title": "t", "content": "c"}, headers=auth_headers)
    assert response.status_code in (404, 422)


def test_empty_content_rejected(client, auth_headers, fake_index):
    response = client.put("/api/knowledge/documents/blank", json={"title": "Blank", "content": "   "}, headers=auth_headers)
    assert response.status_code == 422


def test_delete_document_and_its_chunks(client, auth_headers, fake_index, db_session):
    client.put("/api/knowledge/documents/temp-doc", json={"title": "T", "content": "abc"}, headers=auth_headers)
    assert client.delete("/api/knowledge/documents/temp-doc", headers=auth_headers).status_code == 204
    assert client.get("/api/knowledge/documents/temp-doc", headers=auth_headers).status_code == 404
    assert db_session.query(KnowledgeChunk).filter(KnowledgeChunk.document == "temp-doc").count() == 0


def test_triage_document_cannot_be_deleted(client, auth_headers, fake_index):
    client.put("/api/knowledge/documents/triage_protocol", json={"title": "Triage", "content": "rules"}, headers=auth_headers)
    assert client.delete("/api/knowledge/documents/triage_protocol", headers=auth_headers).status_code == 409


def test_reindex_all(client, auth_headers, monkeypatch, db_session):
    db_session.add(KnowledgeDocument(name="a-doc", title="A", content="text"))
    db_session.flush()
    monkeypatch.setattr("app.api.knowledge.reindex_all", lambda db: 7)
    assert client.post("/api/knowledge/reindex", headers=auth_headers).json() == {"chunks": 7}
