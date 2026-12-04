import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.core.security import MAX_PASSWORD_BYTES

MIN_PASSWORD_LENGTH = 10


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=MAX_PASSWORD_BYTES)
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_BYTES)

    @field_validator("new_password")
    @classmethod
    def _fits_bcrypt(cls, value: str) -> str:
        # max_length counts characters; accented/emoji characters take several bytes.
        if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Password is too long (max {MAX_PASSWORD_BYTES} bytes)")
        return value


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
