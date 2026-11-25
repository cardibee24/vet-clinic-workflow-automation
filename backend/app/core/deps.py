import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import aware_utc
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.staff import StaffMember
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the logged-in login account from the bearer token."""
    if credentials is None:
        raise _unauthorized()

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
        issued_at = int(payload["iat"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise _unauthorized()

    user = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None or not user.is_active:
        raise _unauthorized()
    if user.password_changed_at is not None and issued_at < int(aware_utc(user.password_changed_at).timestamp()):
        raise _unauthorized()  # token predates a password change/reset

    return user


@dataclass
class Actor:
    """Who is doing this request: the device's login account plus, when someone
    picked their name under "Working as", that person. The audit log records `name`."""

    user: User
    name: str
    staff_id: uuid.UUID | None = None

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def email(self) -> str:
        return self.user.email


def get_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Actor:
    # get_current_user already validated the token, so decoding again is safe.
    payload = decode_access_token(credentials.credentials)
    staff_id = payload.get("staff_id")
    if not staff_id:
        return Actor(user=user, name=user.full_name)

    try:
        staff = db.get(StaffMember, uuid.UUID(staff_id))
    except ValueError:
        raise _unauthorized()
    if staff is None or not staff.is_active:
        raise _unauthorized()
    return Actor(user=user, name=staff.name, staff_id=staff.id)
