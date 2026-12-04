"""Calendar logic: visit durations, per-vet / per-room conflicts, open slots, and booking.

All times here are naive clinic-local wall-clock (the form `Appointment.scheduled_at` stores).

Resources
  * Vets: active StaffMember rows with bookable=True. A clinic with none behaves as one
    implicit vet (capacity 1), which is how scheduling worked before calendars existed.
  * Rooms: active Room rows. A clinic with none has no room constraint.

An appointment occupies [scheduled_at, scheduled_at + duration_minutes) on its vet and
room. Cancelled and no-show appointments free their time. An appointment with no vet
still uses up one unit of vet capacity, so unassigned bookings cannot be silently
double-booked past what the clinic can actually handle.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.appointment import Appointment, AppointmentReason, AppointmentStatus
from app.models.clinic import ClinicSettings, Room
from app.models.staff import StaffMember

DEFAULT_VISIT_MINUTES: dict[str, int] = {
    AppointmentReason.CHECKUP.value: 30,
    AppointmentReason.VACCINATION.value: 15,
    AppointmentReason.SURGERY.value: 90,
    AppointmentReason.DENTAL.value: 60,
    AppointmentReason.FOLLOW_UP.value: 15,
    AppointmentReason.EMERGENCY.value: 30,
    AppointmentReason.DIAGNOSTIC.value: 45,
}
FALLBACK_VISIT_MINUTES = 30
MAX_VISIT_MINUTES = 8 * 60

_FREE_STATUSES = (AppointmentStatus.CANCELLED, AppointmentStatus.NO_SHOW)


class SlotUnavailable(Exception):
    """The requested time cannot be booked; `str(exc)` is a message fit to show to staff or a client."""


def effective_durations(settings: ClinicSettings) -> dict[str, int]:
    return {**DEFAULT_VISIT_MINUTES, **{k: int(v) for k, v in (settings.visit_durations or {}).items()}}


def duration_for(settings: ClinicSettings, reason: AppointmentReason | str | None) -> int:
    key = reason.value if isinstance(reason, AppointmentReason) else reason
    return effective_durations(settings).get(key or "", FALLBACK_VISIT_MINUTES)


def end_of(appointment: Appointment) -> datetime:
    return appointment.scheduled_at + timedelta(minutes=appointment.duration_minutes)


def bookable_vets(db: Session) -> list[StaffMember]:
    stmt = select(StaffMember).where(StaffMember.bookable.is_(True), StaffMember.is_active.is_(True)).order_by(StaffMember.name)
    return list(db.execute(stmt).scalars().all())


def active_rooms(db: Session) -> list[Room]:
    return list(db.execute(select(Room).where(Room.active.is_(True)).order_by(Room.name)).scalars().all())


def appointments_in_window(db: Session, start: datetime, end: datetime) -> list[Appointment]:
    """Appointments (excluding cancelled / no-show) overlapping [start, end)."""
    # Fetch a generous window on the early side, then filter by real end time in Python:
    # durations are per-row, and the longest visit is bounded by MAX_VISIT_MINUTES.
    stmt = select(Appointment).where(
        Appointment.scheduled_at < end,
        Appointment.scheduled_at > start - timedelta(minutes=MAX_VISIT_MINUTES),
        Appointment.status.notin_(_FREE_STATUSES),
    )
    return [a for a in db.execute(stmt).scalars() if end_of(a) > start]


@dataclass
class Busy:
    """Who is occupied during a window."""

    vet_ids: set[uuid.UUID]
    room_ids: set[uuid.UUID]
    unassigned: int  # overlapping appointments that hold no particular vet


def busy_during(
    db: Session, start: datetime, end: datetime, exclude_id: uuid.UUID | None = None, window: list[Appointment] | None = None
) -> Busy:
    rows = window if window is not None else appointments_in_window(db, start, end)
    busy = Busy(set(), set(), 0)
    for a in rows:
        if a.id == exclude_id or a.scheduled_at >= end or end_of(a) <= start:
            continue
        if a.staff_id is not None:
            busy.vet_ids.add(a.staff_id)
        else:
            busy.unassigned += 1
        if a.room_id is not None:
            busy.room_ids.add(a.room_id)
    return busy


def free_resources(
    busy: Busy, vets: list[StaffMember], rooms: list[Room], staff_id: uuid.UUID | None, room_id: uuid.UUID | None
) -> tuple[list[uuid.UUID], list[uuid.UUID]] | None:
    """(free vet ids, free room ids) that satisfy the request, or None if it cannot be met.

    With no bookable vets the clinic is a single implicit vet, so the free-vet list is
    empty but a request is still met when nothing else overlaps."""
    if staff_id is not None:
        if staff_id in busy.vet_ids:
            return None
        free_vets = [staff_id]
    elif vets:
        free_vets = [v.id for v in vets if v.id not in busy.vet_ids]
        if len(free_vets) <= busy.unassigned:
            return None
    else:
        if busy.unassigned > 0 or busy.vet_ids:
            return None
        free_vets = []

    if room_id is not None:
        if room_id in busy.room_ids:
            return None
        free_rooms = [room_id]
    elif rooms:
        free_rooms = [r.id for r in rooms if r.id not in busy.room_ids]
        if not free_rooms:
            return None
    else:
        free_rooms = []
    return free_vets, free_rooms


def day_bounds(settings: ClinicSettings, day: date) -> tuple[datetime, datetime]:
    return datetime.combine(day, settings.open_time), datetime.combine(day, settings.close_time)


def slot_starts(settings: ClinicSettings, day: date, minutes: int) -> list[datetime]:
    """Start times on the slot grid whose whole visit fits before closing."""
    opens, closes = day_bounds(settings, day)
    step = timedelta(minutes=settings.slot_minutes)
    starts: list[datetime] = []
    cursor = opens
    while cursor + timedelta(minutes=minutes) <= closes:
        starts.append(cursor)
        cursor += step
    return starts


def closed_reason(settings: ClinicSettings, day: date) -> str | None:
    if day.weekday() not in (settings.open_weekdays or []):
        return "Closed on this weekday"
    for entry in settings.holidays or []:
        if entry.get("date") == day.isoformat():
            return f"Closed: {entry.get('label') or 'Holiday'}"
    return None


def day_availability(
    db: Session,
    settings: ClinicSettings,
    day: date,
    minutes: int,
    staff_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
) -> tuple[str | None, list[tuple[datetime, bool]]]:
    """(closed_reason, [(slot_start, taken)]) for one day and visit length."""
    reason = closed_reason(settings, day)
    if reason is not None:
        return reason, []
    starts = slot_starts(settings, day, minutes)
    if not starts:
        return None, []
    vets, rooms = bookable_vets(db), active_rooms(db)
    window = appointments_in_window(db, starts[0], starts[-1] + timedelta(minutes=minutes))
    result: list[tuple[datetime, bool]] = []
    for start in starts:
        busy = busy_during(db, start, start + timedelta(minutes=minutes), window=window)
        result.append((start, free_resources(busy, vets, rooms, staff_id, room_id) is None))
    return None, result


def next_open_slots(
    db: Session,
    settings: ClinicSettings,
    after: datetime,
    minutes: int,
    staff_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    limit: int = 3,
    days_ahead: int = 14,
) -> list[datetime]:
    """The next open start times strictly after `after`, searching forward day by day."""
    found: list[datetime] = []
    day = after.date()
    for _ in range(days_ahead + 1):
        reason, slots = day_availability(db, settings, day, minutes, staff_id, room_id)
        if reason is None:
            for start, taken in slots:
                if not taken and start > after:
                    found.append(start)
                    if len(found) >= limit:
                        return found
        day += timedelta(days=1)
    return found


def _describe(db: Session, start: datetime, minutes: int, staff_id: uuid.UUID | None, room_id: uuid.UUID | None) -> str:
    who = []
    if staff_id is not None:
        member = db.get(StaffMember, staff_id)
        who.append(member.name if member else "that vet")
    if room_id is not None:
        room = db.get(Room, room_id)
        who.append(room.name if room else "that room")
    scope = " / ".join(who) if who else "the clinic"
    return f"{scope} is not free at {start.strftime('%a %d %b %H:%M')} for {minutes} minutes"


def check_available(
    db: Session,
    start: datetime,
    minutes: int,
    staff_id: uuid.UUID | None,
    room_id: uuid.UUID | None,
    exclude_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    """Resolve the vet and room for this window (auto-picking the least-busy free ones when not
    requested) or raise SlotUnavailable. Returns (staff_id, room_id) to store."""
    end = start + timedelta(minutes=minutes)
    busy = busy_during(db, start, end, exclude_id=exclude_id)
    vets, rooms = bookable_vets(db), active_rooms(db)
    free = free_resources(busy, vets, rooms, staff_id, room_id)
    if free is None:
        raise SlotUnavailable(_describe(db, start, minutes, staff_id, room_id))
    free_vets, free_rooms = free
    chosen_vet = staff_id if staff_id is not None else (_least_loaded_vet(db, start.date(), free_vets) if free_vets else None)
    chosen_room = room_id if room_id is not None else (free_rooms[0] if free_rooms else None)
    return chosen_vet, chosen_room


def _least_loaded_vet(db: Session, day: date, candidates: list[uuid.UUID]) -> uuid.UUID:
    """Spread bookings: the candidate with the fewest appointments that day (ties: first by name)."""
    opens = datetime.combine(day, datetime.min.time())
    rows = db.execute(
        select(Appointment.staff_id).where(
            Appointment.staff_id.in_(candidates),
            Appointment.scheduled_at >= opens,
            Appointment.scheduled_at < opens + timedelta(days=1),
            Appointment.status.notin_(_FREE_STATUSES),
        )
    ).scalars().all()
    return min(candidates, key=lambda vid: (rows.count(vid), candidates.index(vid)))


def lock_calendar(db: Session) -> None:
    """Serialise booking so two requests cannot both take the last free slot."""
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": 7_301_001})


def validate_resources(db: Session, staff_id: uuid.UUID | None, room_id: uuid.UUID | None) -> None:
    if staff_id is not None:
        member = db.get(StaffMember, staff_id)
        if member is None or not member.is_active:
            raise SlotUnavailable("That vet was not found")
        if not member.bookable:
            raise SlotUnavailable(f"{member.name} does not take appointments (turn on 'Takes appointments' on the Staff page)")
    if room_id is not None:
        room = db.get(Room, room_id)
        if room is None or not room.active:
            raise SlotUnavailable("That room was not found")
