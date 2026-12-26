from datetime import datetime

from sqlalchemy import CheckConstraint, SmallInteger, String, false, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Identified

ROLES = ("student", "faculty", "department_admin", "platform_admin")


class User(Identified, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint(f"role IN {ROLES}", name="role"),)

    email: Mapped[str] = mapped_column(String(255), unique=True)
    full_name: Mapped[str] = mapped_column(String(255))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(50), index=True)
    department_code: Mapped[str | None] = mapped_column(String(20), index=True)
    regulation_year: Mapped[str | None] = mapped_column(String(10))
    batch_year: Mapped[int | None] = mapped_column(SmallInteger)
    section: Mapped[str | None] = mapped_column(String(10))
    # A student who may post updates to their own class.
    is_class_rep: Mapped[bool] = mapped_column(server_default=false())
    is_active: Mapped[bool] = mapped_column(server_default=true())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
