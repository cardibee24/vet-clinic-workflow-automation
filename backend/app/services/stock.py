"""Medication stock levels. A drug is tracked only once it has a stock_quantity;
untracked drugs are never deducted from and never alert."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models.catalog import Medication, StockMovement


def is_low(med: Medication) -> bool:
    return med.low_stock


def record_movement(
    db: Session,
    med: Medication,
    delta: int,
    reason: str,
    actor_name: str | None = None,
    appointment_id: uuid.UUID | None = None,
    note: str | None = None,
) -> StockMovement | None:
    """Apply `delta` to a tracked drug and log it. No-op (returns None) for untracked drugs."""
    if med.stock_quantity is None or delta == 0:
        return None
    med.stock_quantity += delta
    movement = StockMovement(
        medication_id=med.id,
        delta=delta,
        quantity_after=med.stock_quantity,
        reason=reason,
        appointment_id=appointment_id,
        note=note,
        actor_name=actor_name,
        created_at=utc_now(),
    )
    db.add(movement)
    db.flush()
    return movement


def set_stock(
    db: Session, med: Medication, quantity: int, actor_name: str | None, note: str | None = None
) -> StockMovement:
    """Start tracking (or recount) a drug at an absolute quantity."""
    if med.stock_quantity is None:
        med.stock_quantity = quantity
        movement = StockMovement(
            medication_id=med.id, delta=quantity, quantity_after=quantity, reason="initial",
            note=note, actor_name=actor_name, created_at=utc_now(),
        )
        db.add(movement)
        db.flush()
        return movement
    movement = record_movement(db, med, quantity - med.stock_quantity, "adjustment", actor_name, note=note or "Recount")
    if movement is None:  # recount equal to current: still leave a trace
        movement = StockMovement(
            medication_id=med.id, delta=0, quantity_after=med.stock_quantity, reason="adjustment",
            note=note or "Recount (no change)", actor_name=actor_name, created_at=utc_now(),
        )
        db.add(movement)
        db.flush()
    return movement


def low_stock_medications(db: Session) -> list[Medication]:
    meds = db.execute(select(Medication).where(Medication.active.is_(True), Medication.stock_quantity.is_not(None))).scalars()
    return sorted((m for m in meds if is_low(m)), key=lambda m: (m.stock_quantity or 0, m.name.lower()))
