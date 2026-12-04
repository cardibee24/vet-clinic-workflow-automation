"""Create a device login.

    python -m scripts.create_login frontdesk@clinic.com "Front desk"   # prompts for a password

A login is what a device (desk PC, room iPad) signs in with; every login has full
(vet) access. Staff names for the audit log are managed on the Staff page.
"""

import argparse
import getpass
import sys

from sqlalchemy import func, select

from app.core.clock import utc_now
from app.core.security import MAX_PASSWORD_BYTES, hash_password
from app.db.session import SessionLocal
from app.models.user import User, UserRole
from app.schemas.user import MIN_PASSWORD_LENGTH


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("full_name")
    args = parser.parse_args()
    email = args.email.strip().lower()

    with SessionLocal() as db:
        if db.execute(select(User.id).where(func.lower(User.email) == email)).first() is not None:
            print("Login already exists.", file=sys.stderr)
            return 1
        password = getpass.getpass(f"Password (min {MIN_PASSWORD_LENGTH} chars): ")
        if len(password) < MIN_PASSWORD_LENGTH or password != getpass.getpass("Repeat password: "):
            print("Password too short or doesn't match.", file=sys.stderr)
            return 1
        if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
            print(f"Password too long (max {MAX_PASSWORD_BYTES} bytes).", file=sys.stderr)
            return 1
        db.add(
            User(
                email=email,
                full_name=args.full_name,
                role=UserRole.VET,
                hashed_password=hash_password(password),
                password_changed_at=utc_now(),
            )
        )
        db.commit()
    print(f"Created login {email}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
