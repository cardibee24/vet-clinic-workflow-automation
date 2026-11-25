import uuid
from datetime import datetime

from pydantic import BaseModel, Field

MIN_PASSWORD_LENGTH = 10


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH)


class AuditLogOut(BaseModel):
    id: uuid.UUID
    at: datetime
    user_email: str | None
    actor_name: str | None
    action: str
    entity_type: str
    entity_id: str | None
    changes: dict | None

    model_config = {"from_attributes": True}
