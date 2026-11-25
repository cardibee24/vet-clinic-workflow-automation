"""Audit trail helper. Call inside the request's DB session so the log row
commits (or rolls back) atomically with the change it describes."""

from typing import Any

from sqlalchemy.orm import Session

from app.models.audit import AuditLog


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "value"):  # enums
        return value.value
    return str(value)


def diff(obj: Any, updates: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{field: {"from": old, "to": new}} for the fields in `updates` that actually change."""
    return {
        field: {"from": _jsonable(getattr(obj, field)), "to": _jsonable(new)}
        for field, new in updates.items()
        if getattr(obj, field) != new
    }


def record_audit(
    db: Session,
    actor: Any,
    action: str,
    entity_type: str,
    entity_id: Any,
    changes: dict[str, Any] | None = None,
) -> None:
    """`actor` is an app.core.deps.Actor, a User, or None (public self check-in)."""
    user = getattr(actor, "user", actor)  # Actor wraps the login User
    safe_changes = None
    if changes:
        safe_changes = {k: v if isinstance(v, dict) else _jsonable(v) for k, v in changes.items()}
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            user_email=user.email if user else None,
            actor_name=(getattr(actor, "name", None) or getattr(actor, "full_name", None)) if actor else None,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            changes=safe_changes,
        )
    )
