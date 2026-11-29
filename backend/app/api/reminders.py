"""Reminder queue: list/track delivery, retry/cancel, run the queue, provider webhook."""

import hmac
import logging
import uuid
from datetime import datetime
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.clock import utc_now
from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.owner import Owner
from app.models.reminder import Reminder, ReminderChannel, ReminderKind, ReminderStatus
from app.services.audit import record_audit
from app.services.messaging import twilio_signature
from app.services.reminders import apply_delivery_status, process_due, sweep_upcoming

logger = logging.getLogger(__name__)
router = APIRouter()


class ReminderOut(BaseModel):
    id: uuid.UUID
    kind: ReminderKind
    channel: ReminderChannel
    status: ReminderStatus
    owner_id: uuid.UUID
    owner_name: str
    appointment_id: uuid.UUID | None
    vaccination_id: uuid.UUID | None
    recipient: str
    subject: str | None
    body: str
    send_at: datetime
    attempts: int
    last_error: str | None
    sent_at: datetime | None
    delivered_at: datetime | None

    model_config = {"from_attributes": True}


class RunResult(BaseModel):
    queued: int
    sent: int
    failed: int
    retry: int
    cancelled: int
    provider: str


def _out_rows(db: Session, reminders: list[Reminder]) -> list[dict]:
    owners = {
        o.id: f"{o.first_name} {o.last_name}"
        for o in db.execute(select(Owner).where(Owner.id.in_({r.owner_id for r in reminders}))).scalars()
    }
    return [
        {**{c: getattr(r, c) for c in (
            "id", "kind", "channel", "status", "owner_id", "appointment_id", "vaccination_id", "recipient",
            "subject", "body", "send_at", "attempts", "last_error", "sent_at", "delivered_at",
        )}, "owner_name": owners.get(r.owner_id, "Unknown")}
        for r in reminders
    ]


@router.get("", response_model=list[ReminderOut])
def list_reminders(
    status_filter: ReminderStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[dict]:
    stmt = select(Reminder).order_by(Reminder.send_at.desc()).limit(limit)
    if status_filter is not None:
        stmt = stmt.where(Reminder.status == status_filter)
    return _out_rows(db, list(db.execute(stmt).scalars().all()))


@router.get("/stats")
def reminder_stats(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> dict[str, int]:
    rows = db.execute(select(Reminder.status, func.count()).group_by(Reminder.status)).all()
    counts = {s.value: 0 for s in ReminderStatus}
    counts.update({s.value: n for s, n in rows})
    return counts


@router.post("/run", response_model=RunResult)
def run_queue(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> RunResult:
    """Queue anything missing, then send everything due now (what the worker does every minute)."""
    queued = sweep_upcoming(db)
    counts = process_due(db)
    record_audit(db, current_user, "run_queue", "reminder", None, {"queued": queued, **counts})
    return RunResult(queued=queued, provider=get_settings().MESSAGING_PROVIDER, **counts)


def _get_reminder_or_404(db: Session, reminder_id: uuid.UUID) -> Reminder:
    reminder = db.get(Reminder, reminder_id)
    if reminder is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    return reminder


@router.post("/{reminder_id}/retry", response_model=ReminderOut)
def retry_reminder(
    reminder_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> dict:
    reminder = _get_reminder_or_404(db, reminder_id)
    if reminder.status not in (ReminderStatus.FAILED, ReminderStatus.CANCELLED):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot retry a {reminder.status.value} reminder")
    reminder.status = ReminderStatus.PENDING
    reminder.attempts = 0
    reminder.last_error = None
    reminder.send_at = utc_now()
    record_audit(db, current_user, "retry", "reminder", reminder.id)
    db.flush()
    return _out_rows(db, [reminder])[0]


@router.post("/{reminder_id}/cancel", response_model=ReminderOut)
def cancel_reminder(
    reminder_id: uuid.UUID, db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)
) -> dict:
    reminder = _get_reminder_or_404(db, reminder_id)
    if reminder.status != ReminderStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only pending reminders can be cancelled")
    reminder.status = ReminderStatus.CANCELLED
    reminder.last_error = "Cancelled by staff"
    record_audit(db, current_user, "cancel", "reminder", reminder.id)
    db.flush()
    return _out_rows(db, [reminder])[0]


@router.post("/webhooks/twilio", status_code=status.HTTP_204_NO_CONTENT)
async def twilio_status_webhook(request: Request, db: Session = Depends(get_db)) -> Response:
    """Twilio posts delivery receipts here. Public, but every request must carry a valid
    X-Twilio-Signature (HMAC of the URL + params with our auth token), or it is rejected."""
    cfg = get_settings()
    if not (cfg.TWILIO_AUTH_TOKEN and cfg.PUBLIC_BASE_URL):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Delivery webhooks are not configured")
    raw = (await request.body()).decode("utf-8", errors="replace")
    params = dict(parse_qsl(raw, keep_blank_values=True))
    url = f"{cfg.PUBLIC_BASE_URL.rstrip('/')}/api/reminders/webhooks/twilio"
    expected = twilio_signature(cfg.TWILIO_AUTH_TOKEN, url, params)
    if not hmac.compare_digest(expected, request.headers.get("x-twilio-signature", "")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid signature")

    sid = params.get("MessageSid") or params.get("SmsSid")
    if sid:
        known = apply_delivery_status(
            db, sid, (params.get("MessageStatus") or params.get("SmsStatus") or "").lower(), params.get("ErrorMessage")
        )
        if not known:
            logger.info("Delivery receipt for unknown message %s ignored", sid)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
