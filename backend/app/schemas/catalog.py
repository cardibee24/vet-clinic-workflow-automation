import uuid
from datetime import datetime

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
    ingredient: str | None = None
    drug_class: str | None = None
    unsafe_species: list[str] | None = None
    safety_note: str | None = None
    safety_verified: bool | None = None
    reorder_level: int | None = Field(default=None, ge=0)
    # Setting a starting quantity is what turns stock tracking on for this drug.
    stock_quantity: int | None = Field(default=None, ge=0)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name is required")
        return v.strip()

    @field_validator("unsafe_species")
    @classmethod
    def _species(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else sorted({s.strip().lower() for s in v if s.strip()})

    @field_validator("generic_name", "form", "strength", "ingredient", "drug_class", "safety_note")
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
    ingredient: str | None = None
    drug_class: str | None = None
    unsafe_species: list[str] | None = None
    safety_note: str | None = None
    safety_verified: bool | None = None
    reorder_level: int | None = Field(default=None, ge=0)

    @field_validator("unsafe_species")
    @classmethod
    def _species(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else sorted({s.strip().lower() for s in v if s.strip()})


class MedicationOut(BaseModel):
    id: uuid.UUID
    name: str
    generic_name: str | None
    form: str | None
    strength: str | None
    price_cents: int | None
    active: bool
    ingredient: str | None = None
    drug_class: str | None = None
    unsafe_species: list[str] = []
    safety_note: str | None = None
    safety_verified: bool = False
    stock_quantity: int | None = None
    reorder_level: int | None = None
    low_stock: bool = False

    model_config = {"from_attributes": True}


class StockAdjust(BaseModel):
    """Restock (+), waste or correction (-), or a recount to an absolute quantity (`set_to`)."""

    delta: int | None = Field(default=None, ge=-100000, le=100000)
    set_to: int | None = Field(default=None, ge=0, le=1000000)
    reason: str = "restock"
    note: str | None = None


class StockMovementOut(BaseModel):
    id: uuid.UUID
    delta: int
    quantity_after: int
    reason: str
    appointment_id: uuid.UUID | None
    note: str | None
    actor_name: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class SafetyWarningOut(BaseModel):
    level: str
    code: str
    message: str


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
    # Required to prescribe past a danger warning (allergy / unsafe species).
    acknowledge_warnings: bool = False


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


class PrescriptionItemCreated(PrescriptionItemOut):
    warnings: list[SafetyWarningOut] = []
