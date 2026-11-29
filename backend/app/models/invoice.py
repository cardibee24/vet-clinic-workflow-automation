import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class InvoiceStatus(str, enum.Enum):
    DRAFT = "draft"
    ISSUED = "issued"
    PAID = "paid"
    VOID = "void"


class PaymentMethod(str, enum.Enum):
    CASH = "cash"
    CARD = "card"
    BANK_TRANSFER = "bank_transfer"
    OTHER = "other"


class Invoice(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "invoices"

    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("owners.id"), nullable=False, index=True)
    appointment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("appointments.id"), nullable=True)
    status: Mapped[InvoiceStatus] = mapped_column(
        Enum(
            InvoiceStatus,
            name="invoice_status",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=False,
        default=InvoiceStatus.DRAFT,
        server_default=InvoiceStatus.DRAFT.value,
    )
    issued_at: Mapped[datetime | None] = mapped_column(nullable=True)
    due_date: Mapped[date | None] = mapped_column(nullable=True)
    notes: Mapped[str | None] = mapped_column(nullable=True)
    # Appointment vet-notes text last used to auto-draft line items - lets us detect
    # when the vet has since added/edited notes and re-sync instead of re-drafting forever.
    synced_vet_notes: Mapped[str | None] = mapped_column(nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payment_method: Mapped[PaymentMethod | None] = mapped_column(
        Enum(
            PaymentMethod,
            name="payment_method",
            values_callable=lambda enum_cls: [e.value for e in enum_cls],
        ),
        nullable=True,
    )
    # Snapshotted from clinic settings when the invoice is created, so later
    # settings changes never rewrite an invoice that already exists.
    currency: Mapped[str] = mapped_column(default="USD", server_default="USD")
    tax_label: Mapped[str] = mapped_column(default="Tax", server_default="Tax")
    tax_rate_bps: Mapped[int] = mapped_column(default=0, server_default="0")
    discount_cents: Mapped[int] = mapped_column(default=0, server_default="0")


class InvoiceLineItem(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "invoice_line_items"

    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invoices.id"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False, default=1, server_default="1")
    unit_price_cents: Mapped[int] = mapped_column(nullable=False)
    # Set when this line mirrors a prescription item; the sync keeps it in step.
    prescription_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("prescription_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The price is a placeholder (0) because no catalog price existed. Issuing is
    # blocked until someone enters the real price.
    price_pending: Mapped[bool] = mapped_column(default=False, server_default="false")
