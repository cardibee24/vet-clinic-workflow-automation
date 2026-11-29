from app.models.catalog import Medication

CSV_HEADERS = "name,generic_name,form,strength,price,active\n"


def _make_med(client, headers, **overrides):
    body = {"name": "Amoxicillin", "generic_name": "Amoxicillin", "form": "tablet", "strength": "250 mg", "price_cents": 150}
    body.update(overrides)
    response = client.post("/api/medications", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


# ---------------------------------------------------------------- services


def test_services_require_auth(client):
    assert client.get("/api/services").status_code == 401


def test_service_crud(client, auth_headers):
    created = client.post(
        "/api/services", json={"name": "Dental scale", "category": "Dental", "price_cents": 12000}, headers=auth_headers
    )
    assert created.status_code == 201
    service_id = created.json()["id"]

    patched = client.patch(f"/api/services/{service_id}", json={"price_cents": 13000}, headers=auth_headers)
    assert patched.json()["price_cents"] == 13000

    assert [s["name"] for s in client.get("/api/services", headers=auth_headers).json()] == ["Dental scale"]

    client.patch(f"/api/services/{service_id}", json={"active": False}, headers=auth_headers)
    assert client.get("/api/services", headers=auth_headers).json() == []
    assert len(client.get("/api/services?include_inactive=true", headers=auth_headers).json()) == 1

    assert client.delete(f"/api/services/{service_id}", headers=auth_headers).status_code == 204


def test_service_names_are_unique_case_insensitively(client, auth_headers):
    client.post("/api/services", json={"name": "Exam", "price_cents": 5000}, headers=auth_headers)
    dup = client.post("/api/services", json={"name": "exam", "price_cents": 6000}, headers=auth_headers)
    assert dup.status_code == 409


def test_service_rejects_negative_price(client, auth_headers):
    response = client.post("/api/services", json={"name": "Exam", "price_cents": -1}, headers=auth_headers)
    assert response.status_code == 422


def test_service_import_preview_then_commit_and_update(client, auth_headers):
    csv_text = "Service,Fee,Category\nExam,$50.00,General\nVaccination,\"1,250.50\",Preventive\nBad row,abc,\n"
    preview = client.post("/api/services/import", json={"csv": csv_text}, headers=auth_headers).json()
    assert preview["dry_run"] is True
    assert preview["created"] == 2
    assert [e["row"] for e in preview["errors"]] == [4]
    assert client.get("/api/services", headers=auth_headers).json() == []  # preview saved nothing

    done = client.post("/api/services/import", json={"csv": csv_text, "dry_run": False}, headers=auth_headers).json()
    assert done["created"] == 2
    prices = {s["name"]: s["price_cents"] for s in client.get("/api/services", headers=auth_headers).json()}
    assert prices == {"Exam": 5000, "Vaccination": 125050}

    again = client.post(
        "/api/services/import", json={"csv": "name,price\nexam,60\n", "dry_run": False}, headers=auth_headers
    ).json()
    assert (again["created"], again["updated"]) == (0, 1)
    assert {s["name"]: s["price_cents"] for s in client.get("/api/services", headers=auth_headers).json()}["Exam"] == 6000


def test_service_import_needs_required_columns(client, auth_headers):
    response = client.post("/api/services/import", json={"csv": "name\nExam\n"}, headers=auth_headers)
    assert response.status_code == 422
    assert "price" in response.json()["detail"]


# -------------------------------------------------------------- medications


def test_medication_search_matches_brand_and_generic(client, auth_headers):
    _make_med(client, auth_headers, name="Clavamox", generic_name="Amoxicillin-clavulanate", strength="62.5 mg")
    _make_med(client, auth_headers, name="Metacam", generic_name="Meloxicam", strength=None)

    by_brand = client.get("/api/medications?q=clava", headers=auth_headers).json()
    assert [m["name"] for m in by_brand] == ["Clavamox"]
    by_generic = client.get("/api/medications?q=MELOX", headers=auth_headers).json()
    assert [m["name"] for m in by_generic] == ["Metacam"]
    assert client.get("/api/medications?q=zzz", headers=auth_headers).json() == []


def test_medication_search_treats_wildcards_literally(client, auth_headers):
    _make_med(client, auth_headers, name="Plain")
    assert client.get("/api/medications?q=%25", headers=auth_headers).json() == []


def test_inactive_medications_hidden_from_search(client, auth_headers):
    med = _make_med(client, auth_headers)
    client.patch(f"/api/medications/{med['id']}", json={"active": False}, headers=auth_headers)
    assert client.get("/api/medications", headers=auth_headers).json() == []
    assert len(client.get("/api/medications?include_inactive=true", headers=auth_headers).json()) == 1


def test_medication_import_upserts_by_name_strength_form(client, auth_headers):
    first = "name,strength,form,price\nAmoxicillin,250 mg,tablet,1.50\nAmoxicillin,500 mg,tablet,2.25\n"
    done = client.post("/api/medications/import", json={"csv": first, "dry_run": False}, headers=auth_headers).json()
    assert done["created"] == 2

    update = "name,strength,form,price\namoxicillin,250 MG,Tablet,1.75\n"
    result = client.post("/api/medications/import", json={"csv": update, "dry_run": False}, headers=auth_headers).json()
    assert (result["created"], result["updated"]) == (0, 1)
    meds = client.get("/api/medications", headers=auth_headers).json()
    assert {(m["strength"], m["price_cents"]) for m in meds} == {("250 mg", 175), ("500 mg", 225)}


def test_medication_import_without_price_column_keeps_price_null(client, auth_headers):
    client.post("/api/medications/import", json={"csv": "name\nMeloxicam\n", "dry_run": False}, headers=auth_headers)
    med = client.get("/api/medications", headers=auth_headers).json()[0]
    assert med["price_cents"] is None


def test_medication_import_reports_row_errors_and_semicolons(client, auth_headers):
    csv_text = "﻿name;price\nGood;3,50\n;5\nWorse;nope\n"
    result = client.post("/api/medications/import", json={"csv": csv_text}, headers=auth_headers).json()
    assert result["created"] == 1
    assert [e["row"] for e in result["errors"]] == [3, 4]


def test_seed_common_names_adds_names_only_and_is_idempotent(client, auth_headers, db_session):
    first = client.post("/api/medications/seed-common-names", headers=auth_headers).json()["added"]
    assert first > 20
    second = client.post("/api/medications/seed-common-names", headers=auth_headers).json()["added"]
    assert second == 0
    seeded = db_session.query(Medication).all()
    # Names only: never a dose/strength or a price.
    assert all(m.price_cents is None and m.strength is None and m.form is None for m in seeded)


def test_unused_medication_can_be_deleted(client, auth_headers):
    med = _make_med(client, auth_headers)
    assert client.delete(f"/api/medications/{med['id']}", headers=auth_headers).status_code == 204
