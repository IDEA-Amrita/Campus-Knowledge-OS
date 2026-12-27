"""Completes short follow-ups, such as "syllabus of it" or "and dinner?", from the message before.

Only the exact lookups get the completed message. When they find nothing, a model reads the original with the whole
conversation, so a wrong guess here costs nothing.
"""

import re
from collections.abc import Sequence
from typing import Any

from app.models import ChatMessage

_LEAD = r"(?:and|also|ok|okay|then|now|what about|how about|wt about)"
_ASKING = r"(?:(?:give|show|tell|get|find|list|what(?:'?s| is| are)?|me|the|any|its|is there|are there|please|pls) )*"
_PART = (
    r"(?:syllabus|credits?|l-?t-?p(?:-?c)?|pre-?\s?requisites?|text ?books?|reference books?|books|(?:course )?outcomes"
    r"|(?:course )?objectives|evaluation pattern|unit \d"
    r"|(?:pyqs?|past questions|previous year questions|question papers?))"
)
_BACK = r"(?:it|this|that|them|these|this (?:course|subject|topic)|that (?:course|subject|topic)|the same)"
_OF_IT = re.compile(
    rf"(?:{_LEAD} )?{_ASKING}(?P<part>{_PART})(?: (?:questions?|of|for|on|about|from|in) {_BACK})?(?: (?:please|pls))?"
)
_ANOTHER = re.compile(rf"{_LEAD} (?:for |of |in )?(?P<name>[a-z][a-z0-9&+ -]{{1,40}})")
_MEAL = re.compile(rf"(?:{_LEAD} )?(?:for )?(?P<meal>breakfast|lunch|dinner|snacks)(?P<day> .+)?")
_DAY = re.compile(r"\b(?:today|tomorrow|(?:sun|mon|tues|wednes|thurs|fri|satur)days?|tonight)\b")
_PAPERS = re.compile(r"pyq|question")


def _lookups(message: ChatMessage) -> list[dict[str, Any]]:
    return (message.evidence or {}).get("lookups") or []


def complete(message: str, history: Sequence[ChatMessage]) -> str:
    """The message with what it leaves out, or as it was when nothing is missing or nothing is known."""
    if not history or len(message.split()) > 9:
        return message
    text = " ".join(message.lower().replace("\u2019", "'").split()).strip(" ?.!,")
    asked = next((item.content.lower() for item in reversed(history) if item.role == "user"), "")
    last = next(iter(_lookups(history[-1])), {})
    if (meal := _MEAL.fullmatch(text)) and re.search(r"\b(?:mess|breakfast|lunch|dinner|snacks)\b", asked):
        day = meal["day"] or (f" {found[0]}" if (found := _DAY.search(asked)) else " today")
        return f"what is for {meal['meal']}{day.replace('tonight', 'today')}"
    course = last.get("course")
    if course and (part := _OF_IT.fullmatch(text)):
        joined = "on" if _PAPERS.search(part["part"]) else "of"
        where = f" {last['programme'].lower()}" if last.get("programme") and joined == "of" else ""
        return f"{part['part']} {joined} {course}{where}"
    if another := _ANOTHER.fullmatch(text):
        name = re.sub(r"^(?:the|is) ", "", another["name"])
        if re.search(r"\b(?:holidays?|leave|when is|which day)\b", asked) and "holiday" in history[-1].content.lower():
            return f"when is {name}"
        if course and last.get("tool") == "timetable" and last.get("about") == "faculty" and not last.get("programme"):
            return f"who teaches {name}"
        if course and last.get("tool") == "courses" and last.get("about") != "total_credits":
            return f"{last.get('about') or 'credits'} of {name}"
    return message


def place_before(message: str, history: Sequence[ChatMessage]) -> dict[str, Any] | None:
    """The place that "how do I go there" means, also when another question came in between."""
    if not re.search(r"\bthere\b|\b(?:to|from|near|far is) (?:it|that)\b", message.lower()):
        return None
    answers = [item for item in history if item.role == "assistant"][-3:]
    found = (one for item in reversed(answers) for one in _lookups(item) if one.get("tool") == "place")
    return next(found, None)
