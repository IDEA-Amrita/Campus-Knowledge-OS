""" "What is there tomorrow": one day as a whole, its classes together with its tests, exams and events."""

import re
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import CurrentUser
from app.services import class_service, event_service
from app.services.calendar_service import WHOLE_DATE
from app.services.lookup_service import Found, shifted

_OPEN = re.compile(r"\b(?:what|anything|agenda|schedule|plans?|programme|program|overview|my day)\b")
_FILLER = set(
    """a about agenda all am any anything at campus coming college day do does for give going happening happens have i
    in is it me my of on our overview plan plans planned program programme schedule scheduled should show special
    tell the there this today tomorrow up us we what will with be are day's lined else""".split()
)
_DAY = re.compile(
    r"\b(?:the )?day after tomorrow\b|\b(?:today|tomorrow|tonight)(?:'s)?\b"
    r"|\b(?:this |next |coming |on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day(?:'s)?\b"
)


def asks(message: str, today: date) -> date | None:
    """The day that is asked about as a whole. A message about classes, tests or anything else names no such day."""
    text = " ".join(re.sub(r"[?!,.]", " ", message.lower()).split())
    if len(text.split()) > 12 or not _OPEN.search(text):
        return None
    plain = WHOLE_DATE.sub(" ", _DAY.sub(" ", text))
    if plain == text or any(word not in _FILLER for word in re.findall(r"[a-z']+|\d+", plain)):
        return None
    return class_service.day_in(text, today)


async def with_the_rest(db: AsyncSession, user: CurrentUser, day: date, classes: Found) -> Found:
    """The classes of the day, followed by what is posted and announced for it."""
    for heading, (lines, evidence) in (
        ("Posted for your class:", await class_service.on_day(db, user, day)),
        ("Events:", await event_service.on_day(db, day)),
    ):
        if lines:
            listed = shifted("\n".join(lines), len(classes.evidence))
            classes.direct = f"{classes.direct}\n\n{heading}\n\n{listed}"
            classes.evidence = [*classes.evidence, *evidence]
            classes.computed = True
    return classes
