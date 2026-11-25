"""Staff roster ("Working as"), pre-check, password change, login limiting,
audit log, and the public-endpoint second factor. Needs the test database.

There is a single staff role (vet = everyone at the clinic), so there are no
permission tests: every logged-in device may do everything."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.clock import utc_now
from app.models.appointment import Appointment
from app.models.audit import AuditLog
from app.models.owner import Owner
from app.models.pet import Pet
from tests.conftest import login_headers, make_staff, working_as_headers


@pytest.fixture()
def desk(client, user):
    return login_headers(client, user)


@pytest.fixture()
def tan(db_session):
    return make_staff(db_session, "Tan")


@pytest.fixture()
def desk_as_tan(client, desk, tan):
    return working_as_headers(client, desk, tan)


@pytest.fixture()
def pet(db_session):
    owner = Owner(first_name="Jane", last_name="Doe", phone="555-7000")
    db_session.add(owner)
    db_session.flush()
    obj = Pet(owner_id=owner.id, name="Rex", species="dog")
    db_session.add(obj)
    db_session.flush()
    return obj


@pytest.fixture(autouse=True)
def _no_ai_drafting(monkeypatch):
    monkeypatch.setattr("app.api.appointments.auto_draft_line_items", lambda *a, **k: None)


def _appointment(client, headers, pet):
    r = client.post(
        "/api/appointments",
        json={"pet_id": str(pet.id), "scheduled_at": "2026-08-01T09:00:00"},
        headers=headers,
    )
    assert r.status_code == 201
    return r.json()["id"]


def _invoice_with_item(client, headers, owner_id, price=1000):
    inv = client.post("/api/invoices", json={"owner_id": str(owner_id)}, headers=headers).json()["id"]
    item = client.post(
        f"/api/invoices/{inv}/line-items",
        json={"description": "Exam", "quantity": 1, "unit_price_cents": price},
        headers=headers,
    ).json()["id"]
    return inv, item


# ---- pre-check and notes ----

def test_precheck_and_visit_notes_are_independent(client, desk, pet):
    appt = _appointment(client, desk, pet)
    pre = client.patch(
        f"/api/appointments/{appt}/precheck",
        json={"temperature_c": 38.6, "weight_kg": 12.4, "precheck_notes": "Owner says limping since Monday"},
        headers=desk,
    )
    assert pre.status_code == 200
    assert pre.json()["temperature_c"] == 38.6
    client.patch(f"/api/appointments/{appt}/notes", json={"prescription": "Amoxicillin 250mg"}, headers=desk)
    # Saving only visit notes must not clear the prescription.
    notes = client.patch(f"/api/appointments/{appt}/notes", json={"visit_notes": "Mild sprain"}, headers=desk)
    assert notes.json()["prescription"] == "Amoxicillin 250mg"
    assert notes.json()["temperature_c"] == 38.6


def test_precheck_rejects_impossible_values(client, desk, pet):
    appt = _appointment(client, desk, pet)
    assert client.patch(f"/api/appointments/{appt}/precheck", json={"temperature_c": 380}, headers=desk).status_code == 422
    assert client.patch(f"/api/appointments/{appt}/precheck", json={"weight_kg": -2}, headers=desk).status_code == 422


# ---- staff roster / working as ----

def test_roster_lists_names_and_working_as_swaps_identity(client, desk, tan):
    created = client.post("/api/staff", json={"name": "Aina"}, headers=desk)
    assert created.status_code == 201
    assert {s["name"] for s in client.get("/api/staff", headers=desk).json()} == {"Tan", "Aina"}
    r = client.post("/api/auth/working-as", json={"staff_id": str(tan.id)}, headers=desk)
    assert r.status_code == 200
    assert r.json()["name"] == "Tan"


def test_working_as_needs_a_logged_in_device_and_active_staff(client, desk, tan):
    assert client.post("/api/auth/working-as", json={"staff_id": str(tan.id)}).status_code == 401
    client.patch(f"/api/staff/{tan.id}", json={"is_active": False}, headers=desk)
    assert client.post("/api/auth/working-as", json={"staff_id": str(tan.id)}, headers=desk).status_code == 404


def test_deactivated_staff_token_stops_working(client, desk, desk_as_tan, tan):
    assert client.get("/api/appointments", headers=desk_as_tan).status_code == 200
    client.patch(f"/api/staff/{tan.id}", json={"is_active": False}, headers=desk)
    assert client.get("/api/appointments", headers=desk_as_tan).status_code == 401


def test_staff_name_is_required(client, desk):
    assert client.post("/api/staff", json={"name": "   "}, headers=desk).status_code == 422


# ---- passwords ----

def test_change_password_invalidates_old_tokens(client, user, db_session):
    old = login_headers(client, user)
    r = client.post(
        "/api/auth/change-password",
        json={"current_password": "hunter2", "new_password": "a-much-longer-pw"},
        headers=old,
    )
    assert r.status_code == 204
    # Tokens carry whole-second timestamps; push the change time forward so the
    # old token is unambiguously older without sleeping in a test.
    user.password_changed_at = utc_now() + timedelta(seconds=5)
    db_session.flush()
    assert client.get("/api/auth/me", headers=old).status_code == 401
    ok = client.post("/api/auth/login", json={"email": user.email, "password": "a-much-longer-pw"})
    assert ok.status_code == 200


def test_change_password_requires_current_password(client, desk):
    r = client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong", "new_password": "a-much-longer-pw"},
        headers=desk,
    )
    assert r.status_code == 400


# ---- login rate limit ----

def test_login_is_rate_limited(client, user):
    codes = [
        client.post("/api/auth/login", json={"email": user.email, "password": "nope"}).status_code
        for _ in range(12)
    ]
    assert codes[:10] == [401] * 10
    assert 429 in codes[10:]
    right = client.post("/api/auth/login", json={"email": user.email, "password": "hunter2"})
    assert right.status_code == 429


# ---- audit log names the person ----

def test_audit_log_records_who_acted_and_what_changed(client, desk, desk_as_tan, db_session, pet):
    appt = _appointment(client, desk, pet)
    client.patch(f"/api/appointments/{appt}/precheck", json={"temperature_c": 39.1}, headers=desk)
    client.patch(f"/api/appointments/{appt}/notes", json={"prescription": "Drops"}, headers=desk_as_tan)
    inv, item = _invoice_with_item(client, desk_as_tan, pet.owner_id)
    client.patch(f"/api/invoices/{inv}/line-items/{item}", json={"unit_price_cents": 5000}, headers=desk_as_tan)
    client.patch(f"/api/invoices/{inv}/status", json={"status": "void"}, headers=desk_as_tan)

    rows = db_session.execute(select(AuditLog)).scalars().all()
    by_action = {(r.entity_type, r.action): r for r in rows}

    precheck = by_action[("appointment", "update_precheck")]
    assert precheck.actor_name == "Front Desk"  # nobody picked a name: the device login's name
    assert precheck.changes["temperature_c"] == {"from": None, "to": 39.1}

    notes = by_action[("appointment", "update_notes")]
    assert notes.actor_name == "Tan"
    assert notes.changes["prescription"] == {"from": None, "to": "Drops"}

    price = by_action[("invoice", "update_line_item")]
    assert price.actor_name == "Tan"
    assert price.changes["unit_price_cents"] == {"from": 1000, "to": 5000}
    assert by_action[("invoice", "status_change")].changes["status"] == {"from": "draft", "to": "void"}


def test_audit_log_endpoint_filters(client, desk, desk_as_tan, pet):
    appt = _appointment(client, desk_as_tan, pet)
    client.patch(f"/api/appointments/{appt}/notes", json={"visit_notes": "a"}, headers=desk_as_tan)
    r = client.get("/api/audit-logs", params={"entity_type": "appointment", "entity_id": appt}, headers=desk)
    assert r.status_code == 200
    assert {row["action"] for row in r.json()} == {"create", "update_notes"}
    assert {row["actor_name"] for row in r.json()} == {"Tan"}
    assert client.get("/api/audit-logs", params={"actor_name": "Nobody"}, headers=desk).json() == []


def test_audit_log_requires_login(client):
    assert client.get("/api/audit-logs").status_code == 401


# ---- public endpoints: second factor + rate limit ----

def test_lookup_requires_matching_last_name(client, pet):
    ok = client.get("/api/owners/lookup", params={"phone": "555-7000", "last_name": "DOE"})
    assert len(ok.json()) == 1
    assert client.get("/api/owners/lookup", params={"phone": "555-7000", "last_name": "Smith"}).json() == []
    assert client.get("/api/owners/lookup", params={"phone": "555-7000"}).status_code == 422


def test_self_check_in_requires_matching_last_name(client, pet):
    bad = client.post("/api/appointments/self-check-in", json={"pet_id": str(pet.id), "last_name": "Smith"})
    assert bad.status_code == 404
    missing = client.post("/api/appointments/self-check-in", json={"pet_id": str(pet.id)})
    assert missing.status_code == 422
    ok = client.post("/api/appointments/self-check-in", json={"pet_id": str(pet.id), "last_name": " doe "})
    assert ok.status_code == 201


def test_public_endpoints_are_rate_limited(client, pet):
    codes = [
        client.get("/api/owners/lookup", params={"phone": "000", "last_name": "x"}).status_code for _ in range(25)
    ]
    assert codes[:20] == [200] * 20
    assert 429 in codes[20:]


# ---- ticket numbers ----

def test_tickets_are_unique_per_day(client, pet, db_session):
    for _ in range(3):
        assert client.post(
            "/api/appointments/self-check-in", json={"pet_id": str(pet.id), "last_name": "Doe"}
        ).status_code == 201
    rows = db_session.execute(select(Appointment.ticket_day, Appointment.ticket_number)).all()
    assert sorted(n for _, n in rows) == [1, 2, 3]
    assert len({d for d, _ in rows}) == 1


def test_ticket_unique_index_rejects_duplicates(db_session, pet):
    from sqlalchemy.exc import IntegrityError

    from app.core.clock import clinic_today

    day = clinic_today()
    for _ in range(2):
        db_session.add(Appointment(pet_id=pet.id, scheduled_at=utc_now(), ticket_day=day, ticket_number=7))
    with pytest.raises(IntegrityError):
        db_session.flush()
