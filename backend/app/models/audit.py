import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import UUIDPKMixin


class AuditLog(Base, UUIDPKMixin):
    """Append-only record of who changed medical/money records, and when."""

    __tablename__ = "audit_logs"

    at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    # The login account the device is signed in with (null for public self check-in).
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    user_email: Mapped[str | None] = mapped_column(nullable=True)
    # The person who was "working as" on that device ("Tan"). A snapshot, so the
    # trail stays readable if a staff member is renamed or removed.
    actor_name: Mapped[str | None] = mapped_column(nullable=True)
    action: Mapped[str] = mapped_column(nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(nullable=True, index=True)
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
