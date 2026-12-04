import uuid

from pydantic import BaseModel


class StaffOut(BaseModel):
    id: uuid.UUID
    name: str
    is_active: bool
    bookable: bool

    model_config = {"from_attributes": True}


class StaffCreate(BaseModel):
    name: str
    bookable: bool = False


class StaffUpdate(BaseModel):
    name: str | None = None
    is_active: bool | None = None
    bookable: bool | None = None


class WorkingAsRequest(BaseModel):
    staff_id: uuid.UUID


class WorkingAsResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    staff_id: uuid.UUID
    name: str
