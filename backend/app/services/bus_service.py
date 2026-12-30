"""The college buses from and to the city, from the page that lists their routes. The shuttle is another bus."""

import re
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.schemas.auth import CurrentUser
from app.services import plain_words, shuttle_service, stored_page
from app.services.lookup_service import Found, evidence_from

_BUS = re.compile(r"\b(?:bus(?:es)?)\b")
_ROW = re.compile(r"S\.No: (\d+) \| Bus Route: (.+?) \| Starting Point: (.+?) \| Boarding Points: (.+)")
_TIMES = re.compile(r"start\s*@?\s*([\d.:]+ ?[ap]m).*?leave the campus\s*@?\s*([\d.:]+ ?[ap]m)", re.IGNORECASE)
_CONTACT = re.compile(r"contact\D{0,20}(\d[\d -]{8,14}\d)", re.IGNORECASE)
# Another bus, or something the page can't settle.
_NOT_THESE = re.compile(
    r"\b(?:ksrtc|setc|government|govt|town|private|volvo|sleeper|intercity|redbus|bengaluru|chennai)\b"
)
# "Transport office number" and "whom do I call about the college bus".
_OFFICE = re.compile(r"\btransport(?:ation)?(?: (?:office|department|section|in-?charge|cell))?\b")
_CALL = re.compile(r"\b(?:phone|contact|call|mobile|telephone|helpline|landline|email|mail)\b")
_MONEY = re.compile(r"\b(?:fees?|fares?|cost|price|charges?|pass(?:es)?|card|free|pay|amount|how much|rate)\b")
_DAYS = re.compile(r"\b(?:sundays?|saturdays?|holidays?|weekends?|vacations?|every ?day|daily)\b")
_ALL = re.compile(r"\b(?:routes?|list|all|which places|how many|where all|places|stops?|points?)\b")
_FILLER = set(
    """a about afternoon all am an and any are at available boarding bus buses by campus can catch college could day
    daily details do does eastern evening every everyday facility first for from get give go goes going have holiday
    holidays home how hostel i in is it its last late latest leave leaves list many me morning much my near nearest next
    no number numbers of on one our pick pickup place places please point points reach reaches return returning route
    routes run runs saturday saturdays schedule service services show start starting starts stop stops sunday sundays
    take tell the their there these through time timing timings times to today tomorrow transport transportation travel
    under university us via want way we weekend weekends what when where which will with you fee fees fare fares cost
    price charge charges pass passes card free pay amount rate register apply amrita coimbatore city day scholar
    scholars student students vacation drop drops back come comes coming tomorrows am pm that area side towards till
    also office department section incharge charge cell phone contact call mobile telephone helpline landline whom who
    email mail regarding ask bus's open opens opened close closes closed timing too also only alone""".split()
)


@dataclass
class Route:
    number: str
    name: str
    start: str
    stops: list[str]
    line: str
    page: int


@dataclass
class _Page:
    document: Document
    routes: list[Route]
    leaves_city: str
    leaves_campus: str
    phone: str | None


def _stops(printed: str) -> list[str]:
    parts = [part.strip(" .") for part in re.split(r"\s*[\u2013-]\s*", printed) if part.strip(" .")]
    joined: list[str] = []
    for part in parts:
        if joined and re.fullmatch(r"[IVX]+", part):
            joined[-1] += f" {part}"  # "Kuruchi Phase - II" is one stop.
        elif part.lower() != "campus":
            joined.append(part)
    return joined


def _clock(printed: str) -> str:
    found = re.match(r"0?(\d{1,2})[.:](\d{2}) ?([ap]m)", printed, re.IGNORECASE)
    return f"{found[1]}:{found[2]} {found[3].upper()}" if found else printed


async def _page(db: AsyncSession, user: CurrentUser) -> _Page | None:
    stored = await stored_page.read(db, user, "| Bus Route: ", "Boarding Points")
    if stored is None:
        return None
    document, lines = stored
    routes: dict[str, Route] = {}
    times = phone = None
    for page, line in lines:
        if row := _ROW.search(line):
            routes[row[1]] = Route(row[1], row[2].strip(), row[3].strip(), _stops(row[4]), line, page)
        times = times or _TIMES.search(line)
        phone = phone or _CONTACT.search(line)
    if not routes or times is None:
        return None
    ordered = sorted(routes.values(), key=lambda route: int(route.number))
    return _Page(document, ordered, _clock(times[1]), _clock(times[2]), phone[1].strip() if phone else None)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _serving(routes: list[Route], wanted: list[str]) -> list[tuple[Route, str]]:
    """Routes with a stop of this name, and how that stop is printed."""
    found = []
    for route in routes:
        for stop in dict.fromkeys([route.name, route.start, *route.stops]):
            words = _words(stop)
            if all(word in words or get_close_matches(word, words, 1, 0.84) for word in wanted):
                found.append((route, stop))
                break
    return found


async def asked_about(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    """None when it is about another bus, or when a word stays unexplained that is no stop."""
    text = " ".join(re.sub(r"[?!,]|\.(?!\d\d)", " ", message.lower()).split())
    calls = _CALL.search(text) or (_OFFICE.search(text) and re.search(r"\bnumbers?\b|\boffice\b", text))
    if not (_BUS.search(text) or (calls and _OFFICE.search(text))) or len(text.split()) > 16:
        return None
    if shuttle_service.is_named(text) or _NOT_THESE.search(text):
        return None
    page = await _page(db, user)
    if page is None:
        return None
    clock = plain_words.clock_in(text)
    text = plain_words.without_clock(text)
    left = [word for word in _words(text) if word not in _FILLER and not word.isdigit()]
    noted: dict[str, Any] = {"tool": "bus"}
    choices = ["List all college bus routes", "Campus shuttle timings"]
    when = f"All college buses leave their starting point at **{page.leaves_city}** and the campus at"
    when += f" **{page.leaves_campus}**."
    ask = f" For questions the page names one number: {page.phone}." if page.phone else ""
    about = "\n".join([f"Buses start at {page.leaves_city} and leave the campus at {page.leaves_campus}.{ask}"])

    def reply(lines: list[str], routes: list[Route]) -> Found:
        held = "\n".join([about, *(route.line for route in routes)])
        source = evidence_from(page.document, 1, "Bus routes", held)
        return Found([source], direct="\n".join(lines), choices=choices, computed=True, noted=noted)

    if left:
        serving = _serving(page.routes, left)
        if not serving:
            named = " ".join(left).title()
            starts = ", ".join(route.name for route in page.routes)
            if len(left) > 3:
                return None
            lines = [f"No college bus route lists **{named}** as a boarding point. [1]", ""]
            return reply([*lines, f"The {len(page.routes)} routes are: {starts}.{ask}"], page.routes)
        places = sorted({stop for _, stop in serving}, key=len)
        one = len(serving) == 1
        lines = [
            f"{'One college bus route stops' if one else f'{len(serving)} college bus routes stop'} at"
            f" **{places[0]}**: [1]",
            "",
        ]
        for route, _ in serving:
            stops = " \u2192 ".join(route.stops)
            lines.append(f"- **Route {route.number}, {route.name}** starts at {route.start}: {stops} \u2192 Campus")
        return reply([*lines, "", f"{when} The times at the stops in between aren't printed."], [r for r, _ in serving])
    if calls:
        if not page.phone:
            return Found(missing="The bus page prints no phone number", final=True)
        said = f"For the college buses, the bus page gives one number: **{page.phone}**. [1]"
        said += " It names no transport office." if _OFFICE.search(text) else ""
        return reply([said], [])
    if _MONEY.search(text):
        return reply([f"The bus page names no fee and says nothing about a bus pass.{ask} [1]", "", when], [])
    if _DAYS.search(text):
        said = f"The bus page doesn't say on which days the buses run.{ask} [1]"
        return reply([said, "", when], [])
    if _ALL.search(text):
        lines = [
            f"There are {len(page.routes)} college bus routes: [1]",
            "",
            "| Route | Starts at | Stops |",
            "|---|---|---|",
        ]
        lines += [f"| {r.number}. {r.name} | {r.start} | {', '.join(r.stops)} |" for r in page.routes]
        return reply([*lines, "", when], page.routes)
    if clock and clock[0] in ("at", "around", "after", "past", "from"):
        at = f"{clock[1].hour % 12 or 12}:{clock[1]:%M} {clock[1]:%p}"
        if at not in (page.leaves_city, page.leaves_campus):
            when = f"The bus page prints no college bus {clock[0]} {at}. {when}"
    lines = [f"{when} [1]", "", f"There are {len(page.routes)} routes. Tell me your area and I can name yours."]
    return reply(lines, [])
