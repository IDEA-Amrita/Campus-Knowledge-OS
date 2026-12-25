"""Which documents a user may see. Every search starts from this list."""

from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document, Notice
from app.schemas.auth import CurrentUser

DocType = Literal["curriculum", "notice", "pyq", "campus"]


def reader_scope(user: CurrentUser) -> ColumnElement[bool]:
    """Documents this user may read. Unapproved and replaced notices are hidden from everyone."""
    published = or_(
        Document.doc_type != "notice",
        exists().where(Notice.document_id == Document.id, Notice.status == "active"),
    )
    if user.role == "platform_admin":
        return and_(Document.status == "indexed", published)
    departments: ColumnElement[bool] = Document.permitted_departments.is_(None)
    if user.department_code:
        departments = or_(departments, Document.permitted_departments.contains([user.department_code]))
    return and_(Document.status == "indexed", published, Document.permitted_roles.contains([user.role]), departments)


def manager_scope(user: CurrentUser) -> ColumnElement[bool]:
    """Documents an administrator may manage, in any state. Department administrators manage their own."""
    if user.role == "platform_admin":
        return Document.id.is_not(None)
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
