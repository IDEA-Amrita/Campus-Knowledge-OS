"""Questions about several things at once, whose answer has to look at all of them together."""

import re
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import CurrentUser
from app.services import classes_left, compare_classes, compare_facts, place_service, shuttle_service
from app.services.lookup_service import Found
from app.services.question_parts import DAY

LONGEST = 30  # Words.
# "And on friday?", "what about tomorrow" and "from ab1".
_LEAD = r"^(?:and |ok |then |so |but )*(?:what about |how about |on |for |is it |the same )*"
_ANOTHER_DAY = re.compile(rf"{_LEAD}(?:on )?(?P<day>{DAY.pattern})(?: then| also| too)?$")
_FROM_THERE = re.compile(r"^(?:from|to) (?:the )?[a-z0-9 ]{2,25}$")


async def asked_about(
    db: AsyncSession,
    user: CurrentUser,
    message: str,
    previous: dict[str, Any] | None,
    now: datetime,
    here: place_service.Here | None = None,
) -> Found | None:
    text = re.sub(r"[?!;()\"]+|:(?!\d\d)", " ", message.lower().replace("\u2019", "'"))
    text = " ".join(re.sub(r"\s*,\s*", " , ", text).split()).strip(" .,")
    if not text or len(text.split()) > LONGEST:
        return None
    if previous and previous.get("tool") == "comparison" and (before := str(previous.get("asked") or "")):
        if day := _ANOTHER_DAY.match(text):
            text = DAY.sub(day["day"], before, count=1) if DAY.search(before) else f"{before} {day['day']}"
        elif _FROM_THERE.match(text) and not re.search(r"\b(?:from|to) ", before):
            text = f"{before} {text}"
    found = shuttle_service.or_walk(text, now, here) or await compare_classes.asked_about(db, user, text, now)
    found = found or await classes_left.asked_about(db, user, text, now)
    found = found or await compare_facts.asked_about(db, user, text, now.date(), here)
    if found:
        found.compared = True
        found.noted = found.noted or {"tool": "comparison", "asked": text}
    return found
