import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.appointment import AppointmentReason, AppointmentStatus


class AppointmentCreate(BaseModel):
    pet_id: uuid.UUID
    assigned_user_id: uuid.UUID | None = None
    scheduled_at: datetime
    reason: AppointmentReason | None = None
    # The vet and room whose calendars this occupies. Left out, the visit length still
    # follows the reason, and a conflict is only checked for what is named.
    staff_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=480)


class AppointmentOut(BaseModel):
    id: uuid.UUID
    pet_id: uuid.UUID
    assigned_user_id: uuid.UUID | None
    scheduled_at: datetime
    status: AppointmentStatus
    reason: AppointmentReason | None
    checked_in_at: datetime | None
    ticket_number: int | None
    temperature_c: float | None
    weight_kg: float | None
    precheck_notes: str | None
    visit_notes: str | None
    prescription: str | None
    staff_id: uuid.UUID | None
    room_id: uuid.UUID | None
    duration_minutes: int
    source: str
    started_at: datetime | None
    completed_at: datetime | None
    symptoms: str | None
    triage_tier: int | None
    triage_source: str | None
    triage_red_flags: list[str] | None
    triage_reasoning: str | None
    triage_acknowledged_at: datetime | None

    model_config = {"from_attributes": True}


class AppointmentUpdate(BaseModel):
    scheduled_at: datetime | None = None
    reason: AppointmentReason | None = None
    assigned_user_id: uuid.UUID | None = None
    staff_id: uuid.UUID | None = None
    room_id: uuid.UUID | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=480)


class AppointmentStatusUpdate(BaseModel):
    status: AppointmentStatus


class AppointmentNotesUpdate(BaseModel):
    visit_notes: str | None = None
    prescription: str | None = None


class AppointmentPrecheckUpdate(BaseModel):
    temperature_c: float | None = Field(default=None, ge=30, le=45)
    weight_kg: float | None = Field(default=None, gt=0, le=250)
    precheck_notes: str | None = None


class SelfCheckInRequest(BaseModel):
    pet_id: uuid.UUID
    # Second factor: must match the pet owner's last name (case-insensitive).
    last_name: str
    reason: AppointmentReason | None = None
    # What the client reports at the kiosk. Assessed on arrival: a Tier 1 result alerts the front desk.
    symptoms: str | None = Field(default=None, max_length=1000)


class SelfCheckInOut(BaseModel):
    """All a client gets back from the kiosk - never the clinical fields."""

    id: uuid.UUID
    pet_id: uuid.UUID
    status: AppointmentStatus
    reason: AppointmentReason | None
    checked_in_at: datetime | None
    ticket_number: int | None
    # Staff have been alerted and the client should go to the front desk now.
    urgent: bool = False

    model_config = {"from_attributes": True}


class QueueEntry(BaseModel):
    position: int
    appointment_id: uuid.UUID
    pet_id: uuid.UUID
    checked_in_at: datetime | None
    ticket_number: int | None
    reason: AppointmentReason | None
    triage_tier: int | None = None
    symptoms: str | None = None
    red_flags: list[str] = []
    waiting_minutes: int | None = None


class QueueSummary(BaseModel):
    total_waiting: int
    entries: list[QueueEntry]


class AppointmentQueueStatus(BaseModel):
    appointment_id: uuid.UUID
    status: AppointmentStatus
    ticket_number: int | None
    position: int | None
    total_waiting: int
    # Tier 1: staff were alerted at check-in; tells the client to head to the front desk.
    urgent: bool = False


class TriageAlert(BaseModel):
    appointment_id: uuid.UUID
    ticket_number: int | None
    pet_id: uuid.UUID
    pet_name: str
    species: str
    owner_name: str
    owner_phone: str | None
    symptoms: str | None
    red_flags: list[str]
    reasoning: str | None
    triage_tier: int
    checked_in_at: datetime | None


class AlertAcknowledge(BaseModel):
    # Staff may confirm Tier 1 (default) or re-triage it to 2 or 3 when they have seen the animal.
    confirmed_tier: int | None = Field(default=None, ge=1, le=3)
