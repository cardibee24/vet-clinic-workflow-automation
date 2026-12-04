"""Symptoms typed at the self check-in kiosk: triage, Tier 1 front-desk alerts, queue priority."""

from datetime import datetime

import pytest

from app.models.appointment import Appointment, AppointmentStatus
from app.services.triage_intake import Assessment, assess_symptoms


@pytest.fixture(autouse=True)
def _no_real_ai(monkeypatch):
    """Tests must never reach Groq: the AI step is replaced unless a test installs its own."""

    def fail(db, symptoms):
        raise RuntimeError("AI unavailable in tests")

    monkeypatch.setattr("app.ai.triage_graph.run_triage", fail)


def _check_in(client, pet, **extra):
    return client.post("/api/appointments/self-check-in", json={"pet_id": str(pet.id), "last_name": "Doe", **extra})


def test_red_flag_symptoms_raise_a_tier_1_alert(client, auth_headers, db_session, pet):
    r = _check_in(client, pet, symptoms="He is having a seizure and drooling")
    assert r.status_code == 201
    body = r.json()
    assert body["urgent"] is True
    assert set(body) == {"id", "pet_id", "status", "reason", "checked_in_at", "ticket_number", "urgent"}  # nothing clinical leaks

    alerts = client.get("/api/appointments/alerts", headers=auth_headers).json()
    mine = [a for a in alerts if a["appointment_id"] == body["id"]]
    assert len(mine) == 1
    alert = mine[0]
    assert alert["pet_name"] == "Rex" and alert["owner_name"] == "Jane Doe" and alert["owner_phone"] == "+60123456789"
    assert alert["red_flags"] == ["Seizure / convulsions"] and alert["triage_tier"] == 1

    stored = db_session.get(Appointment, body["id"])
    assert stored.triage_source == "rules" and stored.reason.value == "emergency" and stored.source == "walk_in"


def test_alerts_need_login(client):
    assert client.get("/api/appointments/alerts").status_code == 401


def test_non_urgent_checkin_raises_no_alert(client, auth_headers, pet):
    r = _check_in(client, pet, symptoms="Mild itching for a week", reason="checkup")
    assert r.status_code == 201  # AI is down in this test - check-in must still succeed
    assert r.json()["urgent"] is False
    assert r.json()["id"] not in [a["appointment_id"] for a in client.get("/api/appointments/alerts", headers=auth_headers).json()]


def test_ai_tier_2_is_stored_but_does_not_alert(client, auth_headers, db_session, pet, monkeypatch):
    monkeypatch.setattr(
        "app.ai.triage_graph.run_triage",
        lambda db, s: {"tier": 2, "reasoning": "Vomiting x2", "needs_more_info": False, "follow_up_question": None, "red_flags": [], "source": "ai"},
    )
    r = _check_in(client, pet, symptoms="vomited twice since this morning but still drinking")
    stored = db_session.get(Appointment, r.json()["id"])
    assert (stored.triage_tier, stored.triage_source) == (2, "ai")
    assert r.json()["urgent"] is False


def test_ai_tier_1_also_alerts(client, auth_headers, db_session, pet, monkeypatch):
    monkeypatch.setattr(
        "app.ai.triage_graph.run_triage",
        lambda db, s: {"tier": 1, "reasoning": "Matches Tier 1", "needs_more_info": False, "follow_up_question": None, "red_flags": [], "source": "ai"},
    )
    assert _check_in(client, pet, symptoms="gums look very pale and he is cold").json()["urgent"] is True


def test_vague_or_unavailable_ai_leaves_visit_untriaged_for_staff(db_session, monkeypatch):
    monkeypatch.setattr(
        "app.ai.triage_graph.run_triage",
        lambda db, s: {"tier": None, "needs_more_info": True, "follow_up_question": "More?", "reasoning": None},
    )
    result = assess_symptoms(db_session, "hmm not sure what is wrong exactly")
    assert result.tier is None and "staff" in result.reasoning
    assert assess_symptoms(db_session, "   ") == Assessment()


def test_symptoms_are_length_limited(client, pet):
    assert _check_in(client, pet, symptoms="x" * 1001).status_code == 422


def test_tier_1_jumps_the_queue_and_client_is_told_to_see_the_desk(client, auth_headers, db_session, pet):
    first = _check_in(client, pet, reason="checkup").json()
    urgent = _check_in(client, pet, symptoms="collapsed and not responding").json()
    queue = client.get("/api/appointments/queue", headers=auth_headers).json()["entries"]
    ids = [e["appointment_id"] for e in queue]
    assert ids.index(urgent["id"]) < ids.index(first["id"])
    entry = next(e for e in queue if e["appointment_id"] == urgent["id"])
    assert entry["triage_tier"] == 1 and entry["red_flags"] == ["Collapse / unresponsive"] and entry["symptoms"]

    public = client.get(f"/api/appointments/{urgent['id']}/queue").json()
    assert public["urgent"] is True and public["position"] == 1
    assert client.get(f"/api/appointments/{first['id']}/queue").json()["urgent"] is False


def test_acknowledging_clears_the_alert_and_can_retriage(client, auth_headers, db_session, pet):
    urgent = _check_in(client, pet, symptoms="ate rat poison an hour ago").json()
    ack = client.post(f"/api/appointments/{urgent['id']}/acknowledge-alert", json={}, headers=auth_headers)
    assert ack.status_code == 200 and ack.json()["triage_acknowledged_at"] is not None
    assert urgent["id"] not in [a["appointment_id"] for a in client.get("/api/appointments/alerts", headers=auth_headers).json()]
    assert ack.json()["triage_tier"] == 1  # still first in the queue until staff say otherwise

    second = _check_in(client, pet, symptoms="seizure")  # new alert
    down = client.post(
        f"/api/appointments/{second.json()['id']}/acknowledge-alert", json={"confirmed_tier": 2}, headers=auth_headers
    ).json()
    assert down["triage_tier"] == 2 and down["triage_source"] == "staff"


def test_acknowledge_requires_a_triage_result(client, auth_headers, pet):
    plain = _check_in(client, pet).json()
    assert client.post(f"/api/appointments/{plain['id']}/acknowledge-alert", json={}, headers=auth_headers).status_code == 409


def test_started_visits_leave_the_alert_list(client, auth_headers, db_session, pet):
    urgent = _check_in(client, pet, symptoms="hit by a car").json()
    client.patch(f"/api/appointments/{urgent['id']}/status", json={"status": "in_progress"}, headers=auth_headers)
    assert urgent["id"] not in [a["appointment_id"] for a in client.get("/api/appointments/alerts", headers=auth_headers).json()]


def test_status_changes_stamp_start_and_finish_times(client, auth_headers, db_session, pet):
    appt = _check_in(client, pet).json()
    started = client.patch(f"/api/appointments/{appt['id']}/status", json={"status": "in_progress"}, headers=auth_headers).json()
    assert started["started_at"] is not None and started["completed_at"] is None
    done = client.patch(f"/api/appointments/{appt['id']}/status", json={"status": "completed"}, headers=auth_headers).json()
    assert done["completed_at"] is not None
    assert datetime.fromisoformat(done["completed_at"]) >= datetime.fromisoformat(done["started_at"])
    assert db_session.get(Appointment, appt["id"]).status == AppointmentStatus.COMPLETED
