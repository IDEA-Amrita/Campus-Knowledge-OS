"""Food on campus: the hostel mess menu, and what the canteens sell right now.

The canteens publish their menus on a public page. It is read when somebody asks and shared for a few minutes. Nothing
about the reader or the question is sent there.
"""

import asyncio
import json
import re
import urllib.parse
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from difflib import get_close_matches
from functools import lru_cache
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import get_redis
from app.models import CampusChunk, Document
from app.schemas.auth import CurrentUser
from app.services import currency, place_service, plain_words
from app.services.lookup_service import Found, evidence_from, listed
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

log = structlog.get_logger()
CATEGORY = "mess_menu"
CANTEENS = ("SOPANAM", "PRASADA", "SAMUDRA")
MENU_PATH = "/api/method/canteen_management.canteen_management.api.get_canteen_menu"
FRESH_SECONDS = 300
KEPT_SECONDS = 24 * 3600
WAIT_AFTER_FAILURE_SECONDS = 60
MOST_BYTES = 3_000_000
MOST_ROWS = 14
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MEALS = ("Breakfast", "Lunch", "Snacks", "Dinner")
ALL_FOOD = "Food"

_SPELLINGS = {
    r"b(?:i|y|)ri?y?i?ya?ni|biriani|briyani": "biriyani",
    r"dosai|dosas|thosai": "dosa",
    r"p[ao]r+ot+a|barotta": "porotta",
    r"idly|idlis|idlies|idlys": "idli",
    r"chap+at+h?i+s?": "chapathi",
    r"pooris?|puris": "poori",
    r"vadai|vadas|wada": "vada",
    r"pakoras?|pakodas|pakkoda": "pakoda",
    r"oml?et+e?s?|omelet+e?s?": "omelette",
    r"pan+e+r": "paneer",
    r"batt?ura|bhatura": "battura",
    r"noddles|noodle": "noodles",
}
_NAMES = {
    "SOPANAM": r"\bsopan+am\b",
    "PRASADA": r"\bprasada?m?\b|\b(?:asb|mba) canteen\b|\bcanteen (?:in|at|near) (?:the )?(?:asb|mba)\b",
    "SAMUDRA": r"\bsamudra\b|\b(?:it|ab2) canteen\b|\bitc\b|\bcanteen (?:in|at|near) (?:the )?(?:it|ab2)\b",
}
_CANTEEN = re.compile("|".join([r"\bcanteens?\b", r"\bcafeteria\b", r"\bfood courts?\b", *_NAMES.values()]))
_SEEKS = re.compile(
    r"\bwhere (?:can|do|could|should) (?:i|we) (?:get|buy|find|eat|have|drink|order)\b"
    r"|\bwhere (?:is|are)\b.*\bavailable\b"
    r"|\bwhich (?:canteens?|place|shop)\b|\b(?:is|are)\b.*\bavailable\b"
    r"|\b(?:price|cost|rate) (?:of|for)\b|\bhow much (?:is|are|for|does)\b"
)
_ORDERED = re.compile(r"\b(?:have|has|having|sells?|serves?|get|there|any|available|price|cost|rate|much|got)\b")
_NOT_FOOD = re.compile(
    r"\b(?:slots?|sir|mam|madam|prof\w*|dr|class(?:es)?|rooms?|labs?|teacher|faculty|fees?|fine|hostels?|bus|buses"
    r"|course\w*"
    r"|electives?|certificates?|forms?|books?|exams?|wi-?fi|laptops?|scholarships?|seats?|syllabus|notices?|semester|sem)\b"
)
_ABOUT_PLACE = re.compile(
    r"\b(?:timings?|times?|hours?|open|opens|close|closes|closed|closing|opening|phone|contact|numbers?|location|located"
    r"|(?:till|until|upto) (?:when|what)"
    r"|where (?:is|are)|list|how many|names?)\b"
)
_MENU = re.compile(r"\b(?:menus?|items?|foods?|dish(?:es)?|eat|specials?|available|serv\w*|sell\w*|have|has)\b")
_HUNGRY = re.compile(
    r"\b(?:i'?m|i am|feeling|we are) (?:so |very |really )?hungry\b|\bsomething to eat\b|\bwhat can i eat\b"
)
_PLACE_TO_EAT = re.compile(
    r"where (?:all )?(?:can|do|should) (?:i|we) (?:eat|get food|find food|get something to eat)"
    r"(?: (?:now|right now|today|on campus|in campus|in college|at this time))*"
    r"|(?:which|any) (?:canteens?|place to eat) (?:is|are)? ?open(?: now| right now)?"
)
_MOST = re.compile(r"\b(?:under|below|less than|within|upto|up to|max(?:imum)?)\s*(?:rs\.?|inr|₹)?\s*(\d{1,4})\b")
_NON_VEG = re.compile(r"\bnon[- ]?veg\w*\b")
_VEG = re.compile(r"\b(?:pure )?veg(?:etarian)?\b")
_CHEAP = re.compile(r"\bcheap(?:est|er)?\b|\blowest price\b")
_NO_MESS_MENU = re.compile(
    r"\b(?:rules?|fees?|timings?|times?|refund|bills?|cards?|committee|secretary|reduction|warden|contact|complaints?|break)\b"
)
_CHEAP_FOOD = re.compile(r"\b(?:foods?|eat|meals?|snacks?|things?|items?|dish(?:es)?|drinks?|lunch|dinner)\b")
# "Is there egg puff now": food only when a canteen lists it.
_IS_THERE = re.compile(
    r"^(?:is|are) there\b|^(?:do|does) (?:we|they|you|any(?:one|body)) (?:have|sell|get)\b|\bis there\b"
)
_IN_CANTEEN = re.compile(
    r"^what(?:'s| is| are| all| do they (?:have|sell))?(?: all)?(?: is| are)?(?: there| available| served| sold)?"
    r"(?: now| today)? (?:in|at) (?:the )?(?P<place>[a-z0-9 ]+?)(?: now| today| canteen)*[ ?.!]*$"
)
_FILLER = set(
    """a about ab2 am an and any are asb at available best buy mba cafeteria campus can canteen canteens cost could
    court courts day did do does drink eat find food foods for from get give good got has have having he hi how i in
    is it item items itc like list low lowest me menu menus much my near need now of on one or order our place
    please pls price priced prices rate right rs rupee rupees sell selling sells serve served serves shop should
    show some something special specials tell the their there they this to today todays us want we what whats when
    where which will with you hungry im monday tuesday wednesday thursday friday saturday sunday cheap cheapest
    cheaper veg vegetarian non under below less than within upto up max maximum inr dish dishes prasada prasad
    sopanam samudra option options kind type types all currently time inside still compare compared comparison
    thing things difference different differ between vs versus than costlier costliest costly expensive more same each
    every both
    across till until upto late evening morning afternoon night noon tonight""".split()
)
_MESS_FILLER = _FILLER | set(
    """mess hostel breakfast lunch dinner snack snacks tomorrow yesterday tonight monday tuesday wednesday thursday
    friday saturday sunday week weekly full whole days next come comes given going be made tiffin night morning now
    evening""".split()
)


# Kinds of items that are a meal or a hot drink, not a packet or an ice cream.
_MEAL_KINDS = {"todays special", "main course", "curries", "chaat", "snacks", "hot drinks", "juices & milk shakes"}
# Enough to know that a message with nothing else, such as "biriyani", is about food.
_DISHES = set(
    """biriyani dosa porotta idli chapathi poori vada pakoda omelette battura noodles meals samosa puff sandwich pizza
    burger coffee tea juice lassi egg maggi milkshake chai curd""".split()
)


_FILLER |= {word[:-1] for word in _FILLER if len(word) > 3 and word.endswith("s")}
_MESS_FILLER |= {word[:-1] for word in _MESS_FILLER if len(word) > 3 and word.endswith("s")}


@dataclass
class Item:
    canteen: str
    name: str
    category: str
    counter: str
    price: float
    available: bool
    veg: bool


@dataclass
class Canteen:
    name: str
    place: str
    opens: time | None
    closes: time | None
    running: bool
    phone: str
    items: list[Item]

    def hours(self) -> str:
        return f"{_clock(self.opens)} to {_clock(self.closes)}" if self.opens and self.closes else "Not stated"

    def is_open(self, now: datetime) -> bool:
        within = self.opens is None or self.closes is None or self.opens <= now.time() < self.closes
        return self.running and within


@dataclass
class Menus:
    read_at: datetime
    canteens: list[Canteen]
    fresh: bool = True


def _clock(moment: time | None) -> str:
    return f"{moment.hour % 12 or 12}:{moment.minute:02} {'AM' if moment.hour < 12 else 'PM'}" if moment else ""


def _plain(value: Any, longest: int = 80) -> str:
    """Text from the canteen page, without anything that could change how the answer is laid out."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.,&()'%/+-]", " ", str(value or ""))).strip()[:longest]


def _time(value: Any) -> time | None:
    found = re.match(r"(\d{1,2}):(\d{2})", str(value or ""))
    return time(int(found[1]) % 24, int(found[2])) if found and int(found[2]) < 60 else None


def words_of(text: str) -> list[str]:
    """Words in one spelling: "dosai" and "dosa", "parotta" and "porotta", "icecream" and "ice cream"."""
    text = re.sub(r"\bmilk ?shakes?\b", "milk shake", re.sub(r"\bice ?creams?\b", "ice cream", text.lower()))
    found = []
    for word in re.findall(r"[a-z0-9]+", text.replace("'", "")):
        same = next((name for spelling, name in _SPELLINGS.items() if re.fullmatch(spelling, word)), None)
        found.append(same or (word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word))
    return found


def read_canteen(name: str, page: dict[str, Any]) -> Canteen:
    about = page.get("canteen_info") or {}
    items = []
    for row in page.get("items") or []:
        title = _plain(row.get("item_name"))
        try:
            price = float(row.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if not title or not row.get("visible_online", 1):
            continue
        items.append(
            Item(
                canteen=name,
                name=title,
                category=_plain(row.get("category_name")),
                counter=_plain(row.get("counter_name")).title(),
                price=price,
                available=bool(row.get("is_available")) and row.get("availability") == "AVAILABLE",
                veg=bool(row.get("is_veg")),
            )
        )
    place = _plain(about.get("description"))
    return Canteen(
        name=name.capitalize(),
        place=place.replace("CANTEEN", "canteen").replace("Canteen", "canteen") if len(place) <= 30 else "",
        opens=_time(about.get("opening_time")),
        closes=_time(about.get("closing_time")),
        running=str(about.get("canteen_operating_status") or "Open").lower() == "open",
        phone=_plain(about.get("phone"), 20),
        items=items,
    )


def _download(name: str) -> dict[str, Any]:
    base = get_settings().canteen_site
    address = f"{base}{MENU_PATH}?canteen={urllib.parse.quote(name)}"
    if not address.startswith("https://"):
        raise ValueError("the canteen site must use https")
    agent = {"User-Agent": "Mozilla/5.0 (compatible; menu reader)"}
    request = urllib.request.Request(address, headers=agent)  # noqa: S310 - checked above
    with urllib.request.urlopen(request, timeout=6) as reply:  # noqa: S310 - the address is checked above
        page = json.loads(reply.read(MOST_BYTES))["message"]
    if not isinstance(page, dict) or not page.get("items"):
        raise ValueError("the canteen page has no items")
    # Only what is needed is kept.
    return {"canteen_info": page.get("canteen_info"), "items": page["items"]}


async def menus(now: datetime) -> Menus | None:
    """What the canteens list now. An older copy stands in for up to a day when their site doesn't answer."""
    if not get_settings().canteen_site:
        return None
    redis = get_redis()
    saved = await redis.get("canteen:menus")
    kept = json.loads(saved) if saved else None
    age = now.timestamp() - kept["read_at"] if kept else None
    fresh = age is not None and 0 <= age < FRESH_SECONDS
    if not fresh and not await redis.exists("canteen:down"):
        try:
            pages = await asyncio.gather(*(asyncio.to_thread(_download, name) for name in CANTEENS))
            kept = {"read_at": now.timestamp(), "pages": dict(zip(CANTEENS, pages, strict=True))}
            await redis.set("canteen:menus", json.dumps(kept), ex=KEPT_SECONDS)
            fresh = True
        except Exception as error:
            log.warning("canteen_site_failed", error=type(error).__name__)
            await redis.set("canteen:down", "1", ex=WAIT_AFTER_FAILURE_SECONDS)
    if kept is None:
        return None
    read_at = datetime.fromtimestamp(kept["read_at"], now.tzinfo)
    return Menus(read_at, [read_canteen(name, page) for name, page in kept["pages"].items()], fresh)


def _money(price: float) -> str:
    return f"₹{price:g}"


class _Reply:
    """Collects the lines of an answer together with the source of each canteen."""

    def __init__(self, found: Menus, now: datetime) -> None:
        self.found, self.now = found, now
        self.evidence: list[Evidence] = []
        self.numbers: dict[str, int] = {}
        self.lines: list[str] = []

    def mark(self, canteen: Canteen, said: str) -> str:
        if canteen.name not in self.numbers:
            name = f"{canteen.name} canteen, live menu"
            read = _clock(self.found.read_at.time())
            about = f"{canteen.name}: {canteen.hours()}. Phone {canteen.phone}. Read at {read}."
            address = f"{get_settings().canteen_site}/cb/canteens"
            key = uuid5(NAMESPACE_URL, f"{address}#{canteen.name}")
            self.evidence.append(Evidence(key, name, 1, None, about, address, live=True))
            self.numbers[canteen.name] = len(self.evidence)
        number = self.numbers[canteen.name]
        self.evidence[number - 1].content += f"\n{said}"
        return f"[{number}]"

    def done(self, food: str | None = None, selling: bool = True) -> Found:
        at = _clock(self.found.read_at.time())
        if self.found.fresh:
            soon = " Items can sell out quickly." if selling else ""
            self.lines += ["", f"Checked on the canteen site at {at}.{soon}"]
        else:
            day = "" if self.found.read_at.date() == self.now.date() else " yesterday"
            self.lines += ["", f"The canteen site isn't answering right now, so this is from {at}{day}."]
        noted = {"tool": "canteen", "food": food} if food else None
        return Found(self.evidence, direct="\n".join(self.lines), settled=True, noted=noted)


def _is_a_meal(item: Item) -> bool:
    return item.category.lower() in ("main course", "curries", "snacks", "chaat")


def _called(item: Item, wanted: Iterable[str]) -> bool:
    return set(wanted) <= set(words_of(item.name))


def _fits(item: Item, wanted: Iterable[str]) -> bool:
    held = {*words_of(item.name), *words_of(item.category)}
    return all(word in held for word in wanted)


def _corrected(wanted: list[str], items: list[Item]) -> list[str]:
    """Small typing mistakes: "biriyni", "sandwitch"."""
    known = {word for item in items for word in words_of(item.name) if len(word) > 4}
    return [
        word if len(word) < 5 or word in known else (get_close_matches(word, known, 1, 0.8) or [word])[0]
        for word in wanted
    ]


# "At 8.30 pm" and "after 9 pm". A bare hour is one of the evening, as no canteen is open at 3 in the night.
_AT = re.compile(r"\b(?:at|after|till|until|by|around|before) (\d{1,2})(?:[:.](\d{2}))? ?(am|pm|a\.m|p\.m)?\b")
_OTHER_DAY = re.compile(
    r"\b(?:on )?((?:sun|mon|tues|wednes|thurs|fri|satur)days?|tomorrow|weekends?|holidays?|vacations?)\b"
)


def _asked_time(text: str) -> time | None:
    found = _AT.search(text)
    if not found or int(found[1]) > 23 or int(found[2] or 0) > 59:
        return None
    hour, half = int(found[1]), (found[3] or "").replace(".", "")
    if half == "pm" or (not half and hour < 7):
        hour = hour % 12 + 12
    elif half == "am":
        hour %= 12
    return time(hour, int(found[2] or 0))


def _places(reply: _Reply, chosen: list[Canteen], text: str = "") -> Found:
    moment, day = _asked_time(text), _OTHER_DAY.search(text)
    asked = reply.now.replace(hour=moment.hour, minute=moment.minute) if moment else reply.now
    same = day and f"The site gives one set of hours. It doesn't say whether they differ {_said_day(day[1])}."
    if len(chosen) == 1:
        one = chosen[0]
        state = "open" if one.is_open(asked) else "closed"
        where = f" ({one.place})" if one.place else ""
        phone = f" Phone: {one.phone}." if one.phone else ""
        when = f"at {_clock(moment)}" if moment else "now"
        said = f"{one.name}{where} is {state} {when}. Its hours are {one.hours()}.{phone}"
        if day and not moment:
            said = f"{one.name}{where} is open from {one.hours()}.{phone}"
        reply.lines.append(f"**{one.name}**{said.removeprefix(one.name)} {reply.mark(one, said)}")
        reply.lines += ["", same] if same else []
        return reply.done(selling=False)
    if re.search(r"\bopen\b", text) and (moment or not day):
        names = listed([f"**{one.name}**" for one in chosen if one.is_open(asked)])
        when = f"at {_clock(moment)}" if moment else "now"
        none = f"None of the canteens on the ordering site is open {when}."
        reply.lines += [f"Open {when}: {names}." if names else none, ""]
    reply.lines += [
        f"The campus has {len(chosen)} canteens on its ordering site:",
        "",
        "| Canteen | Hours | Now | Phone |",
        "|---|---|---|---|",
    ]
    for one in chosen:
        state = "Open" if one.is_open(reply.now) else "Closed"
        name = f"{one.name} ({one.place})" if one.place else one.name
        reply.lines.append(f"| {name} {reply.mark(one, name)} | {one.hours()} | {state} | {one.phone} |")
    reply.lines += ["", same] if same else []
    return reply.done(selling=False)


def _said_day(name: str) -> str:
    return name if name == "tomorrow" else f"on {name.capitalize() if name.rstrip('s').endswith('day') else name}"


def _whole_menu(reply: _Reply, one: Canteen) -> Found:
    ready = [item for item in one.items if item.available]
    if not one.is_open(reply.now):
        reply.lines += [f"{one.name} is closed now. Its hours are {one.hours()}. When last checked, it listed:", ""]
    else:
        reply.lines += [
            f"**{one.name}** has {len(ready)} items available now {reply.mark(one, f'{len(ready)} items')}:",
            "",
        ]
    groups: dict[str, list[Item]] = {}
    for item in ready:
        groups.setdefault(item.category or "Other", []).append(item)
    meals = ("todays special", "main course", "curries", "chaat", "snacks", "bakes & snacks", "hot drinks")
    order = sorted(groups, key=lambda name: (meals.index(name.lower()) if name.lower() in meals else 99, name))
    for name in order:
        shown = [f"{item.name} {_money(item.price)}" for item in groups[name][: 12 if name.lower() in meals[:3] else 6]]
        more = f", and {len(groups[name]) - len(shown)} more" if len(groups[name]) > len(shown) else ""
        text = f"{', '.join(shown)}{more}"
        heading = "Today's special" if name.lower() == "todays special" else name
        reply.lines.append(f"- **{heading}:** {text} {reply.mark(one, text)}")
    return reply.done()


def _list_items(
    reply: _Reply, chosen: list[Canteen], fitting: list[Item], called: str, note: str, wanted: Sequence[str] = ()
) -> Found:
    by_name = {one.name.upper(): one for one in chosen}
    ready = [item for item in fitting if item.available and by_name[item.canteen].is_open(reply.now)]
    seen: set[tuple[str, str, float]] = set()
    rows = []
    for item in fitting:
        key = (item.canteen, item.name.lower(), item.price)
        if key not in seen:
            seen.add(key)
            rows.append(item)
    rows.sort(
        key=lambda item: (
            item not in ready,
            not _called(item, wanted),  # "Juice" is also the group of curd and lassi.
            item.category.lower() not in _MEAL_KINDS,
            item.price if note else 0,
            len(item.name),
            item.name,
        )
    )
    places = list(dict.fromkeys(by_name[item.canteen].name for item in ready))
    several = called == ALL_FOOD
    is_are = "are" if several or called == "Snacks" else "is"
    called = "These items" if several else f"**{called}**"
    if places:
        reply.lines.append(f"{called} {is_are} available now at {listed([f'**{name}**' for name in places])}{note}:")
    elif any(one.is_open(reply.now) for one in chosen):
        reply.lines.append(f"{called} {is_are} on the menu but not available right now{note}:")
    else:
        reply.lines.append(f"The canteens are closed now. {called} {is_are} on their menus{note}:")
    reply.lines += ["", "| Item | Canteen | Now | Price | Counter |", "|---|---|---|---|---|"]
    for item in rows[:MOST_ROWS]:
        one = by_name[item.canteen]
        state = "Available" if item in ready else "Closed" if not one.is_open(reply.now) else "Sold out"
        said = f"{item.name}, {item.counter}, {_money(item.price)}, {state}"
        cells = [item.name, f"{one.name} {reply.mark(one, said)}", state, _money(item.price), item.counter]
        reply.lines.append(f"| {' | '.join(cells)} |")
    if len(rows) > MOST_ROWS:
        reply.lines += ["", f"{len(rows) - MOST_ROWS} more match. Name a canteen or a price to narrow it down."]
    return reply.done(None if several else called.strip("*"))


_VERSUS = re.compile(r"\s*,\s*(?:and |or )?|\s+(?:and|or|vs\.?|versus|than|with|to)\s+")
_COMPARED = re.compile(
    r"\b(?:compar\w+|cheap(?:er|est)|costl(?:y|ier|iest)|expensive|differen\w+|vs|versus|costs? (?:less|more)"
    r"|same price)\b"
)


def _dishes_compared(reply: _Reply, chosen: list[Canteen], text: str, items: list[Item]) -> Found | None:
    """ "Which is cheaper, tea or coffee": the lowest price of each, and where it is."""
    by_name = {one.name.upper(): one for one in chosen}
    found: list[tuple[str, Item, float]] = []
    gone: list[str] = []
    for piece in _VERSUS.split(text.strip(" ?.!")):
        wanted = [word for word in words_of(piece) if word not in _FILLER and not re.fullmatch(_ABOUT_PLACE, word)]
        if not wanted:
            continue
        fitting = [item for item in items if _called(item, wanted)] or [item for item in items if _fits(item, wanted)]
        if not fitting:
            return None
        ready = [item for item in fitting if item.available and by_name[item.canteen].is_open(reply.now)]
        lowest = min(ready or fitting, key=lambda item: (item.price, len(item.name)))
        cheapest = min(fitting, key=lambda item: (item.price, len(item.name)))
        if cheapest.price < lowest.price:
            gone.append(f"{cheapest.name} at {_money(cheapest.price)}")
        found.append((" ".join(wanted).capitalize(), lowest, max(item.price for item in fitting)))
    if not 2 <= len({name for name, _, _ in found}) <= 5:
        return None
    order = sorted(found, key=lambda one: one[1].price)
    if order[0][1].price == order[-1][1].price:
        opening = f"{listed([name for name, _, _ in found])} start at the same price, **{_money(order[0][1].price)}**:"
    else:
        others = listed([f"{_money(item.price)} for {name.lower()}" for name, item, _ in order[1:]])
        word = "cheaper" if len(order) == 2 else "the cheapest"
        opening = f"**{order[0][0]}** is {word}: from **{_money(order[0][1].price)}** against {others}."
    reply.lines += [
        opening,
        "",
        "| Dish | Lowest price | As | Canteen | Now | Highest price |",
        "|---|---|---|---|---|---|",
    ]
    for name, item, highest in found:
        one = by_name[item.canteen]
        state = "Closed" if not one.is_open(reply.now) else "Available" if item.available else "Sold out"
        said = f"{item.name}, {item.counter}, {_money(item.price)}, {state}"
        cells = [name, _money(item.price), item.name, f"{one.name} {reply.mark(one, said)}", state, _money(highest)]
        reply.lines.append(f"| {' | '.join(cells)} |")
    if gone:
        reply.lines += ["", f"Cheaper, but sold out or closed right now: {listed(gone)}."]
    ready_made = reply.done(found[0][0])
    ready_made.compared = True
    return ready_made


def asks_menu(message: str) -> bool:
    """ "What is in samudra" asks for food, and not for the building."""
    asked = _IN_CANTEEN.match(message.lower().strip())
    named = [*_NAMES.values(), r"^(?:campus |college |main )?canteens?$"]
    return asked is not None and any(re.search(pattern, asked["place"]) for pattern in named)


async def _canteens(message: str, previous: dict[str, Any] | None, now: datetime) -> Found | None:
    text = " ".join(message.lower().replace("\u2019", "'").split())
    if len(text.split()) > 16:
        return None
    named = [name for name, pattern in _NAMES.items() if re.search(pattern, text)]
    about_canteen, seeks = _CANTEEN.search(text) is not None, _SEEKS.search(text) is not None
    hungry = _HUNGRY.search(text) is not None or asks_menu(text)
    # A dish and nothing else.
    said = words_of(text)
    versus = _COMPARED.search(text) is not None and len(_DISHES & set(said)) > 1
    only = {word for word in said if word not in _FILLER}  # "Tea in the evening".
    seeks = seeks or versus or bool(_DISHES & set(said) and (len(said) <= 3 or only <= _DISHES))
    if _CHEAP.search(text) and _CHEAP_FOOD.search(text) and not _NOT_FOOD.search(text):
        about_canteen = True
    seeks = seeks or bool(_DISHES & set(said) and _ORDERED.search(text) and len(said) <= 6)
    perhaps = not seeks and len(text.split()) <= 7 and _IS_THERE.search(text) is not None
    seeks = seeks or perhaps
    if not (about_canteen or hungry or (seeks and not _NOT_FOOD.search(text))):
        return None
    most = _MOST.search(text)
    plain = _MOST.sub(" ", text)
    if _PLACE_TO_EAT.fullmatch(text.strip(" ?.!")):
        about_canteen, plain = True, "canteen timings"
    main = re.search(r"\bmain canteen\b", plain)
    if main:
        plain = plain.replace("main canteen", "canteen")
    if about_canteen and _ABOUT_PLACE.search(plain):
        plain = _OTHER_DAY.sub(" ", _AT.sub(" ", plain))
    wanted = [word for word in words_of(plain) if word not in _FILLER and not re.fullmatch(_ABOUT_PLACE, word)]
    # "What about Samudra?" after a dish.
    if (
        named
        and not wanted
        and previous
        and previous.get("tool") == "canteen"
        and re.match(r"(?:what|how) about|and\b|in\b|at\b", text)
    ):
        wanted = [word for word in words_of(str(previous.get("food", ""))) if word not in _FILLER]
    found = await menus(now)
    if found is None:
        if about_canteen and not wanted:
            return Found(missing="The canteen site isn't answering right now. Try again in a few minutes", final=True)
        return None
    chosen = [one for one in found.canteens if not named or one.name.upper() in named]
    if main and not wanted:
        # The ordering site calls its canteens by other names and doesn't say which one is the main canteen.
        text = "canteen timings"
    items = [item for one in chosen for item in one.items]
    reply = _Reply(found, now)
    if main and not wanted:
        which = "The ordering site calls none of its canteens the main one. Prasada is the ASB canteen and Samudra the"
        reply.lines += [f"{which} IT canteen, so it should be Sopanam.", ""]
    note = ""
    if most:
        items = [item for item in items if item.price <= int(most[1])]
        note += f" for ₹{most[1]} or less"
    if _NON_VEG.search(text):
        items = [item for item in items if not item.veg]
        note += ", marked non-vegetarian"
    elif _VEG.search(text):
        items = [item for item in items if item.veg]
        note += ", marked vegetarian"
    if _CHEAP.search(text):
        note += ", cheapest first"
    if perhaps and not (about_canteen or wanted):
        return None
    if len(wanted) > 1 and _COMPARED.search(text) and (compared := _dishes_compared(reply, chosen, plain, items)):
        return compared
    if wanted:
        fitting = [item for item in items if _fits(item, wanted)]
        if not fitting and (about_canteen or max(map(len, wanted)) > 5):
            corrected = _corrected(wanted, items)
            if fitting := [item for item in items if _fits(item, corrected)]:
                wanted = corrected
        if fitting:
            called = " ".join(wanted).capitalize()
            called = "Snacks" if called == "Snack" else called
            return _list_items(reply, chosen, fitting, called, note, wanted)
        # "Masala dosa" when only dosa is sold.
        near = [item for item in items if item.category.lower() in _MEAL_KINDS and _fits(item, wanted[-1:])]
        known = about_canteen or wanted[-1] in _DISHES
        if near and known and len(wanted) > 1 and not _NOT_FOOD.search(text):
            closest = _list_items(reply, chosen, near, wanted[-1].capitalize(), note)
            closest.direct = f"No canteen lists {' '.join(wanted)}. The closest I found:\n\n{closest.direct}"
            return closest
        if about_canteen and _ORDERED.search(text) and not _NOT_FOOD.search(text):
            where = chosen[0].name if len(chosen) == 1 else "None of the campus canteens"
            verb = "doesn't list" if len(chosen) == 1 else "lists"
            return Found(missing=f"{where} {verb} {' '.join(wanted)}{note} right now", final=True)
        return None
    if note:
        meals = [item for item in items if item.available and _is_a_meal(item)]
        return _list_items(reply, chosen, meals or items, ALL_FOOD, note) if items else None
    if _PLACE_TO_EAT.fullmatch(text.strip(" ?.!")):
        return _places(reply, chosen, f"{text} open")
    if _ABOUT_PLACE.search(text) and not re.search(r"\b(?:menus?|items?|foods?)\b", text):
        return _places(reply, chosen, text)
    if len(chosen) == 1 and (_MENU.search(text) or named):
        return _whole_menu(reply, chosen[0])
    if hungry or _MENU.search(text) or re.fullmatch(r"(?:the |campus )?canteens?[ ?.!]*", text):
        serving = [one for one in chosen if one.is_open(now)]
        meals = [item for one in serving for item in one.items if item.available and _is_a_meal(item)]
        ready = _list_items(reply, serving, meals, ALL_FOOD, note) if meals else _places(reply, chosen)
        ready.choices = [f"What is available in {one.name}?" for one in chosen]
        return ready
    return None


def _named_day(text: str, today: date) -> tuple[date | None, str | None]:
    if re.search(r"\btomorrow\b", text):
        return today + timedelta(days=1), "tomorrow"
    if re.search(r"\byesterday\b", text):
        return today - timedelta(days=1), "yesterday"
    for number, name in enumerate(DAYS):
        if re.search(rf"\b{name[:3].lower()}(?:{name[3:].lower()})?s?\b", text):
            return today + timedelta(days=(number - today.weekday()) % 7), None
    return (today, "today") if re.search(r"\btoday\w*|\btonight\b", text) else (None, None)


@lru_cache
def _hostel_words() -> set[str]:
    """All hostels have the same menu, so the name of one is no dish."""
    names = [name for place in place_service.campus().places.values() if place.kind == "hostel" for name in place.aka]
    others = {"boys", "boy", "girls", "girl", "ladies", "mens", "gents"}
    return set(words_of(" ".join(names).lower())) - _MESS_FILLER | others


_ON_WHICH_DAY = re.compile(
    r"\b(?:which|what) days? (?:is|do|does|are|will)\b|\bany day\b"
    r"|\bwhen (?:do|does|will) (?:we|i|they|you|the mess) (?:get|have|serve|give|make)\b"
)


async def _mess(
    db: AsyncSession, user: CurrentUser, message: str, today: date, leaning: bool = False, last: bool = False
) -> Found | None:
    """ "last": the canteens have been asked before."""
    text = " ".join(message.lower().replace("\u2019", "").replace("'", "").split()).strip(" ?.!")
    meals = [meal for meal in MEALS if re.search(rf"\b{meal[:5].lower()}\w*\b", text)]
    if re.search(r"\btonight\b", text) and not meals:
        meals = ["Dinner"]
    mess = re.search(r"\bmess\b|\bhostel (?:food|menu)\b", text) is not None
    day, spoken = _named_day(text, today)
    asks_meal = meals and (day is not None or re.search(r"\bwhat(?:s| is)?\b.*\bfor\b|\bmenu\b", text))
    if _CANTEEN.search(text) or len(text.split()) > 14:
        return None
    opened = mess and _MESS_OPEN.search(text) is not None and (day not in (None, today) or "now" not in text.split())
    if re.search(r"\b(?:when|what time|till|until|upto|up to|timings?|hours|at \d+)\b", text):
        opened = False  # That wants the hours of the mess.
    at_a_time = plain_words.clock_in(text) is not None and not re.search(r"\bwhat\b.*\bfor\b|\bmenu\b", text)
    text = plain_words.without_clock(text)
    if at_a_time:
        text, opened = f"{text} timings", False  # "Is dinner served at 9".
    timed = _MEAL_TIMES.search(text) is not None and not opened
    if (mess or meals) and timed and not _NO_MESS_MENU.search(_MEAL_TIMES.sub(" ", text)):
        left = [word for word in words_of(_MEAL_TIMES.sub(" ", text)) if word not in _MESS_FILLER | _hostel_words()]
        if not left:
            nothing = "The mess menu doesn't print when meals are served. The hostel office can tell you"
            return Found(missing=nothing, choices=["Hostel office phone number", "Mess menu today"], final=True)
    if opened:
        # No page says when the mess is closed, though its menu has every day of the week.
        text = f"mess menu {_DATED.sub(' ', _MESS_OPEN.sub(' ', text)) if day else ''}"
        text = " ".join(word for word in text.split() if word in _MESS_FILLER)
    ahead = day is not None and day != today and _A_DISH_THEN.search(text) is not None
    ahead = ahead or _ON_WHICH_DAY.search(text) is not None  # The canteens sell the same every day.
    if not (mess or asks_meal or meals or ahead) or _NO_MESS_MENU.search(text):
        return None
    rows = await db.execute(
        select(CampusChunk.content, CampusChunk.page_number, Document)
        .join(Document, Document.id == CampusChunk.document_id)
        .where(reader_scope(user), Document.metadata_json["category"].astext == CATEGORY)
        .order_by(Document.ingested_at.desc(), CampusChunk.page_number)
    )
    menu: dict[str, tuple[dict[str, str], int]] = {}
    document: Document | None = None
    for content, page, source in rows:
        if document is not None and source.id != document.id:
            continue  # Only the newest menu counts.
        document = source
        for line in content.splitlines():
            name = next((name for name in DAYS if re.match(rf"{name}s? \| ", line, re.IGNORECASE)), None)
            if name:
                cells = [cell.partition(": ") for cell in line.split(" | ")[1:]]
                menu[name] = ({head.strip(): _dishes(dishes) for head, _, dishes in cells}, page)
    if document is None or not menu:
        return None
    hostels = _hostel_words()
    if alike := re.search(r"\b(?:same|different|differs?|common)\b", text):
        text = re.sub(r"\b(?:same|different|differs?|common|all|every|each|other)\b", " ", text)
    here = bool(alike or hostels & set(words_of(text)))
    wanted = [word for word in words_of(text) if word not in _MESS_FILLER | hostels]
    if not wanted and not (mess or asks_meal or meals):
        return None  # "What do I have tomorrow" names no dish.
    if wanted == ["pongal"] and not (mess or meals):
        return None  # The festival, which the calendar has.
    title = document.title or document.filename
    year = currency.year_of(title, document.source_url)
    note = f"This is the {year} mess menu, so check with the mess if it has changed." if year else ""

    def reply(lines: list[str], names: Iterable[str]) -> Found:
        held = [f"{name}: {meal}: {menu[name][0][meal]}" for name in names if name in menu for meal in menu[name][0]]
        page = next(iter(menu.values()))[1]
        evidence = evidence_from(document, page, "Mess menu", "\n".join(held))
        below = " ".join([*(["The menu is the same in all hostels."] if here else []), *([note] if note else [])])
        when = " ".join(
            [
                *(["for", listed([meal.lower() for meal in meals])] if meals else []),
                *([spoken or f"on {DAYS[day.weekday()]}"] if day else []),
            ]
        )
        noted = {"tool": "mess", "when": when}
        return Found([evidence], direct="\n".join([*lines, *(["", below] if below else [])]), settled=True, noted=noted)

    if mess and _IS_VEG.search(text) and not set(wanted) - _VEG_WORDS:
        eggs = [
            (name, meal, dish.strip())
            for name in DAYS
            for meal, dishes in menu.get(name, ({}, 0))[0].items()
            for dish in dishes.split(",")
            if re.search(r"\begg", dish, re.IGNORECASE)
        ]
        every = " ".join(dishes for name in menu for dishes in menu[name][0].values())
        meat = re.search(r"\b(?:chicken|mutton|beef|fish|prawn\w*|meat)\b", _NO_MEAT.sub(" ", every), re.IGNORECASE)
        if not meat:
            said = "The mess menu lists no meat or fish. [1]"
            if eggs:
                said += f" Eggs are on it: {listed([f'{name} {meal.lower()} ({dish})' for name, meal, dish in eggs])}."
            if _NO_MEAT.search(every):
                said += " Soya masala \u201cchicken flavour\u201d is a soya dish."
            return reply([said], DAYS)
    if wanted:
        served = [
            (name, meal, dishes)
            for name in ([DAYS[day.weekday()]] if day else DAYS)
            for meal, dishes in menu.get(name, ({}, 0))[0].items()
            if (not meals or meal in meals) and set(wanted) <= set(words_of(_NO_MEAT.sub(" ", dishes)))
        ]
        called = " ".join(wanted)
        if not served:
            if re.search(r"\b(?:open|close|timings?|time)", text) or not _WANTS_A_DISH.search(text):
                return None
            other = [
                f"{name} {meal.lower()}"
                for name in DAYS
                for meal, dishes in menu.get(name, ({}, 0))[0].items()
                if set(wanted) <= set(words_of(_NO_MEAT.sub(" ", dishes)))
            ]
            if not other and (leaning or not mess):
                return None  # Nothing that the mess ever has, so the canteens may be meant or no food at all.
            when = f" for {DAYS[day.weekday()]}" if day else ""
            meal_said = f"{' ' if day else ' for '}{listed([meal.lower() for meal in meals])}" if meals else ""
            lines = [f"The mess menu lists no {called}{when}{meal_said}. [1]"]
            if other:
                lines[0] += f" It has {called} on: {listed(other)}. [1]"
            that_day = menu.get(DAYS[day.weekday()], ({}, 0))[0] if day else {}
            shown = {meal: dishes for meal, dishes in that_day.items() if not meals or meal in meals}
            lines += (
                ["", *(f"- **{DAYS[day.weekday()]} {meal.lower()}:** {dishes} [1]" for meal, dishes in shown.items())]
                if day and shown
                else []
            )
            return reply(lines, DAYS)
        if not (mess or asks_meal or day or last or ahead):
            return None  # "Is there dosa for dinner" can be a question about the canteens.
        lines = [f"The mess menu has **{called}** on:", ""]
        lines += [f"- **{name} {meal.lower()}:** {dishes} [1]" for name, meal, dishes in served]
        return reply(lines, dict.fromkeys(name for name, _, _ in served))
    if re.search(r"\b(?:week\w*|full|whole|all)\b", text):
        lines = ["The mess menu for the week [1]:", "", "| Day | Breakfast | Lunch | Dinner |", "|---|---|---|---|"]
        for name in DAYS:
            if name in menu:
                columns = [name, *(menu[name][0].get(meal, "") for meal in ("Breakfast", "Lunch", "Dinner"))]
                lines.append(f"| {' | '.join(columns)} |")
        return reply(lines, DAYS)
    seven = "The mess menu has meals for all seven days of the week. [1] It doesn't say whether the mess closes on"
    seven = f"{seven} holidays or in a vacation, so ask the hostel office before one."
    if opened and day is None:
        return reply([seven], DAYS)
    if day is None:
        day, spoken = today, "today"
    name = DAYS[day.weekday()]
    if name not in menu:
        return Found(missing=f"The mess menu has no entry for {name}", final=True)
    called = f"{spoken} ({name})" if spoken else name
    served_meals = {meal: dishes for meal, dishes in menu[name][0].items() if not meals or meal in meals}
    if not served_meals:
        asked = listed([meal.lower() for meal in meals])
        return Found(missing=f"The mess menu doesn't list {asked} for {name}", final=True)
    lines = [f"The mess menu for **{called}** [1]:", ""]
    lines = [seven, "", *lines] if opened else lines
    lines += [f"- **{meal}:** {dishes}" for meal, dishes in served_meals.items()]
    return reply(lines, [name])


# "Is mess open on friday" and "will the mess be closed for pongal".
_MESS_OPEN = re.compile(
    r"\b(?:is|are|will|does)\b(?=.*\bmess\b)(?=.*\b(?:open|closed?|work(?:ing|s)?|run(?:ning|s)?|function\w*)\b)"
    r"|(?<=\bmess )(?:open|closed?|working|running)\b"
)
_DATED = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\b|\b20\d\d\b")
# "Soya masala (chicken flavour)" has no chicken in it.
_NO_MEAT = re.compile(r"\(?\s*chicken flavour\s*\)?", re.IGNORECASE)
_IS_VEG = re.compile(r"\b(?:pure |only )?(?:non[- ]?)?veg(?:etarian)?\b")
_VEG_WORDS = {"veg", "vegetarian", "nonveg", "non", "pure", "only", "or", "completely"}
_MEAL_TIMES = re.compile(
    r"\b(?:timings?|time|hours|when (?:is|does|do|will)|till when|until when|what time|till what time"
    r"|opens?|opening|closes?|closing|closed)\b"
)
# "Can I change mess" names no dish.
_WANTS_A_DISH = re.compile(
    r"\bmenu\b|\b(?:is|are|will)\b.*\bthere\b|\b(?:have|has|serve[sd]?|get|give|gives|got|when|which day)\b"
    r"|^(?:what about |and )?[a-z]+(?: [a-z]+)? (?:for|on|in|at|today|tomorrow)\b"
)
# "Is there egg tomorrow": the canteens show only what they have now.
_A_DISH_THEN = re.compile(
    r"\b(?:is|are|will)\b.*\bthere\b|\b(?:do|will|can|shall) (?:we|i|they|you) (?:have|get|serve)\b"
    r"|^(?:what about |and )?[a-z]+(?: [a-z]+)? (?:on |this |next )?(?:tomorrow|(?:sun|mon|tues|wednes|thurs|fri"
    r"|satur)day)$"
)


def _dishes(cell: str) -> str:
    """ "Dosa + Alu Masala + Bread+butter" as a list with commas, in the words of the menu."""
    text = re.sub(r"\s*\+\s*", ", ", cell)
    text = re.sub(r"\s+([,.)])", r"\1", re.sub(r"\(\s+", "(", text))
    return re.sub(r"(?:,\s*)+", ", ", re.sub(r"\s+", " ", text)).strip(" ,./")


def asks_food(message: str) -> bool:
    """ "Is there egg" and "egg", with no day, meal or place."""
    text = " ".join(re.sub(r"[?!,]|\.(?!\d\d)", " ", message.lower()).split())
    left = re.sub(
        r"^(?:and |what about |how about )?(?:is|are|will)(?: there)?(?: be)? (?:any |some )?(?:there )?", "", text
    )
    return 0 < len(left.split()) <= 3 and not set(words_of(left)) & _FILLER


async def asked_about(
    db: AsyncSession, user: CurrentUser, message: str, previous: dict[str, Any] | None, now: datetime
) -> Found | None:
    """The answer to a question about food on campus, or None when it is about something else."""
    if previous and previous.get("tool") == "mess" and not _CANTEEN.search(message.lower()) and asks_food(message):
        # "Is there egg" after the breakfast of tomorrow.
        same = " ".join(filter(None, [message.rstrip(" ?.!"), str(previous.get("when") or ""), "in mess"]))
        if found := await _mess(db, user, same, now.date(), leaning=True):
            return found
    found = await _mess(db, user, message, now.date()) or await _canteens(message, previous, now)
    return found or await _mess(db, user, message, now.date(), last=True)
