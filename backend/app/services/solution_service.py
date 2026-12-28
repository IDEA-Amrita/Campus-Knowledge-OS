"""Worked solutions of past questions. A model writes them from what it knows, because papers hold no answers.

This is the one place where an answer does not come from a document, so it always says so.
"""

import asyncio
import hashlib
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.arithmetic import MOST_SHOWN, mistakes
from app.ai.llm import LLMUnavailable, get_llm
from app.ai.plain_math import is_messy, readable
from app.ai.prompts import REVIEWER, SOLVER
from app.core.exceptions import AppError
from app.core.redis import get_redis
from app.models import ChatMessage
from app.schemas.auth import CurrentUser
from app.schemas.chat import Answer, Citation, Review
from app.schemas.pyq import QuestionDetail
from app.services import printed_question, pyq_service
from app.services.printed_question import PrintedQuestion

log = structlog.get_logger()
INTENT = "solution"
VERSION = 3  # Raise it when solutions are checked differently, so older ones are not shown again.
KEEP_SECONDS = 30 * 24 * 3600  # A class asks for the same questions before a test, and free models are limited.
LOCK_SECONDS = 90
LABEL = "**Written by AI, not an official answer key.** Check the steps and numbers against your notes."
FIGURE = "The question has a figure that I can't see, so compare the solution with the original."
SEEN = "I read the question again from its picture, so compare it with the original:"
UNCLEAR = "Not clear in the picture:"
SCANNED = "The question was read from a scan, so compare it with the original first."
UNSURE = "These steps did not add up when I calculated them again, so do not rely on the result:"
BUSY = "The AI models that solve problems well are at their limit right now. Try again in a few minutes."
DOUBTED = "A second AI check doubts these points, so be careful with them:"
MOST_TRIES = 3
LONGEST_SECONDS = 45  # After this no further try is started.
GONE = "I can't open that question any more. Ask for the past questions again."

_SOLVE = re.compile(
    r"\b(?:answers?|ans|solve[ds]?|solutions?|solving|explain|work(?:ed)? out"
    r"|how (?:to|do i|do you|can i) (?:do|solve|answer))\b"
)
_TEACH = re.compile(r"\b(?:explain|teach|define)\b")
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_QUESTION = r"(?:questions?|qns?|ques|q|problems?|pyqs?|ones?|sums?)"
_PLACE = re.compile(
    rf"\b(?:{_QUESTION}\s*(?:no\.?|number|#)?\s*(?P<after>\d{{1,2}})|(?P<before>\d{{1,2}})(?:st|nd|rd|th)\b"
    rf"|(?P<word>{'|'.join(_ORDINALS)}|last|next)\b)(?!\s*(?:sem|year|unit|week|mid|slot|month|floor|hour))"
)
_IT = re.compile(r"\b(?:it|this|that|these|them|those|all|every)\b")
_FILLER = set(
    "the a an of for in on to and or me my please can could you give show tell write full complete detailed step steps"
    " by with question questions qn qns ques q problem one ones pyq pyqs about that this it from is".split()
)


def _words(text: str) -> set[str]:
    return {word.rstrip("s") for word in re.findall(r"[a-z0-9]+", text.lower())} - _FILLER


async def wanted(
    db: AsyncSession, user: CurrentUser, message: str, history: list[ChatMessage]
) -> tuple[list[str], int | None] | None:
    """The questions that were listed, and which one the message wants solved. None when it wants something else."""
    text = " ".join(message.lower().split())
    replies = [item for item in history if item.role == "assistant"]
    listed = next((item for item in reversed(replies) if (item.evidence or {}).get("questions")), None)
    if listed is None or listed.evidence is None or not _SOLVE.search(text):
        return None
    ids: list[str] = listed.evidence["questions"]
    just_now = listed is replies[-1]
    solved = next((item.get("number") for item in listed.evidence.get("lookups", []) if item.get("tool") == INTENT), 0)
    # After a lesson "explain it more simply" is about the lesson, and only a numbered question is about the list.
    lesson = any(item.get("tool") == "tutor" for item in listed.evidence.get("lookups", []))
    if lesson and not re.search(rf"\b{_QUESTION}\b", text):
        return None
    if place := _PLACE.search(text):
        named = re.search(rf"\b{_QUESTION}\b", text)
        if not just_now and not named:
            return None
        if place["word"] == "last":
            number = len(ids)
        elif place["word"] == "next":
            number = solved + 1
        elif place["word"]:
            number = _ORDINALS.index(place["word"]) + 1
        else:
            number = int(place["after"] or place["before"])
        return ids, number if 1 <= number <= len(ids) else None
    if not just_now or len(text) > 400:
        return None
    left = _words(_SOLVE.sub(" ", text))
    if lesson or (left and _TEACH.search(text) and not _IT.search(text) and not re.search(rf"\b{_QUESTION}\b", text)):
        return None  # "Explain normalization" wants a lesson.
    if not left or (_IT.search(text) and len(left) <= 1):
        return ids, solved or (1 if len(ids) == 1 else None)
    # "Solve the ACID one", or the text of a question.
    scores = []
    for index, key in enumerate(ids, 1):
        try:
            found = await pyq_service.question(db, user, UUID(key), "")
        except AppError:
            continue
        scores.append((len(left & _words(found.text)) / len(left), -index))
    best = max(scores, default=(0.0, 0))
    return (ids, -best[1]) if best[0] >= 0.75 else None


def _which(ids: list[str]) -> Answer:
    return Answer(
        answer=f"Which question should I solve? Give its number, from 1 to {len(ids)}.",
        intent=INTENT,
        suggestions=[f"Answer question {number}" for number in range(1, min(len(ids), 4) + 1)],
        questions=ids,
    )


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" for line in text.splitlines() if line.strip())


def _opening(found: QuestionDetail) -> str:
    marks = f", {found.marks} marks" if found.marks else ""
    return "\n\n".join([LABEL, f"**Question** ({found.title}{marks}) [1]", _quoted(found.text)]) + "\n\n"


def cautions(found: QuestionDetail, seen: PrintedQuestion | None) -> list[str]:
    """What the reader has to know about how the question was read."""
    if seen is None:
        said = FIGURE if found.has_diagram else SCANNED if found.scanned else ""
        if not said and found.check_original:
            said = pyq_service.CHECK_FORMULAS.replace("source", "original")
        return [said] if said else []
    parts = [SEEN, _quoted(seen.question)]
    if seen.figure:
        parts[-1] += "\n>\n" + _quoted(f"Figure: {seen.figure}")
    elif found.has_diagram:
        parts.append(FIGURE)
    if seen.unsure:
        parts.append(f"{UNCLEAR} {'; '.join(seen.unsure)}.")
    return parts


@dataclass
class Draft:
    text: str
    sums: list[str]  # Calculations that do not add up.
    doubts: list[str]  # What a second model calls wrong.
    reviewed: bool

    @property
    def problems(self) -> list[str]:
        return [*self.sums, *self.doubts]


async def _checked(prompt: str, text: str) -> Draft:
    sums = mistakes(text)
    try:
        review = await get_llm(review=True).generate_json(REVIEWER, f"{prompt}\n\nSOLUTION\n<<<\n{text}\n>>>", Review)
    except LLMUnavailable:
        return Draft(text, sums, [], reviewed=False)
    return Draft(
        text, sums, [" ".join(readable(line).split())[:300] for line in review.mistakes if line], reviewed=True
    )


async def _worked_out(prompt: str) -> Draft:
    """The best of a few tries. Each one is told what was wrong in the one before."""
    started, note = time.monotonic(), ""
    best: Draft | None = None
    for _ in range(MOST_TRIES):
        try:
            text = readable(await get_llm(careful=True).generate_text(SOLVER, prompt + note)).strip()
        except LLMUnavailable:
            break
        problems = ["It holds LaTeX, second thoughts or a drawing that is not in a fenced block."]
        if not is_messy(text):
            draft = await _checked(prompt, text)
            problems = draft.problems
            if best is None or len(problems) <= len(best.problems):
                best = draft
            if not problems:
                break
        log.info("solution_refused", problems=len(problems))
        if time.monotonic() - started > LONGEST_SECONDS:
            break
        lines = "\n".join(f"- {line}" for line in problems[:MOST_SHOWN])
        note = f"\n\nYOUR FIRST SOLUTION\n<<<\n{text[:6000]}\n>>>\nSAID TO BE WRONG IN IT\n{lines}\n"
        note += "Work these steps out again with everything that follows from them. Write the whole solution anew, "
        note += "without mentioning the first one."
    if best is None:
        raise LLMUnavailable
    return best


def _warnings(draft: Draft) -> str:
    said = ""
    for heading, lines in ((UNSURE, draft.sums), (DOUBTED, draft.doubts)):
        if lines:
            said += f"\n\n**{heading}**\n\n" + "\n".join(f"- {line}" for line in lines[:MOST_SHOWN])
    return said


def _prompt(found: QuestionDetail, seen: PrintedQuestion | None) -> str:
    marks = f"{found.marks} marks" if found.marks else "not printed"
    scanned = found.scanned and seen is None
    prompt = (
        f"PAPER {found.title}\nMARKS {marks}\nHAS A FIGURE {'yes' if found.has_diagram else 'no'}\n"
        f"READ FROM A SCAN {'yes' if scanned else 'no'}\nQUESTION\n<<<\n{seen.question if seen else found.text}\n>>>"
    )
    if seen and seen.figure:
        prompt += f"\nFIGURE\n<<<\n{seen.figure}\n>>>"
    if seen and seen.unsure:
        prompt += f"\nNOT CLEAR IN THE PICTURE\n<<<\n{'; '.join(seen.unsure)}\n>>>"
    return prompt


def for_gemini(found: QuestionDetail) -> str:
    marks = f" for {found.marks} marks" if found.marks else ""
    return f"Solve this exam question{marks} step by step.\n\n{found.text}"


async def written(found: QuestionDetail, seen: PrintedQuestion | None = None) -> str:
    """The worked answer. One that passed both checks is kept, so a class before a test uses the free models once."""
    prompt, redis = _prompt(found, seen), get_redis()
    key = f"solution:{VERSION}:{hashlib.sha256((SOLVER + prompt).encode()).hexdigest()}"
    waited = 0
    while True:
        if text := await redis.get(key):
            return str(text)
        if waited >= LOCK_SECONDS or await redis.set(f"{key}:writing", "1", ex=LOCK_SECONDS, nx=True):
            break
        await asyncio.sleep(2)  # A classmate asked for the same question a moment ago.
        waited += 2
    try:
        draft = await _worked_out(prompt)
        text = (draft.text + _warnings(draft)).strip()
        if draft.reviewed and not draft.problems:
            await redis.set(key, text, ex=KEEP_SECONDS)
        return text
    finally:
        await redis.delete(f"{key}:writing")


async def solve(
    db: AsyncSession, user: CurrentUser, ids: list[str], number: int | None
) -> AsyncIterator[tuple[str, object]]:
    """Token events, then one ("answer", Answer) at the end."""
    if number is None:
        yield "answer", _which(ids)
        return
    try:
        found = await pyq_service.question(db, user, UUID(ids[number - 1]), "")  # Checks the access again.
    except AppError:
        yield "answer", Answer(answer=None, abstained=True, abstention_reason=GONE, intent=INTENT)
        return
    opening = _opening(found)
    yield "token", {"text": opening}
    seen = await printed_question.read(db, found)
    middle = "\n\n".join([*cautions(found, seen), "**Solution**"]) + "\n\n"
    yield "token", {"text": middle}
    opening += middle
    try:
        text = await written(found, seen)
    except LLMUnavailable:
        again = [f"Answer question {number}"]
        busy = Answer(answer=None, abstained=True, abstention_reason=BUSY, intent=INTENT)
        yield (
            "answer",
            busy.model_copy(
                update={
                    "suggestions": again,
                    "questions": ids,
                    "for_gemini": for_gemini(found),
                    "gemini_question": found.id,
                }
            ),
        )
        return
    yield "token", {"text": text}
    others = [f"Answer question {number + 1}"] if number < len(ids) else []
    source = Citation(
        number=1,
        document_id=found.document_id,
        document_name=found.title,
        page=found.page_number,
        section="Question paper",
        excerpt=found.text[:900],
        source_url=found.source_url,
    )
    yield (
        "answer",
        Answer(
            answer=opening + text.strip(),
            intent=INTENT,
            citations=[source],
            suggestions=others,
            questions=ids,
            lookups=[{"tool": INTENT, "number": number}],
        ),
    )
