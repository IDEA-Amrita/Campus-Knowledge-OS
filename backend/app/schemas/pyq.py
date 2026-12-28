from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import Envelope

ExamKind = Literal["mid_semester", "end_semester", "lab_evaluation", "supplementary", "model", "other"]


class PaperItem(BaseModel):
    id: UUID
    document_id: UUID
    title: str
    subject_code: str | None
    subject_name: str
    branches: list[str]
    academic_year: int
    exam_type: ExamKind
    semester: int | None
    questions: int
    page_count: int | None
    source_url: str | None


class PaperList(Envelope):
    items: list[PaperItem]
    total: int


class Region(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float


class PageRegion(Region):
    page: int


class QuestionRegion(Region):
    # Where the question goes on when it is longer than its page.
    rest: list[PageRegion] = Field(default_factory=list)


class QuestionItem(BaseModel):
    id: UUID
    paper_id: UUID
    document_id: UUID
    number: str
    text: str
    marks: int | None
    is_or_alternative: bool
    has_diagram: bool
    # Read by OCR, so letters and symbols may be wrong.
    scanned: bool
    # Formulas may be wrong or missing in the text.
    check_original: bool = False
    topic: str | None
    unit_number: int | None
    page_number: int
    bbox: QuestionRegion | None
    subject_code: str | None
    subject_name: str
    branches: list[str]
    academic_year: int
    exam_type: ExamKind


class QuestionDetail(QuestionItem, Envelope):
    title: str
    page_count: int | None
    source_url: str | None
    # The syllabus the unit number refers to.
    units_from: str | None


class PaperSearch(BaseModel):
    query: str = Field(default="", max_length=300)
    subject: str | None = Field(default=None, max_length=255, description="A course code or the name of a course")
    branches: list[str] = Field(default_factory=list, max_length=20)
    year_from: int | None = Field(default=None, ge=1980, le=2100)
    year_to: int | None = Field(default=None, ge=1980, le=2100)
    exam_type: ExamKind | None = None
    unit_number: int | None = Field(default=None, ge=1, le=10)
    marks_min: int | None = Field(default=None, ge=1, le=100)
    marks_max: int | None = Field(default=None, ge=1, le=100)
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=1000)

    @model_validator(mode="after")
    def years_in_order(self) -> "PaperSearch":
        if self.year_from and self.year_to and self.year_from > self.year_to:
            self.year_from, self.year_to = self.year_to, self.year_from
        return self


class TopicCount(BaseModel):
    topic: str
    unit_number: int | None
    questions: int
    years: list[int]


class QuestionList(Envelope):
    items: list[QuestionItem]
    total: int
    # The course recognised in the words of the search, such as "deadlocks in dbms".
    subject: str | None = None
    # What was asked most often within the filters. Only given for one course.
    topics: list[TopicCount] = Field(default_factory=list)


class SubjectChoice(BaseModel):
    code: str | None
    name: str
    papers: int


class PaperChoices(Envelope):
    subjects: list[SubjectChoice]
    branches: list[str]
    years: list[int]
    papers: int
