import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.clock import clinic_today, set_clinic_timezone
from app.core.deps import Actor, get_actor
from app.models.appointment import AppointmentReason
from app.db.session import get_db
from app.models.clinic import ClinicSettings
from app.schemas.settings import Availability, ClinicSettingsOut, ClinicSettingsUpdate, Slot
from app.services.audit import record_audit
from app.services.clinic_settings import day_slots, get_clinic_settings
from app.services.scheduling import duration_for, effective_durations

router = APIRouter()

MAX_LOGO_BYTES = 512 * 1024
# SVG is deliberately excluded: an SVG can carry script, and the logo is served from our origin.
LOGO_TYPES = {"image/png", "image/jpeg", "image/webp"}
# Columns that are NOT NULL in the table: sending null for them is a client error.
_REQUIRED_FIELDS = (
    "name", "tax_label", "currency", "open_time", "close_time", "slot_minutes", "open_weekdays",
    "default_tax_rate_bps", "reminders_enabled", "default_reminder_channel",
    "appointment_reminder_hours", "vaccination_reminder_days", "holidays", "visit_durations",
    "online_booking_enabled", "booking_min_notice_hours", "booking_horizon_days",
)


def _out(row: ClinicSettings) -> ClinicSettingsOut:
    return ClinicSettingsOut(
        name=row.name,
        address=row.address,
        phone=row.phone,
        email=row.email,
        tax_id=row.tax_id,
        has_logo=row.logo_content_type is not None,
        currency=row.currency,
        tax_label=row.tax_label,
        default_tax_rate_bps=row.default_tax_rate_bps,
        invoice_footer=row.invoice_footer,
        timezone=row.timezone or get_settings().CLINIC_TIMEZONE,
        open_time=row.open_time,
        close_time=row.close_time,
        slot_minutes=row.slot_minutes,
        open_weekdays=list(row.open_weekdays or []),
        holidays=list(row.holidays or []),
        reminders_enabled=row.reminders_enabled,
        default_reminder_channel=row.default_reminder_channel,
        appointment_reminder_hours=row.appointment_reminder_hours,
        vaccination_reminder_days=row.vaccination_reminder_days,
        visit_durations=effective_durations(row),
        online_booking_enabled=row.online_booking_enabled,
        booking_min_notice_hours=row.booking_min_notice_hours,
        booking_horizon_days=row.booking_horizon_days,
    )


@router.get("", response_model=ClinicSettingsOut)
def read_settings(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> ClinicSettingsOut:
    return _out(get_clinic_settings(db))


@router.patch("", response_model=ClinicSettingsOut)
def update_settings(
    body: ClinicSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> ClinicSettingsOut:
    row = get_clinic_settings(db)
    updates = body.model_dump(exclude_unset=True)
    for field in _REQUIRED_FIELDS:
        if field in updates and updates[field] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field} cannot be empty")
    if "holidays" in updates:
        updates["holidays"] = [
            {"date": h["date"].isoformat(), "label": h["label"]}
            for h in sorted(updates["holidays"], key=lambda h: h["date"])
        ]
    # open < close must hold against whichever side is not being changed.
    if updates.get("open_time", row.open_time) >= updates.get("close_time", row.close_time):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "open_time must be before close_time")

    if "visit_durations" in updates:
        # Store only what differs from the built-in defaults, merged over what was saved.
        merged = {**(row.visit_durations or {}), **updates["visit_durations"]}
        updates["visit_durations"] = merged

    changed = {k: {"from": str(getattr(row, k)), "to": str(v)} for k, v in updates.items() if getattr(row, k) != v}
    for field, value in updates.items():
        setattr(row, field, value)
    if changed:
        record_audit(db, current_user, "update", "clinic_settings", row.id, changed)
    db.flush()
    if "timezone" in updates:
        set_clinic_timezone(row.timezone)
    return _out(row)


@router.put("/logo", status_code=status.HTTP_204_NO_CONTENT)
async def upload_logo(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    """Raw image bytes in the body (Content-Type: image/png|jpeg|webp), max 512 KB."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in LOGO_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Logo must be a PNG, JPEG or WebP image")
    data = await request.body()
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Empty file")
    if len(data) > MAX_LOGO_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Logo must be 512 KB or smaller")
    row = get_clinic_settings(db)
    row.logo_data = data
    row.logo_content_type = content_type
    record_audit(db, current_user, "update_logo", "clinic_settings", row.id)
    db.flush()


@router.delete("/logo", status_code=status.HTTP_204_NO_CONTENT)
def delete_logo(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> None:
    row = get_clinic_settings(db)
    row.logo_data = None
    row.logo_content_type = None
    record_audit(db, current_user, "delete_logo", "clinic_settings", row.id)
    db.flush()


@router.get("/logo")
def get_logo(db: Session = Depends(get_db), current_user: Actor = Depends(get_actor)) -> Response:
    row = get_clinic_settings(db)
    if row.logo_data is None or row.logo_content_type is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No logo uploaded")
    return Response(
        content=row.logo_data,
        media_type=row.logo_content_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/availability", response_model=Availability)
def availability(
    day: date | None = None,
    reason: AppointmentReason | None = None,
    minutes: int | None = Query(default=None, ge=5, le=480),
    staff_id: uuid.UUID | None = None,
    room_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Availability:
    """Open slots for a clinic-local day: from the saved hours/slot length/holidays, for the
    visit length of `reason` (or `minutes`), for one vet/room or - when none is named - any."""
    row = get_clinic_settings(db)
    day = day or clinic_today()
    length = minutes or (duration_for(row, reason) if reason else row.slot_minutes)
    closed_reason, slots = day_slots(db, row, day, length, staff_id, room_id)
    return Availability(
        day=day,
        closed_reason=closed_reason,
        slot_minutes=row.slot_minutes,
        duration_minutes=length,
        slots=[Slot(start=start, taken=taken) for start, taken in slots],
    )
