import uuid
from datetime import date, datetime

from sqlalchemy import ForeignKey, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class Vaccination(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "vaccinations"

    pet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pets.id"), nullable=False, index=True)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"), nullable=True)
    vaccine: Mapped[str] = mapped_column(nullable=False)
    administered_on: Mapped[date] = mapped_column(nullable=False)
    next_due_on: Mapped[date | None] = mapped_column(nullable=True, index=True)
    batch_number: Mapped[str | None] = mapped_column(nullable=True)
    notes: Mapped[str | None] = mapped_column(nullable=True)


class WeightRecord(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "weight_records"

    pet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pets.id"), nullable=False, index=True)
    # Set when the weight came from an appointment's pre-check (one record per appointment).
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"), nullable=True, unique=True)
    weight_kg: Mapped[float] = mapped_column(nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(nullable=False)


class PetAttachment(Base, UUIDPKMixin, TimestampMixin):
    """A file on a pet's record: x-ray, lab result, signed consent form, etc.
    Stored in the database so it is covered by the normal DB backups."""

    __tablename__ = "pet_attachments"

    pet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pets.id"), nullable=False, index=True)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"), nullable=True)
    kind: Mapped[str] = mapped_column(nullable=False)  # xray | lab | consent | other
    filename: Mapped[str] = mapped_column(nullable=False)
    content_type: Mapped[str] = mapped_column(nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    notes: Mapped[str | None] = mapped_column(nullable=True)
    uploaded_by: Mapped[str | None] = mapped_column(nullable=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)
