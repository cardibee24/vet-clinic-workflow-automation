from datetime import timedelta

import pytest

from app.config import get_settings
from app.core.clock import clinic_now, clinic_today, utc_now
from app.models.appointment import Appointment, AppointmentStatus
from app.models.record import Vaccination
from app.models.reminder import Reminder, ReminderChannel, ReminderStatus
from app.services import reminders as svc
from app.services.messaging import PermanentSendError, to_e164, twilio_signature


class FakeProvider:
    def __init__(self, fail_with=None):
        self.sent = []
        self.fail_with = fail_with

    def send(self, reminder):
        if self.fail_with:
            raise self.fail_with
        self.sent.append(reminder.recipient)
        return f"SM{len(self.sent)}"


@pytest.fixture()
def enabled(client, auth_headers):
    client.patch("/api/settings", json={"reminders_enabled": True, "name": "Happy Paws", "phone": "03-1234"}, headers=auth_headers)


def _all(db_session):
    return db_session.query(Reminder).order_by(Reminder.send_at).all()


def _book(client, headers, pet, when):
    response = client.post("/api/appointments", json={"pet_id": str(pet.id), "scheduled_at": when.isoformat()}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_nothing_is_queued_while_reminders_are_off(client, auth_headers, db_session, pet):
    _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    assert _all(db_session) == []


def test_booking_queues_a_reminder_ahead_of_the_visit(client, auth_headers, db_session, pet, enabled):
    when = (utc_now() + timedelta(days=3)).replace(microsecond=0)
    _book(client, auth_headers, pet, when)
    (reminder,) = _all(db_session)
    assert reminder.status == ReminderStatus.PENDING
    assert reminder.send_at == when - timedelta(hours=24)
    assert reminder.channel == ReminderChannel.SMS and reminder.recipient == "+60123456789"
    assert "Rex" in reminder.body and "Happy Paws" in reminder.body and "03-1234" in reminder.body


def test_reminder_time_is_converted_from_clinic_wall_clock_to_utc(client, auth_headers, db_session, pet, enabled):
    client.patch("/api/settings", json={"timezone": "Asia/Kuala_Lumpur"}, headers=auth_headers)
    # 10:00 on the clinic clock in Kuala Lumpur (UTC+8) = 02:00 UTC; the reminder goes out 24h before.
    when = (clinic_now() + timedelta(days=3)).replace(hour=10, minute=0, second=0, microsecond=0)
    _book(client, auth_headers, pet, when)
    (reminder,) = _all(db_session)
    assert reminder.send_at == when - timedelta(hours=24) - timedelta(hours=8)
    assert f"{when:%H:%M}" in reminder.body  # the message shows the time as the clinic reads it


def test_short_notice_appointments_get_no_reminder(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(minutes=10))
    assert _all(db_session) == []


def test_reminder_sends_immediately_if_the_lead_time_has_passed(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    (reminder,) = _all(db_session)
    assert reminder.send_at <= utc_now()


def test_rescheduling_replaces_the_pending_reminder(client, auth_headers, db_session, pet, enabled):
    appt = _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    new_time = (utc_now() + timedelta(days=5)).replace(microsecond=0)
    client.patch(f"/api/appointments/{appt['id']}", json={"scheduled_at": new_time.isoformat()}, headers=auth_headers)
    reminders = _all(db_session)
    assert sorted(r.status.value for r in reminders) == ["cancelled", "pending"]
    assert next(r for r in reminders if r.status == ReminderStatus.PENDING).send_at == new_time - timedelta(hours=24)


@pytest.mark.parametrize("new_status", ["cancelled", "no_show", "checked_in"])
def test_status_change_cancels_the_pending_reminder(client, auth_headers, db_session, pet, enabled, new_status):
    appt = _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    client.patch(f"/api/appointments/{appt['id']}/status", json={"status": new_status}, headers=auth_headers)
    assert [r.status for r in _all(db_session)] == [ReminderStatus.CANCELLED]


def test_deleting_an_appointment_removes_its_reminders(client, auth_headers, db_session, pet, enabled):
    appt = _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    assert client.delete(f"/api/appointments/{appt['id']}", headers=auth_headers).status_code == 204
    assert _all(db_session) == []


def test_opted_out_owner_gets_nothing(client, auth_headers, db_session, pet, owner, enabled):
    owner.reminders_opt_out = True
    db_session.flush()
    _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    assert _all(db_session) == []


def test_channel_preference_and_fallback(client, auth_headers, db_session, pet, owner, enabled):
    owner.preferred_channel = "email"
    db_session.flush()
    _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    assert (_all(db_session)[0].channel, _all(db_session)[0].recipient) == (ReminderChannel.EMAIL, "jane@example.com")

    owner.email = None  # preferred channel has no contact -> fall back to the phone
    db_session.flush()
    _book(client, auth_headers, pet, utc_now() + timedelta(days=4))
    assert _all(db_session)[-1].channel == ReminderChannel.SMS

    owner.phone = None
    db_session.flush()
    before = len(_all(db_session))
    _book(client, auth_headers, pet, utc_now() + timedelta(days=5))
    assert len(_all(db_session)) == before  # no way to reach them


def test_process_due_sends_and_tracks(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    provider = FakeProvider()
    counts = svc.process_due(db_session, provider)
    assert counts["sent"] == 1 and provider.sent == ["+60123456789"]
    (reminder,) = _all(db_session)
    assert (reminder.status, reminder.attempts, reminder.provider_message_id) == (ReminderStatus.SENT, 1, "SM1")
    assert reminder.sent_at is not None

    assert svc.process_due(db_session, provider)["sent"] == 0  # never sent twice
    assert provider.sent == ["+60123456789"]


def test_future_reminders_are_not_sent_early(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    provider = FakeProvider()
    assert svc.process_due(db_session, provider)["sent"] == 0 and provider.sent == []


def test_transient_failures_retry_then_fail(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    provider = FakeProvider(fail_with=ConnectionError("network down"))
    for attempt in range(1, svc.MAX_ATTEMPTS + 1):
        svc.process_due(db_session, provider)
        (reminder,) = _all(db_session)
        assert reminder.attempts == attempt and "network down" in reminder.last_error
        if attempt < svc.MAX_ATTEMPTS:
            assert reminder.status == ReminderStatus.PENDING and reminder.send_at > utc_now()
            reminder.send_at = utc_now() - timedelta(seconds=1)  # skip the backoff wait
            db_session.flush()
    assert reminder.status == ReminderStatus.FAILED


def test_permanent_failures_do_not_retry(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    svc.process_due(db_session, FakeProvider(fail_with=PermanentSendError("bad number")))
    (reminder,) = _all(db_session)
    assert (reminder.status, reminder.attempts, reminder.last_error) == (ReminderStatus.FAILED, 1, "bad number")


def test_due_reminder_is_dropped_if_appointment_no_longer_scheduled(client, auth_headers, db_session, pet, enabled):
    appt = _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    db_session.get(Appointment, appt["id"]).status = AppointmentStatus.COMPLETED  # changed behind the hooks' back
    db_session.flush()
    provider = FakeProvider()
    assert svc.process_due(db_session, provider)["cancelled"] == 1 and provider.sent == []


def test_retry_and_cancel_endpoints(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(days=3))
    reminder = _all(db_session)[0]
    cancelled = client.post(f"/api/reminders/{reminder.id}/cancel", headers=auth_headers)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert client.post(f"/api/reminders/{reminder.id}/cancel", headers=auth_headers).status_code == 409

    retried = client.post(f"/api/reminders/{reminder.id}/retry", headers=auth_headers)
    assert retried.json()["status"] == "pending" and retried.json()["attempts"] == 0
    assert client.post(f"/api/reminders/{reminder.id}/retry", headers=auth_headers).status_code == 409


def test_list_stats_and_run_endpoints(client, auth_headers, db_session, pet, enabled):
    _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    listing = client.get("/api/reminders", headers=auth_headers).json()
    assert listing[0]["owner_name"] == "Jane Doe" and listing[0]["status"] == "pending"
    assert client.get("/api/reminders?status=failed", headers=auth_headers).json() == []
    assert client.get("/api/reminders/stats", headers=auth_headers).json()["pending"] == 1

    run = client.post("/api/reminders/run", headers=auth_headers).json()
    assert run["sent"] == 1 and run["provider"] == "log"  # the default provider never sends anything real
    assert client.get("/api/reminders/stats", headers=auth_headers).json()["sent"] == 1


def test_sweep_queues_reminders_enabled_after_booking(client, auth_headers, db_session, pet, appointment):
    appointment.scheduled_at = (utc_now() + timedelta(hours=30)).replace(microsecond=0)
    db_session.flush()
    assert svc.sweep_upcoming(db_session) == 0  # reminders still off
    client.patch("/api/settings", json={"reminders_enabled": True}, headers=auth_headers)
    assert svc.sweep_upcoming(db_session) == 1
    assert svc.sweep_upcoming(db_session) == 0  # already queued: no duplicates


# --------------------------------------------------------------- vaccinations


def test_vaccination_reminder_scheduled_before_due_date(client, auth_headers, db_session, pet, enabled):
    due = clinic_today() + timedelta(days=30)
    client.post(
        f"/api/pets/{pet.id}/vaccinations",
        json={"vaccine": "Rabies", "administered_on": str(clinic_today() - timedelta(days=335)), "next_due_on": str(due)},
        headers=auth_headers,
    )
    (reminder,) = _all(db_session)
    assert reminder.kind.value == "vaccination" and "Rabies" in reminder.body
    assert reminder.send_at > utc_now() + timedelta(days=20)  # ~a week before the due date, not now


def test_vaccination_reminder_follows_edits_and_booster_supersedes(client, auth_headers, db_session, pet, enabled):
    today = clinic_today()
    first = client.post(
        f"/api/pets/{pet.id}/vaccinations",
        json={"vaccine": "Rabies", "administered_on": str(today - timedelta(days=300)), "next_due_on": str(today + timedelta(days=40))},
        headers=auth_headers,
    ).json()
    client.patch(f"/api/pets/{pet.id}/vaccinations/{first['id']}", json={"next_due_on": str(today + timedelta(days=50))}, headers=auth_headers)
    assert sorted(r.status.value for r in _all(db_session)) == ["cancelled", "pending"]

    # A booster is given: the old dose no longer needs a reminder.
    client.post(
        f"/api/pets/{pet.id}/vaccinations",
        json={"vaccine": "Rabies", "administered_on": str(today), "next_due_on": str(today + timedelta(days=365))},
        headers=auth_headers,
    )
    vac = db_session.get(Vaccination, first["id"])
    assert svc.schedule_vaccination_reminder(db_session, vac) is None


def test_deleting_a_vaccination_removes_its_reminders(client, auth_headers, db_session, pet, enabled):
    vac = client.post(
        f"/api/pets/{pet.id}/vaccinations",
        json={"vaccine": "Rabies", "administered_on": str(clinic_today()), "next_due_on": str(clinic_today() + timedelta(days=60))},
        headers=auth_headers,
    ).json()
    assert client.delete(f"/api/pets/{pet.id}/vaccinations/{vac['id']}", headers=auth_headers).status_code == 204
    assert _all(db_session) == []


# ------------------------------------------------------------ providers/webhook


def test_to_e164(monkeypatch):
    assert to_e164("+60 12-345 6789") == "+60123456789"
    assert to_e164("0060123456789") == "+60123456789"
    with pytest.raises(PermanentSendError):
        to_e164("012-345 6789")  # no country code configured
    monkeypatch.setattr(get_settings(), "DEFAULT_COUNTRY_CALLING_CODE", "60")
    assert to_e164("012-345 6789") == "+60123456789"
    assert to_e164("60123456789") == "+60123456789"


def _webhook(client, params, token="secret", signature=None, base="https://clinic.example"):
    url = f"{base}/api/reminders/webhooks/twilio"
    sig = signature if signature is not None else twilio_signature(token, url, params)
    return client.post("/api/reminders/webhooks/twilio", data=params, headers={"X-Twilio-Signature": sig})


def test_webhook_updates_delivery_status(client, auth_headers, db_session, pet, enabled, monkeypatch):
    monkeypatch.setattr(get_settings(), "TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setattr(get_settings(), "PUBLIC_BASE_URL", "https://clinic.example")
    _book(client, auth_headers, pet, utc_now() + timedelta(hours=5))
    svc.process_due(db_session, FakeProvider())

    assert _webhook(client, {"MessageSid": "SM1", "MessageStatus": "delivered"}).status_code == 204
    (reminder,) = _all(db_session)
    assert reminder.status == ReminderStatus.DELIVERED and reminder.delivered_at is not None

    assert _webhook(client, {"MessageSid": "SM1", "MessageStatus": "undelivered", "ErrorMessage": "Handset off"}).status_code == 204
    assert _all(db_session)[0].status == ReminderStatus.FAILED
    assert _all(db_session)[0].last_error == "Handset off"


def test_webhook_rejects_bad_signatures_and_unconfigured(client, monkeypatch):
    params = {"MessageSid": "SM1", "MessageStatus": "delivered"}
    assert _webhook(client, params).status_code == 503  # nothing configured

    monkeypatch.setattr(get_settings(), "TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setattr(get_settings(), "PUBLIC_BASE_URL", "https://clinic.example")
    assert _webhook(client, params, signature="forged").status_code == 403
    assert _webhook(client, params, token="wrong").status_code == 403
    assert _webhook(client, params, base="https://evil.example").status_code == 403
    assert _webhook(client, {"MessageSid": "unknown", "MessageStatus": "delivered"}).status_code == 204


def test_reminder_endpoints_require_auth(client):
    assert client.get("/api/reminders").status_code == 401
    assert client.post("/api/reminders/run").status_code == 401

