from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.clock import utc_now
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit, client_ip
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models.staff import StaffMember
from app.models.user import User
from app.schemas.auth import LoginRequest, Token, UserOut
from app.schemas.staff import WorkingAsRequest, WorkingAsResponse
from app.schemas.user import PasswordChange
from app.services.audit import record_audit

router = APIRouter()


@router.post("/login", response_model=Token)
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)) -> Token:
    s = get_settings()
    email = body.email.strip().lower()
    # Limit by IP and, separately, by target account so one account can't be
    # brute-forced from many IPs.
    check_rate_limit(f"login-ip:{client_ip(request)}", s.LOGIN_RATE_LIMIT, s.LOGIN_RATE_WINDOW_SECONDS)
    check_rate_limit(f"login-acct:{email}", s.LOGIN_RATE_LIMIT, s.LOGIN_RATE_WINDOW_SECONDS)

    user = db.execute(select(User).where(func.lower(User.email) == email)).scalar_one_or_none()

    invalid_credentials = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect email or password",
    )
    if user is None or not user.is_active:
        raise invalid_credentials
    if not verify_password(body.password, user.hashed_password):
        raise invalid_credentials

    access_token = create_access_token(user_id=user.id)
    return Token(access_token=access_token)


@router.get("/me", response_model=UserOut)
def read_current_user(current_user: User = Depends(get_current_user)) -> User:
    return current_user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """Change the device login's password. Other sessions are signed out; log in again afterwards."""
    check_rate_limit(f"pwchange:{current_user.id}", 5, 300)
    if not verify_password(body.current_password, current_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    current_user.hashed_password = hash_password(body.new_password)
    current_user.password_changed_at = utc_now()
    record_audit(db, current_user, "change_password", "user", current_user.id)


@router.post("/working-as", response_model=WorkingAsResponse)
def working_as(
    body: WorkingAsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkingAsResponse:
    """Say who is working on this device (one tap per shift, no PIN).

    Returns a token that behaves exactly like the device's own, except the
    audit log names this person. Same permissions, same lifetime.
    """
    staff = db.get(StaffMember, body.staff_id)
    if staff is None or not staff.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Staff member not found")
    token = create_access_token(current_user.id, staff_id=staff.id)
    return WorkingAsResponse(access_token=token, staff_id=staff.id, name=staff.name)
