import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

AttachmentKind = Literal["xray", "lab", "consent", "other"]
DueStatus = Literal["overdue", "due_soon", "ok", "none"]


class VaccinationCreate(BaseModel):
    vaccine: str = Field(min_length=1)
    administered_on: date
    next_due_on: date | None = None
    batch_number: str | None = None
    notes: str | None = None
    appointment_id: uuid.UUID | None = None

    @field_validator("vaccine")
    @classmethod
    def _vaccine(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("vaccine is required")
        return v.strip()


class VaccinationUpdate(BaseModel):
    vaccine: str | None = Field(default=None, min_length=1)
    administered_on: date | None = None
    next_due_on: date | None = None
    batch_number: str | None = None
    notes: str | None = None


class VaccinationOut(BaseModel):
    id: uuid.UUID
    pet_id: uuid.UUID
    appointment_id: uuid.UUID | None
    vaccine: str
    administered_on: date
    next_due_on: date | None
    batch_number: str | None
    notes: str | None
    # Only the newest record of each vaccine can be overdue; older ones are history.
    due_status: DueStatus = "none"

    model_config = {"from_attributes": True}


class DueVaccination(VaccinationOut):
    pet_name: str
    owner_id: uuid.UUID
    owner_name: str


class WeightCreate(BaseModel):
    weight_kg: float = Field(gt=0, le=250)
    recorded_at: datetime | None = None


class WeightOut(BaseModel):
    id: uuid.UUID
    pet_id: uuid.UUID
    appointment_id: uuid.UUID | None
    weight_kg: float
    recorded_at: datetime

    model_config = {"from_attributes": True}


class AttachmentOut(BaseModel):
    id: uuid.UUID
    pet_id: uuid.UUID
    appointment_id: uuid.UUID | None
    kind: str
    filename: str
    content_type: str
    size_bytes: int
    notes: str | None
    uploaded_by: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class MedicalSummaryUpdate(BaseModel):
    allergies: str | None = None
    medical_alerts: str | None = None


class TimelineEvent(BaseModel):
    type: Literal["visit", "vaccination", "weight", "attachment"]
    at: datetime
    title: str
    detail: str | None = None
    ref_id: uuid.UUID
    appointment_id: uuid.UUID | None = None
