import enum
import uuid
from datetime import date

from sqlalchemy import Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class Pet(Base, UUIDPKMixin, TimestampMixin):
    __tablename__ = "pets"

    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("owners.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(nullable=False)
    species: Mapped[str] = mapped_column(nullable=False)
    breed: Mapped[str | None] = mapped_column(nullable=True)
    date_of_birth: Mapped[date | None] = mapped_column(nullable=True)
    allergies: Mapped[str | None] = mapped_column(nullable=True)
    medical_alerts: Mapped[str | None] = mapped_column(nullable=True)


class AllergyKind(str, enum.Enum):
    DRUG = "drug"
    FOOD = "food"
    ENVIRONMENTAL = "environmental"
    OTHER = "other"


class AllergySeverity(str, enum.Enum):
    UNKNOWN = "unknown"
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


def _enum_col(enum_cls: type[enum.Enum], name: str) -> Enum:
    return Enum(enum_cls, name=name, values_callable=lambda e: [m.value for m in e])


class PetAllergy(Base, UUIDPKMixin, TimestampMixin):
    """One structured allergy on a pet. `allergen` is what safety checks match against
    a drug's name / generic name / ingredient / class, so write it as the substance
    ("penicillin", "chicken"), not a sentence. The free-text `Pet.allergies` column is
    kept for old data only; checks read this table."""

    __tablename__ = "pet_allergies"

    pet_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pets.id", ondelete="CASCADE"), nullable=False, index=True)
    allergen: Mapped[str] = mapped_column(nullable=False)
    kind: Mapped[AllergyKind] = mapped_column(
        _enum_col(AllergyKind, "allergy_kind"), nullable=False, default=AllergyKind.OTHER,
        server_default=AllergyKind.OTHER.value,
    )
    severity: Mapped[AllergySeverity] = mapped_column(
        _enum_col(AllergySeverity, "allergy_severity"), nullable=False, default=AllergySeverity.UNKNOWN,
        server_default=AllergySeverity.UNKNOWN.value,
    )
    reaction: Mapped[str | None] = mapped_column(nullable=True)
