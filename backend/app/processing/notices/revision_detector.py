"""Decides whether a notice is a newer version of an earlier one, and what changed. An administrator confirms it."""

import re
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher, ndiff
from typing import Any

MIN_TITLE_SIMILARITY = 0.40
WINDOW_DAYS = 180
MAX_DIFF_LINES = 80
_NOISE = set(
    "a an and at by for from in of on or the to with reg regarding circular notification notice office order revised "
    "revision extended extension updated corrigendum amended amendment postponed rescheduled new last date dates "
    "semester sem odd even ay academic year".split()
)
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8"}


@dataclass
class Version:
    """The parts of a notice that are compared."""

    title: str
    text: str = ""
    issue_date: date | None = None
    effective_date: date | None = None
    expiry_date: date | None = None
    venue: str | None = None
    audience: dict[str, Any] = field(default_factory=dict)
    actions: list[dict[str, Any]] = field(default_factory=list)


def _limits(title: str) -> dict[str, set[str]]:
    """What a title limits itself to. Elective Change (Sem 4) is not a new version of Elective Change (Sem 6)."""
    plain = title.lower()
    semesters = {
        _ROMAN.get(found, found)
        for found in re.findall(r"\bsem(?:ester)?\s*-?\s*([1-9]|viii|vii|vi|iv|iii|ii|v|i)\b", plain)
    }
    semesters |= {_ROMAN[found] for found in re.findall(r"\b(viii|vii|vi|iv|iii|ii|v|i)\s+sem", plain)}
    return {
        "semester": semesters,
        "half": set(re.findall(r"\b(odd|even)\b", plain)),
        "year": set(re.findall(r"\b(20\d\d)\s*[\u2013\u2014-]+\s*(?:20)?\d\d\b", plain)),
        "batch": set(re.findall(r"\b(20\d\d)\s+(?:batch|admission)", plain)),
        "exam": set(re.findall(r"\b(mid\s?-?\s?term|end\s?-?\s?sem|supplementary)", plain)),
        "degree": set(re.findall(r"\b([bm]\.?\s?tech|m\.?\s?sc|b\.?\s?sc|ph\.?\s?d)\b", plain)),
    }


def _subject(title: str) -> set[str]:
    words = re.findall(r"[a-z]{3,}", title.lower())
    # The first letters are enough: "exam" and "examination", "register" and "registration".
    return {word[:4] for word in words if word not in _NOISE}


def same_subject(new: str, old: str, similarity: float) -> bool:
    """Whether two titles can be versions of one notice. The similarity is the one PostgreSQL gives."""
    ours, theirs = _limits(new), _limits(old)
    if any(ours[name] and theirs[name] and ours[name] != theirs[name] for name in ours):
        return False
    first, second = _subject(new), _subject(old)
    if not first or not second:
        return similarity > MIN_TITLE_SIMILARITY
    shared = len(first & second) / max(len(first), len(second))
    return shared >= 0.5 and (similarity > MIN_TITLE_SIMILARITY or shared >= 0.75)


def _shown(value: Any) -> str | None:
    if isinstance(value, date):
        return f"{value.day} {value:%B %Y}"
    return str(value) if value not in (None, "", []) else None


def _when(action: dict[str, Any]) -> str | None:
    day, at = _shown(action.get("deadline")), action.get("deadline_time")
    return f"{day}, {at:%H:%M}" if day and at else day


_DATE_OR_TIME = re.compile(
    r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?[a-z]{3,9}\.?,?\s+20\d\d\b|\b\d{1,2}[./-]\d{1,2}[./-](?:20)?\d\d\b"
    r"|\b\d{1,2}(?:[.:]\d\d)?\s*[ap]\.?\s?m\b",
)


def _likeness(first: str, second: str) -> float:
    """How surely two actions are the same one. Their dates don't count, but the batches they name do."""
    first, second = (_DATE_OR_TIME.sub(" ", text.lower()) for text in (first, second))
    batches = [set(re.findall(r"\b20\d\d\b", text)) for text in (first, second)]
    if batches[0] != batches[1]:
        return 0
    words = [" ".join(re.findall(r"[a-z]{2,}|\d+", text)) for text in (first, second)]
    return SequenceMatcher(None, *words).ratio()


def _pairs(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> dict[int, int]:
    """Which new action continues which old one. The closest pairs are settled first."""
    scored = [
        (_likeness(ours["action_description"], theirs["action_description"]), _when(ours) == _when(theirs), -m, -n)
        for m, ours in enumerate(new)
        for n, theirs in enumerate(old)
    ]
    found: dict[int, int] = {}
    for score, _, m, n in sorted(scored, reverse=True):
        if score >= 0.75 and -m not in found and -n not in found.values():
            found[-m] = -n
    return found


def _lines(text: str) -> list[str]:
    return [line for raw in text.splitlines() if (line := " ".join(raw.split()))]


def compare(old: Version, new: Version) -> dict[str, Any]:
    dates = [
        {"what": what, "old": _shown(getattr(old, name)), "new": _shown(getattr(new, name))}
        for what, name in (("Issued", "issue_date"), ("In force from", "effective_date"), ("Ends", "expiry_date"))
        if getattr(old, name) != getattr(new, name)
    ]
    pairs = _pairs(old.actions, new.actions)
    left = [item for number, item in enumerate(old.actions) if number not in pairs.values()]
    other = []
    for number, action in enumerate(new.actions):
        if number not in pairs:
            added = " \u2013 ".join(filter(None, [action["action_description"], _when(action)]))
            other.append({"what": "Added", "old": None, "new": added})
            continue
        before = old.actions[pairs[number]]
        if _when(before) != _when(action):
            dates.append({"what": action["action_description"], "old": _when(before), "new": _when(action)})
    other += [
        {
            "what": "Removed",
            "old": " \u2013 ".join(filter(None, [item["action_description"], _when(item)])),
            "new": None,
        }
        for item in left
    ]
    if " ".join(old.title.lower().split()) != " ".join(new.title.lower().split()):
        other.insert(0, {"what": "Title", "old": old.title, "new": new.title})
    venue = {"old": old.venue, "new": new.venue} if (old.venue or "").lower() != (new.venue or "").lower() else None
    lines = [
        {"kind": "added" if line[0] == "+" else "removed", "text": line[2:]}
        for line in ndiff(_lines(old.text), _lines(new.text))
        if line[0] in "+-"
    ]
    return {"changed_dates": dates, "changed_venue": venue, "changed_other": other, "text_diff": lines[:MAX_DIFF_LINES]}


def differs(diff: dict[str, Any]) -> bool:
    return bool(diff["changed_dates"] or diff["changed_venue"] or diff["changed_other"] or diff["text_diff"])
