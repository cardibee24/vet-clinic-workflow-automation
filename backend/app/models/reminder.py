import enum
import uuid
from datetime import datetime

from sqlalchemy import Enum, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class ReminderKind(str, enum.Enum):
    APPOINTMENT = "appointment"
    VACCINATION = "vaccination"


class ReminderChannel(str, enum.Enum):
    SMS = "sms"
    WHATSAPP = "whatsapp"
    EMAIL = "email"


class ReminderStatus(str, enum.Enum):
    PENDING = "pending"  # queued, waiting for send_at
    SENT = "sent"  # handed to the provider
    DELIVERED = "delivered"  # provider confirmed delivery (webhook)
    FAILED = "failed"
    CANCELLED = "cancelled"


def _enum(enum_cls, name):
    return Enum(enum_cls, name=name, values_callable=lambda e: [m.value for m in e])


class Reminder(Base, UUIDPKMixin, TimestampMixin):
    """A queued outbound message. The table is the job queue: a worker claims due
    `pending` rows with FOR UPDATE SKIP LOCKED, so there is no extra broker to run."""

    __tablename__ = "reminders"
    __table_args__ = (Index("ix_reminders_status_send_at", "status", "send_at"),)

    kind: Mapped[ReminderKind] = mapped_column(_enum(ReminderKind, "reminder_kind"), nullable=False)
    channel: Mapped[ReminderChannel] = mapped_column(_enum(ReminderChannel, "reminder_channel"), nullable=False)
    status: Mapped[ReminderStatus] = mapped_column(
        _enum(ReminderStatus, "reminder_status"),
        nullable=False,
        default=ReminderStatus.PENDING,
        server_default=ReminderStatus.PENDING.value,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("owners.id"), nullable=False, index=True)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"), nullable=True, index=True)
    vaccination_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vaccinations.id"), nullable=True, index=True)
    recipient: Mapped[str] = mapped_column(nullable=False)  # phone number or email address
    subject: Mapped[str | None] = mapped_column(nullable=True)
    body: Mapped[str] = mapped_column(nullable=False)
    send_at: Mapped[datetime] = mapped_column(nullable=False)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(nullable=True, index=True)
    sent_at: Mapped[datetime | None] = mapped_column(nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(nullable=True)
