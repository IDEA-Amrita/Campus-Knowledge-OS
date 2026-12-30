"""The shuttle bus inside the campus: its stops, and the next, first and last one. The city buses are documents."""

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import lru_cache
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from app.schemas.chat import Lookup
from app.services import place_service
from app.services.lookup_service import Found
from app.services.search_service import Evidence

_SHUTTLE = re.compile(
    r"\b(?:campus |college )?(?:shuttles?|shuttel|shutle|shuttal|bugg(?:y|ies))(?: (?:bus(?:es)?|service))?\b"
)
_FARE = re.compile(r"\b(?:free|fares?|fees?|cost|price|charges?|pay|paid|tickets?|how much(?! time)|money)\b")
_ON_A_DAY = re.compile(r"\b(?:tomorrow|tonight|this week|next week)\b")
_IS_IT_RUNNING = re.compile(
    r"\b(?:is|are|will|does|do)\b.*\b(?:run(?:s|ning)?|there|available|work(?:s|ing)?|operat\w+|come)\b"
)
_BUS = re.compile(r"\b(?:bus(?:es)?)(?: service)?\b")
_INSIDE = re.compile(
    r"\b(?:inside|within|local|internal|in|around) (?:the |our )?(?:campus|college)\b|\b(?:local|internal) bus"
)
_FOLLOWS = re.compile(r"(?:and|what about|how about|ok|then|from|to|next|last|first|after|before|now|when)\b")
_FROM = re.compile(r"\b(?:from|at|in|near)(?: the)?\s*$")
_CLOCK = r"(\d{1,2}(?:[:.]\d{2})?)\s*([ap])?\.?(?:m\b\.?)?"
_WORDS = set(
    """after afternoon available before board bus buses catch daily day departure departures does evening every first
    frequency last late latest leave leaves local internal morning next now often operate operates pick picks point
    run runs running schedule service start starts stop stops there time timetable timing timings today tomorrow travel
    upcoming when am pm o clock no not many still got be boarding stopping points pass passes via between""".split()
)
_SUNDAY = re.compile(
    r"\b(?:(?:sun|mon|tues|wednes|thurs|fri|satur)days?|sun|sat|holidays?|week ?(?:ends?|days?)|every ?day|daily)\b"
)


@dataclass
class Schedule:
    source: tuple[str, str]
    stops: list[dict[str, Any]]
    ways: tuple[list[time], list[time]]  # From the first stop, and from the last one.

    def evidence(self) -> Evidence:
        lines = [f"Stops: {', '.join(stop['name'] for stop in self.stops)}"]
        for start, times in zip((self.stops[0], self.stops[-1]), self.ways, strict=True):
            lines.append(f"From {start['name']}: {', '.join(map(_say, times))}")
        lines.append("Times at the stops in between are not printed. It runs every day, also on Sundays and holidays.")
        name, address = self.source
        return Evidence(uuid5(NAMESPACE_URL, address), name, 1, None, "\n".join(lines), address, live=True)


@lru_cache
def schedule() -> Schedule:
    stored = json.loads((place_service.FOLDER / "shuttle.json").read_text(encoding="utf-8"))
    first, last = ([time.fromisoformat(at) for at in stored[way]] for way in ("from_first", "from_last"))
    return Schedule((stored["source"][0], stored["source"][1]), stored["stops"], (first, last))


def is_named(text: str) -> bool:
    return bool(_SHUTTLE.search(text) or _INSIDE.search(text))


def _say(at: time) -> str:
    return f"{at.hour % 12 or 12}:{at:%M %p}"


def _stop(place: place_service.Place) -> int | None:
    """The stop at a place, or at the building a department or office is in."""
    for number, stop in enumerate(schedule().stops):
        if {place.id, place.at} & set(stop["near"]):
            return number
    return None


def _time_in(text: str) -> tuple[str, time] | None:
    if not (found := re.search(rf"\b(after|before|at|around|by) {_CLOCK}", text)):
        return None
    clock = Lookup.clock(found[2])
    if clock is None:
        return None
    at = time.fromisoformat(clock)
    if found[3] == "p" and at.hour < 12:
        at = at.replace(hour=at.hour + 12)
    return {"by": "before", "at": "from", "around": "from"}.get(found[1], found[1]), at


def _closest(here: place_service.Here) -> list[int]:
    """The stop closest to the reader, or two when the position is too rough to choose."""
    places = place_service.campus().places
    away = []
    for number, stop in enumerate(schedule().stops):
        at = places[stop["near"][0]]
        away.append((math.dist((here.x or 0, here.z or 0), (at.x or 0, at.z or 0)), number))
    (first, one), (second, two) = sorted(away)[:2]
    return [one] if second - first > here.accuracy else [one, two]


def _walk_to(here: place_service.Here, stop: int) -> place_service.Walk | None:
    return place_service.walk(here, place_service.campus().places[schedule().stops[stop]["near"][0]])


def asked_about(
    message: str,
    previous: dict[str, Any] | None,
    now: datetime,
    here: place_service.Here | None = None,
) -> Found | None:
    """None when it is about another bus or is not understood.

    Without "here", an answer that depends on the reader's position is marked "locate".
    """
    text = " ".join(re.sub(r"[?!,]", " ", message.lower()).split())
    if len(text.split()) > 16:
        return None
    talked = bool(previous and previous.get("tool") == "shuttle")
    if talked and _WALK_INSTEAD.match(text):
        both = " to ".join(stop["near"][-1] for stop in (schedule().stops[0], schedule().stops[-1]))
        return or_walk(f"walk or shuttle from {both}", now, here)
    follows = talked and _FOLLOWS.match(text) is not None
    named = bool(_SHUTTLE.search(text))
    if not named and not follows and not _BUS.search(text):
        return None
    if named and _FARE.search(text):
        held = schedule()
        fare = "The shuttle schedule names no fare and doesn't say whether the ride is free. [1]"
        choices = ["When is the next shuttle?", "Campus shuttle timings"]
        return Found([held.evidence()], direct=fare, choices=choices, computed=True, noted={"tool": "shuttle"})
    limit = _time_in(text)
    plain = re.sub(rf"\b(?:after|before|at|around|by) {_CLOCK}", " ", text) if limit else text
    inside = bool(_INSIDE.search(plain))
    plain = _BUS.sub(" ", _SHUTTLE.sub(" ", _INSIDE.sub(" ", plain)))
    said = place_service.read(_SUNDAY.sub(" ", plain))
    if said.left - _WORDS or said.kind or said.room:
        return None
    stops = [(_stop(place), position) for place, position in said.places]
    if any(stop is None for stop, _ in stops):
        if not named:
            return None
        return _anywhere(said.places, stops)
    if not (named or follows or inside or stops):
        return None  # "When is the last bus" can be about the buses to the city.
    start = next((stop for stop, position in stops if _FROM.search(said.text[:position])), None)
    ends = [stop for stop, _ in stops if stop != start]
    if start is None and len(ends) > 1:
        start, ends = ends[0], ends[1:]
    end = ends[0] if ends else None
    days = bool(_SUNDAY.search(text) or (_ON_A_DAY.search(text) and _IS_IT_RUNNING.search(text)))
    return _answer(text, start, end, limit, now, days, here)


_ON_FOOT = re.compile(r"\b(?:(?:by|on) (?:foot|walk)|walk(?:ing|s)?)\b")
_WALK_INSTEAD = re.compile(
    r"^(?:and |or |so |then |ok )*(?:(?:how (?:long|much time|many min\w*)|what if|can|is it|should)\b"
    r".*\bwalk(?:ing|able)?\b.*"
    r"|(?:by |on )?(?:walk(?:ing)?|foot)(?: instead| then| time)?)$"
)
_EITHER = re.compile(
    r"\b(?:or|vs|versus|than|better|faster|quicker|fastest|quickest|should i|which (?:one|is))\b|\band\b"
)
_CHOOSING = set(
    """or vs versus than better best faster quicker fastest quickest should i we which one is it take taking by go going
    get reach to the a what good time long how much does do will prefer worth just and between me be more easier easy
    way using use ride riding""".split()
)


def or_walk(message: str, now: datetime, here: place_service.Here | None = None) -> Found | None:
    """ "Should I walk from ab1 to ab3 or take the shuttle": how long the walk is, and when the next ones leave."""
    text = " ".join(re.sub(r"[?!,]", " ", message.lower()).split())
    rides = _SHUTTLE.search(text) or _BUS.search(text)
    if not (rides and _ON_FOOT.search(text) and _EITHER.search(text)) or len(text.split()) > 20:
        return None
    plain = _BUS.sub(" ", _SHUTTLE.sub(" ", _INSIDE.sub(" ", _ON_FOOT.sub(" ", text))))
    said = place_service.read(plain)
    if said.left - _WORDS - _CHOOSING or said.kind or said.room or len(said.places) > 2:
        return None
    if not said.places:
        choices = ["Walk or shuttle from AB1 to AB3?", "Walk or shuttle from AB3 to AB1?"]
        return Found(ask="From where to where?", choices=choices) if _SHUTTLE.search(text) else None
    start = next((place for place, at in said.places if _FROM.search(said.text[:at])), None)
    ends = [place for place, _ in said.places if place is not start]
    if not ends:
        return Found(ask="Where do you want to go?")
    if start is None and len(ends) == 2:
        start, ends = ends[0], ends[1:]
    end = ends[0]
    origin: place_service.Place | None = start or here
    held, clock = schedule(), now.time().replace(second=0, microsecond=0)
    if origin is None and all(at < clock for times in held.ways for at in times):
        latest = max(at for times in held.ways for at in times)
        gone = f"**Walk.** The last shuttle of the day was at {_say(latest)}. [1]"
        gone += "\n\nTell me where you are, and I describe the way."
        starts = [name for name in ("AB1", "AB2", "AB3") if name != end.short]
        choices = [f"How do I walk from {name} to {end.short}?" for name in starts]
        return Found([held.evidence()], direct=gone, choices=choices, computed=True, noted={"tool": "shuttle"})
    if origin is None and re.search(r"\band\b", text):
        return None  # Two questions, of which the first has an answer.
    if origin is None:
        near = [name for name in ("AB1", "AB2", "AB3", "the main gate") if name != end.short]
        choices = [f"Walk or shuttle from {name} to {end.short}?" for name in near]
        return Found(ask="From where?", choices=choices, locate=True)
    way = place_service.walk(origin, end)
    if way is None:
        return None
    first, last = _closest(origin)[0] if isinstance(origin, place_service.Here) else _stop(origin), _stop(end)
    evidence = [*place_service.walk_evidence(origin, end, way), held.evidence()]
    ride = f"[{len(evidence)}]"
    foot = f"From {place_service.named(origin)} to {place_service.named(end)} it is {way.said()}. [1]"
    if first is None or last is None or first == last:
        missed = end if last is None or first == last else origin
        why = (
            "stops at neither end of that way"
            if first is None and last is None
            else ("has the same stop for both" if first == last else f"has no stop named after {missed.short}")
        )
        text = f"**Walk.** {foot}\n\nThe campus shuttle {why}. {ride}"
        return Found(evidence, direct=text, computed=True, noted={"tool": "shuttle"})
    direction = 0 if first < last else 1
    ahead = [at for at in held.ways[direction] if at >= clock]
    begin = held.stops[-direction]["short"]
    note = f" It leaves from {begin}, and no times are printed for the stop at {held.stops[first]['short']}."
    note = note if first not in (0, len(held.stops) - 1) else ""
    if not ahead:
        text = f"**Walk.** {foot}\n\nThe last shuttle that way was at {_say(held.ways[direction][-1])}. {ride}"
        return Found(evidence, direct=text, computed=True, noted={"tool": "shuttle"})
    wait = _minutes(ahead[0]) - _minutes(now.time())
    minutes = max(1, round(way.seconds / 60))
    verdict = "**Walking is quicker now.**" if wait >= minutes else "**The shuttle can be quicker now.**"
    then = f", then {' and '.join(_say(at) for at in ahead[1:3])}" if len(ahead) > 1 else ", which is the last one"
    soon = f", in {wait} minute{'' if wait == 1 else 's'}" if wait <= 90 else ""
    text = (
        f"{verdict} {foot}\n\nThe next shuttle that way is at **{_say(ahead[0])}**{soon}{then}. {ride}{note}"
        " The schedule doesn't print how long the ride takes."
    )
    return Found(evidence, direct=text, computed=True, noted={"tool": "shuttle"})


def _minutes(at: time) -> int:
    return at.hour * 60 + at.minute


def _anywhere(places: list[tuple[place_service.Place, int]], stops: list[tuple[int | None, int]]) -> Found:
    """The shuttle does not go everywhere."""
    missed = next(place for (place, _), (stop, _) in zip(places, stops, strict=True) if stop is None)
    names = ", ".join(stop["name"] for stop in schedule().stops)
    said = f"The campus shuttle has no stop named after {missed.short}. It stops at: {names}. [1]"
    choices = ["Campus shuttle timings", f"Where is {missed.short}?"]
    return Found([schedule().evidence()], direct=said, choices=choices, computed=True, noted={"tool": "shuttle"})


def _answer(
    text: str,
    start: int | None,
    end: int | None,
    limit: tuple[str, time] | None,
    now: datetime,
    named_day: bool,
    here: place_service.Here | None,
) -> Found:
    held = schedule()
    last_stop = len(held.stops) - 1
    edge = re.search(r"\b(first|last|latest)\b", text)
    whole = re.search(r"\b(?:schedule|timings?|timetable|all|times|time table)\b", text)
    moment = bool(re.search(r"\b(?:next|now|upcoming|when|today|still)\b", text)) or stops_named(start, end)
    if named_day or re.search(r"\btomorrow\b", text):
        moment = False
    timed = bool(limit or edge or (moment and not whole))
    near_me = bool(re.search(r"\b(?:near(?:est|by)?|clos(?:est|e))\b", text)) and not stops_named(start, end)
    # Where the reader stands decides which times matter.
    own = start is None and (timed or near_me)
    clock, stand, missed = now, [], ""
    if own and here:
        closest = _closest(here)
        names = " or ".join(f"**{held.stops[stop]['name']}**" for stop in closest)
        if len(closest) == 1:
            start = closest[0]
            way_there = _walk_to(here, start)
            stand = [f"The shuttle stop closest to you is {names}{f', {way_there.said()}' if way_there else ''}."]
            if start == end:
                stand.append("That is also the stop you want to go to, so you don't need the shuttle.")
                said_so = " ".join([*stand, f"All stops: {', '.join(stop['name'] for stop in held.stops)}. [1]"])
                return Found([held.evidence()], direct=said_so, computed=True, noted={"tool": "shuttle"})
            if way_there and start in (0, last_stop):
                minutes = math.ceil(way_there.seconds / 60)
                clock = min(now + timedelta(minutes=minutes), now.replace(hour=23, minute=59))
                leaving = held.ways[0 if start == 0 else 1]
                gone = [at for at in leaving if now.time() <= at < clock.time().replace(second=0, microsecond=0)]
                if gone and not (limit or edge):
                    missed = (
                        f"The one at {_say(gone[0])} leaves too soon to walk to the stop, so this is the one after it."
                    )
        else:
            stand = [f"The shuttle stop closest to you is {names}. Your location is too rough to say which."]
        stand.append("")
    if start is not None and end is not None:
        ways = [0 if start < end else 1]
    elif start in (0, last_stop) or end in (0, last_stop):
        ways = [0 if start == 0 or end == last_stop else 1]
    else:
        ways = [0, 1]
    route = " \u2194 ".join(stop["name"] for stop in held.stops)
    lines: list[str] = stand
    if named_day:
        lines += ["The shuttle runs every day, also on Sundays and holidays, at the same times.", ""]
    if re.search(r"\b(?:where|stops?|route|which places|points?)\b", text) and not (
        limit or edge or stops_named(start, end)
    ):
        many = f" {len(held.stops)}" if "how many" in text else ""
        lines.append(f"The campus shuttle runs both ways between these{many} stops: {route}. [1]")
    elif timed or (here and near_me):
        said = [_one_way(way, edge[1] if edge else None, limit, clock.time()) for way in ways]
        if len(said) == 2 and said[0] == said[1]:
            ends = f"{held.stops[0]['short']} and from {held.stops[-1]['short']}"
            lines.append(f"From {ends}, {said[0]}")
        else:
            for way, times in zip(ways, said, strict=True):
                begin, goal = held.stops[-way]["short"], held.stops[way - 1]["short"]
                lines.append(f"- From {begin} towards {goal}, {times}")
        if missed:
            lines += ["", missed]
    elif named_day and not whole:
        for way in ways:
            times = f"**{_say(held.ways[way][0])}**, last at **{_say(held.ways[way][-1])}**"
            lines.append(f"- From {held.stops[-way]['short']}: first at {times}. [1]")
    else:
        lines += [f"The campus shuttle runs both ways: {route}. [1]", ""]
        shown = [f"From {held.stops[-way]['short']}" for way in ways]
        lines += [f"| {' | '.join(shown)} |", "|" + "---|" * len(ways)]
        for row in range(max(len(held.ways[way]) for way in ways)):
            cells = [_say(held.ways[way][row]) if row < len(held.ways[way]) else "\u2013" for way in ways]
            lines.append(f"| {' | '.join(cells)} |")
    if start not in (None, 0, last_stop):
        between = held.stops[start or 0]["short"]
        lines += ["", f"No times are printed for {between}. The bus passes it a little after it leaves the first stop."]
    choices = ["Campus shuttle timings"] if not whole else ["When is the next shuttle?", "Where does the shuttle stop?"]
    noted = {"tool": "shuttle"}
    found = Found([held.evidence()], direct="\n".join(lines), choices=choices, computed=True, noted=noted)
    found.locate = own and here is None
    return found


def stops_named(start: int | None, end: int | None) -> bool:
    return start is not None or end is not None


def _one_way(way: int, edge: str | None, limit: tuple[str, time] | None, clock: time) -> str:
    times = schedule().ways[way]
    first, last = f"**{_say(times[0])}**", f"**{_say(times[-1])}**"
    if limit:
        side, at = limit
        kept = [t for t in times if (t < at if side == "before" else t > at if side == "after" else t >= at)]
        if not kept:
            other = f"The first is at {first}" if side == "before" else f"The last is at {last}"
            return f"there is no shuttle {side} {_say(at)}. {other}. [1]"
        if edge:
            kept = [kept[0] if edge == "first" else kept[-1]]
        return f"{side} {_say(at)}: {', '.join(f'**{_say(t)}**' for t in kept)}. [1]"
    if edge:
        return f"the first shuttle is at {first}. [1]" if edge == "first" else f"the last shuttle is at {last}. [1]"
    ahead = [t for t in times if t >= clock.replace(second=0, microsecond=0)]
    if not ahead:
        return f"the last shuttle of the day is at {_say(times[-1])}, which is over. The first is at {first}. [1]"
    then = f", then {' and '.join(_say(t) for t in ahead[1:3])}" if len(ahead) > 1 else ", which is the last one"
    return f"the next shuttle is at **{_say(ahead[0])}**{then}. [1]"


def offer(message: str, here: place_service.Here | None = None) -> list[str]:
    """A walk between two stops can also be a ride."""
    named = [(place, stop) for place, _ in place_service.read(message).places if (stop := _stop(place)) is not None]
    if here and len(named) == 1:
        return [] if named[0][1] in _closest(here) else [f"When is the next shuttle to {named[0][0].short}?"]
    if len(named) != 2 or named[0][1] == named[1][1]:
        return []
    start, end = named
    if re.search(rf"\bfrom (?:the )?{re.escape(end[0].short.lower())}|\bfrom (?:the )?{end[0].id}\b", message.lower()):
        start, end = end, start
    return [f"When is the next shuttle from {start[0].short} to {end[0].short}?"]


def mentioned(message: str) -> list[Evidence]:
    """The schedule, for the model that answers a longer question about the shuttle."""
    return [schedule().evidence()] if _SHUTTLE.search(message.lower()) else []
