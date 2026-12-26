"""Set a new password from the server's own terminal: `python -m app.reset_password <email>`."""

import sys
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.core.security import hash_password
from app.models import User
from app.schemas.auth import Credentials


def reset(db: Session, email: str, password: str) -> str | None:
    """Returns what is wrong, or None when the password was changed."""
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        return "No account has this email"
    try:
        Credentials(email=user.email, password=password)
    except ValidationError as error:
        return str(error.errors()[0]["msg"])
    user.password_hash = hash_password(password)
    db.commit()
    return None


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Give one email: python -m app.reset_password you@example.com")
    password = getpass("New password: ")
    if password != getpass("Again: "):
        sys.exit("The two passwords are not the same")
    with get_session_factory()() as db:
        if problem := reset(db, sys.argv[1], password):
            sys.exit(problem)
    print("The password is changed. Devices that are signed in stay so for up to seven days.")


if __name__ == "__main__":
    main()
