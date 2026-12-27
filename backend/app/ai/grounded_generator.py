"""Writes an answer from evidence only, then checks it against that evidence before it is trusted."""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.ai.llm import LLMProvider
from app.ai.prompts import ANSWER
from app.schemas.chat import Citation
from app.services.search_service import Evidence

NOT_FOUND = "NOT_FOUND:"
PARTIAL = "PARTIAL:"
MAX_EVIDENCE_CHARACTERS = 3500
# For all pieces together. Free models allow only a few thousand words a minute.
ALL_EVIDENCE_CHARACTERS = 11000
EXCERPT_LINES = 6
MOST_WORDS = 0.6
_MARKER = re.compile(r"\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]")
_CODE = re.compile(r"\b\d{2}[A-Z]{2,4}\d{3}[A-Z]?\b")
# Sheets also print 07.15AM without a space.
_TIME = re.compile(r"(?<![\d.])(\d{1,2})[:.](\d{2})(?!\d)")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan|feb|mar(?!k)|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b", re.IGNORECASE)
# The first days of "25th and 28th September" or "10-12 October".
_LISTED_DAY = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?=(?:\s*(?:,|and|&|to|[-\u2013])\s*\d{{1,2}}(?:st|nd|rd|th)?)+\s+(?:of\s+)?{_MONTH}\b)",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.IGNORECASE)
_NUMERIC_DATE = re.compile(r"\b(\d{1,2})\s?[./-]\s?(\d{1,2})\s?[./-]\s?(?:20)?\d{2}\b")
_AMOUNT = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:credits?|marks?|%|rupees)|(?:₹|\bRs\.?)\s*([\d,]+)", re.IGNORECASE)


@dataclass
class Checked:
    text: str
    citations: list[Citation]
    # None when the answer holds up, otherwise what could not be found in the evidence.
    problem: str | None = None
    exact: bool = True


def build_prompt(question: str, evidence: list[Evidence], context: str) -> str:
    room = max(1200, min(MAX_EVIDENCE_CHARACTERS, ALL_EVIDENCE_CHARACTERS // max(len(evidence), 1)))
    blocks = [
        f"[{number}] {item.document_name}, page {item.page}"
        + (f", {item.section}" if item.section else "")
        + (f", from {item.year}" if item.year else "")
        + f"\n<<<\n{item.content[:room]}\n>>>"
        for number, item in enumerate(evidence, 1)
    ]
    return f"{context}\n\nEVIDENCE\n" + "\n\n".join(blocks) + f"\n\nQUESTION\n{question}"


def write(llm: LLMProvider, question: str, evidence: list[Evidence], context: str) -> AsyncIterator[str]:
    return llm.stream_text(ANSWER, build_prompt(question, evidence, context), temperature=0.1)


def _codes(text: str) -> set[str]:
    return set(_CODE.findall(re.sub(r"\b(\d{2}) ?([A-Z]{2,4}) ?(\d{3})", r"\1\2\3", text)))


def _times(text: str) -> set[tuple[int, int]]:
    """On a 12-hour dial, so 14:05 and 2:05 pm agree."""
    text = _NUMERIC_DATE.sub(" ", text)
    return {(int(hour) % 12, int(minute)) for hour, minute in _TIME.findall(text) if int(minute) < 60}


def _dates(text: str) -> set[tuple[int, int]]:
    found = {(int(day), _MONTHS.index(month.lower()) + 1) for day, month in _DAY_MONTH.findall(text)}
    found |= {(int(day), _MONTHS.index(month.lower()) + 1) for day, month in _LISTED_DAY.findall(text)}
    found |= {(int(day), _MONTHS.index(month.lower()) + 1) for month, day in _MONTH_DAY.findall(text)}
    return found | {(int(day), int(month)) for day, month in _NUMERIC_DATE.findall(text)}


def _amounts(text: str) -> set[str]:
    return {next(filter(None, pair)).replace(",", "") for pair in _AMOUNT.findall(text)}


def excerpt(item: Evidence, answer: str) -> str:
    """The lines of the source closest to the answer, copied word for word."""
    words = set(re.findall(r"\w{3,}", answer.lower()))
    lines = [line for line in item.content.splitlines() if line.strip()]
    scores = [len(words & set(re.findall(r"\w{3,}", line.lower()))) for line in lines]
    best = sorted(range(len(lines)), key=lambda index: -scores[index])[:EXCERPT_LINES]
    return "\n".join(lines[index] for index in sorted(best))[:900]


def plainly(text: str) -> str:
    """Readers never handed over any documents, so nothing was "provided"."""
    return re.sub(
        r"\b(?:provided campus documents|campus documents provided|provided documents)\b", "campus documents", text
    )


def _garbled(line: str) -> bool:
    """Whether a line is what a text reader made of a screenshot: "is . a 2cL vp Co VVIPICLLIUE UE IVCuUuIR"."""
    if " | " in line:
        return False  # A table row.
    words = line.split()
    odd = [
        word
        for word in words
        if re.search(r"[a-z][A-Z]{2}|[A-Z]{2}[a-z]+[A-Z]|^\W+$|^\d[a-z]?[A-Z]|[a-z][\u00c0-\u017f][A-Z]", word)
    ]
    return len(words) >= 4 and len(odd) > len(words) * 0.2


def quotation(item: Evidence, question: str, limit: int = 600) -> str:
    """The part of a source that fits the question best, as one unbroken piece."""
    words = set(re.findall(r"\w{3,}", question.lower()))
    lines = [line.strip() for line in item.content.splitlines()[1:] if line.strip()] or [item.content.strip()]
    lines = [line for line in lines if not _garbled(line)] or lines
    best, kept = -1, lines[:1]
    for start in range(len(lines)):
        end, size = start, 0
        while end < len(lines) and (end == start or size + len(lines[end]) <= limit):
            size += len(lines[end])
            end += 1
        held = words & set(re.findall(r"\w{3,}", " ".join(lines[start:end]).lower()))
        if len(held) > best:
            best, kept = len(held), lines[start:end]
    return "\n".join(kept)[: limit + 200]


def unsupported_numbers(text: str, evidence: list[Evidence], question: str) -> set[str]:
    """Phone numbers, codes and amounts of a refusal that no source holds. A refusal carries no source numbers."""
    source = " ".join([question, *(item.content for item in evidence)])
    return set(re.findall(r"\d{3,}", text)) - set(re.findall(r"\d{3,}", source))


def _tidy(answer: str) -> str:
    """Some models write source numbers as \u30101\u3011 and use spaces and hyphens that don't match typed text."""
    answer = re.sub(r"\u3010(\d{1,2})[^\u3011]*\u3011", r"[\1]", answer)
    return re.sub(r"[\u00a0\u2007\u2009\u202f]", " ", answer).replace("\u2011", "-")


def _source_of(answer: str, evidence: list[Evidence]) -> int | None:
    """The source of an answer that names none: the only one offered, or one that holds most of its words."""
    if len({(item.document_id, item.page) for item in evidence}) == 1:
        return 1
    words = set(re.findall(r"[a-z]{4,}", answer.lower()))
    if len(words) < 4:
        return None
    held = [len(words & set(re.findall(r"[a-z]{4,}", item.content.lower()))) / len(words) for item in evidence]
    best = max(range(len(held)), key=held.__getitem__)
    return best + 1 if held[best] >= MOST_WORDS else None


def check(answer: str, question: str, evidence: list[Evidence]) -> Checked:
    """Codes, times and dates must appear in the cited evidence. Markers are renumbered in reading order."""
    answer = _tidy(answer)
    if not _MARKER.search(answer) and (used := _source_of(answer, evidence)):
        answer = f"{answer.rstrip()} [{used}]"
    order: list[int] = []
    for group in _MARKER.findall(answer):
        for number in map(int, group.split(",")):
            if 1 <= number <= len(evidence) and number not in order:
                order.append(number)

    def renumber(match: re.Match[str]) -> str:
        kept = [order.index(int(part)) + 1 for part in match[1].split(",") if int(part) in order]
        return "".join(f"[{number}]" for number in dict.fromkeys(kept))

    text = _MARKER.sub(renumber, answer).strip()
    text = re.sub(r"\s+(?=\[\d)", " ", text)
    citations = [
        Citation(
            number=position,
            document_id=evidence[number - 1].document_id,
            document_name=evidence[number - 1].document_name,
            page=evidence[number - 1].page,
            section=evidence[number - 1].section,
            excerpt=excerpt(evidence[number - 1], answer),
            source_url=evidence[number - 1].source_url,
            live=evidence[number - 1].live,
        )
        for position, number in enumerate(order, 1)
    ]
    if not citations:
        return Checked(text, [], "no source was named")
    source = "\n".join(f"{item.document_name}\n{item.content}" for item in evidence) + "\n" + question
    plain = _MARKER.sub(" ", answer)
    for kind, read in (("course code", _codes), ("time", _times), ("date", _dates)):
        if read(plain) - read(source):
            return Checked(text, citations, f"a {kind} is not in the sources")
    numbers = set(re.findall(r"\d+(?:\.\d+)?", source.replace(",", "")))
    return Checked(text, citations, exact=_amounts(plain) <= numbers)
