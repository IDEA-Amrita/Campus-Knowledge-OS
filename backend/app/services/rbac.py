"""Which documents a user may see. Every search starts from this list."""

import re
from collections.abc import Sequence
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Document, Notice
from app.schemas.auth import CurrentUser

DocType = Literal["curriculum", "notice", "pyq", "campus"]


def degree_code(user: CurrentUser) -> str | None:
    """MTECH for "MTECH-DATA-SCIENCE". The short codes, such as CSE, belong to the B.Tech programmes."""
    if not user.department_code:
        return None
    found = re.match(r"(MTECH|IMSC|MSC|BSC|BSW|MSW|BA|MA|PHD|PGD)(?:-|$)", user.department_code)
    return found[1] if found else "BTECH"


def _addressed_to(user: CurrentUser, notice: Any) -> ColumnElement[bool]:
    """A notice for some batches or degrees reaches only those students. Staff see what their role allows."""
    if user.role != "student":
        return true()

    def open_to(name: str, value: Any) -> ColumnElement[bool]:
        limit = notice.audience_scope[name]
        nobody_named = func.coalesce(func.jsonb_array_length(limit), 0) == 0
        return nobody_named if value is None else or_(nobody_named, limit.contains([value]))

    return and_(open_to("batch_years", user.batch_year), open_to("degrees", degree_code(user)))


def reader_scope(user: CurrentUser, notices: Sequence[str] = ("active",)) -> ColumnElement[bool]:
    """Documents this user may read. Unapproved and replaced notices are hidden from everyone."""
    notice = aliased(Notice)  # Its own name, so queries that also read notices keep theirs.
    live = select(notice.id).where(
        notice.document_id == Document.id, notice.status.in_(notices), _addressed_to(user, notice)
    )
    published = or_(Document.doc_type != "notice", live.correlate(Document).exists())
    if user.role == "platform_admin":
        return and_(Document.status == "indexed", published)
    departments: ColumnElement[bool] = Document.permitted_departments.is_(None)
    if user.department_code:
        departments = or_(departments, Document.permitted_departments.contains([user.department_code]))
    return and_(Document.status == "indexed", published, Document.permitted_roles.contains([user.role]), departments)


def manager_scope(user: CurrentUser) -> ColumnElement[bool]:
    """Documents an account may manage, in any state: all, those of the department, or those a teacher added."""
    if user.role == "platform_admin":
        return Document.id.is_not(None)
    if user.role == "faculty":
        return Document.uploaded_by == user.id
    if user.role != "department_admin" or not user.department_code:
        return Document.id.is_(None)
    return Document.permitted_departments == [user.department_code]


async def get_permitted_document_ids(
    db: AsyncSession, user: CurrentUser, doc_type: DocType | None = None
) -> list[UUID]:
    query = select(Document.id).where(reader_scope(user))
    if doc_type:
        query = query.where(Document.doc_type == doc_type)
    return list((await db.execute(query)).scalars())
