"""Usage: python -m app.cli create-user EMAIL [--role ADMIN|VIEWER]   (prompts for the password)"""
import argparse
import getpass
import sys

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from .db import SessionLocal
from .models import Role, User
from .schemas import Email
from .security import MIN_PASSWORD_LENGTH, hash_password


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    create = parser.add_subparsers(dest="command", required=True).add_parser("create-user")
    create.add_argument("email")
    create.add_argument("--role", choices=[r.value for r in Role], default=Role.ADMIN.value)
    args = parser.parse_args()
    try:
        email = TypeAdapter(Email).validate_python(args.email)
    except ValidationError:
        sys.exit("Invalid email address")
    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            sys.exit("User already exists")
        password = getpass.getpass(f"Password (min {MIN_PASSWORD_LENGTH} characters): ")
        if len(password) < MIN_PASSWORD_LENGTH:
            sys.exit("Password is too short")
        if password != getpass.getpass("Repeat password: "):
            sys.exit("Passwords do not match")
        db.add(User(email=email, password_hash=hash_password(password), role=Role(args.role)))
        db.commit()
    print(f"Created {args.role} user")


if __name__ == "__main__":
    main()
