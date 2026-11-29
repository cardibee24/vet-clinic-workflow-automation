"""Shared invoice/appointment logic used by both the invoices and appointments
routers - keeping it here (rather than duplicated, or one router importing the
other) avoids a circular import between the two.

Pricing rule: money never comes from the AI. The model only names the services
performed; prices come from the clinic's service catalog (price_from_catalog) and
drugs are billed from structured prescription items (app.services.prescriptions).
Anything we cannot price is left at 0 and flagged `price_pending`, which blocks
issuing the invoice until a person enters the real price.
"""

import difflib
import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.invoice_draft import draft_line_items
from app.models.appointment import Appointment
from app.models.catalog import Service
from app.models.invoice import Invoice, InvoiceLineItem
from app.models.pet import Pet
from app.schemas.invoice import CommonLineItem, LineItemCreate
from app.services.clinic_settings import get_clinic_settings

logger = logging.getLogger(__name__)

# How close an AI-written name must be to a catalog name to count as the same service.
_FUZZY_CUTOFF = 0.88


def appointment_notes_text(appointment: Appointment) -> str | None:
    """What the AI reads to draft *service* lines. Medications are deliberately
    excluded - they are billed from the structured prescription."""
    if appointment.visit_notes:
        return f"Description: {appointment.visit_notes}"
    return None


def new_invoice(db: Session, owner_id: uuid.UUID, **fields) -> Invoice:
    """Create a draft invoice carrying the clinic's current currency and tax rate."""
    clinic = get_clinic_settings(db)
    invoice = Invoice(
        owner_id=owner_id,
        currency=clinic.currency,
        tax_label=clinic.tax_label,
        tax_rate_bps=clinic.default_tax_rate_bps,
        **fields,
    )
    db.add(invoice)
    db.flush()
    return invoice


def get_or_create_invoice_for_appointment(db: Session, appointment: Appointment) -> Invoice:
    """The invoice this appointment bills to, creating a draft on first use so that
    saving notes or prescribing is what starts the billing paper trail - staff
    shouldn't have to separately remember to go create an invoice."""
    existing = db.execute(select(Invoice).where(Invoice.appointment_id == appointment.id)).scalars().first()
    if existing is not None:
        return existing
    pet = db.execute(select(Pet).where(Pet.id == appointment.pet_id)).scalar_one()
    return new_invoice(db, pet.owner_id, appointment_id=appointment.id)


def get_line_items(db: Session, invoice_id: uuid.UUID) -> list[InvoiceLineItem]:
    stmt = select(InvoiceLineItem).where(InvoiceLineItem.invoice_id == invoice_id).order_by(InvoiceLineItem.created_at)
    return list(db.execute(stmt).scalars().all())


def service_catalog(db: Session) -> list[CommonLineItem]:
    stmt = select(Service).where(Service.active.is_(True)).order_by(Service.name)
    return [CommonLineItem(description=s.name, unit_price_cents=s.price_cents) for s in db.execute(stmt).scalars()]


def price_from_catalog(items: list[LineItemCreate], catalog: list[CommonLineItem]) -> list[LineItemCreate]:
    """Set each item's price from the service catalog, ignoring whatever price came in.

    Exact (case-insensitive) name match first, then a near match to absorb small
    spelling differences. No match -> price 0 with `price_pending=True`.
    """
    by_name = {c.description.strip().lower(): c for c in catalog}
    priced: list[LineItemCreate] = []
    for item in items:
        key = item.description.strip().lower()
        match = by_name.get(key)
        if match is None:
            close = difflib.get_close_matches(key, list(by_name), n=1, cutoff=_FUZZY_CUTOFF)
            match = by_name[close[0]] if close else None
        if match is not None:
            priced.append(
                LineItemCreate(description=match.description, quantity=item.quantity, unit_price_cents=match.unit_price_cents)
            )
        else:
            priced.append(
                LineItemCreate(description=item.description, quantity=item.quantity, unit_price_cents=0, price_pending=True)
            )
    return priced


def common_line_items(db: Session) -> list[CommonLineItem]:
    stmt = select(
        InvoiceLineItem.description,
        InvoiceLineItem.unit_price_cents,
        func.count().label("price_count"),
    ).group_by(InvoiceLineItem.description, InvoiceLineItem.unit_price_cents)
    rows = db.execute(stmt).all()

    description_totals: dict[str, int] = {}
    best_price: dict[str, tuple[int, int]] = {}  # description -> (unit_price_cents, count)
    for description, unit_price_cents, price_count in rows:
        description_totals[description] = description_totals.get(description, 0) + price_count
        current = best_price.get(description)
        if current is None or price_count > current[1]:
            best_price[description] = (unit_price_cents, price_count)

    ranked = sorted(description_totals.items(), key=lambda item: item[1], reverse=True)
    return [
        CommonLineItem(description=description, unit_price_cents=best_price[description][0])
        for description, _ in ranked[:8]
    ]


def auto_draft_line_items(db: Session, invoice: Invoice, appointment: Appointment) -> None:
    """Best-effort: keep service lines in sync with the appointment's vet notes.

    Re-drafts whenever the notes text differs from what was last synced (covers
    both the first draft and the vet adding/editing notes after the fact), and
    skips any drafted item whose description already exists on the invoice so a
    re-sync doesn't duplicate items that are already there. Prices come from the
    service catalog, never from the model. Never raises - AI drafting being
    unavailable (missing API key, LLM error, etc.) must not block invoice
    creation or block viewing the invoice; staff can always add line items by hand.
    """
    notes = appointment_notes_text(appointment)
    if notes is None or notes == invoice.synced_vet_notes:
        return
    try:
        catalog = service_catalog(db)
        items = price_from_catalog(draft_line_items(notes, catalog), catalog)
    except Exception:
        logger.exception("AI line-item drafting failed for invoice %s", invoice.id)
        return

    existing_descriptions = {item.description.strip().lower() for item in get_line_items(db, invoice.id)}
    for item in items:
        if item.description.strip().lower() in existing_descriptions:
            continue
        db.add(InvoiceLineItem(invoice_id=invoice.id, **item.model_dump()))
    invoice.synced_vet_notes = notes
    db.flush()
