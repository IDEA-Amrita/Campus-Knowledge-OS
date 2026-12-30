"""Where the curriculum teaches a topic."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import CurriculumChunk, CurriculumCourse, Document
from app.schemas.auth import CurrentUser
from app.services.lookup_service import Found, evidence_from
from app.services.pyq_service import names_of
from app.services.rbac import reader_scope


async def not_in_papers(db: AsyncSession, user: CurrentUser, topic: str, course: str | None) -> Found | None:
    """For a topic that no past question names: the unit that teaches it. None when it isn't in the curriculum either,
    because the words may then mean something else."""
    item, chunk = CurriculumCourse, CurriculumChunk
    query = (
        select(item, chunk, Document)
        .join(chunk, chunk.course_id == item.id)
        .join(Document, Document.id == item.document_id)
        .where(reader_scope(user), chunk.metadata_json["part"].as_string().in_(("unit", "syllabus")))
        .options(defer(chunk.embedding))
        .order_by(item.regulation_year.desc(), item.semester.nulls_last(), chunk.page_number)
    )
    query = query.where(item.department_code == user.department_code) if user.department_code else query
    if user.regulation_year:
        query = query.where(item.regulation_year == user.regulation_year)
    if course:
        query = query.where(func.lower(item.course_name) == course.lower())
    for name in names_of(topic):
        words = func.phraseto_tsquery("english", name)
        row = (await db.execute(query.where(chunk.search.op("@@")(words)).limit(1))).first()
        if row is None:
            continue
        taught, passage, document = row._tuple()
        unit = passage.metadata_json.get("unit_number")
        where = f"unit {unit} of " if unit else ""
        said = (
            f"None of the past papers I have names {topic}. It is taught in {where}**{taught.course_name}** "
            f"({taught.course_code}) [1], so it can still be asked."
        )
        content = f"{taught.course_code} {taught.course_name}\n{passage.content}"
        evidence = [evidence_from(document, passage.page_number, f"{taught.course_code} syllabus", content)]
        choices = [f"Teach me {topic}", f"Important topics for {taught.course_name}"]
        return Found(evidence, said, settled=True, computed=True, choices=choices)
    return None
