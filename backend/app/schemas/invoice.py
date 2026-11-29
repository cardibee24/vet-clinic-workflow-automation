import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, computed_field

from app.models.invoice import InvoiceStatus, PaymentMethod
from app.services.money import compute_totals


class LineItemCreate(BaseModel):
    description: str
    quantity: int = Field(default=1, ge=1)
    unit_price_cents: int = Field(ge=0)
    # True when unit_price_cents is only a placeholder because no catalog price exists.
    price_pending: bool = False


class LineItemUpdate(BaseModel):
    description: str | None = None
    quantity: int | None = Field(default=None, ge=1)
    unit_price_cents: int | None = Field(default=None, ge=0)


class LineItemOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID
    description: str
    quantity: int
    unit_price_cents: int
    prescription_item_id: uuid.UUID | None = None
    price_pending: bool = False

    model_config = {"from_attributes": True}

    @computed_field
    @property
    def amount_cents(self) -> int:
        return self.quantity * self.unit_price_cents


class InvoiceCreate(BaseModel):
    owner_id: uuid.UUID
    appointment_id: uuid.UUID | None = None
    due_date: date | None = None
    notes: str | None = None


class InvoiceUpdate(BaseModel):
    """Draft-only edits to the invoice itself (not its line items)."""

    due_date: date | None = None
    notes: str | None = None
    discount_cents: int | None = Field(default=None, ge=0)
    tax_rate_bps: int | None = Field(default=None, ge=0, le=10000)


class InvoiceOut(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    appointment_id: uuid.UUID | None
    status: InvoiceStatus
    issued_at: datetime | None
    due_date: date | None
    notes: str | None
    paid_at: datetime | None
    payment_method: PaymentMethod | None
    currency: str
    tax_label: str
    tax_rate_bps: int
    discount_cents: int

    model_config = {"from_attributes": True}


class InvoiceWithLineItems(InvoiceOut):
    line_items: list[LineItemOut] = []

    @computed_field
    @property
    def subtotal_cents(self) -> int:
        return sum(item.amount_cents for item in self.line_items)

    @computed_field
    @property
    def applied_discount_cents(self) -> int:
        return compute_totals(self.subtotal_cents, self.discount_cents, self.tax_rate_bps).discount_cents

    @computed_field
    @property
    def tax_cents(self) -> int:
        return compute_totals(self.subtotal_cents, self.discount_cents, self.tax_rate_bps).tax_cents

    @computed_field
    @property
    def total_cents(self) -> int:
        return compute_totals(self.subtotal_cents, self.discount_cents, self.tax_rate_bps).total_cents


class InvoiceListOut(InvoiceOut):
    total_cents: int


class InvoiceStatusUpdate(BaseModel):
    status: InvoiceStatus
    payment_method: PaymentMethod | None = None


class CommonLineItem(BaseModel):
    description: str
    unit_price_cents: int


class DraftLineItemsRequest(BaseModel):
    notes: str
