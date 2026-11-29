"""Prescription -> invoice lines, in plain code (no AI involved).

Each prescription item owns at most one invoice line (linked by
`prescription_item_id`). Catalog drugs are billed at the catalog price captured
when they were prescribed; custom items at the vet's own price. A drug with no
price anywhere becomes a 0-priced line flagged `price_pending`, which blocks
issuing until someone enters the price.

Only DRAFT invoices are touched - once an invoice is issued its lines are frozen.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.appointment import Appointment
from app.models.catalog import Medication, PrescriptionItem
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceStatus
from app.services.invoice_drafting import get_or_create_invoice_for_appointment


def medication_label(med: Medication) -> str:
    return " ".join(part for part in (med.name, med.strength, med.form) if part)


def _line_for_item(db: Session, item: PrescriptionItem) -> InvoiceLineItem | None:
    return db.execute(
        select(InvoiceLineItem).where(InvoiceLineItem.prescription_item_id == item.id)
    ).scalar_one_or_none()


def sync_prescription_line(
    db: Session, appointment: Appointment, item: PrescriptionItem, reprice: bool = True
) -> None:
    """Create or update the invoice line mirroring `item` (draft invoices only).

    `reprice=False` leaves an existing line's price alone, so changing e.g. the
    quantity never undoes a price someone adjusted by hand on the invoice."""
    invoice = get_or_create_invoice_for_appointment(db, appointment)
    if invoice.status != InvoiceStatus.DRAFT:
        return

    values = {
        "description": item.name,
        "quantity": item.quantity,
        "unit_price_cents": item.unit_price_cents or 0,
        "price_pending": item.unit_price_cents is None,
    }
    line = _line_for_item(db, item)
    if line is None:
        db.add(InvoiceLineItem(invoice_id=invoice.id, prescription_item_id=item.id, **values))
    else:
        if not reprice:
            values.pop("unit_price_cents")
            values.pop("price_pending")
        for field, value in values.items():
            setattr(line, field, value)
    db.flush()


def remove_prescription_line(db: Session, item: PrescriptionItem) -> None:
    """Drop the draft-invoice line for a deleted prescription item. Lines on issued/paid
    invoices stay (they were billed); the FK just detaches them from the item."""
    line = _line_for_item(db, item)
    if line is None:
        return
    invoice = db.get(Invoice, line.invoice_id)
    if invoice is not None and invoice.status == InvoiceStatus.DRAFT:
        db.delete(line)
        db.flush()
