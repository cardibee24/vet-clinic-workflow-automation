from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base
from app.models.mixins import TimestampMixin, UUIDPKMixin


class StaffMember(Base, UUIDPKMixin, TimestampMixin):
    """A person who works at the clinic (the vet, an assistant). Devices pick
    "who is working" once per shift (no PIN) so the audit log names a person
    rather than the shared login. Accountability, not authentication: it never
    changes what the device is allowed to do - that comes from the login's role."""

    __tablename__ = "staff_members"

    name: Mapped[str] = mapped_column(nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")
    # Takes appointments: gets a calendar column and can be booked (the vet, not the reception assistant).
    bookable: Mapped[bool] = mapped_column(default=False, server_default="false")
