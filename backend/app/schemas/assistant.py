import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class AssistantRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class BookedAppointment(BaseModel):
    appointment_id: uuid.UUID
    pet_name: str
    owner_name: str
    scheduled_at: datetime
    duration_minutes: int
    reason: str
    vet_name: str | None
    room_name: str | None


class AssistantResponse(BaseModel):
    intent: str
    reply: str
    # Set when the assistant actually created an appointment (staff can open or cancel it).
    booking: BookedAppointment | None = None
