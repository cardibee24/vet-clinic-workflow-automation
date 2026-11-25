import enum
from datetime import datetime

from sqlalchemy import Enum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class UserRole(str, enum.Enum):
    # Everyone who works at the clinic (the vet and their assistants) is a "vet":
    # full access on every device. The pet owner (client) is not a user at all -
    # the Owner model - and only does public self check-in and queue lookup.
    # Kept as an enum so a restricted role can be added later with one migration.
    VET = "vet"


def role_column() -> Enum:
    return Enum(UserRole, name="user_role", values_callable=lambda enum_cls: [e.value for e in enum_cls])


class User(Base, UUIDPKMixin, TimestampMixin):
    """A login account for a clinic device. In a small clinic this is usually one
    shared login on the desk PC and room tablets; who is actually working is
    recorded separately with StaffMember ("Working as")."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(nullable=False, unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(nullable=False)
    full_name: Mapped[str] = mapped_column(nullable=False)
    role: Mapped[UserRole] = mapped_column(role_column(), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    # Tokens issued before this moment are rejected (set on password change/reset).
    password_changed_at: Mapped[datetime | None] = mapped_column(nullable=True)
