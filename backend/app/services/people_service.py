"""Who somebody is and who holds an office, from the class timetables, the advisor lists and the intercom book."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampusChunk, Document
from app.schemas.auth import CurrentUser
from app.services import advisor_service, teacher_service
from app.services.lookup_service import Found, evidence_from, listed, shifted
from app.services.rbac import reader_scope
from app.services.search_service import Evidence
from app.services.timetable_service import INDIA

INTERCOM = "intercom"
MOST = 8
Line = tuple[str, Document, int]
_DEPARTMENTS = (
    (r"cse|computer science|school of computing", r"\bcse\b|computer science", "CSE"),
    (r"ece|electronics", r"\bece\b|electronics", "ECE"),
    (r"eee|electrical", r"\beee\b|electrical", "EEE"),
    (r"mee|mech\w*", r"\bmech", "Mechanical Engineering"),
    (r"cie|civil", r"civil", "Civil Engineering"),
    (r"che|chemical", r"chemical", "Chemical Engineering"),
    (r"aee|aero\w*", r"aerospace", "Aerospace Engineering"),
    (r"aie|ai|asai|artificial intell?ig?ence", r"artificial|\basai\b", "Artificial Intelligence"),
    (r"cys|cyber ?(?:security)?", r"cyber", "Cyber Security"),
    (r"maths?|mathematics", r"\bmath", "Mathematics"),
    (r"english", r"english", "English"),
    (r"sciences?|physics|chemistry", r"physical sciences|science, school", "Sciences"),
    (r"engineering|engg|ase", r"\bengg\b|\bengineering\b", "Engineering"),
    (r"business|management|mba|asb", r"business|\basb\b", "Business"),
    (r"law", r"\blaw\b|\basl\b|\baisl\b", "Law"),
    (r"food science|fsn", r"food science", "Food Science"),
    (r"social work|msw", r"\bmsw\b", "Social Work"),
    (r"pg(?: programmes?)?", r"\bpg programmes", "PG Programmes"),
)
# What is asked, the words of the line that names the holder, and its nearest offices when nobody is named.
_ROLES = (
    (r"vice[ -]?chair\w*|(?:vice|assistant|asst) hod", r"vice[ -]chair", None, "vice chairperson"),
    (
        r"hods?|heads? of (?:the )?(?:department|dept)|(?:department|dept) heads?|chair ?(?:person|man|woman)s?",
        r"(?<!vice)(?<!vice[ -])chair|principal",
        r"vice[ -]chair|principal|secretary",
        "chairperson",
    ),
    (r"vice[ -]?chancellor|vc", r"vice[ -]chancellor", r"\bvc\b", "vice chancellor"),
    (r"pro[ -]?chancellor", r"^(?!office).*pro-chancellor$", r"pro-chancellor", "pro-chancellor"),
    (r"vice[ -]?principal", r"vice principal", None, "vice principal"),
    (r"principals?", r"(?<!vice )principal", None, "principal"),
    (r"deans?", r"\bdean\b", None, "dean"),
    (r"(?:deputy |dy\.? )?registrar", r"registrar", None, "registrar"),
    (
        r"(?:deputy )?controllers? of (?:the )?exam\w*|coe|exam controller",
        r"controller of exam",
        None,
        "controller of examinations",
    ),
    (r"campus director|director of (?:the )?campus", r"campus director", None, "campus director"),
    (
        r"(?:placement|cir) (?:officer|head|director|in-?charge|coordinator)|heads? of (?:placements?|cir)",
        r"placement|joint director - cir|director's office",
        None,
        "head of placements",
    ),
    (r"librarians?|head of (?:the )?library", r"librarian", None, "librarian"),
    (r"(?:chief |hostel |head )?wardens?", r"warden", None, "warden"),
    (r"(?:campus |college )?(?:doctors?|medical officers?)", r"medical officer", None, "medical officer"),
    (
        r"(?:sports|physical(?: education)?) (?:director|officer|head|in-?charge|sir)",
        r"physical education",
        None,
        "director of physical education",
    ),
    (
        r"students? (?:affairs|welfare) (?:head|dean|officer)|(?:head|dean) of students?(?: affairs| welfare)?",
        r"students affairs",
        None,
        "head of student affairs",
    ),
    (
        r"admissions? (?:head|officer|director|chairman|coordinator)|head of admissions?",
        r"admission",
        None,
        "head of admissions",
    ),
    (r"(?:chief )?finance (?:officer|manager)", r"finance", None, "finance officer"),
    (r"security (?:officer|head|in-?charge)", r"security office", None, "security office"),
    (r"icts (?:director|head)|(?:director|head) of icts", r"director-icts", None, "director of ICTS"),
)
_CONTACT = re.compile(
    r"\b(?:intercom|extension|ext|land ?line|telephone|phones?|mobile|contacts?|call|number|numbers|no|e-?mail|mail)\b"
)
_PHONE = re.compile(r"\b(?:intercom|extension|ext|land ?line|telephone|phones?|mobile|contacts?|call|numbers?)\b")
_MAIL = re.compile(r"\be-?mails?\b|\bmails?(?: ids?)?\b")
SITS = re.compile(r"\b(?:cabins?|seats?|sits?|sitting|office)\b")
_CABIN = re.compile(r"\b(?:cabins?|rooms?|seat|sits?|sitting|office)\b")
_TEACHES = re.compile(r"\b(?:subjects?|courses?|teach(?:es|ing)?|handl(?:es|e|ing)|takes?|taking)\b")
_WHO = re.compile(r"\bwho(?:'?s| is| are)?\b|\babout\b|\bdetails?\b|\bprofile\b|\bdepartment\b|\bdesignation\b")
_FILLER = set(
    """a about address all an and any are at book by campus can current department dept details detail designation do
    does dr email emails extension ext faculty find for from get give have her his i id ids in info information
    intercom is know land landline line list ma'am madam mail mails mam me miss mr mrs ms my name named need no
    number numbers of office official on our phone phones please pls prof professor profile reach s say sir tell
    the their there to teacher telephone us want we what what's whats where which who who's whos whose will with
    you contact contacts call mobile cabin cabins room rooms seat sit sits sitting subject subjects course
    courses teach teaches teaching handle handles handling take takes taking amrita coimbatore college now new
    present head""".split()
)
# What students call an office, and the words of the address book.
_OFFICES = (
    (r"exam(?:ination)?s? (?:cell|section|dep\w+|office)|coe office", "exam office"),
    (r"(?:campus |college )?hospital|medical cent(?:re|er)|health cent(?:re|er)", "clinic"),
    (r"hostel office|hostel (?:warden|in-?charge)", "council of wardens"),
    (r"(?:accounts?|fees?)(?: section| department| counter)?(?: office)?", "accounts"),
    (r"placements?(?: cell| office| department)?|cir office", "cir office"),
    (r"(?:it|wifi|wi-fi|internet|network) (?:support|help ?desk|help|office|team)", "icts"),
    (r"admissions?(?: office| cell)?", "office admissions"),
    (r"(?:sports|gym)(?: office| department)?", "gym"),
    (r"security(?: guards?)?(?: office)?", "security"),
    (r"library(?: office| desk)?", "library"),
    (r"transport(?: office)?|bus office", "transport"),
)


@dataclass
class Someone:
    names: list[str] = field(default_factory=list)
    initials: set[str] = field(default_factory=set)
    teaches: list[teacher_service.Held] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    looks_after: list[advisor_service.Listed] = field(default_factory=list)


def _people_on(line: str) -> list[str]:
    """Everybody whom a line names. Teachers who share a room have one extension."""
    parts = re.split(r"(?i)[,&/]|(?=\b(?:dr|mr|mrs|ms|prof)\b)", line.split(" | ")[0])
    named = [
        " ".join(part.split()).strip(" -") for part in parts if re.match(r"(?i)\s*(?:dr|mr|mrs|ms|prof|br)\b", part)
    ]
    return [name for name in named if not re.search(r"(?i)\b(?:cabin|room|lab|office|chair\w*|director|head)\b", name)]


async def _intercom(db: AsyncSession, user: CurrentUser) -> list[Line]:
    rows = await db.execute(
        select(CampusChunk.content, CampusChunk.page_number, Document)
        .join(Document, Document.id == CampusChunk.document_id)
        .where(reader_scope(user), Document.metadata_json["category"].astext == INTERCOM)
    )
    found: dict[str, Line] = {}
    for content, page, document in rows:
        for line in content.splitlines():
            if " | " in line:
                found.setdefault(line, (line, document, page))
    return list(found.values())


async def asked_about(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    text = " ".join(re.sub(r"[?!,;()\"]+|:(?!\d\d)", " ", message.lower().replace("\u2019", "'")).split()).strip(" .")
    if (
        not text
        or len(text.split()) > 12
        or re.search(r"\bexam (?:date|schedule)|\bhow (?:to|do|does|can)\b(?! i (?:contact|call|reach|find))", text)
    ):
        return None
    text = re.sub(r"\bhow (?:to|do|can) (?:i |we )?(?:contact|call|reach|find)\b", "contact", text)
    if re.search(r"\bhow\b", text):
        return None
    if found := await _own_teacher(db, user, text):
        return found
    return await _holder(db, user, text) or await _person(db, user, text) or await _office(db, user, text)


# ---------------------------------------------------------------------------------------------------------------------
# Offices


def _book(lines: list[Line], intro: str, more: int = 0) -> Found:
    document, page = lines[0][1], lines[0][2]
    printed = [re.sub(r"(?<=[a-z]{3})\. (?=\|)| (?=\|)", "", line).replace("| ", ", ") for line, _, _ in lines]
    shown = "\n".join(f"- {line} [1]" for line in printed)
    after = f"\n\n{more} more match. Add a name or a department." if more > 0 else ""
    evidence = evidence_from(document, page, "Intercom", "\n".join(line for line, _, _ in lines))
    return Found([evidence], direct=f"{intro}\n\n{shown}{after}", settled=True)


async def _holder(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Who is the HOD of CSE" and "dean of engineering"."""
    for asked, named, near, called in _ROLES:
        if not (role := re.search(rf"\b(?:{asked})\b", text)):
            continue
        rest = f"{text[: role.start()]} {text[role.end() :]}"
        department = next((one for one in _DEPARTMENTS if re.search(rf"\b(?:{one[0]})\b", rest)), None)
        own = re.search(r"\b(?:our|my)\b", text) is not None or called == "chairperson"
        if department is None and own and user.department_code:
            department = next((one for one in _DEPARTMENTS if re.search(one[0], user.department_code.lower())), None)
        if department:
            rest = re.sub(rf"\b(?:{department[0]})\b", " ", rest)
        if set(re.findall(r"[a-z']+", rest)) - _FILLER:
            return None
        lines = await _intercom(db, user)
        if department:
            lines = [one for one in lines if re.search(department[1], one[0].lower())]
        held = [one for one in lines if re.search(named, one[0].lower())]
        # The person comes before the office and the secretary.
        held.sort(key=lambda one: (not re.match(r"(?:Dr|Mr|Ms|Mrs|Prof|Br)\b", one[0]), "office" in one[0].lower()))
        where = f" of {department[2]}" if department else ""
        named_people = [one for one in held if re.match(r"(?:Dr|Mr|Ms|Mrs|Prof|Br)\b", one[0])]
        if held and (named_people or not near):
            intro = f"The campus intercom book lists for the {called}{where}:"
            if re.search(r"\be?-?mails?\b", text) and not any("@" in one[0] for one in held[:MOST]):
                intro = f"The campus intercom book prints no e-mail address for the {called}{where}. It lists:"
            return _book(held[:MOST], intro, len(held) - MOST)
        others = [one for one in lines if near and re.search(near, one[0].lower())]
        if others:
            intro = f"The campus intercom book doesn't name the {called}{where}. The nearest it lists:"
            return _book(sorted(others, key=lambda one: one not in held)[:MOST], intro, len(others) - MOST)
        return None
    return None


# When a person is free, and what else is asked with it.
_FREE_WHEN = re.compile(
    r"\b(?:free|available|availability|busy|class(?:es)?|time ?tables?|schedule|slots?|hours?|timings?|time|when|now"
    r"|right"
    r"|currently|moment|today|tomorrow|(?:sun|mon|tues|wednes|thurs|fri|satur)days?|this|next|week|after|before|till|until"
    r"|\d+(?:[:.]\d+)?|am|pm|meet|have|has|had|having|there|if|been|busy|see|morning|afternoon|evening|lunch)\b"
)


# "Hod timings", "office hours of the dean" and "when can i meet the hod".
_VISITS = re.compile(
    r"\b(?:office |visiting |working |cabin |meeting )?(?:hours?|timings?)\b"
    r"|\b(?:when|what time) (?:can|could|should|do|may) (?:i|we|students?)"
    r" (?:meet|see|visit|catch|find|go to|talk to)\b"
    r"|\btill (?:when|what time)\b"
)


async def role_hours(db: AsyncSession, user: CurrentUser, message: str, today: date) -> Found | None:
    """ "Is the hod of ece free now": the intercom book names them, and the class timetables have their classes."""
    text = " ".join(re.sub(r"[?!,]", " ", message.lower().replace("\u2019", "'").replace("'s ", " ")).split())
    visits = _VISITS.search(text) is not None
    if len(text.split()) > 14 or not (visits or teacher_service.asks_hours(text)):
        return None
    text = re.sub(r"\b(?:office|visiting|cabin|meeting)\b(?= (?:hours?|timings?)\b)", " ", text)
    called = next((one[3] for one in _ROLES if re.search(rf"\b(?:{one[0]})\b", text)), None)
    held = await _holder(db, user, " ".join(_FREE_WHEN.sub(" ", text).split())) if called else None
    if held is None or held.direct is None:
        return None
    names = re.findall(r"^((?:Dr|Mr|Ms|Mrs|Prof|Br)\b[^|,\n]*)", held.evidence[0].content, re.M)
    unsaid = f"None of the pages I have prints when the {called} can be met. " if visits else ""
    if not names or "doesn't name" in held.direct:
        held.direct = f"{unsaid or 'I cannot tell when they are free. '}{held.direct}"
        return held
    name = names[0].strip()
    wanted = await teacher_service.hours_of(db, user, name, message, today)
    if wanted is None or not wanted.direct:
        unsaid = unsaid or f"The class timetables don't name {name}, so I can't tell when they are free."
        held.direct = f"{unsaid.strip()}\n\n{held.direct}"
        return held
    first = f"{unsaid}The campus intercom book names **{name}** as the {called}. [1] In the class timetables:"
    wanted.direct = f"{first}\n\n{shifted(wanted.direct, 1)}"
    wanted.evidence = [held.evidence[0], *wanted.evidence]
    return wanted


BOOK = "From the campus intercom address book:"
_HAS_ROOM = re.compile(r"\b(?:office|reception|cell|section|counter|desk)\b")


def _stem(word: str) -> str:
    return re.sub(r"(?:ies|y|ian|s)$", "", word) if len(word) > 4 else word


async def lines_of(db: AsyncSession, user: CurrentUser, words: str) -> list[Line]:
    """The lines of the intercom book with all of some words, the offices first."""
    wanted = {_stem(word) for word in words.split()}
    found = [
        one
        for one in await _intercom(db, user)
        if wanted <= {_stem(word) for word in re.findall(r"[a-z0-9]+", one[0].lower())}
    ]
    return sorted(found, key=lambda one: ("office" not in one[0].lower(), len(one[0])))


async def _office(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Exam cell contact number", "extension of the library", and "where is the accounts office"."""
    where = re.match(r"(?:where is|where's|which room is|location of)\b", text) and _HAS_ROOM.search(text)
    if not (_PHONE.search(text) or where):
        return None
    if where:
        text = re.sub(r"^(?:where is|where's|which room is|location of)", " ", text)
    for asked, printed in _OFFICES:
        if re.search(rf"\b(?:{asked})\b", text):
            text = re.sub(rf"\b(?:{asked})\b", printed, text, count=1)
            break
    kept = _FILLER - ({"office"} if re.search(r"\b(?:exam|cir) office\b|\boffice admissions\b", text) else set())
    wanted = {_stem(word) for word in re.findall(r"[a-z0-9]+", text.replace("'s", "")) if word not in kept}
    if not wanted:
        return None
    found = [
        one
        for one in await _intercom(db, user)
        if wanted <= {_stem(word) for word in re.findall(r"[a-z0-9]+", one[0].lower())}
    ]
    if not found:
        return None
    # The office itself comes before the people and rooms around it.
    found.sort(key=lambda one: ("office" not in one[0].lower(), len(one[0])))
    intro = "I have no room for it. The campus intercom book can help you to ask:" if where else BOOK
    return _book(found[:MOST], intro, len(found) - MOST)


# ---------------------------------------------------------------------------------------------------------------------
# People


def _name_words(name: str) -> tuple[frozenset[str], set[str]]:
    """The long words of a name and its initials. "Dr.Kumar T" and "Dr. T. Kumar" are one person."""
    parsed = teacher_service.people_in(name.split(" | ")[0].split(",")[0])
    return (parsed[0][1], set(parsed[0][2])) if parsed else (frozenset(), set())


def _close(word: str, known: Iterable[str]) -> str | None:
    if len(word) < 5:
        return None
    ranked = max(((SequenceMatcher(None, word, name).ratio(), name) for name in known), default=(0.0, ""))
    return ranked[1] if ranked[0] >= teacher_service.SIMILAR else None


async def _everybody(db: AsyncSession, user: CurrentUser) -> dict[frozenset[str], list[Someone]]:
    """Everyone in the timetables, the advisor lists and the intercom book, by the long words of their names."""
    if (known := db.info.get(("people", user.id))) is not None:
        return cast(dict[frozenset[str], list[Someone]], known)
    people: dict[frozenset[str], list[Someone]] = {}

    def add(name: str) -> Someone:
        words, letters = _name_words(name)
        same = people.setdefault(words, [])
        someone = next((one for one in same if not one.initials or not letters or one.initials == letters), None)
        if someone is None:
            someone = Someone()
            same.append(someone)
        someone.initials |= letters
        someone.names.append(name.split(" | ")[0].split(",")[0].strip())
        return someone

    for teacher in await teacher_service.everyone(db, user):
        add(teacher.name).teaches += teacher.classes
    for row, document in await advisor_service.everyone(db, user):
        add(row["name"]).looks_after.append((row, document))
    for line in await _intercom(db, user):
        for name in _people_on(line[0]):
            add(name).lines.append(line)
    people.pop(frozenset(), None)
    db.info["people", user.id] = people
    return people


@dataclass
class Reached:
    """How somebody can be reached, with the pages that say so."""

    mails: list[tuple[str, Document, int]] = field(default_factory=list)
    phones: list[Line] = field(default_factory=list)


async def reached(db: AsyncSession, user: CurrentUser, name: str) -> Reached:
    """The e-mail addresses and extensions that the lists give for one teacher."""
    words, letters = _name_words(name)
    same = (await _everybody(db, user)).get(words, [])
    someone = next((one for one in same if not one.initials or not letters or one.initials == letters), None)
    if someone is None or not words:
        return Reached()
    mails = {row["email"]: (row["email"], document, row["page"]) for row, document in someone.looks_after}
    return Reached([mail for email, mail in mails.items() if email], someone.lines)


def number_on(line: str) -> str:
    """ "extension 5795, 0422 2685795" of a line of the intercom book."""
    told = [part.strip() for part in line.split(" | ")[1:] if re.match(r"\s*(?:extension\b|[\d\s/&,-]+$)", part)]
    return ", ".join(told) + (" (shared room)" if len(_people_on(line)) > 1 else "")


_NOT_GIVEN = "The timetable doesn't give their phone number or email."


_WANTS_PHONE = re.compile(r"\b(?:phone|mobile|numbers?|extension|call|cell)\b")


async def _with_phones(db: AsyncSession, user: CurrentUser, found: Found) -> Found:
    """The advisor lists print mail addresses. The intercom book may have an extension."""
    lines = []
    for name in dict.fromkeys(re.findall(r"\*\*([^*]+)\*\*", found.direct or "")):
        for line, document, page in (await reached(db, user, name)).phones[:2]:
            found.evidence.append(evidence_from(document, page, "Intercom", line))
            lines.append(f"- {name}: {number_on(line)} [{len(found.evidence)}]")
    said = "In the intercom book:\n\n" + "\n".join(lines) if lines else "The intercom book has no number for them."
    found.direct = f"{found.direct}\n\n{said}"
    return found


async def with_contacts(db: AsyncSession, user: CurrentUser, found: Found, message: str) -> Found:
    """The answer to "my os teacher email" with what the other lists have about that teacher."""
    if found.direct and SITS.search(message.lower()):
        found.direct = f"The records don't say where they sit. {found.direct}"
    if found.direct and "class advisors are" in found.direct and _WANTS_PHONE.search(message.lower()):
        return await _with_phones(db, user, found)
    if not found.direct or _NOT_GIVEN not in found.direct:
        return found
    said = []
    for name in re.findall(r"\*\*([^*]+)\*\*", found.direct.split(_NOT_GIVEN)[0])[:3]:
        known = await reached(db, user, name)
        for email, document, page in known.mails:
            found.evidence.append(evidence_from(document, page, "Class advisors", f"{name}: {email}"))
            said.append(f"{name}: {email} [{len(found.evidence)}]")
        for line, document, page in known.phones[:2]:
            found.evidence.append(evidence_from(document, page, "Intercom", line))
            said.append(f"{name}, in the intercom book: {number_on(line)} [{len(found.evidence)}]")
    instead = "\n".join(f"- {one}" for one in said) or (
        "Neither the timetable, the advisor list nor the intercom book gives their phone number or e-mail address."
    )
    found.direct = found.direct.replace(_NOT_GIVEN, instead)
    return found


async def _own_teacher(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "My os teacher email" and "cabin of my daa sir": the name stands in the timetable of the reader's class."""
    named = teacher_service.OF_COURSE.search(text)
    if named is None or not (_CONTACT.search(text) or _CABIN.search(text)):
        return None
    rest = f"{text[: named.start()]} {text[named.end() :]}"
    if set(re.findall(r"[a-z]+", rest)) - _FILLER:
        return None
    teacher = await teacher_service.of_own_course(db, user, text, datetime.now(INDIA).date())
    if teacher is None:
        return None
    words, letters = _name_words(teacher.name)
    same = (await _everybody(db, user)).get(words, [])
    someone = next((one for one in same if not one.initials or not letters or one.initials == letters), None)
    return _profile(someone, text) if someone else None


async def _person(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Who is Asha Rao", "velraj sir cabin" and a name alone."""
    said = [word for word in re.findall(r"[a-z]+", text.replace("'s", "")) if word not in _FILLER]
    long, short = {word for word in said if len(word) > 2}, {word for word in said if len(word) <= 2}
    if not long or len(said) > 5:
        return None
    people = await _everybody(db, user)
    known = {word for words in people for word in words}
    cue = bool(_WHO.search(text) or _CONTACT.search(text) or _CABIN.search(text) or _TEACHES.search(text))
    cue = cue or re.search(r"\b(?:dr|mr|mrs|ms|prof|sir|mam|madam)\b", text) is not None
    exact = set[str]()
    for word in long:
        near = word if word in known else _close(word, known) if cue else None
        if near is None:
            return None
        exact.add(near)
    fitting = [one for words, same in people.items() if exact <= words for one in same]
    if short:
        fitting = [one for one in fitting if short <= one.initials or "".join(sorted(short)) in one.initials] or fitting
    whole = [one for words, same in people.items() if exact == words for one in same if one in fitting]
    fitting = whole or fitting
    if not fitting or len(fitting) > MOST:
        return None
    if len(fitting) > 1:
        names = sorted({max(one.names, key=len) for one in fitting})
        if len(names) > 1:
            return Found(ask=f"Which one: {listed(names, 'or')}?", choices=[f"Who is {name}?" for name in names[:6]])
    return _profile(fitting[0], text)


def _profile(person: Someone, text: str) -> Found:
    name = max(person.names, key=len)
    evidence: list[Evidence] = []
    number: dict[tuple[UUID, str], int] = {}
    lines: list[str] = []

    def source(document: Document, page: int, section: str, content: str) -> str:
        key = (document.id, section)
        if key not in number:
            evidence.append(evidence_from(document, page, section, content))
            number[key] = len(evidence)
        return f"[{number[key]}]"

    courses: dict[str, dict[str, Document]] = {}
    for item, document, assists in person.teaches:
        title = re.split(r" \(Lab\)| \u2013 | (?=(?:Dr|Mr|Ms|Mrs|Prof)\b)", item.title)[0].strip(" -,(")
        if assists or title.lower().startswith("mentoring"):
            continue
        who = f"{item.department_code} {item.section} semester {item.semester}"
        courses.setdefault(title, {}).setdefault(who, document)
    for title, classes in list(courses.items())[:6]:
        taught = [
            f"{who} {source(one, 1, 'Class timetable', f'{who}: {title}, {name}')}" for who, one in classes.items()
        ]
        lines.append(f"- Teaches **{title}** to {listed(taught[:6])}")
    for row, document in person.looks_after:
        code, section = advisor_service.class_of(row)
        batch = f"{row['batch']} batch" if row["batch"] else "PG"
        said = f"{row['department']} {row['class']}: {row['name']}, {row['email'] or ''}"
        role = "Batch coordinator" if "oordinator" in row["class"] else "Class advisor"
        mark = source(document, row["page"], "Class advisors", said)
        lines.append(f"- {role} of {f'{code} {section}'.strip()}, {batch} {mark}")
    mails = {row["email"]: (row, document) for row, document in person.looks_after if row["email"]}
    for email, (row, document) in mails.items():
        lines.append(f"- E-mail: {email} {source(document, row['page'], 'Class advisors', email)}")
    for line, document, page in person.lines[:3]:
        shared = len(_people_on(line)) > 1
        about = "" if shared else ", ".join(line.split(" | ")[0].split(",")[1:]).strip()
        rest = ", ".join(filter(None, [about, *(part.strip(" .") for part in line.split(" | ")[1:])]))
        rest += ", a room shared with other teachers" if shared else ""
        lines.append(f"- In the intercom book: {rest} {source(document, page, 'Intercom', line)}")
    unknown = []
    if _CABIN.search(text) and not any("cabin" in line.lower() for line, _, _ in person.lines):
        unknown.append("cabin")
    if _PHONE.search(text) and not person.lines:
        unknown.append("phone number")
    if _MAIL.search(text) and not mails:
        unknown.append("e-mail address")
    opening = f"**{name}**"
    if unknown:
        opening += f": the records don't give their {listed(unknown, 'or')}. They do give this:"
    helps = [item for item, _, assists in person.teaches if assists]
    if not lines and helps:
        document = person.teaches[0][1]
        title = helps[0].title
        lines.append(f"- Assists in {title} {source(document, 1, 'Class timetable', f'{title}: {name}')}")
    return Found(evidence, direct="\n".join([opening, "", *lines]), settled=True, computed=True)
