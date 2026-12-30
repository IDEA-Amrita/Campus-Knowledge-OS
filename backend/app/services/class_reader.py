"""Reads questions about classes with the words of the timetables: the courses of the class, its days and its rooms.

It comes after quick_plan, which knows no course names. Here too every word has to be accounted for, so "when is os",
"maths teacher" and "cse c monday" are understood, and anything else is left to the planning model.
"""

import re
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services import calendar_reader
from app.services.lookup_service import DAYS, Found
from app.services.programmes import degree_of, initials, year_of_study
from app.services.quick_plan import CLOCK, NAMES, PROGRAMME, SECTION, SEMESTER, YEAR, number_of
from app.services.timetable_service import Week, class_of, settle, slots_of_the_day

_WRITTEN_OUT = (
    (r"mechanical|mech", "mee"),
    (r"computer science(?: and engineering)?", "cse"),
    (r"electronics and communication|electronics", "ece"),
    (r"electrical and electronics|electrical", "eee"),
    (r"civil", "cie"),
    (r"chemical", "che"),
    (r"aerospace|aero", "aee"),
    (r"cyber ?security|cyber", "cys"),
)
_DEGREE = re.compile(r"\b(m\.?\s?tech|b\.?\s?tech|i?m\.?\s?sc|b\.?\s?sc)\b")
_WHO = re.compile(
    r"\bwho(?: all| else)?(?: is| are|'s| will)?(?: the| my| our)? ?(?:teach(?:es|ing)?|tak(?:e|es|ing)"
    r"|handl(?:e|es|ing)|engag\w+|be teaching)\b|\b(?:teachers?|facult(?:y|ies)|sirs?|mams?|madam|professors?|profs?"
    r"|lecturers?|staffs?|instructors?)(?:'?s)?(?: (?:names?|list|members?))?\b|\bwho\b"
)
_ADVISOR = re.compile(
    r"\b(?:class |faculty |batch |student )?(?:advis[eo]rs?|counsell?ors?|mentors?|in-?charges?|co-?ordinators?)\b"
    r"|\bclass (?:teachers?|sirs?|mams?)\b"
)
_WHERE = re.compile(r"\b(?:where|(?:class ?|lecture )?rooms?|venues?|halls?|location|which (?:block|floor|building))\b")
_WHEN = re.compile(
    r"\b(?:when|time ?tables?|timings?|times?|schedules?|sched|what days?|which days?|days?|hours?|periods?)\b"
)
_COUNT = re.compile(r"\b(?:how many|number of|no\.? of|count of|total)\b")
_WEEKLY = re.compile(r"\b(?:(?:in|per|every|each|this|the|for this|for the|of the|a|next) )*(?:whole )?weeks?(?:ly)?\b")
_LAB = re.compile(r"\b(?:labs?|laborator(?:y|ies)|practicals?|lab (?:class(?:es)?|sessions?|hours?))\b")
_THEORY = re.compile(r"\b(?:theory|lectures?)\b")
_FREE = re.compile(r"\bfree\b(?! elective)|\bno class(?:es)?\b|\bgaps?\b")
_MOMENT = re.compile(
    r"\b(?:right now|now|currently|current|going on|happening|running|ongoing|next|upcoming|first|last|start(?:s|ing)?"
    r"|begin(?:s|ning)?|ends?|ending|over|finish(?:es)?|leave|done|get(?:s)?)\b"
)
_LESSON = re.compile(r"\b(?:class(?:es)?|lectures?|sessions?|hours?|periods?|subjects?|courses?|slots?)\b")
_TIMES = (
    ("after", re.compile(rf"\bafter\s+{CLOCK}")),
    ("before", re.compile(rf"\bbefore\s+{CLOCK}")),
    ("at", re.compile(rf"\b(?:at|from)\s+{CLOCK}")),
)
_SLOT = re.compile(r"\bslot\s*\d{1,2}\b|\b\d{1,2}(?:st|nd|rd|th)\s+(?:slot|hour|period)\b")
_ORDINAL_SLOT = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8}
_DAY = re.compile(
    r"\b(?:sun|mon|tue|wed|thu|fri|sat)(?:day|s|sday|nesday|r|rs|rsday|urday)?s?(?:'s)?\b|\b(?:today|tomorrow)(?:'s)?\b"
)
_TIMINGS = re.compile(
    r"\b(?:lunch|break|interval|recess)(?: ?break)?(?:'s)?(?: (?:time|timings?|hours?))?\b"
    r"|\b(?:college|class|slot|campus|working|lecture|period|hour) (?:time|timings?|hours?|slots?)\b|\bslots\b"
    r"|\bhow long\b|\bduration\b"
)
_FILLER = set(
    """a about all also am an and any are as at attend be been bro by can check could daily do does day during each for
    from full give going get got had has have having held hello help here hey hi i if in is it its just kindly know let
    like list me mean my need of ok okay on one or our out please pls regular say sec section see send share should show
    so some student students tell than that the their them then there these they this those to undo up us want was we
    well what what's whats when which will with would you your handle handles teach teaches taking takes take taught
    coming conducted scheduled happen happens year years semester sem batch btech college morning afternoon evening
    noon we'll i'm i've who's where's when's sir's mam's between till until total yeah and/or usually
    normally""".split()
)
_GENERIC = set("engineering system systems introduction principles of and the for lab laboratory advanced free".split())


def _course(text: str, week: Week) -> tuple[str | None, str]:
    """The course that some words of the text name, and the text without them. The longest name wins."""
    words = text.split()
    for length in range(min(8, len(words)), 0, -1):
        for start in range(len(words) - length + 1):
            part = " ".join(words[start : start + length])
            if not re.fullmatch(r"[a-z0-9&+' -]+", part) or set(part.split()) <= _FILLER | _GENERIC:
                continue
            if _names_course(part, week):
                return part, " ".join([*words[:start], "|", *words[start + length :]])
    return None, text


def _names_course(part: str, week: Week) -> bool:
    if re.fullmatch(r"\d{2}[a-z]{2,4}\d{3}", part):
        return True
    if len(part) < 2 or part.split()[0] in _FILLER or part.split()[-1] in _FILLER:
        return False
    if " " not in part and len(part) <= 6 and any(part in initials(name) for name, _ in week.called()):
        return True
    found = week.matching(part)
    if not found or len({item.course_code or item.title for item in found}) > (2 if "elective" in part else 1):
        return False
    return len(part) >= 4 or " " in part


async def read(
    db: AsyncSession, user: CurrentUser, message: str, today: date, previous: dict[str, Any] | None
) -> Lookup | Found | None:
    """The lookup, or an answer about the slots of the day. None when a language model should read the message."""
    text = " ".join(re.sub(r"[?!,;:()\"]+(?!\d)", " ", message.lower().replace("\u2019", "'")).split()).strip(" .")
    if not text or len(text.split()) > 16 or re.search(r"\bexams?\b|\bmid ?sem|\bend ?sem|\bquiz|\bpyqs?\b", text):
        return None
    asked, found = text, dict[str, Any]()

    def take(pattern: re.Pattern[str]) -> re.Match[str] | None:
        nonlocal text
        match = pattern.search(text)
        text = " ".join(pattern.sub(" | ", text).split()) if match else text
        return match

    for name, code in _WRITTEN_OUT:
        text = re.sub(rf"\b(?:{name})(?: engineering| department| dept| branch)?\b", code, text)
    if degree := take(_DEGREE):
        found["degree"] = degree_of(degree[1])
    if year_of_study(text) and take(YEAR):
        found["year"] = True
    if semester := take(SEMESTER):
        found["semester"] = number_of(next(filter(None, semester.groups())))
    if batch := take(re.compile(r"\b(20[12]\d)(?: (?:batch|admissions?))?\b")):
        found["batch_year"] = int(batch[1])
    if programme := take(PROGRAMME):
        found["programme"] = NAMES[programme[1]]
        if programme[2]:
            found["section"] = programme[2].upper()
    if section := take(SECTION):
        found["section"] = next(filter(None, section.groups())).upper()
    sections = take(re.compile(r"\b(?:which|what|all) (?:sections?|secs?|class(?:es)? of \w+)\b")) is not None
    before = previous if previous and previous.get("tool") == "timetable" and not previous.get("teacher") else None
    if before and not found and not re.search(r"\b(?:my|our|us|i|we)\b", asked):
        found |= {
            key: before[key] for key in ("degree", "programme", "section", "semester", "batch_year") if before.get(key)
        }
    if not found.get("programme") and not (user.department_code and user.batch_year and user.section):
        return None

    wanted = Lookup.model_validate({"tool": "timetable", "all_sections": sections, **found})
    wanted = settle(wanted, asked, today)
    weeks, _ = await class_of(db, user, wanted, today)  # None for a class whose timetable is missing.

    advisor = take(_ADVISOR) is not None
    who = take(_WHO) is not None
    course = None
    if weeks:
        course, text = _course(text, weeks[0])
    if re.search(r"\b\d{2}[a-z]{2,4}\d{3}\b", course or "") and not weeks[0].matching(str(course)):
        return None  # The code of a course that this class doesn't have.
    for cue in (_SLOT, *(pattern for _, pattern in _TIMES)):
        take(cue)
    if spelled := re.search(rf"\b({'|'.join(_ORDINAL_SLOT)}) (?:slot|hour|period)\b", asked):
        if spelled[1] not in ("first", "last"):
            wanted = wanted.model_copy(update={"slot": _ORDINAL_SLOT[spelled[1]]})
            text = re.sub(rf"\b{spelled[0]}\b", " | ", text)
    timings = take(_TIMINGS) is not None if not course and not who else False
    day = take(_DAY) is not None
    if not day and (named := calendar_reader.day_named(asked, today)) and take(calendar_reader.WHOLE_DATE):
        wanted, day = wanted.model_copy(update={"weekdays": [DAYS[(named.weekday() + 1) % 7].lower()]}), True
    counted, weekly = take(_COUNT) is not None, take(_WEEKLY) is not None
    lab, theory, free = take(_LAB) is not None, take(_THEORY) is not None, take(_FREE) is not None
    where, when = take(_WHERE) is not None, take(_WHEN) is not None
    moment, lesson = take(_MOMENT) is not None, take(_LESSON) is not None
    if _rest(text):
        return None

    if advisor:
        return None if course or free or day else wanted.model_copy(update={"about": "contact", "weekdays": []})
    named_class = "programme" in found or "section" in found
    timed = wanted.slot or wanted.at or wanted.after or wanted.before
    hours = re.search(r"\bcollege\b", asked) and re.search(r"\b(?:what time|timings?|morning|evening|hours?)\b", asked)
    if timings or hours or (wanted.slot and not (day or course or free or who or named_class)):
        if day or who or free or lab or course:
            return None
        return slots_of_the_day(weeks[0], wanted, asked) if weeks else None
    if who and free and not course:
        # "Which faculty is free now" can only mean the teachers of the class.
        return wanted.model_copy(update={"about": "faculty", "free": True}) if weeks and not lab else None
    update: dict[str, Any] = {"course": course, "labs_only": lab, "free": free}
    if who:
        # "Who teaches os" and "my teachers", but not "who is free".
        ours = re.search(r"\b(?:my|our|us|we|teach\w*)\b", asked) is not None
        if day or free or timed or not (course or named_class or ours):
            return None
        return wanted.model_copy(update={"course": course, "about": "faculty", "weekdays": []})
    if theory and course and not lab:
        update["course"] = f"{course} theory"
    if re.search(r"\bcollege\b", asked) and not day and not course:
        return None  # "When does college start" is about the semester or the usual hours.
    anchored = course or day or timed or free or lab or named_class or (weekly and (lesson or when or counted))
    anchored = anchored or ((moment or when) and lesson) or bool(re.search(r"\btime ?table\b", asked))
    return wanted.model_copy(update=update) if anchored and (course or _is_about_classes(asked) or where) else None


def _rest(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9][a-z0-9'/]*", text) if word not in _FILLER]


def _is_about_classes(text: str) -> bool:
    """A day alone is not enough: "what is there on friday" can mean an event as well."""
    return bool(
        re.search(
            r"\b(?:class(?:es)?|labs?|lectures?|time ?tables?|schedules?|periods?|hours?|slots?|subjects?|free|teach\w*"
            r"|advis[eo]rs?|sessions?|(?:do|will|am|are|did) (?:i|we)|(?:i|we) have|my|our|cse|ece|[a-z]{3} [a-h])\b",
            text,
        )
    )
