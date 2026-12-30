"""One page of the college site with all its text, found by words that only that page has."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampusChunk, Document
from app.schemas.auth import CurrentUser
from app.services.rbac import reader_scope

Lines = list[tuple[int, str]]
# The School of Agriculture keeps its own copies of these pages.
OTHER_SCHOOL = "School of Agriculture%"


async def read(db: AsyncSession, user: CurrentUser, *marks: str) -> tuple[Document, Lines] | None:
    """The newest page the reader may open that has all the marks, line by line with page numbers."""
    having = [
        Document.id.in_(select(CampusChunk.document_id).where(CampusChunk.content.contains(mark, autoescape=True)))
        for mark in marks
    ]
    document = await db.scalar(
        select(Document)
        .where(reader_scope(user), *having)
        .order_by(Document.title.like(OTHER_SCHOOL), Document.created_at.desc())
        .limit(1)
    )
    if document is None:
        return None
    rows = await db.execute(
        select(CampusChunk.page_number, CampusChunk.content)
        .where(CampusChunk.document_id == document.id)
        .order_by(CampusChunk.page_number, CampusChunk.id)
    )
    return document, [(page, " ".join(line.split())) for page, text in rows for line in text.splitlines()]
