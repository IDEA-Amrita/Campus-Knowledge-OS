from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import Envelope

Average = Annotated[Decimal, Field(ge=0, le=10)]
Marks = Annotated[float, Field(ge=0, le=100)]


class GpaSource(BaseModel):
    document_id: UUID
    document_name: str
    page: int
    source_url: str | None = None


class GpaProgramme(BaseModel):
    code: str
    title: str
    regulations: list[str]


class GpaCourse(BaseModel):
    key: str
    code: str | None  # A place for an elective has none.
    name: str
    credits: float
    optional: bool = False  # Not part of the printed total of the semester.


class GpaPlan(Envelope):
    """The courses of a semester, and what is needed to work out an average for it."""

    programmes: list[GpaProgramme]
    programme: str | None = None  # Without a programme there is nothing else either.
    regulation: str | None = None
    semester: int | None = None
    semesters: list[int] = []
    courses: list[GpaCourse] = []
    ungraded: list[str] = []
    credits: float = 0
    choose: bool = False  # More courses are listed than a student takes.
    credits_before: float | None = None
    credits_of_degree: float | None = None
    grades: dict[str, float] = {}
    curriculum: GpaSource | None = None
    rules: GpaSource | None = None  # The page with the grade points.
    formula: GpaSource | None = None


class GpaRequest(BaseModel):
    programme: str | None = Field(default=None, max_length=40)
    regulation: str | None = Field(default=None, max_length=10)
    semester: int | None = Field(default=None, ge=1, le=10)
    grades: dict[str, str] = Field(default_factory=dict, max_length=40)  # By the key of the course.
    marks: dict[str, Marks] = Field(default_factory=dict, max_length=40)
    cgpa: Average | None = None
    credits_before: Annotated[Decimal, Field(ge=0, le=400)] | None = None
    target: Average | None = None


class GpaTarget(BaseModel):
    wanted: float
    needed: float  # The SGPA of this semester. More than 10 can't be reached.
    best: float
    grade: str | None
    later: float | None


class GpaLine(BaseModel):
    key: str
    name: str
    credits: float
    grade: str
    points: float
    product: float


class GpaResult(Envelope):
    lines: list[GpaLine]
    missing: list[str]
    estimated: bool
    sgpa: float | None = None
    cgpa: float | None = None
    target: GpaTarget | None = None
    # The equations with the numbers in them, in the order in which they are worked out.
    steps: list[str]
