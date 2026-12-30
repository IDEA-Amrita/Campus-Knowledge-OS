"""Answers "how do I get a transcript", "can I wear jeans" and "wifi not working" from the pages of the college."""

import re
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampusChunk, Document
from app.schemas.auth import CurrentUser
from app.services import plain_words
from app.services.guides import FEE, FORM, PAGES, WHEN, WHO, Guide, Line, words
from app.services.guides_campus import ACCOUNTS, DISTRESS, HOSTEL, LIFE, OFFICES, RULES
from app.services.guides_exam_cell import EXAM_CELL
from app.services.lookup_service import Found, evidence_from
from app.services.rbac import reader_scope

log = structlog.get_logger()
GUIDES = (*EXAM_CELL, *OFFICES, *ACCOUNTS, *HOSTEL, *RULES, *LIFE)
LONGEST = 22

# Words that a question about any of these can have.
_FRAME = words(
    """a about after all allowed also am amrita an and any anyone apply applying are as ask at available be before bro
    by campus can can't cannot check college come could detail details did do does doing done exactly find for from
    full get getting give go going got had has have having hello help hey hi how i i'm i've if in info information
    inside into here is it its itself just kindly know let like long made make many may me mean more much must my
    necessary need needed needs no not now of office official ok okay on one online only or our out person place
    please pls possible procedure process required request rule rules say see shall should show sir so some someone
    steps still student students take tell than that the their them then there these they thing this those time to
    too university until up us use want was way we were what what's when where where's which while who who's whom
    will with without work would yes you your"""
)
_HOW = re.compile(
    r"\bhow (?:do|to|can|should|does|is|will)\b|\bsteps?\b|\bprocedure\b|\bprocess\b|\bapply\b"
    r"|\bwhat (?:should|to|do|if)\b"
)
_ALL = re.compile(r"\b(?:rules?|instructions?|guidelines|everything|details)\b")
_YES_OR_NO = re.compile(
    r"^(?:so |then |hey |hi |bro |but |and )*(?:can|could|may|is|are|am|do|does|did|should|must|will|shall|has|have)\b"
)
_MUST = re.compile(r"\b(?:needs?|needed|should|must|have to|has to|compulsory|mandatory|required|necessary)\b")
_FORBIDDEN = re.compile(r"\b(?:banned|prohibited|forbidden|not allowed|not permitted|illegal|against)\b")
_WORD = re.compile(r"[a-z0-9][a-z0-9'-]*")

# "Kill a process" is about operating systems, and a drama about suicide is an event.
_NO_DISTRESS = re.compile(r"\b(?:prevention|awareness|drama|squad|topics?|syllabus|die (?:casting|roll\w*|rolls))\b")

_ASPECTS = {pattern.pattern for pattern in (FEE, WHEN, WHO, FORM)}
_ASKS_ON = re.compile("|".join(sorted(_ASPECTS)))

Held = dict[str, tuple[Document, list[tuple[int, str]]]]


class _Pages:
    """The stored pages that a guide rests on, and what an answer has quoted from them."""

    def __init__(self, held: Held) -> None:
        self.held = held
        self.quoted: dict[tuple[str, int], list[str]] = {}

    def find(self, line: Line) -> list[tuple[re.Match[str], str]]:
        """What the page prints, with the number of its source. All places when every one is a row."""
        if line.page not in self.held:
            return []
        found: list[tuple[re.Match[str], str]] = []
        for page, text in self.held[line.page][1]:
            for match in re.finditer(line.printed, text, re.IGNORECASE):
                said = self.quoted.setdefault((line.page, page), [])
                if match[0] not in said:
                    said.append(match[0])
                found.append((match, f"[{list(self.quoted).index((line.page, page)) + 1}]"))
                if not line.every:
                    return found
        return found

    def evidence(self) -> list[Any]:
        return [
            evidence_from(self.held[key][0], page, key.capitalize(), "\n".join(said))
            for (key, page), said in self.quoted.items()
        ]


async def _read(db: AsyncSession, user: CurrentUser, keys: set[str]) -> Held:
    titles = {PAGES[key]: key for key in keys}
    documents = await db.scalars(
        select(Document)
        .where(reader_scope(user), Document.title.in_(titles), Document.status == "indexed")
        .order_by(Document.created_at)
    )
    newest = {document.id: document for document in {one.title: one for one in documents}.values()}
    rows = await db.execute(
        select(CampusChunk.document_id, CampusChunk.page_number, CampusChunk.content)
        .where(CampusChunk.document_id.in_(newest))
        .order_by(CampusChunk.page_number, CampusChunk.id)
    )
    held: Held = {}
    for document_id, page, text in rows:
        document = newest[document_id]
        parts = held.setdefault(titles[document.title or ""], (document, []))[1]
        parts.append((page or 1, " ".join(text.split())))
    return held


def _tidy(message: str) -> str:
    text = re.sub(r"[?!,;()\"\[\]]+|:(?!\d\d)|\.(?=\s|$)", " ", message.lower().replace("\u2019", "'"))
    return " ".join(text.split())


def _understands(guide: Guide, text: str) -> bool:
    """The guide is what the message asks for, and no word of it is left over."""
    if guide.unless and guide.unless.search(text):
        return False
    known = _FRAME | guide.knows
    for asks in (guide.asks, *guide.or_asks):
        if not all(pattern.search(text) for pattern in asks):
            continue
        rest = text
        for pattern in (*asks, *(line.on for line in guide.lines if line.on), *(one for one, _ in guide.unsaid)):
            rest = pattern.sub(" ", rest)
        if all(word in known for word in _WORD.findall(rest)):
            return True
    return False


def _is_aspect(line: Line) -> bool:
    return line.on is not None and line.on.pattern in _ASPECTS


def _chosen(guide: Guide, text: str) -> tuple[list[Line], bool]:
    """The lines that the message asks for, and whether they are only a part of the matter."""
    named = {line.about for line in guide.lines if line.about and line.about.search(text)}
    lines = [line for line in guide.lines if not named or line.about is None or line.about in named]
    asked = [line for line in lines if line.on and line.on.search(text)]
    plain = [line for line in lines if line.on is None or line.main]
    if asked and not (plain and _HOW.search(text)):
        return asked, True
    if not plain or (not asked and _ALL.search(text)):
        return lines, False
    # A special case stays out unless it was named.
    return [line for line in lines if line in plain or line in asked or _is_aspect(line)], False


def _verdict(line: Line, text: str) -> str:
    """The yes or no before the sentence. "Can I" asks for something else than "do I have to"."""
    if not _YES_OR_NO.search(text) or _FORBIDDEN.search(text):
        return ""
    if line.must == "Yes" and re.search(r"\bwithout\b", text):
        return "**No.** "
    said = line.must if _MUST.search(text) else line.verdict
    return f"**{said}.** " if said else ""


def written(guide: Guide, text: str, pages: _Pages) -> str | None:
    """The answer, or None when the pages no longer print anything of it."""
    said: list[tuple[Line, str]] = []
    rows: list[str] = []
    lines, only_some = _chosen(guide, text)
    for line in lines:
        found = pages.find(line)
        if not found:
            log.warning("a guide is not printed any more", guide=guide.name, page=line.page, says=line.says)
        for match, mark in found:
            sentence = line.says.format(*match.groups())
            if line.every:
                rows.append(f"{sentence.rstrip(' |')} {mark} |")
            elif all(sentence not in before for _, before in said):
                asked_for = not said and (only_some or line.on is None)
                said.append((line, f"{_verdict(line, text) if asked_for else ''}{sentence} {mark}"))
    if rows:
        return f"{guide.opening}\n" + "\n".join(rows)
    if not said:
        return None
    left_open = " ".join(note for pattern, note in guide.unsaid if pattern.search(text))
    if guide.steps and len(said) > 2 and not only_some:
        # Whom to ask is no step.
        steps = [sentence for line, sentence in said if line.on is not WHO]
        numbered = "\n".join(f"{number}. {sentence}" for number, sentence in enumerate(steps, 1))
        contacts = [sentence for line, sentence in said if line.on is WHO]
        return "\n\n".join(filter(None, [left_open, guide.opening, numbered, *contacts]))
    sentences = [sentence for _, sentence in said]
    opening = guide.opening if len(sentences) > 2 and not only_some else ""
    first, more = ([], sentences) if opening else (sentences[:1], sentences[1:])
    listed = "\n".join(f"- {one}" for one in more) if len(more) > 1 else "".join(more)
    return "\n\n".join(filter(None, [left_open, opening, *first, listed]))


async def asked_about(
    db: AsyncSession, user: CurrentUser, message: str, previous: dict[str, Any] | None = None
) -> Found | None:
    text = _tidy(message)
    if plain_words.clock_in(text):
        text = f"{plain_words.without_clock(text)} time"  # "Can i come back to the hostel at 10 pm".
    if not text or len(text.split()) > LONGEST:
        return None
    guide = next((one for one in GUIDES if _understands(one, text)), None)
    if guide is None and previous and previous.get("tool") == "guide" and len(text.split()) <= 7:
        # "And how much is it" after the answer on transcripts.
        before = next((one for one in GUIDES if one.name == previous.get("about")), None)
        rest = set(_WORD.findall(_ASKS_ON.sub(" ", text)))
        guide = before if before and _ASKS_ON.search(text) and rest <= _FRAME else None
    return await _answer(db, user, guide, text) if guide else None


def urgent(message: str) -> Guide | None:
    """The guide for somebody in danger, whatever else the message says."""
    text = _tidy(message)
    if not DISTRESS.search(text) or _NO_DISTRESS.search(text):
        return None
    return next(one for one in GUIDES if one.urgent)


async def in_distress(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    """Where to get help at once. This looks at a message before anything else does."""
    guide = urgent(message)
    return await _answer(db, user, guide, _tidy(message)) if guide else None


async def _answer(db: AsyncSession, user: CurrentUser, guide: Guide, text: str) -> Found | None:
    pages = _Pages(await _read(db, user, {line.page for line in guide.lines}))
    answer = written(guide, text, pages)
    if answer is None:
        no_lines = guide.urgent or not guide.lines
        said = " ".join(note for pattern, note in guide.unsaid if no_lines and pattern.search(text))
        return Found(missing=said, final=True, choices=list(guide.choices)) if said else None
    noted = {"tool": "guide", "about": guide.name}
    return Found(pages.evidence(), direct=answer, settled=True, computed=True, noted=noted, choices=list(guide.choices))
