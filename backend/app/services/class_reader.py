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
from app.services import calendar_reader, course_names, people_service
from app.services.lookup_service import DAYS, Found
from app.services.programmes import degree_of, initials, year_of_study
from app.services.quick_plan import CLOCK, NAMES, PROGRAMME, SECTION, SEMESTER, YEAR, number_of
from app.services.timetable_service import NTH_CLASS, WHICH_CLASS, Week, class_of, settle, slots_of_the_day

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
    r"\b(?:class |faculty |batch |student )?(?:advis[eo]rs?|counsell?ors?|mentors?|in-?charges?|co-?ordinators?)"
    r"(?:'s?)?(?!\w)|\bclass (?:teachers?|sirs?|mams?)(?:'s?)?(?!\w)"
)
# "How can I contact my advisor": the advisors are shown with their mail addresses in any case.
_REACHED = re.compile(
    r"\b(?:contact(?:ed)?|reach|meet|e-?mails?|mails?|ids?|address(?:es)?|call|talk|speak|message|find|write|names?|details?"
    r"|info|information|how|i|to|phone|mobile|numbers?|no|extension|cell)\b"
)
_ALL = re.compile(r"\b(?:all|every|each|list|everyone)\b")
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
    rf"{NTH_CLASS.pattern}"
    r"|\b(?:right now|now|currently|current|going on|happening|running|ongoing|next|upcoming|first|last|start(?:s|ing)?"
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
    r"\b(?:sun|mon|tue|wed|thu|fri|sat)(?:day|s|sday|nesday|r|rs|rsday|urday)?s?(?:'s)?\b"
    r"|\b(?:today|tomorrow|(?:the )?day before yesterday|yesterday)(?:'s)?\b"
)
_TIMINGS = re.compile(
    r"\b(?:lunch|break|interval|recess)(?: ?break)?(?:'s)?(?: (?:time|timings?|hours?))?\b"
    r"|\b(?:college|class|slot|campus|working|lecture|period|hour) (?:time|timings?|hours?|slots?)\b|\bslots\b"
    r"|\bhow long\b|\bduration\b"
)
_FILLER = set(
    """a about all also am an and any are as at attend be been bro by can check could daily do does did day during
    each for from full give going get got had has have having held hello help here hey hi i if in is it its just
    kindly know
    let like list
    me mean my need of ok okay on one or our out please pls regular say sec section see send share should show
    so some student students tell than that the their them then there these they this those to undo up us want was we
    meet well what
    what's whats when which will with would you your handle handles teach teaches taking takes take taught
    coming conducted scheduled happen happens year years semester sem batch btech college among amongst out
    we'll i'm i've who's where's when's sir's mam's between till until total yeah and/or usually
    normally yes right detail details info information""".split()
)
# settle() reads these.
_PART_OF_DAY = re.compile(
    r"\b(?:in the |this |the )?(?:morning|forenoon|afternoon|evening)s?\b|\b(?:after|before|post|pre) lunch\b"
)
# "What is os about" and "what do we learn in os" ask for the syllabus.
_ABOUT_IT = re.compile(
    r"^what(?:'s| is| are)? .+ (?:all )?about$|^what (?:do|will|can|would) (?:i|we|you) (?:learn|study)\b"
    r"|^what (?:all )?(?:does|do|will) .+ (?:cover|contain|include|deal with|teach)\b|^what is (?:taught|covered)\b"
)
# These ask what the curriculum offers, and not when the elective of this semester is.
_TO_CHOOSE = re.compile(r"\belectives?\b.*\b(?:can|could|should) (?:i|we)\b|\belectives?\b.*\bnext sem")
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
    if _ABOUT_IT.search(text) or _TO_CHOOSE.search(text):
        return None
    asked, found = text, dict[str, Any]()

    def take(pattern: re.Pattern[str]) -> re.Match[str] | None:
        nonlocal text
        match = pattern.search(text)
        text = " ".join(pattern.sub(" | ", text).split()) if match else text
        return match

    for name, code in _WRITTEN_OUT:
        written = re.compile(rf"\b(?:{name})(?: engineering| department| dept| branch)?\b")
        if (word := written.search(text)) and word[0] not in await _course_words(db, user, asked):
            text = written.sub(code, text)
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
    every = r"\b(?:which|what|all) (?:sections?|secs?|class(?:es)? of \w+)\b"
    sections = take(re.compile(rf"{every}|{WHICH_CLASS}")) is not None
    before = previous if previous and previous.get("tool") == "timetable" and not previous.get("teacher") else None
    if before and not found and not re.search(r"\b(?:my|our|us|i|we)\b", asked):
        found |= {
            key: before[key] for key in ("degree", "programme", "section", "semester", "batch_year") if before.get(key)
        }
    if not found.get("programme") and not (user.department_code and user.batch_year and user.section):
        if not (sections and user.department_code):
            return None
        found["programme"] = user.department_code  # "Which section has os on friday", asked by a teacher.

    wanted = Lookup.model_validate({"tool": "timetable", "all_sections": sections, **found})
    wanted = settle(wanted, asked, today)
    weeks, missing = await class_of(db, user, wanted, today)  # None for a class whose timetable is missing.

    advisor = take(_ADVISOR) is not None
    if advisor:
        take(people_service.SITS)
        take(_REACHED)
    who = take(_WHO) is not None
    course = None
    if weeks:
        course, text = _course(text, weeks[0])
    if re.search(r"\b\d{2}[a-z]{2,4}\d{3}\b", course or "") and not weeks[0].matching(str(course)):
        return None  # The code of a course that this class doesn't have.
    for cue in (_SLOT, *(pattern for _, pattern in _TIMES), _PART_OF_DAY):
        take(cue)
    if spelled := re.search(rf"\b({'|'.join(_ORDINAL_SLOT)}) (?:slot|hour|period)\b", asked):
        if spelled[1] not in ("first", "last"):
            wanted = wanted.model_copy(update={"slot": _ORDINAL_SLOT[spelled[1]]})
            text = re.sub(rf"\b{spelled[0]}\b", " | ", text)
    timings = take(_TIMINGS) is not None if not (course or who or _FREE.search(text)) else False
    day = take(_DAY) is not None
    if not day and (named := calendar_reader.day_named(asked, today)) and take(calendar_reader.WHOLE_DATE):
        wanted, day = wanted.model_copy(update={"weekdays": [DAYS[(named.weekday() + 1) % 7].lower()]}), True
    counted, weekly = take(_COUNT) is not None, take(_WEEKLY) is not None
    lab, theory, free = take(_LAB) is not None, take(_THEORY) is not None, take(_FREE) is not None
    where, when = take(_WHERE) is not None, take(_WHEN) is not None
    moment, lesson = take(_MOMENT) is not None, take(_LESSON) is not None
    if left := _rest(text):
        # "When is the compiler design class": a course of the programme that this class doesn't have now, though it
        # may have another one with "design" in its name.
        # The course can still tell which semester is meant.
        if advisor or free or not (weeks or (missing and missing.ask)):
            return None
        known = await course_names.courses_of(db, user, found.get("programme") or user.department_code)
        other = course_names.find(asked, known, lambda word: word in _FILLER)
        if other.sure < 2 and who and "programme" in found:
            # "Who teaches os in mechanical", which has no such course.
            known = await course_names.courses_of(db, user, None)
            other = course_names.find(" ".join(left), known, lambda word: word in _FILLER)
        said = {*left, *_rest(_LESSON.sub(" ", course or ""))}  # "Compiler" and "design class".
        if other.sure < 2 or not said <= set(other.phrase.split()):
            return None
        names = {one.name for one in other.courses}
        course = names.pop() if len(names) == 1 else other.phrase
        return wanted.model_copy(update={"course": course, "about": "faculty" if who else ""})

    if advisor:
        if course or free or day:
            return None
        own = "section" in found or re.search(r"\b(?:my|our|us|i|we|me)\b(?! (?:need|want))", asked)
        wider = {"programme", "batch_year", "year", "semester"} & found.keys() or _ALL.search(asked)
        every_one = sections or (not own and bool(wider))  # "Class advisors of cse 2024".
        return wanted.model_copy(update={"about": "contact", "weekdays": [], "all_sections": every_one})
    named_class = "programme" in found or "section" in found
    timed = wanted.slot or wanted.at or wanted.after or wanted.before
    hours = re.search(r"\bcollege\b", asked) and re.search(
        r"\b(?:what time|timings?|morning|evening|hours?|over|closes?|ends?)\b(?! ?(?:sem|exam))", asked
    )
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
        if (day or timed or moment or lab) and not (course or free or theory):
            return wanted.model_copy(update={"labs_only": lab})  # "Who takes my last class on thursday".
        if day or free or timed or not (course or named_class or ours):
            return None
        return wanted.model_copy(update={"course": course, "about": "faculty", "weekdays": []})
    if theory and course and not lab:
        update["course"] = f"{course} theory"
    if re.search(r"\bcollege\b", asked) and not day and not course:
        return None  # "When does college start" is about the semester or the usual hours.
    anchored = course or day or timed or free or lab or named_class or (weekly and (lesson or when or counted))
    anchored = anchored or ((moment or when) and lesson) or bool(re.search(r"\btime ?table\b", asked))
    # "What do we have now" can only mean a class.
    anchored = anchored or (moment and bool(re.search(r"\bwhat(?:'s| is)?\b.*\b(?:i|we|do i|do we) have\b", asked)))
    return wanted.model_copy(update=update) if anchored and (course or _is_about_classes(asked) or where) else None


async def _course_words(db: AsyncSession, user: CurrentUser, asked: str) -> str:
    """The name of a course of the reader's programme: the "electronics" of "digital electronics" is no department."""
    if not user.department_code:
        return ""
    known = await course_names.courses_of(db, user, user.department_code)
    other = course_names.find(asked, known, lambda word: word in _FILLER)
    return other.phrase if other.sure >= 2 else ""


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
