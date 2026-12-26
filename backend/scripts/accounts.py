"""Create and manage accounts.

    python scripts/accounts.py add --email a@amrita.edu --name "A Student" --role student --department CSE --batch 2024
    python scripts/accounts.py import people.csv --passwords passwords.csv
    python scripts/accounts.py reset a@amrita.edu
    python scripts/accounts.py disable a@amrita.edu
    python scripts/accounts.py enable a@amrita.edu

A CSV needs the columns email, full_name and role, and may have department_code, regulation_year,
batch_year and section.
Every new account gets its own random password. People change it under their name in the website.
"""

import argparse
import asyncio
import csv
import secrets
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import BaseModel, EmailStr, Field, ValidationError, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_engine, get_sessionmaker
from app.core.redis import get_redis
from app.core.security import end_sessions, hash_password
from app.models import AuditLog, User
from app.schemas.auth import Role


class Person(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=255)
    role: Role
    department_code: str | None = Field(default=None, max_length=20)
    regulation_year: str | None = Field(default=None, pattern=r"^20\d{2}$")
    batch_year: int | None = Field(default=None, ge=2000, le=2100)
    section: str | None = Field(default=None, pattern=r"^[A-Z]$")

    @field_validator("*", mode="before")
    @classmethod
    def tidy(cls, value: Any) -> Any:
        """Empty cells of a spreadsheet mean nothing was given."""
        return (value.strip() or None) if isinstance(value, str) else value


async def _find(db: AsyncSession, email: str) -> User | None:
    found: User | None = await db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    return found


async def add(db: AsyncSession, people: list[Person]) -> dict[str, str]:
    """The new accounts with their passwords. Accounts that exist are left as they are."""
    passwords: dict[str, str] = {}
    for person in people:
        email = person.email.lower()
        if email in passwords or await _find(db, email):
            continue
        passwords[email] = secrets.token_urlsafe(12)
        details = person.model_dump() | {"email": email}
        if person.department_code:
            details["department_code"] = person.department_code.upper()
        user = User(**details, hashed_password=await asyncio.to_thread(hash_password, passwords[email]))
        db.add(user)
        await db.flush()
        db.add(AuditLog(action="user.created", entity_type="user", entity_id=user.id))
    await db.commit()
    return passwords


async def change(db: AsyncSession, email: str, action: str) -> str | None:
    """Reset, disable or enable an account. Signs it out everywhere. Returns the new password after a reset."""
    user = await _find(db, email)
    if user is None:
        raise SystemExit(f"There is no account for {email}")
    password = secrets.token_urlsafe(12) if action == "reset" else None
    if password:
        user.hashed_password = hash_password(password)
    else:
        user.is_active = action == "enable"
    done = {"reset": "password_reset", "disable": "disabled", "enable": "enabled"}[action]
    db.add(AuditLog(action=f"user.{done}", entity_type="user", entity_id=user.id))
    await db.commit()
    await end_sessions(user.id)
    return password


def read_people(path: Path) -> list[Person]:
    people, problems = [], []
    with path.open(encoding="utf-8-sig", newline="") as file:
        for number, row in enumerate(csv.DictReader(file), 2):
            try:
                people.append(Person.model_validate(row))
            except ValidationError as error:
                fields = ", ".join(str(item["loc"][0]) for item in error.errors())
                problems.append(f"Line {number}: check {fields}")
    if problems:
        raise SystemExit("Nothing was added.\n" + "\n".join(problems))
    return people


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("add")
    for name in ("email", "name", "role"):
        one.add_argument(f"--{name}", required=True)
    for name in ("department", "regulation", "batch", "section"):
        one.add_argument(f"--{name}")
    many = commands.add_parser("import")
    many.add_argument("file", type=Path)
    many.add_argument("--passwords", type=Path, required=True, help="New file for the passwords. Delete it afterwards")
    for name in ("reset", "disable", "enable"):
        commands.add_parser(name).add_argument("email")
    options = parser.parse_args()
    async with get_sessionmaker()() as db:
        if options.command == "add":
            try:
                person = Person(
                    email=options.email, full_name=options.name, role=options.role, department_code=options.department,
                    regulation_year=options.regulation, batch_year=options.batch, section=options.section,
                )  # fmt: skip
            except ValidationError as error:
                raise SystemExit("\n".join(f"{item['loc'][0]}: {item['msg']}" for item in error.errors())) from None
            made = await add(db, [person])
            print(
                "\n".join(f"{email} {password}" for email, password in made.items()) or "That account already exists."
            )
        elif options.command == "import":
            people = read_people(options.file)
            # Opened first and never overwritten, so passwords cannot be lost.
            with options.passwords.open("x", encoding="utf-8", newline="") as file:
                made = await add(db, people)
                csv.writer(file).writerows([("email", "password"), *made.items()])
            print(f"{len(made)} accounts added, {len(people) - len(made)} already there.")
        else:
            password = await change(db, options.email, options.command)
            print(f"New password: {password}" if password else f"Done: {options.command}d.")
    await get_redis().aclose()
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
