from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.audit import AuditLog
from app.schemas.user import AuditLogOut

router = APIRouter()


@router.get("", response_model=list[AuditLogOut])
def list_audit_logs(
    entity_type: str | None = None,
    entity_id: str | None = None,
    actor_name: str | None = None,
    since: datetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> list[AuditLog]:
    stmt = select(AuditLog).order_by(AuditLog.at.desc())
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if actor_name:
        stmt = stmt.where(AuditLog.actor_name == actor_name)
    if since:
        stmt = stmt.where(AuditLog.at >= since)
    return list(db.execute(stmt.limit(limit).offset(offset)).scalars().all())
