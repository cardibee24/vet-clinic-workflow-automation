import uuid

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class Service(Base, UUIDPKMixin, TimestampMixin):
    """A billable service on the clinic's price list (exam, vaccination, dental...)."""

    __tablename__ = "services"

    name: Mapped[str] = mapped_column(nullable=False, unique=True)
    category: Mapped[str | None] = mapped_column(nullable=True)
    price_cents: Mapped[int] = mapped_column(nullable=False)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")


class Medication(Base, UUIDPKMixin, TimestampMixin):
    """The clinic's formulary. `price_cents` is per dispensing unit (tablet, ml,
    tube...) and null until the clinic sets it - names are seeded, prices never are."""

    __tablename__ = "medications"

    name: Mapped[str] = mapped_column(nullable=False, index=True)
    generic_name: Mapped[str | None] = mapped_column(nullable=True)
    form: Mapped[str | None] = mapped_column(nullable=True)  # tablet, injection, ointment...
    strength: Mapped[str | None] = mapped_column(nullable=True)  # "250 mg"
    price_cents: Mapped[int | None] = mapped_column(nullable=True)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")

    # Safety data - the clinic's own, vet-curated. Allergy checks match a pet's allergen
    # against name / generic_name / ingredient / drug_class; species checks use unsafe_species.
    ingredient: Mapped[str | None] = mapped_column(nullable=True)
    drug_class: Mapped[str | None] = mapped_column(nullable=True)
    unsafe_species: Mapped[list[str]] = mapped_column(JSON, default=list)
    safety_note: Mapped[str | None] = mapped_column(nullable=True)
    # False until a person at the clinic has reviewed this drug's safety data. Starter
    # data we ship is never marked verified.
    safety_verified: Mapped[bool] = mapped_column(default=False, server_default="false")

    # Stock. stock_quantity is NULL when the clinic does not track this drug (no alerts,
    # no deductions); reorder_level is the "running low" threshold.
    stock_quantity: Mapped[int | None] = mapped_column(nullable=True)
    reorder_level: Mapped[int | None] = mapped_column(nullable=True)

    @property
    def low_stock(self) -> bool:
        """Tracked and either out of stock or at/below its reorder level."""
        if self.stock_quantity is None:
            return False
        if self.stock_quantity <= 0:
            return True
        return self.reorder_level is not None and self.stock_quantity <= self.reorder_level


class StockMovement(Base, UUIDPKMixin, TimestampMixin):
    """Append-only ledger of every change to a tracked drug's stock."""

    __tablename__ = "stock_movements"

    medication_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("medications.id"), nullable=False, index=True)
    delta: Mapped[int] = mapped_column(nullable=False)
    quantity_after: Mapped[int] = mapped_column(nullable=False)
    # initial | restock | adjustment | waste | prescribed | prescription_removed
    reason: Mapped[str] = mapped_column(nullable=False)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("appointments.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str | None] = mapped_column(nullable=True)
    actor_name: Mapped[str | None] = mapped_column(nullable=True)


class PrescriptionItem(Base, UUIDPKMixin, TimestampMixin):
    """One prescribed drug on an appointment: from the formulary (medication_id)
    or a free-text custom item the vet prices by hand."""

    __tablename__ = "prescription_items"

    appointment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("appointments.id"), nullable=False, index=True)
    medication_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("medications.id"), nullable=True)
    # Snapshot of what was prescribed, so printouts stay correct if the formulary changes.
    name: Mapped[str] = mapped_column(nullable=False)
    dose: Mapped[str | None] = mapped_column(nullable=True)
    frequency: Mapped[str | None] = mapped_column(nullable=True)
    duration: Mapped[str | None] = mapped_column(nullable=True)
    quantity: Mapped[int] = mapped_column(default=1, server_default="1")
    # Price per unit at the time of prescribing (catalog price, or the vet's own
    # for custom items). Null = not priced yet.
    unit_price_cents: Mapped[int | None] = mapped_column(nullable=True)
    instructions: Mapped[str | None] = mapped_column(nullable=True)
