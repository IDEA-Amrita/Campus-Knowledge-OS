from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import Envelope
from app.schemas.pyq import QuestionItem


class StudyPart(BaseModel):
    """One topic to study. Its key names it in the other requests."""

    key: str
    name: str
    covers: list[str]
    unit: int | None
    done: bool
    planned_for: date | None


class StudyTask(BaseModel):
    key: str
    # Empty for an official exam, which nobody can change here.
    update_id: UUID | None
    kind: Literal["evaluation", "assignment", "exam"]
    subject: str
    title: str
    course: str | None
    due: date
    at: str | None
    venue: str | None
    details: str | None
    posted_by: str
    # Added by the student for themselves. Nobody else sees it.
    private: bool
    # No topics were posted, so the whole syllabus is planned.
    unsaid: bool
    parts: list[StudyPart]


class StudyStep(BaseModel):
    task: str
    # Without a part it is the last day before the test, for revision and one whole paper.
    part: str | None


class StudyDay(BaseModel):
    day: date
    steps: list[StudyStep]


class StudyBoard(Envelope):
    today: date
    tasks: list[StudyTask]
    days: list[StudyDay]
    # Planned for an earlier day and not finished, so they were moved.
    moved: list[str]
    needs_section: bool


class PartTick(BaseModel):
    task: str = Field(min_length=1, max_length=300)
    part: str = Field(min_length=1, max_length=300)
    done: bool


class PracticeList(Envelope):
    # The name of the paper when the questions are one whole paper.
    paper: str | None
    items: list[QuestionItem]


class SolutionText(Envelope):
    question_id: UUID
    # Written by a model, because the papers hold no answers.
    text: str
    # What the reader has to know first, such as a figure the model could not see.
    notes: list[str]
