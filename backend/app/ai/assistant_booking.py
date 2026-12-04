"""The code half of the assistant's booking branch.

The language model only turns the staff member's sentence into fields (pet name, owner's
last name, date/time, visit type, vet). Everything that decides whether something is booked
is plain code: who the pet is, whether the slot is open, and the booking itself. Ambiguity
(two pets called Rex, an unknown vet, a taken slot) is answered with a question or with the
next open times - the assistant never guesses its way into a booking.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.appointment import AppointmentReason
from app.models.clinic import Room
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.staff import StaffMember
from app.services.booking import book_appointment, validate_start
from app.services.clinic_settings import get_clinic_settings
from app.services.scheduling import SlotUnavailable, bookable_vets, check_available, duration_for, next_open_slots

logger = logging.getLogger(__name__)

_REASON_WORDS: list[tuple[str, AppointmentReason]] = [
    ("vaccin", AppointmentReason.VACCINATION),
    ("booster", AppointmentReason.VACCINATION),
    ("jab", AppointmentReason.VACCINATION),
    ("shot", AppointmentReason.VACCINATION),
    ("surg", AppointmentReason.SURGERY),
    ("spay", AppointmentReason.SURGERY),
    ("neuter", AppointmentReason.SURGERY),
    ("castrat", AppointmentReason.SURGERY),
    ("dental", AppointmentReason.DENTAL),
    ("teeth", AppointmentReason.DENTAL),
    ("follow", AppointmentReason.FOLLOW_UP),
    ("recheck", AppointmentReason.FOLLOW_UP),
    ("re-check", AppointmentReason.FOLLOW_UP),
    ("emergenc", AppointmentReason.EMERGENCY),
    ("urgent", AppointmentReason.EMERGENCY),
    ("x-ray", AppointmentReason.DIAGNOSTIC),
    ("xray", AppointmentReason.DIAGNOSTIC),
    ("scan", AppointmentReason.DIAGNOSTIC),
    ("blood", AppointmentReason.DIAGNOSTIC),
    ("diagnos", AppointmentReason.DIAGNOSTIC),
    ("test", AppointmentReason.DIAGNOSTIC),
    ("check", AppointmentReason.CHECKUP),
    ("exam", AppointmentReason.CHECKUP),
]


@dataclass
class BookingOutcome:
    reply: str
    booking: dict | None = None


def coerce_reason(text: str | None) -> AppointmentReason | None:
    if not text:
        return None
    lowered = text.strip().lower().replace(" ", "_")
    for reason in AppointmentReason:
        if lowered == reason.value:
            return reason
    plain = text.lower()
    for word, reason in _REASON_WORDS:
        if word in plain:
            return reason
    return None


def _fmt(when: datetime) -> str:
    return when.strftime("%a %d %b at %H:%M")


def find_pets(db: Session, pet_name: str, owner_last_name: str | None) -> list[tuple[Pet, Owner]]:
    stmt = (
        select(Pet, Owner)
        .join(Owner, Owner.id == Pet.owner_id)
        .where(func.lower(Pet.name) == pet_name.strip().lower())
        .order_by(Owner.last_name, Pet.name)
    )
    if owner_last_name and owner_last_name.strip():
        stmt = stmt.where(func.lower(Owner.last_name) == owner_last_name.strip().lower())
    return [(pet, owner) for pet, owner in db.execute(stmt).all()]


def _find_vet(db: Session, vet_name: str) -> StaffMember | None | list[StaffMember]:
    wanted = vet_name.strip().lower().removeprefix("dr.").removeprefix("dr ").strip()
    matches = [v for v in bookable_vets(db) if wanted and wanted in v.name.lower()]
    if len(matches) == 1:
        return matches[0]
    return matches or None


def _availability_reply(db: Session, requested: datetime, reason_text: str | None, vet_name: str | None) -> BookingOutcome:
    """"Is Tuesday 2pm free?" - answer from the calendar without booking anything."""
    settings = get_clinic_settings(db)
    reason = coerce_reason(reason_text) or AppointmentReason.CHECKUP
    minutes = duration_for(settings, reason)
    staff_id = None
    if vet_name and vet_name.strip():
        vet = _find_vet(db, vet_name)
        if not isinstance(vet, StaffMember):
            return BookingOutcome(f"I don't know which vet you mean by {vet_name.strip()}.")
        staff_id = vet.id
    try:
        validate_start(db, requested.replace(second=0, microsecond=0), minutes, require_grid=False)
        check_available(db, requested, minutes, staff_id, None)
    except SlotUnavailable as exc:
        reply = f"{_fmt(requested)} isn't available: {exc}."
        alternatives = next_open_slots(db, settings, requested, minutes, staff_id=staff_id, limit=3)
        if alternatives:
            reply += " Next open times: " + ", ".join(_fmt(t) for t in alternatives) + "."
        return BookingOutcome(reply)
    return BookingOutcome(
        f"{_fmt(requested)} is free for a {minutes}-minute {reason.value.replace('_', ' ')}. "
        "Tell me the pet and owner's last name and I'll book it."
    )


def attempt_booking(
    db: Session,
    actor,
    *,
    requested: datetime | None,
    reason_text: str | None,
    pet_name: str | None,
    owner_last_name: str | None,
    vet_name: str | None,
    check_only: bool = False,
) -> BookingOutcome:
    if requested is None:
        return BookingOutcome("What date and time would you like?")
    requested = requested.replace(tzinfo=None)
    if check_only:
        return _availability_reply(db, requested, reason_text, vet_name)
    if not pet_name or not pet_name.strip():
        return BookingOutcome("Which pet is this for? Give me the pet's name and the owner's last name.")

    matches = find_pets(db, pet_name, owner_last_name)
    if not matches:
        suffix = f" with owner surname {owner_last_name}" if owner_last_name else ""
        return BookingOutcome(f"I couldn't find a pet called {pet_name.strip()}{suffix}. Check the spelling, or add them under Owners first.")
    if len(matches) > 1:
        owners = ", ".join(sorted({f"{o.first_name} {o.last_name}" for _, o in matches}))
        return BookingOutcome(f"There's more than one pet called {pet_name.strip()} ({owners}). Which owner's last name?")
    pet, owner = matches[0]

    reason = coerce_reason(reason_text)
    reason_note = ""
    if reason is None:
        reason = AppointmentReason.CHECKUP
        reason_note = " (no visit type given, so I used a checkup)"

    staff_id = None
    if vet_name and vet_name.strip():
        vet = _find_vet(db, vet_name)
        if vet is None:
            names = ", ".join(v.name for v in bookable_vets(db)) or "none set up yet"
            return BookingOutcome(f"I don't know a vet called {vet_name.strip()}. Vets taking appointments: {names}.")
        if isinstance(vet, list):
            return BookingOutcome(f"{vet_name.strip()} matches {', '.join(v.name for v in vet)}. Which one?")
        staff_id = vet.id

    settings = get_clinic_settings(db)
    minutes = duration_for(settings, reason)
    try:
        # A savepoint so a failed attempt leaves nothing half-written in the caller's transaction.
        with db.begin_nested():
            appointment = book_appointment(db, actor, pet, requested, reason, source="assistant", staff_id=staff_id)
    except SlotUnavailable as exc:
        alternatives = next_open_slots(db, settings, requested, minutes, staff_id=staff_id, limit=3)
        reply = f"I couldn't book that: {exc}."
        if alternatives:
            reply += " Next open times: " + ", ".join(_fmt(t) for t in alternatives) + "."
        return BookingOutcome(reply)

    vet = db.get(StaffMember, appointment.staff_id) if appointment.staff_id else None
    room = db.get(Room, appointment.room_id) if appointment.room_id else None
    booking = {
        "appointment_id": appointment.id,
        "pet_name": pet.name,
        "owner_name": f"{owner.first_name} {owner.last_name}",
        "scheduled_at": appointment.scheduled_at,
        "duration_minutes": appointment.duration_minutes,
        "reason": reason.value,
        "vet_name": vet.name if vet else None,
        "room_name": room.name if room else None,
    }
    where = ", ".join(x for x in (f"with {vet.name}" if vet else "", f"in {room.name}" if room else "") if x)
    reply = (
        f"Booked {pet.name} ({owner.first_name} {owner.last_name}) for a {reason.value.replace('_', ' ')} on "
        f"{_fmt(appointment.scheduled_at)} for {appointment.duration_minutes} minutes{(' ' + where) if where else ''}"
        f"{reason_note}."
    )
    return BookingOutcome(reply, booking)
