"""Teaches a topic, sets practice questions and gives study advice, with the syllabus and real past questions beside it.

Documents hold no lessons, so a model writes them from what it knows, and the answer always says so. Everything about
the campus itself still comes from documents only.
"""

import asyncio
import hashlib
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import date

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.arithmetic import MOST_SHOWN, mistakes
from app.ai.grounded_generator import quotation
from app.ai.llm import LLMUnavailable, get_llm
from app.ai.plain_math import readable
from app.ai.prompts import REVIEWER, TUTOR
from app.core.redis import get_redis
from app.models import ChatMessage
from app.schemas.auth import CurrentUser
from app.schemas.chat import Answer, Citation, Lookup, Review
from app.services import pyq_service, study_service
from app.services.search_service import Evidence

log = structlog.get_logger()
INTENT = "tutor"
VERSION = 2  # Raise it when lessons are made differently, so older ones are not shown again.
REVIEW_SECONDS = 12  # The lesson can already be read while it is checked.
KEEP_SECONDS = 24 * 3600
LABEL = "*Written by AI to help you learn, not taken from a campus document. Check it against your notes.*"
UNSURE = "These steps did not add up when I calculated them again, so do not rely on them:"
BUSY = "The AI models that explain things are at their limit right now. Try again in a few minutes."
BUSY_BUT = f"{BUSY} Until then, this is what the syllabus and the question papers have on it:"
NO_PAST = "**I found no past question on this in the papers I have, so the examples here are made up for practice.**"
DOUBTED = "A second AI check doubts these points, so be careful with them:"
UNCHECKED = "No second AI was free to check these steps, so go through them carefully."
BROKEN_OFF = "The lesson broke off here. Ask me to continue it."
WORTH_KEEPING = 600  # Characters of a lesson that was not finished.
DIVIDER = "\n\n---\n\n"  # The app looks for sources only below the last one, because lessons hold code such as a[1].
MOST_QUESTIONS = 3
LAST_ANSWER = 5000  # Enough of the reply before to judge the answers to a quiz.


@dataclass
class Material:
    """What the campus documents have on the topic."""

    course: str | None = None
    unit: Evidence | None = None
    unit_number: int | None = None
    evidence: list[Evidence] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    rows: list[pyq_service.Row] = field(default_factory=list)
    outline: str = ""  # All units, when the whole course is the subject.
    often: str = ""  # What the papers ask most, when the whole course is the subject.


_PAST = re.compile(r"\b(?:pyqs?|(?:past|previous|old|last)\b.*\b(?:questions?|papers?|years?))\b", re.IGNORECASE)
_GENERAL = re.compile(
    r"(?:(?:overview|basics?|introduction|everything|all|whole|full|entire|course|subject|syllabus|exams?|examinations?"
    r"|preparation|prepare|prep|revision|plan|strategy|tips|crash|study|last|minute|quick|end|mid|semester|sem|term|topics?"
    r"|important|important topics|units?|of|the|for|to|and|how|tomorrow)\s*)+",
    re.IGNORECASE,
)
_QUIZ = re.compile(r"\b(?:quiz\w*|mcqs?|flash ?cards?|mock|practi[cs]e|test me)\b", re.IGNORECASE)


async def _material(db: AsyncSession, user: CurrentUser, wanted: Lookup, quiz: bool) -> Material:
    topic, course = (wanted.topic or "").strip(), (wanted.course or "").strip() or None
    if topic and not course:  # "Teach me dbms" names a course, not a topic.
        course = await pyq_service.course_named(db, user, topic)
        topic = "" if course else topic
    found = Material(course)
    # "I have a DBMS exam tomorrow and know nothing" is about all of it.
    subject = (course or "").lower()
    whole = bool(course) and (not topic or _GENERAL.fullmatch(topic) is not None or topic.lower() == subject)
    if topic and not quiz and not whole:  # Two numbered lists would make "answer question 2" unclear.
        names = study_service.names_in_papers(topic)
        found.rows = sorted(await pyq_service.about(db, user, names, course, MOST_QUESTIONS), key=pyq_service.clear)
        subjects = {row[1].subject_name for row in found.rows}
        if len(subjects) == 1:
            found.course = subjects.pop()
    if found.course:
        code = found.course if re.fullmatch(r"\d{2}[A-Z]{2,4}\d{3}[A-Z]?", found.course) else None
        units = await study_service.syllabus(db, user, code, found.course, user.department_code or "", user.batch_year)
        if whole:
            found.outline = "\n".join(
                f"Unit {unit.number}: " + ", ".join(dict.fromkeys(name for _, name in unit.printed))[:600]
                for unit in units
            )
            often = await pyq_service.listing(db, user, Lookup(tool="papers", course=course, about="important_topics"))
            if often.direct and not quiz:
                found.evidence, found.often = often.evidence, often.direct
            elif units and not quiz:
                found.evidence = [unit.source for unit in units]
            return found
        number = wanted.unit or (study_service.place(topic, units).unit if topic else None)
        if unit := next((unit for unit in units if unit.number == number), None):
            found.unit, found.unit_number = unit.source, unit.number
    found.evidence, found.lines = pyq_service.printed(found.rows)
    if found.unit:
        found.evidence.append(found.unit)
    return found


def _below(found: Material) -> str:
    """What the documents have, with its sources. No model has a say in it."""
    if found.often:
        return found.often
    if found.outline and found.evidence:
        marks = "".join(f"[{number}]" for number in range(1, len(found.evidence) + 1))
        return f"The full syllabus of {found.course} {marks}"
    parts = []
    if found.lines:
        parts.append("**Past exam questions on this**\n\n" + "\n".join(found.lines))
    if found.unit:
        parts.append(f"In your syllabus: {found.course}, unit {found.unit_number} [{len(found.evidence)}]")
    return "\n\n".join(parts)


def _prompt(question: str, message: str, history: Sequence[ChatMessage], about: str, found: Material) -> str:
    recent = list(history[-4:])
    said = []
    for item in recent:
        text = item.content.replace(LABEL, "").replace(NO_PAST, "").strip()
        if (item.evidence or {}).get(
            "citations"
        ):  # Lessons hold lines across themselves. The last one starts the sources.
            text = text.rsplit(DIVIDER, 1)[0]
        # The end of the last answer counts: it holds the quiz, or the place where a lesson broke off.
        text = text[-LAST_ANSWER:] if item is recent[-1] else text[:500]
        said.append(f"{'Student' if item.role == 'user' else 'You'}: {text}")
    prompt = f"{about}\n\nCONVERSATION\n" + ("\n".join(said) or "(none)")
    if found.course:
        prompt += f"\n\nCOURSE {found.course}"
    often = re.sub(r"\[\d+\]", "", found.often)[:1500]
    if found.outline:
        prompt += f"\nTHE WHOLE SYLLABUS\n<<<\n{found.outline[:3500]}\n>>>"
    if often:
        prompt += f"\nASKED MOST IN PAST PAPERS\n<<<\n{often}\n>>>"
    if found.unit:
        prompt += f"\nSYLLABUS UNIT\n<<<\n{found.unit.content[:1500]}\n>>>"
    if found.rows:
        asked = "\n".join(
            f"Q{number} ({pyq_service.name_of(row[1])}"
            + (f", {row[0].marks} marks" if row[0].marks else "")
            + (", read from a scan" if row[0].ocr_confidence is not None else "")
            + f"): {row[0].question_text[:900]}"
            for number, row in enumerate(found.rows, 1)
        )
        prompt += f"\n\nPAST EXAM QUESTIONS\n<<<\n{asked}\n>>>"
    else:
        prompt += "\n\nPAST EXAM QUESTIONS none"
    return f"{prompt}\n\nTHE REQUEST {question}\nIN THE STUDENT'S WORDS {message}"


async def _doubts(prompt: str, text: str) -> list[str] | None:
    """What a second model calls wrong. None when no model was free to look."""
    asked = prompt[prompt.rfind("PAST EXAM QUESTIONS") :]
    try:
        async with asyncio.timeout(REVIEW_SECONDS):
            solved = f"{asked}\n\nSOLUTION\n<<<\n{text}\n>>>"
            review = await get_llm(review=True).generate_json(REVIEWER, solved, Review)
    except (LLMUnavailable, TimeoutError):
        return None
    return [" ".join(readable(line).split())[:300] for line in review.mistakes if line]


def _choices(found: Material, wanted: Lookup, quiz: bool) -> list[str]:
    topic = wanted.topic
    if not topic:
        return []
    if quiz:
        return ["Show me the answers", f"Teach me {topic}"]
    first = ["Answer question 1"] if found.rows else []
    return [*first, "Explain it more simply", f"Quiz me on {topic}"][:3]


async def lesson(
    db: AsyncSession,
    user: CurrentUser,
    wanted: Lookup,
    question: str,
    message: str,
    history: Sequence[ChatMessage],
    about: str,
    today: date,
) -> AsyncIterator[tuple[str, object]]:
    """Token events, then one ("answer", (Answer, evidence)) at the end."""
    last = ((history[-1].evidence or {}).get("lookups") or [{}])[0] if history else {}
    same = last.get("quiz") and (not wanted.topic or wanted.topic.lower() == str(last.get("topic", "")).lower())
    quiz = bool(_QUIZ.search(message) or (same and not re.search(r"\b(?:teach|explain|pyqs?)\b", message.lower())))
    found = await _material(db, user, wanted, quiz)
    prompt = _prompt(question, message, history, about, found)
    opening = f"{LABEL}\n\n"
    if not found.rows and not quiz and _PAST.search(message):
        opening += f"{NO_PAST}\n\n"
    yield "status", {"text": "Writing an explanation"}
    # The day and the reader's details are in the prompt, so nobody gets a lesson made for somebody else.
    key = f"lesson:{VERSION}:{hashlib.sha256((TUTOR + prompt).encode()).hexdigest()}"
    text = str(await get_redis().get(key) or "")
    below, broken = _below(found), False
    elsewhere: str | None = None
    if text:
        yield "token", {"text": opening + text}
    else:
        try:
            async for part in get_llm(lesson=True).stream_text(TUTOR, prompt, temperature=0.2):
                yield "token", {"text": part if text else opening + part}
                text += part
        except LLMUnavailable:
            log.warning("lesson_failed", started=bool(text))
            elsewhere = f"I study engineering. Answer this step by step, with a small example:\n\n{question}"
            if not below and len(text) < WORTH_KEEPING:
                yield (
                    "answer",
                    (
                        Answer(
                            answer=None,
                            abstained=True,
                            abstention_reason=BUSY,
                            intent=INTENT,
                            for_gemini=elsewhere,
                        ),
                        [],
                    ),
                )
                return
            if broken := len(text) >= WORTH_KEEPING:
                text = f"{readable(text).strip()}\n\n**{BROKEN_OFF}**"
            else:
                opening, text = "", BUSY_BUT
        else:
            text = readable(text).strip()
            wrong = mistakes(text)
            doubts: list[str] | None = []
            if found.rows:  # A question was worked out, so somebody else looks at it.
                yield "status", {"text": "Checking the steps"}
                doubts = await _doubts(prompt, text)
            if doubts is None:
                text += f"\n\n**{UNCHECKED}**"
            elif doubts:
                text += f"\n\n**{DOUBTED}**\n\n" + "\n".join(f"- {line}" for line in doubts[:MOST_SHOWN])
            if wrong:
                text += f"\n\n**{UNSURE}**\n\n" + "\n".join(f"- {line}" for line in wrong[:MOST_SHOWN])
            if not wrong and doubts == []:
                await get_redis().set(key, text, ex=KEEP_SECONDS)
    citations = [
        Citation(
            number=number,
            document_id=item.document_id,
            document_name=item.document_name,
            page=item.page,
            section=item.section,
            excerpt=quotation(item, wanted.topic or question),
            source_url=item.source_url,
        )
        for number, item in enumerate(found.evidence, 1)
    ]
    answer = Answer(
        answer=opening + text + (DIVIDER + below if below else ""),
        intent=INTENT,
        citations=citations,
        suggestions=["Continue the lesson"] if broken else _choices(found, wanted, quiz),
        questions=[str(row[0].id) for row in found.rows],
        for_gemini=elsewhere,
        lookups=[wanted.model_dump(exclude_defaults=True) | ({"quiz": True} if quiz else {})],
    )
    yield "answer", (answer, found.evidence)
