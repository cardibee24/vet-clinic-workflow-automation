import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.invoice_draft import draft_line_items
from app.core.clock import utc_now
from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.appointment import Appointment
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceStatus
from app.models.owner import Owner
from app.models.pet import Pet
from app.models.user import User
from app.schemas.invoice import (
    CommonLineItem,
    DraftLineItemsRequest,
    InvoiceCreate,
    InvoiceListOut,
    InvoiceOut,
    InvoiceStatusUpdate,
    InvoiceUpdate,
    InvoiceWithLineItems,
    LineItemCreate,
    LineItemOut,
    LineItemUpdate,
)
from app.services.audit import diff, record_audit
from app.services.invoice_drafting import (
    auto_draft_line_items,
    common_line_items,
    get_line_items,
    new_invoice,
    price_from_catalog,
    service_catalog,
)
from app.services.money import compute_totals

router = APIRouter()

# Legal next states per current status; empty set means terminal.
_ALLOWED_TRANSITIONS: dict[InvoiceStatus, set[InvoiceStatus]] = {
    InvoiceStatus.DRAFT: {InvoiceStatus.ISSUED, InvoiceStatus.VOID},
    InvoiceStatus.ISSUED: {InvoiceStatus.PAID, InvoiceStatus.VOID},
    InvoiceStatus.PAID: set(),
    InvoiceStatus.VOID: set(),
}


def _get_invoice_or_404(db: Session, invoice_id: uuid.UUID) -> Invoice:
    invoice = db.execute(select(Invoice).where(Invoice.id == invoice_id)).scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    return invoice


def _require_owner(db: Session, owner_id: uuid.UUID) -> Owner:
    owner = db.execute(select(Owner).where(Owner.id == owner_id)).scalar_one_or_none()
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Owner not found")
    return owner


def _require_appointment_for_owner(db: Session, appointment_id: uuid.UUID, owner_id: uuid.UUID) -> Appointment:
    appointment = db.execute(select(Appointment).where(Appointment.id == appointment_id)).scalar_one_or_none()
    if appointment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")

    pet = db.execute(select(Pet).where(Pet.id == appointment.pet_id)).scalar_one_or_none()
    if pet is None or pet.owner_id != owner_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Appointment does not belong to this owner",
        )
    return appointment


def _get_line_item_or_404(db: Session, invoice_id: uuid.UUID, line_item_id: uuid.UUID) -> InvoiceLineItem:
    stmt = select(InvoiceLineItem).where(
        InvoiceLineItem.id == line_item_id, InvoiceLineItem.invoice_id == invoice_id
    )
    line_item = db.execute(stmt).scalar_one_or_none()
    if line_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found")
    return line_item


@router.post("", response_model=InvoiceOut, status_code=status.HTTP_201_CREATED)
def create_invoice(
    body: InvoiceCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Invoice:
    _require_owner(db, body.owner_id)
    appointment = None
    if body.appointment_id is not None:
        appointment = _require_appointment_for_owner(db, body.appointment_id, body.owner_id)

    invoice = new_invoice(db, **body.model_dump())
    record_audit(db, current_user, "create", "invoice", invoice.id, {"owner_id": body.owner_id})

    if appointment is not None:
        auto_draft_line_items(db, invoice, appointment)

    return invoice


@router.get("", response_model=list[InvoiceListOut])
def list_invoices(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[InvoiceListOut]:
    stmt = select(Invoice).order_by(Invoice.created_at.desc())
    invoices = list(db.execute(stmt).scalars().all())

    subtotals_stmt = select(
        InvoiceLineItem.invoice_id,
        func.sum(InvoiceLineItem.quantity * InvoiceLineItem.unit_price_cents),
    ).group_by(InvoiceLineItem.invoice_id)
    subtotals = dict(db.execute(subtotals_stmt).all())

    return [
        InvoiceListOut(
            **InvoiceOut.model_validate(invoice).model_dump(),
            total_cents=compute_totals(
                int(subtotals.get(invoice.id, 0)), invoice.discount_cents, invoice.tax_rate_bps
            ).total_cents,
        )
        for invoice in invoices
    ]


@router.get("/common-line-items", response_model=list[CommonLineItem])
def get_common_line_items(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[CommonLineItem]:
    """Most frequently used line-item descriptions, with their most commonly charged price, for quick-add."""
    return common_line_items(db)


@router.get("/catalog-line-items", response_model=list[CommonLineItem])
def get_catalog_line_items(
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[CommonLineItem]:
    """The clinic's active service price list, for the add-line-item picker."""
    return service_catalog(db)


@router.post("/draft-line-items", response_model=list[LineItemCreate])
def draft_line_items_endpoint(
    body: DraftLineItemsRequest,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> list[LineItemCreate]:
    """Propose invoice line items from free-text visit notes using an LLM.

    The model only names the services; prices come from the service catalog in
    code, and anything unmatched is returned at 0 with `price_pending=true`.
    Nothing is saved here — review the proposals and add each one via the
    existing add-line-item endpoint.
    """
    catalog = service_catalog(db)
    try:
        return price_from_catalog(draft_line_items(body.notes, catalog), catalog)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI drafting is unavailable right now. Check GROQ_API_KEY and try again.",
        ) from exc


@router.get("/{invoice_id}", response_model=InvoiceWithLineItems)
def get_invoice(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> InvoiceWithLineItems:
    invoice = _get_invoice_or_404(db, invoice_id)
    line_items = get_line_items(db, invoice.id)
    return InvoiceWithLineItems(line_items=list(line_items), **InvoiceOut.model_validate(invoice).model_dump())


@router.post("/{invoice_id}/auto-draft-line-items", response_model=InvoiceWithLineItems)
def retry_auto_draft_line_items(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> InvoiceWithLineItems:
    """Sync line items with the linked appointment's current vet notes.

    Covers invoices created before notes were written, AI drafting being
    unavailable at creation time (e.g. GROQ_API_KEY wasn't set yet), and the
    vet adding or editing notes after the invoice already has line items. A
    no-op if the invoice isn't a draft, has no linked appointment, has no
    notes, or the notes haven't changed since the last sync.
    """
    invoice = _get_invoice_or_404(db, invoice_id)
    if invoice.status == InvoiceStatus.DRAFT and invoice.appointment_id is not None:
        appointment = db.execute(
            select(Appointment).where(Appointment.id == invoice.appointment_id)
        ).scalar_one_or_none()
        if appointment is not None:
            auto_draft_line_items(db, invoice, appointment)

    line_items = get_line_items(db, invoice.id)
    return InvoiceWithLineItems(line_items=list(line_items), **InvoiceOut.model_validate(invoice).model_dump())


@router.patch("/{invoice_id}", response_model=InvoiceWithLineItems)
def update_invoice(
    invoice_id: uuid.UUID,
    body: InvoiceUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> InvoiceWithLineItems:
    """Edit a draft's due date, notes, discount and tax rate. Once issued, the money is frozen."""
    invoice = _get_invoice_or_404(db, invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot edit a non-draft invoice")
    updates = body.model_dump(exclude_unset=True)
    for required in ("discount_cents", "tax_rate_bps"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    if "discount_cents" in updates:
        subtotal = sum(item.quantity * item.unit_price_cents for item in get_line_items(db, invoice.id))
        if updates["discount_cents"] > subtotal:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Discount cannot exceed the invoice subtotal")
    changes = diff(invoice, updates)
    for field, value in updates.items():
        setattr(invoice, field, value)
    if changes:
        record_audit(db, current_user, "update", "invoice", invoice.id, changes)
    db.flush()
    line_items = get_line_items(db, invoice.id)
    return InvoiceWithLineItems(line_items=list(line_items), **InvoiceOut.model_validate(invoice).model_dump())


@router.post("/{invoice_id}/line-items", response_model=LineItemOut, status_code=status.HTTP_201_CREATED)
def add_line_item(
    invoice_id: uuid.UUID,
    body: LineItemCreate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> InvoiceLineItem:
    invoice = _get_invoice_or_404(db, invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify line items on a non-draft invoice",
        )

    line_item = InvoiceLineItem(invoice_id=invoice.id, **body.model_dump())
    db.add(line_item)
    db.flush()
    record_audit(
        db, current_user, "add_line_item", "invoice", invoice.id,
        {"description": body.description, "quantity": body.quantity, "unit_price_cents": body.unit_price_cents},
    )
    return line_item


@router.patch("/{invoice_id}/line-items/{line_item_id}", response_model=LineItemOut)
def update_line_item(
    invoice_id: uuid.UUID,
    line_item_id: uuid.UUID,
    body: LineItemUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> InvoiceLineItem:
    invoice = _get_invoice_or_404(db, invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify line items on a non-draft invoice",
        )

    line_item = _get_line_item_or_404(db, invoice_id, line_item_id)
    updates = body.model_dump(exclude_unset=True)
    for required in ("description", "quantity", "unit_price_cents"):
        if required in updates and updates[required] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{required} cannot be empty")
    changes = diff(line_item, updates)
    for field, value in updates.items():
        setattr(line_item, field, value)
    if "unit_price_cents" in updates:
        line_item.price_pending = False  # someone has now entered the real price
    if changes:
        record_audit(db, current_user, "update_line_item", "invoice", invoice.id, {"line_item_id": line_item.id, **changes})
    db.flush()
    return line_item


@router.delete("/{invoice_id}/line-items/{line_item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_line_item(
    invoice_id: uuid.UUID,
    line_item_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    invoice = _get_invoice_or_404(db, invoice_id)
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot modify line items on a non-draft invoice",
        )

    line_item = _get_line_item_or_404(db, invoice_id, line_item_id)
    record_audit(
        db, current_user, "delete_line_item", "invoice", invoice.id,
        {"description": line_item.description, "unit_price_cents": line_item.unit_price_cents},
    )
    db.delete(line_item)
    db.flush()


@router.patch("/{invoice_id}/status", response_model=InvoiceOut)
def update_invoice_status(
    invoice_id: uuid.UUID,
    body: InvoiceStatusUpdate,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> Invoice:
    invoice = _get_invoice_or_404(db, invoice_id)
    if body.status not in _ALLOWED_TRANSITIONS[invoice.status]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot transition invoice from '{invoice.status.value}' to '{body.status.value}'",
        )

    if body.status == InvoiceStatus.ISSUED:
        line_items = get_line_items(db, invoice.id)
        if not line_items:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Cannot issue an invoice with no line items",
            )
        unpriced = [item.description for item in line_items if item.price_pending]
        if unpriced:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Set a price before issuing: {', '.join(unpriced)}",
            )
        invoice.issued_at = utc_now()

    if body.status == InvoiceStatus.PAID:
        if body.payment_method is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="payment_method is required when marking an invoice as paid",
            )
        invoice.payment_method = body.payment_method
        invoice.paid_at = utc_now()

    record_audit(
        db, current_user, "status_change", "invoice", invoice.id,
        {
            "status": {"from": invoice.status.value, "to": body.status.value},
            "payment_method": body.payment_method.value if body.payment_method else None,
        },
    )
    invoice.status = body.status
    db.flush()
    return invoice


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_invoice(
    invoice_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: Actor = Depends(get_actor),
) -> None:
    invoice = _get_invoice_or_404(db, invoice_id)
    record_audit(db, current_user, "delete", "invoice", invoice.id, {"status": invoice.status.value})

    for line_item in get_line_items(db, invoice.id):
        db.delete(line_item)
    db.flush()

    db.delete(invoice)
    db.flush()
