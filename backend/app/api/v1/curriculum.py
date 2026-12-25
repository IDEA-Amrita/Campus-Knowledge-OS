from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import Select, func, or_, select

from app.api.deps import DB, User
from app.api.v1.chat import chat
from app.core.exceptions import AppError
from app.models import CurriculumCourse, CurriculumPrerequisite, Document
from app.schemas.auth import CurrentUser
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.curriculum import (
    CourseDetail,
    CourseItem,
    CourseList,
    ElectiveGroup,
    ElectiveList,
    Prerequisite,
    Programme,
    ProgrammeList,
    Unit,
)
from app.services.lookup_service import course_passages, programme_titles
from app.services.rbac import reader_scope

router = APIRouter(prefix="/curriculum", tags=["curriculum"])
CourseType = Literal["core", "PE", "NPE", "audit", "mandatory", "project"]


def _allowed(user: CurrentUser, *columns: Any) -> Select[Any]:
    return (
        select(*(columns or (CurriculumCourse,)))
        .join(Document, Document.id == CurriculumCourse.document_id)
        .where(reader_scope(user))
    )


def _item(course: CurriculumCourse) -> CourseItem:
    return CourseItem.model_validate(course, from_attributes=True)


@router.post("/query", response_model=ChatResponse)
async def query(request: Request, db: DB, user: User, body: ChatRequest) -> Response | ChatResponse:
    return await chat(request, db, user, body)


@router.get("/programmes")
async def programmes(request: Request, db: DB, user: User) -> ProgrammeList:
    titles = await programme_titles(db, user)
    items = [
        Programme(department_code=code, title=max(years.items())[1], regulation_years=sorted(years, reverse=True))
        for code, years in titles.items()
    ]
    items.sort(key=lambda item: item.title)
    return ProgrammeList(items=items, request_id=request.state.request_id)


@router.get("/courses")
async def courses(
    request: Request,
    db: DB,
    user: User,
    regulation_year: str | None = None,
    department_code: str | None = None,
    semester: Annotated[int | None, Query(ge=1, le=12)] = None,
    course_type: CourseType | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CourseList:
    course, statement = CurriculumCourse, _allowed(user)
    wanted = {
        "regulation_year": regulation_year,
        "department_code": department_code,
        "semester": semester,
        "course_type": course_type,
    }
    for name, value in wanted.items():
        if value is not None:
            statement = statement.where(getattr(course, name) == value)
    if search and (term := search.strip()):
        code = term.replace(" ", "").upper()
        statement = statement.where(
            or_(
                course.course_code.startswith(code, autoescape=True),
                course.course_name.icontains(term, autoescape=True),
                func.word_similarity(term, course.course_name) > 0.6,
            )
        )
    total = await db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = await db.scalars(
        statement.order_by(
            course.department_code, course.regulation_year.desc(), course.semester.nulls_last(), course.source_page
        )
        .order_by(course.course_code)
        .limit(limit)
        .offset(offset)
    )
    return CourseList(items=[_item(row) for row in rows], total=total, request_id=request.state.request_id)


@router.get("/courses/{code}")
async def course_detail(
    request: Request,
    db: DB,
    user: User,
    code: str,
    regulation_year: str | None = None,
    department_code: str | None = None,
) -> CourseDetail:
    course = CurriculumCourse
    statement = _allowed(user, course, Document).where(course.course_code == code.upper())
    if regulation_year:
        statement = statement.where(course.regulation_year == regulation_year)
    if department_code:
        statement = statement.where(course.department_code == department_code)
    own = course.department_code == (user.department_code or "")
    row = (await db.execute(statement.order_by(own.desc(), course.regulation_year.desc()).limit(1))).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "That course isn't in the curricula you can open")
    found, document = row.CurriculumCourse, row.Document
    links = await db.execute(
        select(CurriculumPrerequisite.prerequisite_code, course.course_name)
        .outerjoin(course, course.id == CurriculumPrerequisite.prerequisite_id)
        .where(CurriculumPrerequisite.course_id == found.id)
    )
    units: list[Unit] = []
    sections: list[Unit] = []
    for chunk in await course_passages(db, found.id):
        # The first line repeats the course; the second is the heading.
        _, title, content = [*chunk.content.split("\n", 2), "", ""][:3]
        parts = units if chunk.chunk_type == "syllabus_unit" else sections
        if chunk.metadata_json["part"] == "prerequisites":
            continue
        if parts and parts[-1].title == title:  # It goes on over the next page.
            parts[-1].content = f"{parts[-1].content}\n{content}".strip()
        else:
            parts.append(Unit(title=title, content=content, page=chunk.page_number))
    return CourseDetail(
        **_item(found).model_dump(),
        document_name=document.title or document.filename,
        source_url=document.source_url,
        prerequisites_raw=found.prerequisites_raw,
        prerequisites=[Prerequisite(code=item, name=name) for item, name in links],
        units=units,
        sections=sections,
        request_id=request.state.request_id,
    )


@router.get("/electives")
async def electives(
    request: Request,
    db: DB,
    user: User,
    department_code: str,
    regulation_year: str,
    group_type: Literal["PE", "NPE"] | None = None,
) -> ElectiveList:
    course = CurriculumCourse
    statement = _allowed(user).where(
        course.department_code == department_code,
        course.regulation_year == regulation_year,
        course.elective_group_id.is_not(None),
    )
    if group_type:
        statement = statement.where(course.course_type == group_type)
    groups: dict[tuple[str, str], list[CourseItem]] = {}
    for row in await db.scalars(statement.order_by(course.source_page, course.course_code)):
        groups.setdefault((row.elective_group_id or "", row.course_type), []).append(_item(row))
    items = [ElectiveGroup(name=name, course_type=kind, courses=found) for (name, kind), found in groups.items()]
    return ElectiveList(items=items, request_id=request.state.request_id)
