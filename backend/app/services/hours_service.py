"""When a place on the campus is open, and what it costs.

The library and the canteens have readers of their own. Of the others only the computer labs print their hours, so for
the rest the answer is that nobody prints them, with the number to ask.
"""

import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import CurrentUser
from app.services import people_service, place_service, plain_words, stored_page
from app.services.lookup_service import Found, evidence_from

_ASKED = re.compile(
    r"\b(?:timings?|hours|opening|closing|open|opens|opened|close|closes|closed|till when|until when)\b"
    r"|\bwhat time\b.*\b(?:start|starts|end|ends)\b"
)
_VISITS = re.compile(r"\bcan (?:i|we) (?:go|visit|come|use|enter|get in)\b")
_COSTS = re.compile(r"\b(?:fees?|charges?|price|costs?|membership|how much)\b")
# These have readers of their own, or are open in another sense.
_OTHERS = re.compile(
    r"\b(?:library|canteens?|cafes?|cafeterias?|mess|bus|buses|shuttle|class(?:es)?|exams?(?! (?:office|cell|section))"
    r"|lectures?|periods?|semester"
    r"|registration|portal|website|link|forms?|electives?|free|my|our|time ?table)\b"
)
_FILLER = set(
    """timing timings hours hour open opens opened opening close closes closed closing working time times when what
    till until from now today tomorrow tonight still right currently late early long day days daily every week
    weekday weekdays weekend weekends sunday sundays monday tuesday wednesday thursday friday saturday saturdays
    holiday holidays morning evening night afternoon start starts end ends it be if am pm office visit use using
    allowed usually normally general centre center centers centres fee fees charge charges price cost costs membership
    member members entry much per month monthly year yearly join pay""".split()
)
# "Is there a doctor now" and "doctor timings".
_DOCTOR = re.compile(
    r"\b(?:doctors?|medical officers?)\b(?=.*\b(?:now|today|available|timings?|there|in|come|time)\b)|\b(?:is|are"
    r"|any|when)\b.*\b(?:doctors?|medical officers?)\b"
)
_WITH_A_DOCTOR = set(
    """a an the is are there any doctor doctors medical officer officers available in at clinic campus do does will come
    comes be of for on can see meet i we to me have we've has""".split()
)
NOT_OPEN = "\u2013"
_LABS = {"cplabs", "cad", "cisco", "hwlab", "pglab"}
# The words of the intercom book for the people who look after a place.
_IN_THE_BOOK = {
    "clinic": "clinic",
    "bank": "bank",
    "exam": "exam office",
    "admission": "office admissions",
    "wifi": "icts",
    "security": "security office",
    "gate": "security main gate",
    "guest": "guest house",
    "warden": "council wardens",
    "admin": "accounts",
}


async def asked_about(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    text = " ".join(re.sub(r"[?!,;()\"]+|:(?!\d\d)", " ", message.lower().replace("\u2019", "'")).split())
    costs, clock = _COSTS.search(text) is not None, plain_words.clock_in(text)
    if clock:
        # "Is the lab open at 9 pm" is about the evening.
        text = f"{plain_words.without_clock(text)}{' evening' if clock[1].hour >= 17 else ''}"
    # "Can i use the pool at 7" and "gym at 6 am".
    visits = clock is not None and (_VISITS.search(text) is not None or len(text.split()) <= 3)
    if _PLACED.search(text) and not {*re.findall(r"[a-z]+", text)} - _FILLER - _SMALL_WORDS - _WITH_PLACEMENTS:
        return await _placements(db, user)
    if (
        not (costs or visits or _ASKED.search(text) or _DOCTOR.search(text))
        or _OTHERS.search(text)
        or len(text.split()) > 14
    ):
        return None
    if _DOCTOR.search(text) and not {*re.findall(r"[a-z]+", text)} - _FILLER - _WITH_A_DOCTOR:
        return await _doctors(db, user)
    text = re.sub(r"\bcomputer cent(?:re|er)s?\b", "computer labs", text)
    said = place_service.read(text)
    if not costs and ((said.left - _FILLER and _OFFICE.search(text)) or (not said.places and said.left & _OFFICES)):
        return await _office(db, user, text)
    if said.left - _FILLER or said.room or (not said.places and said.kind != "gym"):
        return None
    if any(place.id in _LABS for place, _ in said.places):
        return None if costs else await _labs(db, user, text)
    return await _not_printed(db, user, said, costs)


# "Is the accounts office open at 4": places that only the intercom book has.
_OFFICE = re.compile(r"\b(?:office|cell|section|counter|desk|department|store)\b")
_OFFICES = {"accounts", "admission", "admissions", "transport", "placement", "placements", "cir", "icts", "press"}


# "When is placement season" and "which companies come for placement".
_PLACED = re.compile(
    r"(?=.*\b(?:placements?|campus (?:drives?|recruitments?|interviews?))\b)"
    r"(?=.*\b(?:when|season|start\w*|begin\w*|dates?|months?|companies|company|visit\w*|which|what time|schedule)\b)"
)
_WITH_PLACEMENTS = set(
    """placement placements campus drive drives recruitment recruitments interview interviews season start starts
    starting begin begins beginning date dates month months company companies visit visits visiting visited come comes
    coming schedule which year final semester sem usually happen happens who contact ask whom until till end ends cir
    recruit recruits recruiting process this next""".split()
)


async def _placements(db: AsyncSession, user: CurrentUser) -> Found | None:
    if not (lines := (await people_service.lines_of(db, user, "cir office"))[:3]):
        return None
    evidence = evidence_from(lines[0][1], lines[0][2], "Intercom", "\n".join(line for line, _, _ in lines))
    shown = "\n".join(f"- {line.replace(' | ', ', ')} [1]" for line, _, _ in lines)
    unsaid = "None of the campus pages I have says when placements start or which companies come."
    direct = f"{unsaid} The placement office (CIR) can tell you:\n\n{shown}"
    return Found([evidence], direct=direct, settled=True, computed=True)


async def _office(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    left = [word for word in re.findall(r"[a-z]+", text) if word not in _FILLER | _SMALL_WORDS]
    named = " ".join(left)
    if not 1 <= len(left) <= 3 or not (lines := (await people_service.lines_of(db, user, named))[:3]):
        return None
    document, page = lines[0][1], lines[0][2]
    evidence = evidence_from(document, page, "Intercom", "\n".join(line for line, _, _ in lines))
    shown = "\n".join(f"- {line.replace(' | ', ', ')} [1]" for line, _, _ in lines)
    called = named if _OFFICE.search(named) else f"{named} office"
    direct = f"None of the campus pages I have prints when the {called} is open. Numbers to ask:\n\n{shown}"
    return Found([evidence], direct=direct, settled=True, computed=True)


_SMALL_WORDS = set(
    """a an the is are was will at in on of for to and or i we you my our can could do does did go come get have has if
    any there here this that please pls tell me about know""".split()
)


# What a question calls a day, and how the page calls it.
_LAB_DAYS = (
    (r"sundays?|weekends?", r"sunday", "On Sundays"),
    (r"saturdays?|weekends?", r"non-working saturday", "On Saturdays without classes"),
    (r"holidays?", r"holiday", "On national holidays"),
    (r"evenings?|nights?|late|after class(?:es)?|after 5(?: ?pm)?", r"extra", "In the evening of a working day"),
)


async def _labs(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """The table of the ICTS page."""
    stored = await stored_page.read(db, user, "Extra Lab Hours", "All Computer Labs")
    if stored is None:
        return None
    document, lines = stored
    rows, quoted, wrong = [], [], False
    for page, line in lines:
        if found := re.match(r"Day: (?P<day>[^|]+) \| Labs: (?P<labs>[^|]+) \| Timings: (?P<hours>.+)$", line):
            starts = re.match(r"(\d{1,2})[:.]\d\d PM to (\d{1,2})[:.]\d\d PM", found["hours"])
            odd = bool(starts and int(starts[1]) % 12 > int(starts[2]) % 12)
            wrong = wrong or odd
            rows.append(f"| {found['day'].strip()} | {found['labs'].strip()} | {found['hours'].strip()}{' *' * odd} |")
            quoted.append((page, line))
        elif found := re.match(r"Day: (?P<day>[^|]+) \| Labs/Timings: (?P<hours>.+)$", line):
            rows.append(f"| {found['day'].strip()} | {found['hours'].strip()} | {NOT_OPEN} |")
            quoted.append((page, line))
    if not rows:
        return None
    evidence = evidence_from(document, quoted[0][0], "Computer lab hours", "\n".join(line for _, line in quoted))
    said = []
    for asked, printed, called in _LAB_DAYS:
        if re.search(rf"\b(?:{asked})\b", text):
            for row in (row for row in rows if re.search(printed, row.split("|")[1].lower())):
                _, _, labs, open_at, _ = (part.strip() for part in row.split("|"))
                said.append(f"- {called}: {labs.lower() if open_at == NOT_OPEN else f'{labs}, {open_at}'} [1]")
    said += [""] if said else []
    said += ["The computer labs are open at these times: [1]", "", "| Day | Labs | Open |", "|---|---|---|", *rows]
    if wrong:
        said += ["", "\\* The page prints it like this, so one of these two times must be wrong."]
    said += ["", "During class hours a lab can be in use by a class."]
    return Found([evidence], direct="\n".join(said), settled=True, computed=True)


async def _doctors(db: AsyncSession, user: CurrentUser) -> Found | None:
    """ "Is there a doctor now": the hours are printed nowhere, so whom to call is what helps."""
    lines = [
        *(await people_service.lines_of(db, user, "medical officer")),
        *await people_service.lines_of(db, user, "clinic"),
    ]
    if not lines:
        return None
    lines = list(dict.fromkeys(lines))[:4]
    document, page = lines[0][1], lines[0][2]
    evidence = evidence_from(document, page, "Intercom", "\n".join(line for line, _, _ in lines))
    shown = "\n".join(f"- {line.replace(' | ', ', ')} [1]" for line, _, _ in lines)
    text = f"None of the campus pages I have prints when a doctor is at the clinic. Call before you go:\n\n{shown}"
    return Found([evidence], direct=text, settled=True, computed=True, choices=["Where is the clinic?"])


async def _not_printed(db: AsyncSession, user: CurrentUser, said: place_service.Read, costs: bool) -> Found | None:
    place = said.places[0][0] if said.places else None
    if place and place.kind in ("canteen", "library", "mess"):
        return None
    sports = said.kind == "gym" or (place is not None and place.kind in ("gym", "sports"))
    if costs and not sports:
        return None
    name = place_service.named(place) if place else "the gym"
    missing = f"None of the campus pages I have prints {f'a fee for {name}' if costs else f'when {name} is open'}"
    words = "gym" if sports else _IN_THE_BOOK.get(place.id) if place else None
    lines = (await people_service.lines_of(db, user, words))[:3] if words else []
    if not lines:
        where = [f"Where is {name}?"] if place else []
        return Found(missing=missing, choices=where, final=True)
    document, page = lines[0][1], lines[0][2]
    evidence = evidence_from(document, page, "Intercom", "\n".join(line for line, _, _ in lines))
    shown = "\n".join(f"- {line.replace(' | ', ', ')} [1]" for line, _, _ in lines)
    text = f"{missing}. The campus intercom book has these numbers to ask:\n\n{shown}"
    return Found([evidence], direct=text, settled=True, computed=True, choices=[f"Where is {name}?"])
