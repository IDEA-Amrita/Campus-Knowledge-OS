"""Where things are on campus, and how to walk there.

Buildings hardly ever move, so they are kept in app/campus/places.json. A new place is one more line in that file.
"""

import heapq
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid5

from app.schemas.chat import Position
from app.services.lookup_service import Found
from app.services.quick_plan import CODES
from app.services.search_service import Evidence

FOLDER = Path(__file__).parent.parent / "campus"
MAP = "https://amrita-3dmap.vercel.app/"
PIN = "https://www.google.com/maps/search/?"
# places.json measures in metres from here.
LATITUDE, LONGITUDE = 10.9027, 76.9006
METRES_PER_DEGREE = math.radians(1) * 6378137
START = "gate"
# From the middle of a large building to the path in front of it.
CLOSEST_PATH = 95
PASSING = 60
MOST_PASSED = 4
# A position further than this from every path is not on campus.
OUTSIDE = 150
# A device that knows its position less exactly than this can't tell one building from the next.
ROUGH = 200
# Off the paths, in metres a second. The reader can choose among the paths that are about as close as the nearest one.
PACE = 1.0
CHOICE = 40
FLOORS = ("ground", "first", "second", "third", "fourth")
COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")
BLOCKS = ("ab1", "ab2", "ab3", "ab4")

_NUMBERS = {"1": "1", "2": "2", "3": "3", "4": "4", "i": "1", "ii": "2", "iii": "3", "iv": "4"}
_NUMBERS |= {"one": "1", "two": "2", "three": "3", "four": "4"}
_BLOCK = re.compile(
    r"\b(?:(?:academic|acadamic|acedemic|acad)\s*(?:block|blk)|ab|block|blk)\s*(iv|iii|ii|i|[1-4]|one|two|three|four)\b"
)
_ROOM = re.compile(r"\b([a-hw])\s?([1-5])(\d{2})\b")
# "How to get to the library", but not "how to get a bonafide certificate".
_GOES = re.compile(
    r"\bhow (?:do|can|to|should|shall|could)\b.*\b(?:go|reach|walk|come|get (?:to|there|from))\b|\bdirections?\b"
    r"|\broute\b|\b(?:way|path) to\b|\btake me\b|\bguide me\b"
)
_ASKS = re.compile(
    rf"{_GOES.pattern}|\bwhere\b|\bwheres\b|\blocat(?:ed|ion|e)\b|\bsituated\b|\breach\b|\bhow (?:far|close)\b"
    r"|\bdistance\b|\bnear(?:est|by|er)?\b|\bclos(?:est|e to|er)\b|\bnext to\b|\bbeside\b|\bbehind\b"
    r"|\b(?:which|what) (?:academic )?(?:block|building|floor|side|place)\b|\bmap\b|\blandmarks?\b"
)
_INSIDE = re.compile(r"\bwhat(?:s| is| are| all)?\b.*\b(?:in|inside)\b|\babout\b")
# "What is in AI" asks about the subject, not about a building.
_SUBJECTS = ("department", "office", "service")
_LISTS = re.compile(
    r"\bhow many\b|\blist\b|\bnames?\b|\bwhich\b|\bwhat (?:are|all)\b|\bany\b|\bis there\b|\bare there\b|\bdo we have\b"
)
_ON_CAMPUS = re.compile(r"\b(?:in|on|inside) (?:the |our |this )?(?:campus|college)\??$")  # "Medical shop in campus"
_IS_THERE = re.compile(r"^(?:and |so |ok )?(?:is|are) there (?:a |an |any |the )")
_NEAR = re.compile(r"\bnear(?:est|by|er)?\b|\bclos(?:est|e to|er|e)\b|\bnext to\b|\bbeside\b|\baround\b")
_FROM = re.compile(
    r"(?:\bfrom|\bbetween|\b(?:i am|im|we are|were|i m|iam|standing|currently|now|sitting) (?:now )?"
    r"(?:in|at|near|inside))(?: the| my)?\s*$"
)
_BACK = re.compile(r"\b(?:there|it|that|this|here)\b")
# The reader's own position.
_ME = re.compile(
    r"\b(?:near(?:est|by|er)?|clos(?:e|est|er)|next|beside|around|from|to|of|between)(?: to)?"
    r" (?:me|us|here|where (?:i am|im|we are)|(?:my|our) (?:current )?(?:location|position|place))\b"
    r"|\bnear(?:by|est)$|\baround here\b"
)
_WHERE_AM_I = re.compile(r"\bwhere (?:am i|are we|i am|im)\b|\b(?:my|our) (?:current )?(?:location|position)\b")
_FAR = re.compile(r"\bfar\b|\bdistance\b|\bhow (?:close|long)\b")
_AROUND = re.compile(r"\bwhat\b|\bwhats\b|\bwhich\b|\bplaces\b|\bbuildings?\b|\blandmarks?\b|\bblocks?\b")
# "Which canteen is open now" asks for its hours, and "where is cse a now" for a class.
_NO_PLACE = re.compile(
    # Whether a doctor is there is another question than where the clinic is.
    r"\b(?:is|are|any|when)\b(?!.*\bwhere\b).*\bdoctors?\b|\bdoctors?\b.*\b(?:now|available|timings?|time)\b|"
    r"\bgates?\b.*\b(?:time|timings?|clos\w+|opens?|opening)\b|\b(?:when|time)\b.*\bgates?\b.*\b(?:open|close)\b|"
    r"\bmess\b.*\b(?:open|closed?|timings?|now)\b|"
    r"^(?=.*\b(?:canteens?|cafeterias?|cafes?)\b)(?=.*\b(?:open|opens|closed?|closes|timings?|hours)\b)"
    rf"|\b(?:{CODES})\s?[a-h]\b(?! (?:block|wing|building|department|branch|different|separate))"
)
_CAMPUS_MAP = re.compile(
    r"\b(?:campus|college|university|amrita|3d) map\b|\bmap of (?:the )?(?:campus|college|university)\b"
)

KINDS = {
    "hostel": r"hostels?|bhavanams?",
    "canteen": r"canteens?|cafeterias?|cafes?",
    "atm": r"atms?|cash|money",
    "gym": r"gyms?|gymnasium|fitness cent(?:re|er)",
    "academic": r"academic blocks?|acadamic blocks?",
    "hall": r"(?:seminar |conference )?halls?|auditoriums?",
    "parking": r"parking|park(?: (?:my |our |a |the )?(?:bikes?|cars?|cycles?|bicycles?|scooters?|vehicles?))?",
    "stay": r"stay|accommodation",
}
HEADINGS = {
    "hostel": "hostels",
    "canteen": "canteens",
    "atm": "ATMs",
    "gym": "gyms",
    "academic": "academic blocks",
    "hall": "halls",
    "parking": "parking areas",
    "stay": "places to stay for visitors",
}
_FILLER = set(
    """a about academic actually after all also am amrita an and anna any are area around as at be before behind
    beside between bhai block branch bro building buildings buy by called campus can close closeby closer
    closest coimbatore collect college come correct could current currently department dept different direction
    directions distance do does each every exact exactly far fast find first floor for fresher freshers from
    get give go going got guest guests guide hai has have hello help here hey hi how i iam im in inside is
    it joined just kindly know landmark landmarks list locate located location long look looking m machan
    main many map me meet much mins min instead metres minutes
    my name names near nearby nearer nearest need new next now number
    of ok okay on one open or our out outside parent parents path place places plan please pls plz position possible
    present proper quickly reach room route s say second see shall shortest should show side sir sitting
    situated so standing student students take tell that the their then there these this time to today too
    total u university us various visit visitors walk walking want was way we were what whats when where
    wheres which will with withdraw year you your
    """.split()
)
_TITLES = {
    "department",
    "dept",
    "building",
    "block",
    "branch",
    "office",
    "bhavanam",
    "hostel",
    "area",
}


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    kind: str
    where: str
    x: float | None
    z: float | None
    aka: tuple[str, ...]
    src: tuple[str, ...]
    map: str | None = None
    at: str | None = None
    who: str | None = None
    room: str | None = None
    more: str | None = None
    also: str | None = None
    inside: tuple[str, ...] = ()

    @property
    def short(self) -> str:
        return re.sub(r"\s*\(.*\)", "", self.name)


@dataclass(frozen=True)
class Here(Place):
    """Where the reader stands. It is never stored."""

    accuracy: float = 0


@dataclass
class Campus:
    places: dict[str, Place]
    names: dict[str, str]
    words: set[str]
    sources: dict[str, tuple[str, str]]
    nodes: list[tuple[float, float]]
    paths: list[list[tuple[int, float, float]]] = field(default_factory=list)


@lru_cache
def campus() -> Campus:
    stored = json.loads((FOLDER / "places.json").read_text(encoding="utf-8"))
    walks = json.loads((FOLDER / "paths.json").read_text(encoding="utf-8"))
    raw = {row["id"]: row for row in stored["places"]}
    places = {}
    for key, row in raw.items():
        x, z = row["xz"] or raw.get(row.get("at"), {}).get("xz") or (None, None)
        parent = raw.get(row.get("at"), {})
        places[key] = Place(
            **{name: row[name] for name in ("id", "name", "kind", "where")},
            **{name: row.get(name) for name in ("at", "who", "room", "more", "also")},
            map=row.get("map") or parent.get("map"),
            x=x,
            z=z,
            aka=tuple(row["aka"]),
            src=tuple(row["src"]),
            inside=tuple(row.get("inside", ())),
        )
    names = {_plain(name): place.id for place in places.values() for name in (place.short, *place.aka)}
    paths: list[list[tuple[int, float, float]]] = [[] for _ in walks["nodes"]]
    for start, end, metres, there, back in walks["paths"]:
        paths[start].append((end, metres, there))
        paths[end].append((start, metres, back))
    words = {word for name in names for word in name.split()}
    sources = {key: (name, address) for key, (name, address) in stored["sources"].items()}
    return Campus(places, names, words, sources, [(x, z) for x, z in walks["nodes"]], paths)


def _plain(text: str) -> str:
    text = re.sub(r"\b(where|what|it|there)['\u2019]s\b", r"\1 is", text.lower())
    text = re.sub(r"['\u2019.]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = re.sub(r"\bbh?a[vw]h?an(?:am|a|um)?s?\b", "bhavanam", text)
    return _BLOCK.sub(lambda found: f"ab{_NUMBERS[found[1]]}", text).strip()


@dataclass
class Read:
    """What a message names: places in their order, a kind of place, a room, and words nobody accounted for."""

    text: str
    places: list[tuple[Place, int]]
    kind: str | None
    who: str | None
    room: re.Match[str] | None
    left: set[str]


def read(message: str) -> Read:
    known, text = campus(), _plain(message)
    kinds = re.compile("|".join(f"(?P<{kind}>\\b(?:{words})\\b)" for kind, words in KINDS.items()))
    words = text.split()
    for index, word in enumerate(words):
        # Small typing mistakes: "libary", "cantin".
        if len(word) > 4 and word not in _FILLER and word not in known.words and not kinds.fullmatch(word):
            words[index] = (get_close_matches(word, known.words | {"hostel", "canteen"}, 1, 0.82) or [word])[0]
    text = " ".join(words)
    room = _ROOM.search(text)
    rest = text if room is None else text[: room.start()] + " " * len(room[0]) + text[room.end() :]
    found: list[tuple[Place, int]] = []
    for name in sorted(known.names, key=len, reverse=True):
        for match in re.finditer(rf"\b{re.escape(name)}\b", rest):
            if (place := known.places[known.names[name]]) not in [seen for seen, _ in found]:
                found.append((place, match.start()))
            end = match.end()
            title = re.match(r" (\w+)", rest[end:])
            if title and title[1] in _TITLES:
                end += title.end()
            rest = rest[: match.start()] + " " * (end - match.start()) + rest[end:]
    who = "girls" if re.search(r"\b(?:girls?|ladies|women|womens)\b", rest) else None
    who = who or ("boys" if re.search(r"\b(?:boys?|gents|men|mens)\b", rest) else None)
    if who:
        rest = re.sub(r"\b(?:girls?|ladies|women|womens|boys?|gents|men|mens)\b", " ", rest)
    grouped = kinds.search(rest)
    if grouped:
        rest = kinds.sub(" ", rest)
    kind = grouped.lastgroup if grouped else None
    return Read(text, sorted(found, key=lambda item: item[1]), kind, who, room, set(rest.split()) - _FILLER)


def _spot(place: Place) -> tuple[float, float]:
    return (place.x or 0.0, place.z or 0.0)


def _node(place: Place) -> int | None:
    if place.x is None or place.z is None:
        return None
    spots = campus().nodes
    best = min(range(len(spots)), key=lambda one: math.dist(spots[one], _spot(place)))
    most = OUTSIDE if isinstance(place, Here) else CLOSEST_PATH
    return best if math.dist(spots[best], _spot(place)) <= most else None


def stand(position: Position) -> Here | str:
    """The reader's place on campus, or why the position can't be used."""
    x = (position.longitude - LONGITUDE) * METRES_PER_DEGREE * math.cos(math.radians(LATITUDE))
    z = (LATITUDE - position.latitude) * METRES_PER_DEGREE
    away = min(math.dist((x, z), spot) for spot in campus().nodes)
    if away - position.accuracy > OUTSIDE:
        return "Your location is outside the campus, so it isn't used here."
    if position.accuracy > ROUGH or away > OUTSIDE:
        near = f"{position.accuracy / 1000:.1f} km" if position.accuracy >= 1000 else f"{position.accuracy:.0f} m"
        return f"Your device knows your location only to about {near}, which is too rough to use here."
    return Here("here", "where you are", "here", "", x, z, (), (), accuracy=position.accuracy)


@dataclass
class Walk:
    metres: float
    seconds: float
    nodes: list[int]

    def said(self) -> str:
        minutes = max(1, round(self.seconds / 60))
        return f"about {minutes} minute{'s' * (minutes > 1)} on foot ({max(10, round(self.metres, -1)):.0f} m)"


def walk(start: Place, end: Place) -> Walk | None:
    """The quickest way along the campus paths, uphill and downhill included."""
    first, last = _node(start), _node(end)
    if first is None or last is None:
        return None
    if not isinstance(start, Here):
        return _quickest(first, last)
    # A building is measured from its path, but the reader can stand anywhere.
    away = [(math.dist(_spot(start), spot), node) for node, spot in enumerate(campus().nodes)]
    most = min(away)[0] + CHOICE
    return _search({node: metres for metres, node in away if metres <= most}, last)


@lru_cache(maxsize=512)
def _quickest(first: int, last: int) -> Walk | None:
    return _search({first: 0.0}, last)


def _search(starts: dict[int, float], last: int) -> Walk | None:
    """From the best of some nodes, each with the metres it takes to get to it."""
    queue = [(metres / PACE, metres, node) for node, metres in starts.items()]
    heapq.heapify(queue)
    came: dict[int, int] = {}
    best = {node: metres / PACE for node, metres in starts.items()}
    while queue:
        seconds, metres, node = heapq.heappop(queue)
        if node == last:
            nodes = [node]
            while nodes[-1] in came:
                nodes.append(came[nodes[-1]])
            return Walk(metres, seconds, nodes[::-1])
        if seconds > best[node]:
            continue
        for other, length, time in campus().paths[node]:
            if seconds + time < best.get(other, math.inf):
                best[other], came[other] = seconds + time, node
                heapq.heappush(queue, (seconds + time, metres + length, other))
    return None


def _heading(start: tuple[float, float], end: tuple[float, float]) -> str:
    turned = math.degrees(math.atan2(end[0] - start[0], start[1] - end[1]))
    return COMPASS[round(turned / 45) % 8]


def _passed(way: Walk, start: Place, end: Place) -> list[str]:
    """Buildings beside the way, in the order in which they come."""
    spots = [campus().nodes[node] for node in way.nodes]
    line = [
        (one[0] + (two[0] - one[0]) * part / 4, one[1] + (two[1] - one[1]) * part / 4)
        for one, two in pairwise(spots)
        for part in range(4)
    ]
    ends = [_spot(start), _spot(end)]
    seen: list[tuple[int, float, str]] = []
    for place in campus().places.values():
        if place.at or place.map is None or place.x is None or place.z is None or place.kind in ("gate", "parking"):
            continue
        spot = (place.x, place.z)
        if not line or any(math.dist(spot, one) < 45 for one in ends):
            continue
        distance, index = min((math.dist(spot, one), index) for index, one in enumerate(line))
        # Not two names for one building.
        if distance <= PASSING and all(math.dist(spot, campus_spot(name)) > 30 for _, _, name in seen):
            seen.append((index, distance, place.id))
    nearest = sorted(seen, key=lambda item: item[1])[:MOST_PASSED]
    return [campus().places[key].short for _, _, key in sorted(nearest)]


def campus_spot(key: str) -> tuple[float, float]:
    return _spot(campus().places[key])


class _Sources:
    def __init__(self) -> None:
        self.items: list[Evidence] = []

    def add(self, name: str, address: str, content: str) -> str:
        for number, item in enumerate(self.items, 1):
            if item.source_url == address:
                item.content += f"\n{content}"
                return f"[{number}]"
        key = uuid5(NAMESPACE_URL, address)
        self.items.append(Evidence(key, name, 1, None, content, address, live=True))
        return f"[{len(self.items)}]"

    def of(self, place: Place) -> str:
        """The pages that say where a place is. The 3D map gets a link of its own."""
        said = f"{place.name}: {place.where}."
        known = campus().sources
        return "".join(self.add(*known[key], said) for key in place.src if key != "map" and key in known)

    def on_map(self, place: Place) -> str | None:
        if place.map is None:
            return None
        return self.add("3D campus map", f"{MAP}?{urlencode({'b': place.map})}", f"{place.name}: {place.where}.")

    def pin(self, place: Place) -> str | None:
        if place.x is None or place.z is None:
            return None
        latitude = LATITUDE - place.z / METRES_PER_DEGREE
        longitude = LONGITUDE + place.x / METRES_PER_DEGREE / math.cos(math.radians(LATITUDE))
        address = PIN + urlencode({"api": 1, "query": f"{latitude:.6f},{longitude:.6f}"})
        return self.add("Google Maps", address, f"{place.name}: {latitude:.6f}, {longitude:.6f}")


# Names without "the".
_BARE = set(
    """mech aero civil cultural print wifi bank cys gym1 gym2 girlsgym vparking sparking park station salon anokha
    aartc maths""".split()
)


def _is(place: Place) -> str:
    """ "The Main Canteen is", "Computer labs are", "Kapila Bhavanam is"."""
    plural = re.search(r"(?:labs|courts|workshops|halls)$", place.short) or place.id in ("mechlabs", "wifi", "print")
    name = named(place)
    the = "The " if name.startswith("the ") or place.id == START else ""
    girls = f" ({place.who}' hostel)" if place.who else ""
    return f"{the}**{place.name}**{girls} {'are' if plural else 'is'}"


def _noted(place: Place) -> dict[str, Any]:
    return {"tool": "place", "place": place.id}


def _where(place: Place, start: Place | None = None) -> Found:
    sources = _Sources()
    lines = [f"{_is(place)} {place.where}. {sources.of(place)}".rstrip()]
    if place.inside:
        lines += ["", "What is there:" if place.x is not None else "They are here:"]
        lines += [f"- {line}" for line in place.inside]
    begin = start or campus().places[START]
    way = walk(begin, place) if place.id != begin.id and not place.also else None
    if way and way.metres > 15:
        lines += ["", f"From {named(begin)} it is {way.said()}."]
    links = []
    if not place.also and (shown := sources.on_map(place)):
        links.append(f"on the 3D campus map {shown}")
    if not place.also and (pinned := sources.pin(place)):
        links.append(f"in Google Maps {pinned}")
    if links:
        lines += ["", f"See it {' or '.join(links)}."]
    choices = [f"How do I walk to {named(place)} from the main gate?"] if way and place.id != START else []
    if place.x is not None and place.kind in ("academic", "library"):
        choices.append(f"What is near {named(place)}?")
    if place.more:
        choices.append(place.more[0].upper() + place.more[1:] + ("?" if place.more.startswith(("wh", "how")) else ""))
    return Found(sources.items, direct="\n".join(lines), choices=choices, computed=True, noted=_noted(place))


def named(place: Place) -> str:
    if isinstance(place, Here):
        return place.name
    bare = place.kind in ("hostel", "academic", "hall") and place.id not in ("mtech", "cir", "pandal")
    bare = bare or place.id in _BARE
    name = place.short[0].lower() + place.short[1:] if place.id == START else place.short
    return name if bare else f"the {name}"


def _way(start: Place, end: Place) -> Found:
    way = walk(start, end)
    if way is None:
        return _where(end)
    sources = _Sources()
    if isinstance(start, Here) and math.dist(_spot(start), _spot(end)) <= max(40, start.accuracy):
        marks = sources.of(end) or sources.on_map(end) or ""
        close = f"As far as your location shows, you are right by {named(end)}. It is {end.where}. {marks}"
        return Found(sources.items, direct=close + _exact(start), computed=True, noted=_noted(end))
    if (start.at or start.id) == (end.at or end.id) or way.metres < 15:
        marks = sources.of(end) or sources.on_map(end) or ""
        same = f"You are already there: {named(end)} is {end.where}. {marks}"
        return Found(sources.items, direct=same, computed=True, noted=_noted(end))
    spots = [campus().nodes[node] for node in way.nodes]
    ahead = next((spot for spot in spots if math.dist(spot, spots[0]) > 40), spots[-1])
    link = ""
    if start.map and end.map and start.map != end.map:
        address = f"{MAP}?{urlencode({'from': start.map, 'to': end.map})}"
        about = f"Walk from {start.name} to {end.name}: {way.said()}."
        link = sources.add("3D campus map, walking route", address, about)
    lines = [f"From {named(start)} to {named(end)} it is **{way.said()}**.", ""]
    leave = "Start" if isinstance(start, Here) else f"Leave {named(start)}"
    lines.append(f"1. {leave} towards the {_heading(spots[0], ahead)}.")
    passed = _passed(way, start, end)
    if passed:
        listed = passed[0] if len(passed) == 1 else f"{', '.join(passed[:-1])} and then {passed[-1]}"
        lines.append(f"2. You pass {listed}.")
    goal = named(end)
    lines.append(f"{len(lines) - 1}. {goal[0].upper()}{goal[1:]} is {end.where}. {sources.of(end)}".rstrip())
    if link:
        lines += ["", f"The 3D campus map shows every turn {link}."]
    elif pinned := sources.pin(end):
        lines += ["", f"See the place in Google Maps {pinned}."]
    return Found(sources.items, direct="\n".join(lines) + _exact(start), computed=True, noted=_noted(end))


def walk_evidence(start: Place, end: Place, way: Walk) -> list[Evidence]:
    """The walk on the 3D campus map, as a source."""
    sources = _Sources()
    address = f"{MAP}?{urlencode({'from': start.map, 'to': end.map})}" if start.map and end.map else MAP
    sources.add("3D campus map, walking route", address, f"Walk from {start.name} to {end.name}: {way.said()}.")
    return sources.items


def closest(start: Place, ends: Sequence[Place], farthest: bool = False) -> Found | None:
    """Which of several places is the shortest walk away."""
    ways = [(end, way) for end in ends if (way := walk(start, end))]
    if len(ways) < 2:
        return None
    ways.sort(key=lambda one: one[1].metres, reverse=farthest)
    sources = _Sources()
    lines = [f"- {named(end)[0].upper()}{named(end)[1:]}: {way.said()} {sources.of(end)}".rstrip() for end, way in ways]
    if not sources.items:
        sources.add("3D campus map", MAP, "\n".join(lines))
        lines[0] += " [1]"
    word = ("farther" if farthest else "closer") if len(ways) == 2 else ("farthest" if farthest else "closest")
    opening = f"From {named(start)}, **{named(ways[0][0])}** is {word}:"
    text = "\n".join([opening, "", *lines]) + _exact(start)
    return Found(sources.items, direct=text, computed=True, noted=_noted(ways[0][0]))


def nearest(kind: str, start: Place, who: str | None = None) -> Place | None:
    """The place of a kind that is the shortest walk away."""
    alike = [one for one in campus().places.values() if one.kind == kind and who in (None, one.who)]
    ways = [(way.seconds, one.id) for one in alike if one.id != start.id and (way := walk(start, one))]
    return campus().places[min(ways)[1]] if ways else None


def _exact(start: Place | None) -> str:
    """How far off the position can be, when that matters."""
    if not isinstance(start, Here) or start.accuracy <= 40:
        return ""
    return f"\n\nYour device gives your location to about {start.accuracy:.0f} m, so the start can be a little off."


def _group(kind: str, who: str | None, near: Place | None) -> Found | None:
    chosen = [place for place in campus().places.values() if place.kind == kind and who in (None, place.who)]
    if kind == "gym" and who:
        chosen = [place for place in campus().places.values() if place.kind == "gym" and who[:4] in place.name.lower()]
    if not chosen:
        return None
    sources = _Sources()
    ways = {place.id: walk(near, place) for place in chosen} if near else {}
    if near:
        chosen = [place for place in chosen if ways[place.id] and place.id != near.id]
        chosen = sorted(chosen, key=lambda place: ways[place.id].seconds)[:3]  # type: ignore[union-attr]
        if not chosen:
            return None
    title = f"{who}' {HEADINGS[kind]}" if who and kind == "hostel" else HEADINGS[kind]
    lines = [f"The {title} closest to {named(near)}:" if near else f"The {title} on campus:", ""]
    for place in chosen:
        way = ways.get(place.id)
        whose = f" ({place.who})" if place.who and not who else ""
        far = f", {way.said()}" if way else ""
        marks = "".join(re.findall(r"\[\d+\]", sources.of(place))[:1])
        lines.append(f"- **{place.name}**{whose}{far}: {place.where}. {marks}".rstrip())
    if near is None:
        lines += ["", f"See them on the 3D campus map {sources.add('3D campus map', MAP, title)}."]
    choices = [f"Where is {named(place)}?" for place in chosen[:2]] if near is None else []
    whole = "\n".join(lines) + _exact(near)
    return Found(sources.items, direct=whole, choices=choices, computed=True, noted=_noted(chosen[0]))


def _around(place: Place) -> Found | None:
    others = [
        (way.seconds, other, way)
        for other in campus().places.values()
        if other.x is not None and not other.at and other.id != place.id and (way := walk(place, other))
    ]
    if not others:
        return None
    sources = _Sources()
    lines = [f"Closest to {named(place)}:", ""]
    if isinstance(place, Here):
        first = min((other for _, other, _ in others), key=lambda other: math.dist(_spot(place), _spot(other)))
        lines = [f"As far as your location shows, you are near **{first.name}**.", "", "Closest to you:", ""]
    for _, other, way in sorted(others, key=lambda item: item[0])[:6]:
        lines.append(f"- **{other.name}**, {way.said()}")
    if isinstance(place, Here):
        # A pin would write the reader's position into the saved answer.
        mark = sources.add("3D campus map", MAP, "Map of the Coimbatore campus")
        lines += ["", f"See them on the map {mark}."]
        return Found(sources.items, direct="\n".join(lines) + _exact(place), computed=True, noted=_noted(first))
    shown = sources.on_map(place) or sources.pin(place)
    lines += ["", f"See them on the map {shown}."]
    return Found(sources.items, direct="\n".join(lines), computed=True, noted=_noted(place))


def _which_building(question: str) -> Found:
    """The position is needed and not known."""
    ask = "I can't see where you are. Which building are you at, or close to?"
    keys = ("ab1", "ab2", "ab3", "library", "maincanteen")
    known = [campus().places[key] for key in keys if key in campus().places]
    return Found(ask=ask, choices=[f"{question} {named(place)}?" for place in known], locate=True)


def _room(room: re.Match[str], block: Place | None) -> Found:
    letter, digit, rest = room[1].upper(), int(room[2]), room[3]
    name, floor = f"{letter}-{digit}{rest}", FLOORS[digit - 1]
    sources, places = _Sources(), campus().places
    numbering = f"{name}. Rooms from 101 are on the ground floor, from 201 on the first, from 301 on the second."
    mark = sources.add(*campus().sources["labs"], numbering)
    known = [place for place in places.values() if place.room == name and (not block or place.at == block.id)]
    if block:
        lines = [f"**{name}** in {block.name} is on the **{floor} floor**. {mark}"]
        lines += [f"It is the {place.short}. {sources.of(place)}" for place in known]
        lines += ["", f"{block.short} is {block.where}. {sources.on_map(block)}"]
        way = walk(campus().places[START], block)
        lines += ["", f"From the main gate it is {way.said()}."] if way else []
        return Found(sources.items, direct="\n".join(lines), computed=True, noted=_noted(block))
    rule = "the first digit is the floor, and 1 is the ground floor"
    lines = [f"**{name}** is on the **{floor} floor**: {rule}. {mark}", ""]
    for place in known:
        lines += [f"In {places[place.at or START].short} it is the {place.short}. {sources.of(place)}", ""]
    lines.append("The blocks use the same numbers, so which block is it? Your timetable names it.")
    choices = [f"Where is {name} in AB{number}?" for number in (1, 2, 3)]
    noted = {"tool": "place", "room": f"{letter}{digit}{rest}"}
    return Found(sources.items, direct="\n".join(lines), choices=choices, computed=True, noted=noted)


def called(place: str) -> str | None:
    """The name of a place of the campus map, for a question that says "there"."""
    found = campus().places.get(place)
    return named(found).removeprefix("the ") if found else None


def asked_about(message: str, previous: dict[str, Any] | None = None, here: Here | None = None) -> Found | None:
    """Answers only when every word of the message is understood. Anything else is no plain question about a place.

    Without "here", an answer that depends on the reader's position is marked "locate".
    """
    if len(message) > 300:
        return None
    said = read(message)
    if _NO_PLACE.search(said.text):
        return None
    if previous and previous.get("tool") != "place":
        previous = None
    if _CAMPUS_MAP.search(said.text) and not said.left and not said.places:
        sources = _Sources()
        mark = sources.add("3D campus map", MAP, "Map of the Coimbatore campus")
        board = sources.add(*campus().sources["board"], "Map of the Coimbatore campus")
        shown = f"Here is the 3D campus map, with search and walking directions {mark}. The signboard on campus shows "
        return Found(sources.items, direct=f"{shown}all buildings on one page {board}.", computed=True)
    if said.left:
        return None
    asks = bool(_ASKS.search(said.text)) or bool(said.places and _ON_CAMPUS.search(said.text))
    places = [place for place, _ in said.places]
    # What there is for sports, a page of the college says better.
    alone = len(places) == 1 and said.kind is None and places[0].kind != "sports"
    alone = alone and places[0].id not in ("wifi", "print", "station")
    if alone and _IS_THERE.match(said.text):
        asks = True  # "Is there a medical shop also".
    about_last = previous and re.match(r"(?:and|what about|how about|ok|then|from|in)\b", said.text)
    if previous and previous.get("room") and len(places) == 1 and places[0].id in BLOCKS and said.room is None:
        room = _ROOM.search(previous["room"].lower())
        if room and len(said.text.split()) <= 5:
            return _room(room, places[0])
    if said.room:
        block = next((place for place in places if place.id in BLOCKS), None)
        return _room(said.room, block) if asks or block else None
    own = bool(_ME.search(said.text))
    if not places and said.kind is None and (_WHERE_AM_I.search(said.text) or (own and _AROUND.search(said.text))):
        return _around(here) if here else _which_building("What is near")
    start = next((place for place, position in said.places if _FROM.search(said.text[:position])), None)
    if len(places) == 2 and start is None and re.search(r"\bab\d to |\w to \w", said.text):
        between = said.text[said.places[0][1] : said.places[1][1]]
        # "Library to AB3", but not "how to go to AB3".
        start = places[0] if re.search(r"\bto(?: the)?\s*$", between) and said.places[0][1] < 12 else None
    ends = [place for place in places if place is not start]
    if start and not ends and _FAR.search(said.text) and re.search(r"\b(?:am i|i am|im|are we|we are)\b", said.text):
        # "How far am I from AB3".
        ends, start, own = [start], None, True
    last = campus().places.get(previous.get("place", "")) if previous else None
    if said.kind and (asks or _LISTS.search(said.text)):
        near = start or (ends[0] if ends and _NEAR.search(said.text) else None)
        if near is None and _NEAR.search(said.text) and _BACK.search(said.text):
            near = last if not own else None
        if near is None and not ends and _NEAR.search(said.text):
            found = _group(said.kind, said.who, here)
            if found and found.direct and here is None:
                found.locate = True
                found.direct = f"{found.direct}\n\nTell me which building you are at, and I can say which is closest."
            return found
        if near or not ends:
            return _group(said.kind, said.who, near)
    if last and not ends and (start or (asks and _BACK.search(said.text))):
        ends = [last]
    if not ends:
        return None
    end = ends[0]
    if said.kind == "hostel" and start is None and _GOES.search(said.text) and last is None:
        # "From hostel to AB1" can start at any of them.
        hostels = [one for one in campus().places.values() if one.kind == "hostel" and said.who in (None, one.who)]
        return Found(
            ask=f"Which hostel do you start from? Then I can show the way to {named(end)}.",
            choices=[f"How do I walk from {one.short} to {named(end)}?" for one in hostels[:6]],
        )
    if not (asks or about_last or start or (end.kind not in _SUBJECTS and _INSIDE.search(said.text))):
        return None
    if end.kind == "mess" and not asks and not start:
        return None  # "What is there in the mess now" is about the food.
    if start:
        return _way(start, end)
    if (
        len(ends) == 1
        and re.search(r"\bnear(?:by)?\b|\baround\b|\bclose to\b", said.text)
        and re.search(r"\bwhat\b|\bwhats\b|\bwhich\b|\bplaces\b|\blandmarks?\b", said.text)
    ):
        return _around(end)
    # "Is the library near AB2" and "the distance between the library and AB3".
    if len(ends) > 1 and (_NEAR.search(said.text) or re.search(r"\bfar\b|\bdistance\b", said.text)):
        return _way(ends[1], end)
    goes = bool(_GOES.search(said.text))
    if goes or own or _FAR.search(said.text):
        if here:
            return _way(here, end)
        found = _way(campus().places[START], end) if goes and end.id != START else _where(end)
        found.locate = True
        return found
    return _where(end)


def mentioned(message: str) -> list[Evidence]:
    """The places a longer question names, for the model that writes its answer."""
    said = read(message)
    if not _ASKS.search(said.text):
        return []
    chosen = [place for place, _ in said.places][:4]
    for kind, words in KINDS.items():
        if re.search(rf"\b(?:{words})\b", said.text) and (not chosen or kind in ("stay", "parking")):
            alike = [one for one in campus().places.values() if one.kind == kind and said.who in (None, one.who)]
            chosen += [one for one in alike if one not in chosen][:8]
    if not chosen:
        return []
    lines = []
    for place in chosen:
        way = walk(campus().places[START], place)
        far = f" From the main gate it is {way.said()}." if way and place.id != START else ""
        lines.append(f"{place.name}: {place.where}.{far} {' '.join(place.inside)}".strip())
    return [Evidence(uuid5(NAMESPACE_URL, MAP), "3D campus map", 1, None, "\n".join(lines), MAP, live=True)]
