import uuid

from pydantic import BaseModel, Field, field_validator


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class ServiceCreate(BaseModel):
    name: str = Field(min_length=1)
    category: str | None = None
    price_cents: int = Field(ge=0)
    active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is required")
        return v.strip()


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    category: str | None = None
    price_cents: int | None = Field(default=None, ge=0)
    active: bool | None = None


class ServiceOut(BaseModel):
    id: uuid.UUID
    name: str
    category: str | None
    price_cents: int
    active: bool

    model_config = {"from_attributes": True}


class MedicationCreate(BaseModel):
    name: str = Field(min_length=1)
    generic_name: str | None = None
    form: str | None = None
    strength: str | None = None
    price_cents: int | None = Field(default=None, ge=0)
    active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is required")
        return v.strip()

    @field_validator("generic_name", "form", "strength")
    @classmethod
    def _optional(cls, v: str | None) -> str | None:
        return _clean(v)


class MedicationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    generic_name: str | None = None
    form: str | None = None
    strength: str | None = None
    price_cents: int | None = Field(default=None, ge=0)
    active: bool | None = None


class MedicationOut(BaseModel):
    id: uuid.UUID
    name: str
    generic_name: str | None
    form: str | None
    strength: str | None
    price_cents: int | None
    active: bool

    model_config = {"from_attributes": True}


class CsvImportRequest(BaseModel):
    csv: str
    # Default is a preview: nothing is saved until the client re-sends with dry_run=false.
    dry_run: bool = True


class ImportRowError(BaseModel):
    row: int  # 1-based spreadsheet row (header is row 1)
    message: str


class ImportResult(BaseModel):
    dry_run: bool
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[ImportRowError] = []
    notes: list[str] = []


class PrescriptionItemCreate(BaseModel):
    medication_id: uuid.UUID | None = None
    # Custom item (not in the formulary): name is required, price is the vet's own.
    name: str | None = None
    unit_price_cents: int | None = Field(default=None, ge=0)
    dose: str | None = None
    frequency: str | None = None
    duration: str | None = None
    quantity: int = Field(default=1, ge=1, le=10000)
    instructions: str | None = None


class PrescriptionItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    unit_price_cents: int | None = Field(default=None, ge=0)
    dose: str | None = None
    frequency: str | None = None
    duration: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=10000)
    instructions: str | None = None


class PrescriptionItemOut(BaseModel):
    id: uuid.UUID
    appointment_id: uuid.UUID
    medication_id: uuid.UUID | None
    name: str
    dose: str | None
    frequency: str | None
    duration: str | None
    quantity: int
    unit_price_cents: int | None
    instructions: str | None

    model_config = {"from_attributes": True}
