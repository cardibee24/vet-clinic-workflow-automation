"""Calendars (per vet / per room), visit durations, public online booking and assistant booking."""

from datetime import date, datetime, time, timedelta

import pytest

from app.ai.assistant_booking import attempt_booking, coerce_reason
from app.core.clock import clinic_today
from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.clinic import Room
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.staff import StaffMember
from app.services.clinic_settings import get_clinic_settings
from app.services.scheduling import (
    SlotUnavailable,
    check_available,
    day_availability,
    duration_for,
    next_open_slots,
)


def _future_weekday(weekday: int = 2, weeks: int = 2) -> date:
    """A date `weeks` weeks out that falls on `weekday` (0=Mon)."""
    day = clinic_today() + timedelta(weeks=weeks)
    return day + timedelta(days=(weekday - day.weekday()) % 7)


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm))


@pytest.fixture()
def clinic(db_session):
    """Known opening hours regardless of what the dev DB's settings row says."""
    row = get_clinic_settings(db_session)
    row.open_time, row.close_time, row.slot_minutes = time(9, 0), time(17, 0), 30
    row.open_weekdays, row.holidays, row.visit_durations = [0, 1, 2, 3, 4, 5, 6], [], {}
    row.online_booking_enabled = True
    row.booking_min_notice_hours, row.booking_horizon_days = 2, 90
    db_session.flush()
    return row


@pytest.fixture()
def vets(db_session):
    made = []
    for name in ("Dr Adams", "Dr Baker"):
        member = StaffMember(name=name, bookable=True)
        db_session.add(member)
        made.append(member)
    db_session.flush()
    return made


@pytest.fixture()
def rooms(db_session):
    made = [Room(name="Room 1"), Room(name="Room 2")]
    db_session.add_all(made)
    db_session.flush()
    return made


def _appt(db_session, pet, start, minutes=30, staff=None, room=None, status=AppointmentStatus.SCHEDULED):
    obj = Appointment(
        pet_id=pet.id, scheduled_at=start, duration_minutes=minutes,
        staff_id=staff.id if staff else None, room_id=room.id if room else None, status=status,
    )
    db_session.add(obj)
    db_session.flush()
    return obj


# ---------------------------------------------------------------- durations


def test_visit_durations_default_and_override(db_session, clinic):
    assert duration_for(clinic, AppointmentReason.VACCINATION) == 15
    assert duration_for(clinic, AppointmentReason.SURGERY) == 90
    assert duration_for(clinic, None) == 30
    clinic.visit_durations = {"surgery": 120}
    assert duration_for(clinic, "surgery") == 120


def test_settings_api_edits_durations_and_rejects_bad_ones(client, auth_headers, clinic):
    ok = client.patch("/api/settings", json={"visit_durations": {"dental": 75}}, headers=auth_headers)
    assert ok.status_code == 200 and ok.json()["visit_durations"]["dental"] == 75
    assert ok.json()["visit_durations"]["surgery"] == 90  # defaults still reported
    assert client.patch("/api/settings", json={"visit_durations": {"nonsense": 30}}, headers=auth_headers).status_code == 422
    assert client.patch("/api/settings", json={"visit_durations": {"dental": 2}}, headers=auth_headers).status_code == 422


# ---------------------------------------------------------------- conflicts per vet / room


def test_long_visit_blocks_every_overlapped_slot_for_its_vet_only(db_session, clinic, vets, pet):
    day = _future_weekday()
    adams, baker = vets
    _appt(db_session, pet, at(day, 10), minutes=90, staff=adams)  # 10:00-11:30

    _, adams_slots = day_availability(db_session, clinic, day, 30, staff_id=adams.id)
    taken = {s.strftime("%H:%M") for s, t in adams_slots if t}
    assert taken == {"10:00", "10:30", "11:00"}

    _, baker_slots = day_availability(db_session, clinic, day, 30, staff_id=baker.id)
    assert not any(t for _, t in baker_slots)

    _, any_slots = day_availability(db_session, clinic, day, 30)  # Baker is still free
    assert not any(t for _, t in any_slots)


def test_any_vet_slot_closes_only_when_every_vet_is_busy(db_session, clinic, vets, pet):
    day = _future_weekday()
    for vet in vets:
        _appt(db_session, pet, at(day, 14), staff=vet)
    _, slots = day_availability(db_session, clinic, day, 30)
    assert dict(slots)[at(day, 14)] is True
    assert dict(slots)[at(day, 14, 30)] is False


def test_visit_must_fit_before_closing(db_session, clinic):
    day = _future_weekday()
    _, slots = day_availability(db_session, clinic, day, 90)
    assert slots[-1][0] == at(day, 15, 30)  # a 90-minute visit cannot start after 15:30


def test_room_conflict_and_auto_assignment(db_session, clinic, vets, rooms, pet):
    day = _future_weekday()
    adams, baker = vets
    _appt(db_session, pet, at(day, 11), staff=adams, room=rooms[0])

    staff_id, room_id = check_available(db_session, at(day, 11), 30, baker.id, None)
    assert staff_id == baker.id and room_id == rooms[1].id  # Room 1 is taken, Room 2 chosen

    with pytest.raises(SlotUnavailable):
        check_available(db_session, at(day, 11), 30, baker.id, rooms[0].id)
    with pytest.raises(SlotUnavailable):
        check_available(db_session, at(day, 11, 15), 30, adams.id, None)  # overlaps Adams' 11:00 visit


def test_cancelled_and_no_show_free_the_slot(db_session, clinic, vets, pet):
    day = _future_weekday()
    adams = vets[0]
    _appt(db_session, pet, at(day, 10), staff=adams, status=AppointmentStatus.CANCELLED)
    _appt(db_session, pet, at(day, 10), staff=adams, status=AppointmentStatus.NO_SHOW)
    assert check_available(db_session, at(day, 10), 30, adams.id, None)[0] == adams.id


def test_unassigned_appointment_still_consumes_a_vet(db_session, clinic, vets, pet):
    day = _future_weekday()
    _appt(db_session, pet, at(day, 9))  # nobody named
    _appt(db_session, pet, at(day, 9), staff=vets[0])
    with pytest.raises(SlotUnavailable):
        check_available(db_session, at(day, 9), 30, None, None)  # one unassigned + Adams = both vets used


def test_no_vets_configured_behaves_as_one_implicit_vet(db_session, clinic, pet):
    day = _future_weekday()
    _appt(db_session, pet, at(day, 9))
    with pytest.raises(SlotUnavailable):
        check_available(db_session, at(day, 9), 30, None, None)
    assert check_available(db_session, at(day, 9, 30), 30, None, None) == (None, None)


def test_next_open_slots_skips_busy_times(db_session, clinic, pet):
    day = _future_weekday()
    _appt(db_session, pet, at(day, 9, 30), minutes=60)  # 9:30-10:30
    found = next_open_slots(db_session, clinic, at(day, 9), 30, limit=2)
    assert found == [at(day, 10, 30), at(day, 11)]


def test_closed_days_have_no_slots(db_session, clinic):
    day = _future_weekday()
    clinic.holidays = [{"date": day.isoformat(), "label": "Founders Day"}]
    reason, slots = day_availability(db_session, clinic, day, 30)
    assert "Founders Day" in reason and slots == []


# ---------------------------------------------------------------- staff API


def test_staff_create_checks_named_vet_and_stores_duration(client, auth_headers, db_session, clinic, vets, pet):
    day = _future_weekday()
    body = {
        "pet_id": str(pet.id), "scheduled_at": at(day, 10).isoformat(),
        "reason": "surgery", "staff_id": str(vets[0].id),
    }
    first = client.post("/api/appointments", json=body, headers=auth_headers)
    assert first.status_code == 201
    assert first.json()["duration_minutes"] == 90 and first.json()["staff_id"] == str(vets[0].id)

    clash = client.post("/api/appointments", json={**body, "scheduled_at": at(day, 11).isoformat()}, headers=auth_headers)
    assert clash.status_code == 409 and "Dr Adams" in clash.json()["detail"]

    other_vet = client.post(
        "/api/appointments", json={**body, "staff_id": str(vets[1].id), "scheduled_at": at(day, 11).isoformat()},
        headers=auth_headers,
    )
    assert other_vet.status_code == 201


def test_staff_can_move_an_appointment_but_not_onto_a_conflict(client, auth_headers, db_session, clinic, vets, pet):
    day = _future_weekday()
    a = _appt(db_session, pet, at(day, 10), staff=vets[0])
    _appt(db_session, pet, at(day, 11), staff=vets[0])

    moved = client.patch(f"/api/appointments/{a.id}", json={"scheduled_at": at(day, 14).isoformat()}, headers=auth_headers)
    assert moved.status_code == 200
    onto = client.patch(f"/api/appointments/{a.id}", json={"scheduled_at": at(day, 11).isoformat()}, headers=auth_headers)
    assert onto.status_code == 409
    longer = client.patch(f"/api/appointments/{a.id}", json={"scheduled_at": at(day, 10, 30).isoformat(), "duration_minutes": 60}, headers=auth_headers)
    assert longer.status_code == 409  # 10:30-11:30 runs into the 11:00 visit


def test_non_bookable_staff_cannot_be_assigned(client, auth_headers, db_session, clinic, pet):
    assistant = StaffMember(name="Assistant", bookable=False)
    db_session.add(assistant)
    db_session.flush()
    r = client.post(
        "/api/appointments",
        json={"pet_id": str(pet.id), "scheduled_at": at(_future_weekday(), 10).isoformat(), "staff_id": str(assistant.id)},
        headers=auth_headers,
    )
    assert r.status_code == 409


def test_availability_endpoint_uses_visit_type_length_and_vet(client, auth_headers, db_session, clinic, vets, pet):
    day = _future_weekday()
    _appt(db_session, pet, at(day, 10), staff=vets[0])
    r = client.get(
        "/api/settings/availability",
        params={"day": day.isoformat(), "reason": "surgery", "staff_id": str(vets[0].id)},
        headers=auth_headers,
    ).json()
    assert r["duration_minutes"] == 90
    taken = {s["start"][11:16] for s in r["slots"] if s["taken"]}
    assert {"09:00", "09:30", "10:00"} <= taken  # a 90-min surgery from 9:00-9:30 would run into 10:00


def test_calendar_endpoint_groups_by_vet_and_room(client, auth_headers, db_session, clinic, vets, rooms, pet):
    day = _future_weekday()
    a = _appt(db_session, pet, at(day, 10), minutes=45, staff=vets[0], room=rooms[1])
    _appt(db_session, pet, at(day, 12), staff=vets[1], status=AppointmentStatus.CANCELLED)
    body = client.get("/api/calendar", params={"start": day.isoformat(), "days": 1}, headers=auth_headers).json()
    assert [v["name"] for v in body["vets"]] == ["Dr Adams", "Dr Baker"]
    assert [r["name"] for r in body["rooms"]] == ["Room 1", "Room 2"]
    entries = [e for e in body["entries"] if e["id"] == str(a.id)]
    assert entries and entries[0]["end"][11:16] == "10:45" and entries[0]["room_id"] == str(rooms[1].id)
    assert all(e["status"] != "cancelled" for e in body["entries"])


def test_rooms_api(client, auth_headers, db_session):
    made = client.post("/api/rooms", json={"name": "Surgery"}, headers=auth_headers)
    assert made.status_code == 201
    assert client.post("/api/rooms", json={"name": "surgery"}, headers=auth_headers).status_code == 409
    off = client.patch(f"/api/rooms/{made.json()['id']}", json={"active": False}, headers=auth_headers)
    assert off.json()["active"] is False


# ---------------------------------------------------------------- public booking


def _booking_payload(pet, start, reason="checkup", **extra):
    return {"pet_id": str(pet.id), "last_name": "Doe", "reason": reason, "scheduled_at": start.isoformat(), **extra}


def test_online_booking_is_off_by_default_and_hidden(client, db_session, clinic, pet):
    clinic.online_booking_enabled = False
    db_session.flush()
    assert client.get("/api/booking/config").json()["enabled"] is False
    day = _future_weekday()
    assert client.get("/api/booking/availability", params={"day": day.isoformat(), "reason": "checkup"}).status_code == 404
    assert client.post("/api/booking", json=_booking_payload(pet, at(day, 10))).status_code == 404


def test_online_booking_end_to_end(client, auth_headers, db_session, clinic, vets, rooms, pet):
    day = _future_weekday()
    config = client.get("/api/booking/config").json()
    assert config["enabled"] and "emergency" not in [r["reason"] for r in config["reasons"]]
    assert {v["name"] for v in config["vets"]} == {"Dr Adams", "Dr Baker"}

    times = client.get("/api/booking/availability", params={"day": day.isoformat(), "reason": "checkup"}).json()["times"]
    assert "10:00" in times

    made = client.post("/api/booking", json=_booking_payload(pet, at(day, 10), staff_id=str(vets[0].id)))
    assert made.status_code == 201
    confirmation = made.json()
    assert confirmation["vet_name"] == "Dr Adams" and confirmation["duration_minutes"] == 30

    stored = db_session.get(Appointment, confirmation["appointment_id"])
    assert stored.source == "online" and stored.room_id is not None and stored.status == AppointmentStatus.SCHEDULED

    # Dr Adams is now busy at 10:00 but Dr Baker is not.
    adams_times = client.get(
        "/api/booking/availability", params={"day": day.isoformat(), "reason": "checkup", "staff_id": str(vets[0].id)}
    ).json()["times"]
    assert "10:00" not in adams_times
    assert "10:00" in client.get("/api/booking/availability", params={"day": day.isoformat(), "reason": "checkup"}).json()["times"]

    again = client.post("/api/booking", json=_booking_payload(pet, at(day, 10), staff_id=str(vets[0].id)))
    assert again.status_code == 409


def test_online_booking_verifies_owner_and_blocks_emergencies(client, db_session, clinic, pet):
    day = _future_weekday()
    wrong = {**_booking_payload(pet, at(day, 10)), "last_name": "Smith"}
    assert client.post("/api/booking", json=wrong).status_code == 404
    assert client.post("/api/booking", json=_booking_payload(pet, at(day, 10), reason="emergency")).status_code == 422


def test_online_booking_rules_grid_notice_horizon_and_limit(client, db_session, clinic, pet):
    day = _future_weekday()
    assert client.post("/api/booking", json=_booking_payload(pet, at(day, 10, 15))).status_code == 409  # off the slot grid

    soon = (datetime.now() + timedelta(minutes=30)).replace(second=0, microsecond=0)
    assert client.post("/api/booking", json=_booking_payload(pet, soon)).status_code == 409  # inside notice window

    far = at(clinic_today() + timedelta(days=clinic.booking_horizon_days + 30), 10)
    assert client.post("/api/booking", json=_booking_payload(pet, far)).status_code == 409

    for hour in (9, 10):
        assert client.post("/api/booking", json=_booking_payload(pet, at(day, hour))).status_code == 201
    third = client.post("/api/booking", json=_booking_payload(pet, at(day, 11)))
    assert third.status_code == 409 and "upcoming" in third.json()["detail"]


def test_online_booking_is_rate_limited(client, db_session, clinic):
    codes = [client.get("/api/booking/config").status_code for _ in range(25)]
    assert 429 in codes


# ---------------------------------------------------------------- assistant booking


def _book(db_session, **kw):
    defaults = dict(requested=None, reason_text=None, pet_name=None, owner_last_name=None, vet_name=None)
    return attempt_booking(db_session, None, **{**defaults, **kw})


def test_assistant_books_a_resolved_pet_into_a_free_slot(db_session, clinic, vets, rooms, pet):
    day = _future_weekday()
    outcome = _book(
        db_session, requested=at(day, 14), reason_text="vaccination booster", pet_name="rex",
        owner_last_name="doe", vet_name="Baker",
    )
    assert outcome.booking is not None and "Booked Rex" in outcome.reply
    stored = db_session.get(Appointment, outcome.booking["appointment_id"])
    assert stored.source == "assistant" and stored.reason == AppointmentReason.VACCINATION
    assert stored.duration_minutes == 15 and stored.staff_id == vets[1].id and stored.room_id is not None


def test_assistant_asks_instead_of_guessing(db_session, clinic, vets, pet):
    day = _future_weekday()
    assert "date and time" in _book(db_session, pet_name="Rex").reply
    assert "Which pet" in _book(db_session, requested=at(day, 10)).reply
    assert "couldn't find" in _book(db_session, requested=at(day, 10), pet_name="Nobody").reply

    twin_owner = Owner(first_name="Sam", last_name="Smith")
    db_session.add(twin_owner)
    db_session.flush()
    db_session.add(Pet(owner_id=twin_owner.id, name="Rex", species="dog"))
    db_session.flush()
    ambiguous = _book(db_session, requested=at(day, 10), pet_name="Rex")
    assert ambiguous.booking is None and "more than one" in ambiguous.reply
    assert _book(db_session, requested=at(day, 10), pet_name="Rex", owner_last_name="Smith").booking is not None

    assert "don't know a vet" in _book(db_session, requested=at(day, 11), pet_name="Rex", owner_last_name="Doe", vet_name="Zed").reply


def test_assistant_suggests_open_times_when_the_slot_is_taken(db_session, clinic, pet):
    day = _future_weekday()
    _appt(db_session, pet, at(day, 10))
    outcome = _book(db_session, requested=at(day, 10), pet_name="Rex", owner_last_name="Doe")
    assert outcome.booking is None and "couldn't book" in outcome.reply and "Next open times" in outcome.reply
    # and the failed attempt left nothing behind
    assert db_session.query(Appointment).filter(Appointment.source == "assistant").count() == 0


def test_assistant_refuses_past_and_after_hours(db_session, clinic, pet):
    yesterday = at(clinic_today() - timedelta(days=1), 10)
    assert "passed" in _book(db_session, requested=yesterday, pet_name="Rex", owner_last_name="Doe").reply
    late = at(_future_weekday(), 16, 45)
    assert "outside opening hours" in _book(db_session, requested=late, pet_name="Rex", owner_last_name="Doe").reply


def test_assistant_can_just_check_availability(db_session, clinic, pet):
    day = _future_weekday()
    free = _book(db_session, requested=at(day, 10), check_only=True)
    assert "is free" in free.reply and free.booking is None
    assert db_session.query(Appointment).filter(Appointment.source == "assistant").count() == 0


def test_reason_coercion():
    assert coerce_reason("annual check-up") == AppointmentReason.CHECKUP
    assert coerce_reason("dental") == AppointmentReason.DENTAL
    assert coerce_reason("spay") == AppointmentReason.SURGERY
    assert coerce_reason("something odd") is None


def test_assistant_endpoint_returns_booking_card(client, auth_headers, db_session, clinic, pet, monkeypatch):
    day = _future_weekday()

    def fake_run_assistant(db, message, actor=None):
        outcome = attempt_booking(
            db, actor, requested=at(day, 15), reason_text="checkup", pet_name="Rex", owner_last_name="Doe", vet_name=None
        )
        return {"intent": "booking", "reply": outcome.reply, "booking": outcome.booking}

    monkeypatch.setattr("app.api.assistant.run_assistant", fake_run_assistant)
    r = client.post("/api/assistant", json={"message": "book Rex Doe next week"}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["booking"]["pet_name"] == "Rex" and r.json()["booking"]["duration_minutes"] == 30
