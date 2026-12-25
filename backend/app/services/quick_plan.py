"""Understands plain questions without a language model, whose free allowance is about a hundred questions a day.

Every word has to be accounted for. Anything else goes to the planning model, so a clever question is never
answered as if it were a simple one.
"""

import re
from typing import Any

from app.schemas.chat import Lookup
from app.services.programmes import ALIASES, SHORT_CODES, year_of_study

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8}
_NAMES = {name.lower(): name for name in ALIASES} | {short.lower(): code for short, code in SHORT_CODES.items()}
# "are" is a word far more often than Automation and Robotics Engineering.
_CODES = "|".join(sorted(_NAMES.keys() - {"are"}, key=len, reverse=True))
_PROGRAMME = re.compile(rf"\b({_CODES})(?:[\s-]*(?:sec(?:tion)?\s*)?([a-h]))?\b")
_SECTION = re.compile(r"\bsec(?:tion)?\s*-?\s*([a-h])\b|\b([a-h])\s*sec(?:tion)?\b")
_SEMESTER = re.compile(
    r"\bsem(?:ester)?\s*-?\s*([1-8]|viii|vii|vi|iv|v|iii|ii|i)\b|\b([1-8])\s*(?:st|nd|rd|th)?\s*sem(?:ester)?\b|\bs([1-8])\b"
)
_DAY = re.compile(
    r"\b(?:sun|mon|tue|wed|thu|fri|sat)(?:day|s|sday|nesday|r|rs|rsday|urday)?s?\b|\b(?:today|tomorrow|tomorow|tmrw|tmr|tmw)\b"
)
_CLOCK = r"(\d{1,2}(?:[:.]\d{2})?)\s*(?:[ap]\.?m\b\.?)?"
_TIMES = (("after", re.compile(rf"\bafter\s+{_CLOCK}")), ("before", re.compile(rf"\bbefore\s+{_CLOCK}")))
# What settle() reads by itself: slot numbers, "at 3", "2nd year" and "which sections".
_SETTLED = re.compile(
    rf"\bslot\s*\d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)\s+(?:slot|hour|period)\b|\bat\s+{_CLOCK}"
    r"|\b(?:which|what|any|all)(?: \w+)? (?:sec|secs|sections?|sessions?)\b"
)
_YEAR = re.compile(r"\b(?:[1-5]\s?(?:st|nd|rd|th)|first|second|third|fourth|final|fifth)[\s-]+years?\b")
_EXAMS = (
    ("missed_midterm", re.compile(r"\bmissed\s+mid[\s-]*(?:term|sem(?:ester)?)?s?\b")),
    ("midterm", re.compile(r"\bmid[\s-]*(?:terms?|sems?|semesters?)\b|\bmids?\b")),
    ("end_semester", re.compile(r"\bend[\s-]*(?:sems?|semesters?)\b")),
)
_CUES = (
    ("contact", re.compile(r"\b(?:how (?:can|do) (?:i|we) )?contact\b|\b(?:email|phone)(?: (?:id|number))?\b")),
    (
        "faculty",
        re.compile(
            r"\bwho(?:'?s| is)?\s+(?:teach(?:es|ing)?|handl(?:es|ing)|tak(?:es|ing))\b"
            r"|\b(?:faculty|teacher|sir|mam)\b"
        ),
    ),
    ("prerequisites", re.compile(r"\bpre-?\s?requisites?\b|\bprereqs?\b")),
    ("credits", re.compile(r"\bcredits?\b|\bl-?t-?p\b")),
    ("exams", re.compile(r"\bexam(?:ination)?s?\b")),
    ("subjects", re.compile(r"\b(?:subjects|courses)\b")),
    (
        "timetable",
        re.compile(
            r"\btime\s?tables?\b|\bclass(?:es)?\b|\blab(?:oratory|s)?\b|\bfree\b|\bslots?\b"
            r"|\bhours?\b|\bhrs\b|\brooms?\b|\bvenues?\b"
        ),
    ),
)
_PLAIN = set(
    "a about all am and any are at can day days date dates did do does for from give has have having how i in is it "
    "know list many me need no not of on our ours out please pls plz show tell that the their them there these they "
    "this time timing timings to us want was we what whats when whens where which will with you".split()
)
_CLASS = ("degree", "programme", "section", "semester")


def read(message: str, previous: dict[str, Any] | None) -> Lookup | None:
    """The lookup a plain message asks for, or None when a language model should read it."""
    text = " ".join(message.lower().replace("\u2019", "'").split())
    found: dict[str, Any] = {}

    def take(pattern: re.Pattern[str]) -> re.Match[str] | None:
        nonlocal text
        match = pattern.search(text)
        text = pattern.sub(" | ", text) if match else text
        return match

    corrected = take(re.compile(r"^\W*(?:i mean|i meant|sorry|no i)\b")) is not None
    year = year_of_study(text) is not None and take(_YEAR) is not None
    for exam, pattern in _EXAMS:
        if take(pattern):
            found.setdefault("exam_type", exam)
    if semester := take(_SEMESTER):
        value = next(filter(None, semester.groups()))
        found["semester"] = _ROMAN.get(value) or int(value)
    if programme := take(_PROGRAMME):
        found["programme"] = _NAMES[programme[1]]
        if programme[2]:
            found["section"] = programme[2].upper()
    sections = bool(re.search(r"\b(?:which|what)\b.*\b(?:secs?|sections?|sessions?)\b", text))
    take(_SETTLED)
    if section := take(_SECTION):
        found["section"] = next(filter(None, section.groups())).upper()
    if admitted := take(re.compile(r"\b(20[12]\d)(?:\s+(batch|regulation|admissions?))?\b")):
        found["year"] = (int(admitted[1]), admitted[2] or "")
    for name, pattern in _TIMES:
        if clock := take(pattern):
            found[name] = Lookup.clock(clock[1])
    for name, start in (("afternoon", "after"), ("morning", "before")):
        if take(re.compile(rf"\b{name}\b")):
            found[start] = "13:00"
    named_day = take(_DAY) is not None
    same_day = take(re.compile(r"\b(?:that|the same|same) day\b|\bthen\b")) is not None
    lab = re.search(r"\blab(?:oratory|s)?\b", text) is not None
    cues = [cue for cue, pattern in _CUES if take(pattern)]
    if sections:
        take(re.compile(r"\b(?:secs?|sections?|sessions?)\b"))
    rest = [word for word in re.findall(r"[a-z0-9&]+", text) if word not in _PLAIN]
    if len(rest) > 6:
        return None

    before = previous if previous and previous.get("tool") in ("timetable", "exams", "courses") else None
    details = {key: value for key, value in found.items() if key != "year"}
    if not cues and "exam_type" not in found:
        # Only a detail, such as "cse g??" or "what about monday": the question before, with that changed.
        if before is None or rest or before["tool"] != "timetable" or not (details or named_day):
            return None
        if details.keys() <= {"programme"} and not named_day:
            return None  # "what is cse" is a new question.
        kept_all = "section" not in found and before.get("all_sections", False)
        return Lookup.model_validate({**before, **details, "all_sections": sections or kept_all})

    kept = {key: before[key] for key in _CLASS if before and before.get(key)}
    # Codes are written in capitals everywhere else.
    rest = [word.upper() if re.match(r"\d{2}[a-z]{2,4}\d{3}", word) else word for word in rest]
    course = " ".join(rest) or None
    year_named, kind = found.get("year", (None, ""))
    if "exam_type" in found or "exams" in cues:
        if set(cues) - {"exams"}:
            return None
        wanted = {"tool": "exams", "course": course, **details, "batch_year": year_named}
        exact = course and (re.search(r"\d{2}[A-Z]{2,4}\d{3}", course) or "programme" in found or year_named)
        settled = exact or (not course and ("programme" in found and (year or year_named or "semester" in found)))
    elif {"credits", "prerequisites", "subjects"} & set(cues):
        if len(cues) > 1 or (not course and "subjects" not in cues):
            return None
        wanted = {"tool": "courses", "course": course, **details}
        wanted["batch_year" if kind == "batch" else "regulation_year"] = year_named
        wanted["about"] = "prerequisites" if "prerequisites" in cues else None
        settled = course if "subjects" not in cues else not course and {"programme", "semester"} <= found.keys()
    else:
        wanted = {"tool": "timetable", **kept, **details, "course": course, "labs_only": lab, "all_sections": sections}
        if "programme" in found and "section" not in found:
            wanted.pop("section", None)
        wanted["about"] = next((cue for cue in ("contact", "faculty") if cue in cues), None)
        if (corrected or same_day) and before:
            wanted["weekdays"] = before.get("weekdays", [])
        named = wanted.get("section") or sections
        settled = named and wanted.get("programme") and (wanted.get("semester") or year) and not year_named
    return Lookup.model_validate(wanted) if settled else None
