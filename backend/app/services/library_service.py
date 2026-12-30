"""The library: its hours, and what the printed rules say about borrowing. Read from the library's own pages."""

import re
from datetime import datetime, time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.processing.campus.calendar import say_date
from app.processing.common.text_dates import MONTH
from app.schemas.auth import CurrentUser
from app.services import calendar_reader, calendar_service, plain_words, stored_page
from app.services.calendar_days import why_off
from app.services.lookup_service import Found, evidence_from
from app.services.rbac import degree_code
from app.services.search_service import Evidence

_LIBRARY = re.compile(r"\b(?:central |college |campus |digital )?library\b")
# "Fine for late books" and "how to renew a book" can only mean the library.
_BOOKS = re.compile(
    r"(?=.*\bbooks?\b)(?=.*\b(?:fines?|overdue|late|renew\w*|reissue|borrow\w*|lend\w*|return\w*|due date|lost"
    r"|how many books (?:can|may|do|does|could|should) (?:i|we|a student|students|ug|pg) (?:take|get|keep|have"
    r"|issue))\b)"
    r"(?!.*\b(?:text ?books?|note ?books?|record books?|book ?stores?|book ?shops?|bus|ticket)\b)"
)
_CLOCK = r"(\d{1,2}|midnight)(?:[:.](\d{2}))? ?([ap]m)?"
_SPAN = re.compile(rf"^{_CLOCK} ?(?:-|to) ?{_CLOCK}$", re.IGNORECASE)
_HOURS = re.compile(
    r"\b(?:timings?|time|hours?|open|opens|opened|opening|close|closes|closed|closing|working|till|until|when|now)\b"
)
_FINE = re.compile(r"\b(?:fines?|overdue|penalty|late (?:fees?|returns?|charges?))\b")
_RENEW = re.compile(r"\b(?:renew\w*|extend|extension|reissue|re-issue)\b")
_LOST = re.compile(r"\b(?:lost|lose|losing|missing|damaged?|torn)\b")
_BORROW = re.compile(
    r"\b(?:borrow\w*|take|taken|lend\w*|issued?|limit|how many (?:books?|days?)|how long|keep|return|loan|due date)\b"
)
_CARD = re.compile(r"\b(?:membership|member|cards?|join|entry|enter)\b")
_ALL_RULES = re.compile(r"\b(?:rules?|regulations?|policy|policies)\b")
_FILLER = set(
    """a about after all allowed am an and any are at be been book books borrow borrowed borrowing by can card central
    charge charges close closed closes closing college campus date day days digital do does due during enter entry exam
    exams examination examinations extend extension fee fees fine fines for from get give go have holiday holidays hour
    hours how i if in is it its join keep last late lend lending library limit loan long lost lose losing many maximum
    max me member membership midnight missing much my need night no now of on once one open opened opening opens or our
    overdue pay penalty per period please return returned returning renew renewal renewed renewing reissue rule rules
    study student students take taken tell the their there they till time times timing timings to today tomorrow until
    ug pg us want we week weekday weekdays weekend weekends what when which will with work working you phd btech mtech
    faculty teacher teachers damaged damage torn issue issued at sunday sundays saturday saturdays monday tuesday
    id identity cards needed required require necessary compulsory must show carry bring without regulation regulations
    policy policies main all
    wednesday thursday friday which reading room tonight evening morning this next coming""".split()
)


def _moment(hour: str, minute: str | None, half: str | None) -> time | None:
    """Midnight has no time of its own on the same day."""
    if hour.lower() == "midnight":
        return None
    number = int(hour) % 12 + (12 if (half or "").lower() == "pm" else 0)
    return time(number, int(minute or 0))


def _say(at: time | None) -> str:
    return "midnight" if at is None else f"{at.hour % 12 or 12}{f':{at:%M}' if at.minute else ''} {at:%p}"


class _Hours:
    def __init__(
        self, document: Document, page: int, lines: list[str], kinds: dict[str, tuple[time | None, ...]]
    ) -> None:
        self.document, self.page, self.lines, self.kinds = document, page, lines, kinds

    def evidence(self) -> Evidence:
        return evidence_from(self.document, self.page, "Library hours", "\n".join(self.lines))

    def say(self, kind: str) -> str:
        opens, closes = self.kinds[kind]
        return f"{_say(opens)} to {_say(closes)}"


def _kind(label: str) -> str | None:
    label = label.lower()
    if "exam" in label:
        return "exams"
    if "sunday" in label or "holiday" in label:
        return "off"
    if "saturday" in label:
        return "saturday"
    return "working" if re.search(r"monday|working|weekday", label) else None


async def _hours(db: AsyncSession, user: CurrentUser) -> _Hours | None:
    """From the handbook of the year, whose table was read with the first row as its heading, or from the rules."""
    for marks in (("LIBRARY TIMING", "During examinations"), ("Library Rules", "Working Hours")):
        stored = await stored_page.read(db, user, *marks)
        if stored is None:
            continue
        document, lines = stored
        kinds: dict[str, tuple[time | None, ...]] = {}
        said, on = [], 1
        for page, line in lines:
            pairs = []
            if table := re.fullmatch(r"([^|:]+): ([^|]+) \| ([^|:]+): ([^|]+)", line):
                pairs = [(table[1], table[3]), (table[2], table[4])]
            elif single := re.fullmatch(r"([A-Za-z][A-Za-z &-]+) ?: ?(.+)", line):
                pairs = [(single[1], single[2])]
            for label, printed in pairs:
                kind, span = _kind(label), _SPAN.match(printed.strip())
                if kind and span and kind not in kinds:
                    kinds[kind] = (_moment(*span.group(1, 2, 3)), _moment(*span.group(4, 5, 6)))
                    said.append(f"{label.strip()}: {printed.strip()}")
                    on = page
        if {"working", "saturday", "off"} <= set(kinds):
            return _Hours(document, on, said, kinds)
    return None


_TILL_WHEN = re.compile(
    r"^(?:and |so )?(?:till when|until when|(?:when|what time) (?:does|do|will) (?:it|they)|from when)\b"
)


async def _when_open(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> Found | None:
    hours = await _hours(db, user)
    if hours is None:
        return None
    noted: dict[str, Any] = {"tool": "library"}
    evidence = [hours.evidence()]
    exams = hours.kinds.get("exams")
    late = f" During examinations it stays open until {_say(exams[1])}." if exams else ""

    def reply(said: str) -> Found:
        return Found(evidence, direct=said, choices=["Library timings"], computed=True, noted=noted)

    today = now.date()
    day = calendar_service.day_named(text, today)
    if day is None and not _DAY_SPAN.search(text):
        day = calendar_reader.weekday_named(text, today)
    asked = plain_words.clock_in(text)
    if asked and re.search(rf"\b{asked[0]} (?:8|9|10|11|12)\b(?![:.]\d| ?[ap]\.?m)", text):
        asked = None  # "Open at 9" can be in the morning and at night.
    day = day or (today if asked or re.search(r"\b(?:now|today|tonight)\b", text) else None)
    general = re.search(r"\b(?:sundays?|holidays?)\b", text)
    if general and not asked and (day is None or day.weekday() == 6) and not re.search(r"\d", text):
        return reply(f"On Sundays and holidays the library is open from **{hours.say('off')}**. [1]{late}")
    if re.search(r"\bexam\w*\b", text) and exams:
        return reply(f"During examinations the library is open from **{hours.say('exams')}**. [1]")
    if day is None:
        lines = [
            "The Central Library is open: [1]",
            "",
            f"- **Monday to Friday:** {hours.say('working')}",
            f"- **Saturday:** {hours.say('saturday')}",
            f"- **Sundays and holidays:** {hours.say('off')}",
        ]
        if exams:
            lines.append(f"- **During examinations:** {hours.say('exams')}")
        return reply("\n".join(lines))
    calendar = await calendar_service.current(db, user)
    known = calendar.days.get(day) if calendar else None
    # The calendar calls the Saturdays without classes holidays as well. The library has hours of their own for them.
    free = known is not None and bool(known["holiday"]) and (day.weekday() != 5 or bool(why_off(known)))
    off = free or day.weekday() == 6
    kind = "off" if off else "saturday" if day.weekday() == 5 else "working"
    why = ""
    if calendar and known and free and day.weekday() != 6:
        evidence += calendar.evidence([day])
        why = f" {calendar.say(day)} [2]"
    opens, closes = hours.kinds[kind]
    called = {0: "today", 1: "tomorrow"}.get((day - today).days, f"on {say_date(day)}")
    noted["day"] = called
    if asked:
        how, at = asked
        if how in ("till", "until", "before"):
            enough = closes is None or at <= closes
            said = f"{'Yes' if enough else 'No'}, the library closes at **{_say(closes)}** {called}."
        else:
            is_open = (closes is None or at < closes) and (opens is None or at >= opens)
            said = f"{'Yes' if is_open else 'No'}, the library is {'open' if is_open else 'closed'} {called}"
            said += f" at **{_say(at)}**."
        return reply(f"{said} Its hours are {hours.say(kind)}. [1]{why}{late}")
    if (
        day == today
        and re.search(r"\b(?:now|open|closed?)\b", text)
        and not re.search(r"\b(?:till|until|when)\b", text)
    ):
        clock = now.time()
        if opens and clock < opens:
            state = f"The library is closed now. It opens today at **{_say(opens)}** and closes at {_say(closes)}."
        elif closes and clock >= closes:
            tomorrow = "It may still be open if exams are on." if exams else ""
            state = f"The library closed at **{_say(closes)}** today. {tomorrow}".strip()
        else:
            state = f"Yes, the library is open now, until **{_say(closes)}**."
        return reply(f"{state} [1]{why}{late}")
    return reply(f"The library is open {called} from **{hours.say(kind)}**. [1]{why}{late}")


async def _rules(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    stored = await stored_page.read(db, user, "Library Rules", "borrowing privileges")
    if stored is None:
        return None
    document, lines = stored
    whole = " ".join(line for _, line in lines)
    limits = {
        row[1].strip(): (row[2], row[3].strip())
        for _, line in lines
        if (row := re.fullmatch(r"([^|]+) \| (\d+) \| ([^|]+)(?: \| .+)?", line))
    }
    fine = re.search(r"fine will be charged @ (Re\.? ?\d+|Rs\.? ?\d+) per day per book from the due date", whole)
    rupees = re.sub(r"R[es]\.? ?", "₹", fine[1]) if fine else ""
    renewals = re.search(r"renewed (\w+) times, provided there is no demand", whole)
    lost = re.search(r"replace the book with a new copy failing which he/she has to remit (\w+) the cost", whole)
    year = re.search(r"\b\d{1,2}-[A-Z][a-z]{2}-(\d{4})\b", whole)
    said: list[str] = []
    quoted: list[str] = []
    in_full = _ALL_RULES.search(text) and not any(
        one.search(text) for one in (_FINE, _RENEW, _LOST, _BORROW, _CARD, _HOURS)
    )
    if _FINE.search(text) and fine:
        said.append(f"The fine is **{rupees} per day for each book**, from the due date.")
        quoted.append(fine[0])
    if _RENEW.search(text) and renewals:
        said.append(f"You can renew a book **{renewals[1]} times**, as long as nobody else asked for it.")
        quoted.append(renewals[0])
    if _LOST.search(text) and lost:
        said.append(
            "Tell the librarian at once with the form for lost books. You replace the book with a new copy, or pay"
            f" **{lost[1]} its cost**. The late fine runs until the loss is reported."
        )
        quoted.append(lost[0])
    if not said and (in_full or _BORROW.search(text)) and limits:
        own = {"MTECH": "PG Students", "MSC": "PG Students", "MA": "PG Students", "MSW": "PG Students"}
        kind = own.get(degree_code(user) or "", "UG Students") if user.role == "student" else "Faculty Members"
        for pattern, name in (
            (r"\bug\b|btech", "UG Students"),
            (r"\bpg\b|mtech", "PG Students"),
            (r"\bphd\b", "Phd-Research Scholar"),
            (r"faculty|teachers?", "Faculty Members"),
        ):
            kind = name if re.search(pattern, text) else kind
        if kind not in limits:
            return None
        books, period = limits[kind]
        said.append(f"{kind} can borrow **{books} books** at a time, for **{period}**.")
        quoted += [f"{name}: {count} books, {span}" for name, (count, span) in limits.items()]
        if renewals:
            said.append(f"You can renew a book {renewals[1]} times if nobody else asked for it.")
            quoted.append(renewals[0])
        if fine:
            said.append(f"After that the fine is {rupees} per day for each book.")
            quoted.append(fine[0])
    if in_full and lost:
        said.append(f"For a lost book you bring a new copy, or pay **{lost[1]} its cost**.")
        quoted.append(lost[0])
    if (in_full or (not said and _CARD.search(text))) and "Identity Card issued by the university" in whole:
        said.append(
            "Your **university ID card is your library card**. Scan it at the entrance, and show it to borrow books."
        )
        quoted.append("The Identity Card issued by the university can also be used as the Library Membership Card.")
    if not said:
        return None
    old = f" These are the library rules of {year[1]}, so ask at the desk if something changed." if year else ""
    page = next((page for page, line in lines if "Overdue Charges" in line or "borrowing privileges" in line), 1)
    source = evidence_from(document, page, "Library rules", "\n".join(quoted))
    choices = ["Library timings", "How many books can I borrow?"]
    direct = f"{' '.join(said)} [1]\n\n{old.strip()}".strip()
    return Found([source], direct=direct, choices=choices, computed=True, noted={"tool": "library"})


_DAY_SPAN = re.compile(r"day (?:to|till|-) \w+day\b")
_DAY = re.compile(
    r"\b(?:(?:sun|mon|tues|wednes|thurs|fri|satur)day|today|tomorrow"
    rf"|\d{{1,2}}(?:st|nd|rd|th)? {MONTH})\b"
)


async def _with_date(db: AsyncSession, user: CurrentUser, text: str, now: datetime) -> str:
    """ "Is the library open on pongal" with the date of that holiday."""
    if not (named := re.search(r"\b(?:on|during|for) (?P<what>[a-z]+(?: [a-z]+){0,2})$", text)):
        return text
    if set(named["what"].split()) <= _FILLER or not (calendar := await calendar_service.current(db, user)):
        return text
    day = calendar_reader.dated(calendar, named["what"], now.date(), degree_code(user))
    return f"{text[: named.start()]}on {day[1].day} {day[1]:%B %Y}".lower() if day else text


async def asked_about(
    db: AsyncSession, user: CurrentUser, message: str, previous: dict[str, Any] | None, now: datetime
) -> Found | None:
    text = " ".join(re.sub(r"[?!,']|\.(?!\d\d)", " ", message.lower()).split())
    follows = bool(previous and previous.get("tool") == "library") and len(text.split()) <= 8
    if not (_LIBRARY.search(text) or _BOOKS.search(text) or follows) or len(text.split()) > 16:
        return None
    dated = await _with_date(db, user, text, now)
    days = {found[0] for found in _DAY.finditer(text)} | ({dated} if dated != text else set())
    if len(days) > 1 and not _DAY_SPAN.search(text):
        return None  # Each day has its own hours, so the message is divided.
    text = dated
    plain = plain_words.without_clock(calendar_service.WHOLE_DATE.sub(" ", text))
    if any(word not in _FILLER and not word.isdigit() for word in re.findall(r"[a-z0-9]+", plain)):
        return None
    if found := await _rules(db, user, text):
        return found
    if follows and previous and previous.get("day") and not days and _TILL_WHEN.search(text):
        text = f"{text} {previous['day']}"  # "Till when" after "is the library open tomorrow".
    if _HOURS.search(text) or calendar_service.day_named(text, now.date()) or _DAY.search(text):
        return await _when_open(db, user, text, now)
    return None
