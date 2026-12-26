"""Create the development accounts, one or more for each role. Safe to run again."""

import asyncio
import sys
from itertools import zip_longest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_engine, get_sessionmaker
from app.core.security import hash_password
from app.models import User

PASSWORD = "CampusOS@123"  # noqa: S105 - published development password
ACCOUNTS: list[tuple[str | int | bool | None, ...]] = [
    ("student.cse@amrita.edu", "CSE Student", "student", "CSE", "2023", 2024),
    ("student.ece@amrita.edu", "ECE Student", "student", "ECE", "2023", 2024),
    ("student.cseb@amrita.edu", "CSE B Student", "student", "CSE", "2023", 2025, "B"),
    ("rep.cseb@amrita.edu", "CSE B Representative", "student", "CSE", "2023", 2025, "B", True),
    ("faculty.cse@amrita.edu", "CSE Faculty", "faculty", "CSE", "2023", None),
    ("deptadmin.cse@amrita.edu", "CSE Administrator", "department_admin", "CSE", None, None),
    ("admin@amrita.edu", "Platform Administrator", "platform_admin", None, None, None),
]


async def seed(db: AsyncSession) -> int:
    columns = (
        "email",
        "full_name",
        "role",
        "department_code",
        "regulation_year",
        "batch_year",
        "section",
        "is_class_rep",
    )
    password = hash_password(PASSWORD)
    rows = [
        {
            **dict(zip_longest(columns, account)),
            "is_class_rep": len(account) == len(columns),
            "hashed_password": password,
        }
        for account in ACCOUNTS
    ]
    added = await db.scalars(insert(User).values(rows).on_conflict_do_nothing().returning(User.id))
    count = len(added.all())
    await db.commit()
    return count


async def main() -> None:
    if get_settings().app_env == "production":
        raise SystemExit("These accounts use a published password and are for development only.")
    async with get_sessionmaker()() as db:
        added = await seed(db)
    await get_engine().dispose()
    print(f"{added} accounts added, {len(ACCOUNTS) - added} already there.")


if __name__ == "__main__":
    asyncio.run(main())
