import uuid
from datetime import date

from pydantic import BaseModel, Field, field_validator

from app.models.pet import AllergyKind, AllergySeverity
from app.schemas.catalog import SafetyWarningOut


class PetCreate(BaseModel):
    name: str
    species: str
    breed: str | None = None
    date_of_birth: date | None = None
    allergies: str | None = None


class PetUpdate(BaseModel):
    name: str | None = None
    species: str | None = None
    breed: str | None = None
    date_of_birth: date | None = None
    allergies: str | None = None


class PetOut(BaseModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    species: str
    breed: str | None
    date_of_birth: date | None
    allergies: str | None = None
    medical_alerts: str | None = None

    model_config = {"from_attributes": True}


class AllergyCreate(BaseModel):
    allergen: str = Field(min_length=1, max_length=120)
    kind: AllergyKind = AllergyKind.OTHER
    severity: AllergySeverity = AllergySeverity.UNKNOWN
    reaction: str | None = Field(default=None, max_length=300)

    @field_validator("allergen")
    @classmethod
    def _allergen(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("allergen is required")
        return v.strip()


class AllergyUpdate(BaseModel):
    allergen: str | None = Field(default=None, min_length=1, max_length=120)
    kind: AllergyKind | None = None
    severity: AllergySeverity | None = None
    reaction: str | None = Field(default=None, max_length=300)


class AllergyOut(BaseModel):
    id: uuid.UUID
    pet_id: uuid.UUID
    allergen: str
    kind: AllergyKind
    severity: AllergySeverity
    reaction: str | None

    model_config = {"from_attributes": True}


class MedicationCheck(BaseModel):
    medication_id: uuid.UUID
    requires_acknowledgement: bool
    warnings: list[SafetyWarningOut]
