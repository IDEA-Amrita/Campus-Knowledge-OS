from uuid import UUID

from pydantic import BaseModel

from app.schemas.common import Envelope


class CourseItem(BaseModel):
    id: UUID
    document_id: UUID
    course_code: str
    course_name: str
    lecture_hours: int | None
    tutorial_hours: int | None
    practical_hours: int | None
    credits: float | None
    course_type: str
    semester: int | None
    regulation_year: str
    department_code: str
    elective_group_id: str | None
    ltpc_anomaly: bool
    other_load: str | None
    other_load_page: int | None
    source_page: int | None


class CourseList(Envelope):
    items: list[CourseItem]
    total: int


class Prerequisite(BaseModel):
    code: str
    name: str | None


class Unit(BaseModel):
    title: str
    content: str
    page: int


class CourseDetail(CourseItem, Envelope):
    document_name: str
    source_url: str | None
    prerequisites_raw: str | None
    prerequisites: list[Prerequisite]
    units: list[Unit]
    # Objectives, outcomes, books and evaluation pattern, in printed order.
    sections: list[Unit]


class ElectiveGroup(BaseModel):
    name: str
    course_type: str
    courses: list[CourseItem]


class ElectiveList(Envelope):
    items: list[ElectiveGroup]


class Programme(BaseModel):
    department_code: str
    title: str
    regulation_years: list[str]


class ProgrammeList(Envelope):
    items: list[Programme]
