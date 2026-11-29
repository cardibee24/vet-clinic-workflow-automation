"""Reminder scheduling and delivery.

The `reminders` table is the job queue (no separate broker): scheduling inserts
`pending` rows, and `process_due` - run by the worker loop (app.worker) or the
"Send due now" button - claims due rows with FOR UPDATE SKIP LOCKED so two
workers can never send the same message twice. Each row records what happened
(attempts, last error, provider message id, sent/delivered times).
"""

import logging
import uuid
from datetime import datetime, time, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.clock import clinic_now, clinic_today, local_naive_to_utc, utc_now
from app.models.appointment import Appointment, AppointmentStatus
from app.models.clinic import ClinicSettings
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.record import Vaccination
from app.models.reminder import Reminder, ReminderChannel, ReminderKind, ReminderStatus
from app.services.clinic_settings import get_clinic_settings
from app.services.messaging import MessageProvider, PermanentSendError, get_provider

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_BACKOFF_MINUTES = 5
# Don't text about an appointment that starts in less than this - it's too late to be useful.
MIN_LEAD_MINUTES = 30
VACCINATION_SEND_HOUR = 9  # clinic-local


# ------------------------------------------------------------------ helpers


def pick_channel(owner: Owner, clinic: ClinicSettings) -> tuple[ReminderChannel, str] | None:
    """The owner's preferred channel (else the clinic default) with the contact it needs;
    falls back to whichever contact the owner does have. None if they have neither."""
    preferred = owner.preferred_channel or clinic.default_reminder_channel
    order = [preferred] + [c for c in ("sms", "whatsapp", "email") if c != preferred]
    for name in order:
        contact = owner.email if name == "email" else owner.phone
        if contact and contact.strip():
            return ReminderChannel(name), contact.strip()
    return None


def _cancel_pending(db: Session, **where) -> None:
    stmt = (
        update(Reminder)
        .where(Reminder.status == ReminderStatus.PENDING, *[getattr(Reminder, k) == v for k, v in where.items()])
        .values(status=ReminderStatus.CANCELLED, last_error="Superseded or no longer needed")
    )
    db.execute(stmt)


def _owner_and_pet(db: Session, pet_id: uuid.UUID) -> tuple[Owner, Pet] | None:
    pet = db.get(Pet, pet_id)
    owner = db.get(Owner, pet.owner_id) if pet else None
    return (owner, pet) if owner and pet else None


# --------------------------------------------------------------- scheduling


def schedule_appointment_reminder(db: Session, appointment: Appointment) -> Reminder | None:
    """(Re)schedule the reminder for an appointment; cancels any pending one first.

    Called whenever an appointment is created, moved or changes status, and by the
    sweep. Returns the new reminder, or None when none is wanted (reminders off,
    owner opted out, no contact, not an upcoming 'scheduled' appointment...)."""
    _cancel_pending(db, appointment_id=appointment.id, kind=ReminderKind.APPOINTMENT)
    clinic = get_clinic_settings(db)
    # scheduled_at is clinic-local wall-clock time; delivery times (send_at) are UTC.
    if not clinic.reminders_enabled or appointment.status != AppointmentStatus.SCHEDULED:
        return None
    if appointment.scheduled_at - clinic_now() < timedelta(minutes=MIN_LEAD_MINUTES):
        return None
    pair = _owner_and_pet(db, appointment.pet_id)
    if pair is None or pair[0].reminders_opt_out:
        return None
    owner, pet = pair
    target = pick_channel(owner, clinic)
    if target is None:
        return None
    channel, recipient = target

    when = appointment.scheduled_at.strftime("%a %d %b, %H:%M")
    body = f"Hi {owner.first_name}, a reminder that {pet.name} has an appointment at {clinic.name} on {when}."
    if clinic.phone:
        body += f" Need to change it? Call {clinic.phone}."
    reminder = Reminder(
        kind=ReminderKind.APPOINTMENT,
        channel=channel,
        owner_id=owner.id,
        appointment_id=appointment.id,
        recipient=recipient,
        subject=f"Appointment reminder for {pet.name}",
        body=body,
        send_at=max(
            utc_now(),
            local_naive_to_utc(appointment.scheduled_at - timedelta(hours=clinic.appointment_reminder_hours)),
        ),
    )
    db.add(reminder)
    db.flush()
    return reminder


def cancel_appointment_reminders(db: Session, appointment_id: uuid.UUID, delete_rows: bool = False) -> None:
    _cancel_pending(db, appointment_id=appointment_id, kind=ReminderKind.APPOINTMENT)
    if delete_rows:
        _detach(db, Reminder.appointment_id == appointment_id)


def _is_current_dose(db: Session, vac: Vaccination) -> bool:
    newer = db.execute(
        select(Vaccination.id).where(
            Vaccination.pet_id == vac.pet_id,
            Vaccination.vaccine == vac.vaccine,
            Vaccination.administered_on > vac.administered_on,
        ).limit(1)
    ).first()
    return newer is None


def schedule_vaccination_reminder(db: Session, vac: Vaccination) -> Reminder | None:
    """Queue a 'booster due' reminder `vaccination_reminder_days` before next_due_on."""
    _cancel_pending(db, vaccination_id=vac.id)
    clinic = get_clinic_settings(db)
    if not clinic.reminders_enabled or vac.next_due_on is None or not _is_current_dose(db, vac):
        return None
    today = clinic_today()
    if vac.next_due_on < today:
        return None  # already overdue: it shows on the recall list instead of a stale text
    pair = _owner_and_pet(db, vac.pet_id)
    if pair is None or pair[0].reminders_opt_out:
        return None
    owner, pet = pair
    target = pick_channel(owner, clinic)
    if target is None:
        return None
    channel, recipient = target

    local_send = datetime.combine(
        vac.next_due_on - timedelta(days=clinic.vaccination_reminder_days), time(VACCINATION_SEND_HOUR)
    )
    send_at = max(utc_now(), local_naive_to_utc(local_send))
    body = (
        f"Hi {owner.first_name}, {pet.name}'s {vac.vaccine} vaccination is due on "
        f"{vac.next_due_on.strftime('%d %b %Y')}. Please book a visit with {clinic.name}"
    )
    body += f" on {clinic.phone}." if clinic.phone else "."
    reminder = Reminder(
        kind=ReminderKind.VACCINATION,
        channel=channel,
        owner_id=owner.id,
        vaccination_id=vac.id,
        recipient=recipient,
        subject=f"{pet.name}'s {vac.vaccine} vaccination is due",
        body=body,
        send_at=send_at,
    )
    db.add(reminder)
    db.flush()
    return reminder


def cancel_vaccination_reminders(db: Session, vaccination_id: uuid.UUID, delete_rows: bool = False) -> None:
    _cancel_pending(db, vaccination_id=vaccination_id)
    if delete_rows:
        _detach(db, Reminder.vaccination_id == vaccination_id)


def _detach(db: Session, condition) -> None:
    """Reminders already sent are history; when their appointment/vaccination is deleted,
    drop the rows that would dangle (the FK would otherwise block the delete)."""
    from sqlalchemy import delete

    db.execute(delete(Reminder).where(condition))


def sweep_upcoming(db: Session) -> int:
    """Safety net for the hooks: queue reminders for upcoming appointments and due
    vaccinations that have none yet (e.g. reminders were switched on after they were
    booked). Returns how many were created."""
    clinic = get_clinic_settings(db)
    if not clinic.reminders_enabled:
        return 0
    created = 0
    now = clinic_now()
    horizon = now + timedelta(hours=clinic.appointment_reminder_hours + 24)

    has_reminder = select(Reminder.appointment_id).where(
        Reminder.appointment_id.is_not(None), Reminder.status != ReminderStatus.CANCELLED
    )
    appointments = db.execute(
        select(Appointment).where(
            Appointment.status == AppointmentStatus.SCHEDULED,
            Appointment.scheduled_at > now,
            Appointment.scheduled_at <= horizon,
            Appointment.id.not_in(has_reminder),
        )
    ).scalars().all()
    for appointment in appointments:
        if schedule_appointment_reminder(db, appointment):
            created += 1

    today = clinic_today()
    has_vac_reminder = select(Reminder.vaccination_id).where(
        Reminder.vaccination_id.is_not(None), Reminder.status != ReminderStatus.CANCELLED
    )
    vaccinations = db.execute(
        select(Vaccination).where(
            Vaccination.next_due_on.is_not(None),
            Vaccination.next_due_on >= today,
            Vaccination.next_due_on <= today + timedelta(days=clinic.vaccination_reminder_days + 1),
            Vaccination.id.not_in(has_vac_reminder),
        )
    ).scalars().all()
    for vac in vaccinations:
        if schedule_vaccination_reminder(db, vac):
            created += 1
    return created


# ----------------------------------------------------------------- delivery


def _still_wanted(db: Session, reminder: Reminder) -> str | None:
    """Reason to drop a due reminder instead of sending it, or None to send."""
    owner = db.get(Owner, reminder.owner_id)
    if owner is None or owner.reminders_opt_out:
        return "Owner opted out of reminders"
    if reminder.appointment_id is not None:
        appointment = db.get(Appointment, reminder.appointment_id)
        if appointment is None or appointment.status != AppointmentStatus.SCHEDULED:
            return "Appointment is no longer scheduled"
    return None


def process_due(db: Session, provider: MessageProvider | None = None, limit: int = 50) -> dict[str, int]:
    """Send every due pending reminder. Safe to run from several workers at once."""
    provider = provider or get_provider()
    now = utc_now()
    due = db.execute(
        select(Reminder)
        .where(Reminder.status == ReminderStatus.PENDING, Reminder.send_at <= now)
        .order_by(Reminder.send_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars().all()

    counts = {"sent": 0, "failed": 0, "retry": 0, "cancelled": 0}
    for reminder in due:
        skip_reason = _still_wanted(db, reminder)
        if skip_reason:
            reminder.status = ReminderStatus.CANCELLED
            reminder.last_error = skip_reason
            counts["cancelled"] += 1
            continue
        reminder.attempts += 1
        try:
            reminder.provider_message_id = provider.send(reminder)
        except PermanentSendError as exc:
            reminder.status = ReminderStatus.FAILED
            reminder.last_error = str(exc)[:500]
            counts["failed"] += 1
        except Exception as exc:  # network blips, provider 5xx...: retry with backoff
            logger.warning("Reminder %s attempt %d failed: %s", reminder.id, reminder.attempts, exc)
            reminder.last_error = str(exc)[:500]
            if reminder.attempts >= MAX_ATTEMPTS:
                reminder.status = ReminderStatus.FAILED
                counts["failed"] += 1
            else:
                reminder.send_at = now + timedelta(minutes=RETRY_BACKOFF_MINUTES * reminder.attempts)
                counts["retry"] += 1
        else:
            reminder.status = ReminderStatus.SENT
            reminder.sent_at = now
            reminder.last_error = None
            counts["sent"] += 1
    db.flush()
    return counts


def apply_delivery_status(db: Session, provider_message_id: str, provider_status: str, error: str | None = None) -> bool:
    """Record a provider's delivery receipt. Returns False if we don't know the message."""
    reminder = db.execute(
        select(Reminder).where(Reminder.provider_message_id == provider_message_id)
    ).scalar_one_or_none()
    if reminder is None:
        return False
    if provider_status == "delivered" or provider_status == "read":
        reminder.status = ReminderStatus.DELIVERED
        reminder.delivered_at = utc_now()
    elif provider_status in {"failed", "undelivered"}:
        reminder.status = ReminderStatus.FAILED
        reminder.last_error = error or f"Provider reported: {provider_status}"
    db.flush()
    return True
