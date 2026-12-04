"""Exam / surgery rooms: each gets its own column on the calendar."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.models.appointment import Appointment
from app.models.clinic import Room
from app.services.audit import diff, record_audit

router = APIRouter()


class RoomCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class RoomUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    active: bool | None = None


class RoomOut(BaseModel):
    id: uuid.UUID
    name: str
    active: bool

    model_config = {"from_attributes": True}


def _name_taken(db: Session, name: str, except_id: uuid.UUID | None = None) -> bool:
    stmt = select(Room.id).where(func.lower(Room.name) == name.lower())
    if except_id is not None:
        stmt = stmt.where(Room.id != except_id)
    return db.execute(stmt).first() is not None


@router.get("", response_model=list[RoomOut])
def list_rooms(db: Session = Depends(get_db), actor: Actor = Depends(get_actor)) -> list[Room]:
    return list(db.execute(select(Room).order_by(Room.name)).scalars().all())


@router.post("", response_model=RoomOut, status_code=status.HTTP_201_CREATED)
def create_room(body: RoomCreate, db: Session = Depends(get_db), actor: Actor = Depends(get_actor)) -> Room:
    name = body.name.strip()
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Name is required")
    if _name_taken(db, name):
        raise HTTPException(status.HTTP_409_CONFLICT, f"A room named '{name}' already exists")
    room = Room(name=name)
    db.add(room)
    db.flush()
    record_audit(db, actor, "create", "room", room.id, {"name": name})
    return room


@router.patch("/{room_id}", response_model=RoomOut)
def update_room(
    room_id: uuid.UUID, body: RoomUpdate, db: Session = Depends(get_db), actor: Actor = Depends(get_actor)
) -> Room:
    room = db.get(Room, room_id)
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Room not found")
    updates = body.model_dump(exclude_unset=True)
    if "name" in updates:
        updates["name"] = (updates["name"] or "").strip()
        if not updates["name"]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Name is required")
        if _name_taken(db, updates["name"], room.id):
            raise HTTPException(status.HTTP_409_CONFLICT, f"A room named '{updates['name']}' already exists")
    if "active" in updates and updates["active"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "active cannot be empty")
    changes = diff(room, updates)
    for field, value in updates.items():
        setattr(room, field, value)
    if changes:
        record_audit(db, actor, "update", "room", room.id, changes)
    db.flush()
    return room


@router.delete("/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_room(room_id: uuid.UUID, db: Session = Depends(get_db), actor: Actor = Depends(get_actor)) -> None:
    room = db.get(Room, room_id)
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Room not found")
    if db.execute(select(Appointment.id).where(Appointment.room_id == room_id).limit(1)).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This room has appointments - mark it inactive instead")
    record_audit(db, actor, "delete", "room", room.id, {"name": room.name})
    db.delete(room)
    db.flush()
