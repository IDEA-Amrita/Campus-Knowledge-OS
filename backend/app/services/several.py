"""Answers every question of a message that asks several.

The records are asked for each part as if the parts had been sent one after the other. An answer to the whole message is
kept only when it leaves out nothing that the answers to its parts say.
"""

import copy
import re
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any, Protocol

from app.models import ChatMessage
from app.schemas.chat import Answer
from app.services import local_words, plain_words, question_parts
from app.services.lookup_service import shifted
from app.services.place_service import called
from app.services.quick_plan import NAMES
from app.services.search_service import Evidence

READINGS = 6  # Of one part. Each costs a few queries.
CHOICES = 4


class Known(Protocol):
    """How far the records alone got with a question."""

    ready: tuple[Answer, list[Evidence]] | None
    locate: bool
    compared: bool

    @property
    def answered(self) -> bool: ...


Ask = Callable[[str, Sequence[ChatMessage]], Awaitable[Any]]


@dataclass
class Part:
    title: str
    question: str
    known: Any
    history: list[ChatMessage]


async def read(
    ask: Ask,
    message: str,
    history: list[ChatMessage],
    names: Iterable[tuple[str, str]] = (),
    short: Iterable[str] = (),
) -> list[Part]:
    """The parts of a message with what the records say to each. A message with one question is one part.

    The names are the words around the "and" in the titles of courses, which join nothing. The short ones stand for
    the reader's own courses.
    """
    words = _Words(frozenset(names), frozenset(short))
    message = question_parts.with_where(message)
    # "Os quiz eppozha daa lab evide" has two questions, which are easier to tell apart in English.
    local = local_words.clauses(message)
    said = [question_parts.Piece(one) for one in local] if len(local) > 1 else None
    pieces = [_untied(one) for one in said or question_parts.split(question_parts.kept(message, words.names))]
    plain = plain_words.plain(pieces[0].text)
    leans = question_parts.leaning(plain, words.short) if history else None
    if history and not leans and len(pieces) == 1:
        leans = question_parts.in_the_hostel(plain, _talk(history)) or question_parts.of_a_day(plain, _talk(history))
    if len(pieces) == 1 and not pieces[0].preface:
        if leans and (parts := await _leaning(ask, leans, message, history, words)):
            return parts
        parts = await _things(ask, message, history, words)
        if question_parts.of_a_person(message) and len(message.split()) <= 9 and len(parts) == 1:
            # "When is she free" is not about the reader. Who is meant, only a model or the reader can tell.
            parts[0].known = _unread(parts[0].known)
        elif history and not leans and not any(part.known.answered or part.known.locate for part in parts):
            # "Can i take a calculator" after the rules of the exam hall.
            if len(message.split()) <= 9 and (found := await _leaning(ask, plain, message, history, words)):
                return found
        return parts
    whole = await ask(message, history)
    alone = [Part(message, message, whole, history)]
    if whole.compared:
        return alone
    found = await _in_turn(ask, pieces, history, words, _talk(history) if leans else question_parts.Meant())
    if not any(part.known.answered for part in found):
        # "Nothing is posted this week" and "nothing is posted next week" are answers to both questions as well.
        told = not whole.answered and all(part.known.ready and not part.known.locate for part in found)
        return _without_repeats(found)[: question_parts.MOST] if told else alone
    return alone if _covered(whole, found) else _without_repeats(found)[: question_parts.MOST]


@dataclass(frozen=True)
class _Words:
    names: frozenset[tuple[str, str]]
    short: frozenset[str]


def _untied(piece: question_parts.Piece) -> question_parts.Piece:
    return question_parts.Piece(question_parts.loose(piece.text), question_parts.loose(piece.preface))


async def _leaning(ask: Ask, leans: str, message: str, history: list[ChatMessage], words: _Words) -> list[Part] | None:
    """A message such as "and on friday" in the first reading that the records answer."""
    meant = _talk(history)
    said, same = _text_before(history), None
    if meant.question and _is_said(leans, said):
        parts = await _things(ask, meant.question, history, words)
        if all(part.known.answered for part in parts):
            parts[0].title = message
            return parts
    for reading in question_parts.carried(leans, meant, words.short)[:READINGS] if meant.question else ():
        if reading.strip(" ?.!") in (leans, f"what about {leans}"):
            continue  # Without what was named before, it would be about something else.
        parts = await _things(ask, reading, history, words)
        if all(part.known.answered or part.known.locate for part in parts):
            if len(parts) == 1:
                parts[0].title = message
                if _text(parts[0].known) == said and _asks_more(leans, said) and not _is_said(leans, said):
                    same = same or parts
                    continue
            return parts
    return same


def _unread(known: Any) -> Any:
    """What is known about a message that no reader understood."""
    other = copy.copy(known)
    other.ready, other.quick, other.unknown, other.locate = None, None, None, False
    return other


async def _in_turn(
    ask: Ask,
    pieces: Sequence[question_parts.Piece],
    history: list[ChatMessage],
    words: _Words,
    meant: question_parts.Meant | None = None,
) -> list[Part]:
    """Asks one question after the other. Each may lean on the one before it."""
    found: list[Part] = []
    before = list(history)
    meant = meant or question_parts.Meant()
    for number, piece in enumerate(pieces, 1):
        if found and not piece.preface and _is_said(piece.text, _text(found[-1].known)):
            continue
        told_of = None
        if piece.preface:
            told_of = _told(piece.preface)
            meant = told_of.after(meant)
            own = await ask(piece.preface, before)
            if own.answered and any(one.get("tool") == "guide" for one in _lookups(own)):
                # "I lost my id card. Who is my class advisor" needs help with the card as well.
                found.append(Part(piece.preface, piece.preface, own, before))
            # "We have a gap at 2 on friday, which rooms are free" can only be read together.
            told = Part(piece.text, piece.whole, await ask(piece.whole, before), before)
            parts = [told]
            if not told.known.answered:
                parts = await _piece(ask, piece.text, before, meant, words)
                parts = parts if any(part.known.answered for part in parts) else [told]
        else:
            day = question_parts.shared_day(piece.text, pieces[-1].text) if number < len(pieces) else ""
            dated = f"{piece.text.rstrip(' ?.!')} {day}"
            parts = await _piece(ask, dated, before, meant, words) if day else []
            if not parts or not all(part.known.answered for part in parts):
                parts = await _piece(ask, piece.text, before, meant, words)
        # After "I have the os quiz tomorrow, what are the topics" the talk is still about the quiz.
        last = _meant(parts[-1], piece.text if told_of else None)
        meant = told_of.after(last).after(meant) if told_of else last.after(meant)
        found += parts
        before = [*before, *_turn(parts[-1])]
    return found


# What a second question can ask for, and how it looks in an answer that gives it already.
_SAID = (
    (r"(?:e-?)?mails?(?: ids?)?", r"[\w.]+@[\w.]+"),
    (r"phone|contact|intercom|extension|number", r"intercom"),
)
# "When are they" and "which room" after classes that are listed with their times and rooms.
_WHEN_IS_IT = re.compile(
    r"^(?:when|(?:at )?what time|(?:on )?(?:which|what) days?)(?: (?:is|are|does|do|will))?"
    r"(?: (?:it|they|that|those|these|the class(?:es)?|the labs?))?(?: (?:be|held|start|happen|conducted|on))*[ ?.!]*$"
)
_WHERE_IS_IT = re.compile(
    r"^(?:where|(?:in |at )?(?:which|what) (?:class ?)?(?:room|venue|hall|place|block))(?: (?:is|are|will))?"
    r"(?: (?:it|they|that|those|these|the class(?:es)?|the labs?))?(?: (?:be|held|happen|conducted|in|at))*[ ?.!]*$"
)
_WHO_IS_IT = re.compile(
    r"^(?:and )?who(?:'s| is| will be)? (?:teaches|takes|handles|teaching|taking|handling|there|in charge)"
    r"(?: (?:it|that|this|them|these|there|the class|the lab))?[ ?.!]*$"
)
_WITH_TEACHER = re.compile(r"\d\d:\d\d to \d\d:\d\d[^\n]*, with (?:Dr|Mr|Ms|Mrs|Prof)\b")
_WHICH_IS_IT = re.compile(
    r"^(?:which|what) (?:class|lab|subject|course|period)(?: (?:is|are|will))?(?: (?:it|they|that|those))?(?: be)?"
    r"[ ?.!]*$"
)
_HOW_MUCH_IS_IT = re.compile(
    r"^(?:how much(?: (?:is|are|does|do|for))?(?: (?:it|that|they|this|one))?(?: costs?)?"
    r"|(?:what(?: is|'s) )?(?:the )?(?:price|cost|rate)(?: of (?:it|that))?)[ ?.!]*$"
)
# "How is os evaluated and how much is the internal": the table has a row for it.
_OF_THE_MARKS = re.compile(
    r"^(?:(?:how much|how many marks|what)(?: marks?)?(?: is| are)?|marks?)(?: (?:the|for|of|in))*"
    r" (?:internals?|externals?|mid[ -]?(?:sem|term)s?|end[ -]?sems?|labs?|theory|continuous assessment|ca)"
    r"(?: (?:marks?|exams?|part|worth|weightage))*[ ?.!]*$"
)
_WITH_LESS = re.compile(
    r"^what (?:happens?|will happen|if|do i do|is the (?:penalty|consequence))\b.*"
    r"\b(?:less|below|lower|under|short\w*|lack|not|don'?t)\b"
)
_WHICH_TIMETABLE = re.compile(r"^(?:which|what)(?: day'?s?)? (?:time ?table|schedule)(?: is it| then)?[ ?.!]*$")
_WHAT_TIME = re.compile(r"^(?:at |and )?(?:what time|(?:what|which) timings?|timings?)[ ?.!]*$")
_CLOCK = re.compile(r"\b\d{1,2}(?::\d\d)? ?[AP]M\b|\b\d\d:\d\d\b")
# "No bus goes there": so there is no time and no price of it either.
# "Is she busy" after "is my os teacher free at 10".
_IS_FREE_THEN = re.compile(
    r"^(?:and |so |then |ok )*(?:is|are) (?:he|she|they|sir|madam|ma'?am) (?:really |also )?"
    r"(?:free|busy|available|occupied|engaged|teaching)(?: then| (?:at |on )?that (?:time|day|hour|slot))?[ ?.!]*$"
)
_SAYS_FREE = re.compile(r"\*\* has (?:no|a) class (?:on|at|in)\b")
_NOTHING_THERE = re.compile(r"(?:No|None|Nothing|There (?:is|are) no)\b")
_ROOM_UNKNOWN = re.compile(r"\b(?:doesn't state|don't name|doesn't name) the room\b")
_CLASS_LINE = re.compile(r"\b\d\d:\d\d to \d\d:\d\d\b")
_NO_ROOM = re.compile(r"\d\d:\d\d to \d\d:\d\d: [^,\n]+(?:\n|$)|\| *\|$", re.MULTILINE)


_ONLY_CONTACT = re.compile(
    r"^(?:and |the |what is (?:the )?)*(?:(?:phone|contact|mobile|intercom) ?)?(?:numbers?|no|phone|contact|extension"
    r"|e-?mails?(?: ids?)?|mails?(?: ids?)?)[ ?.!]*$"
)


def _is_said(piece: str, before: str) -> bool:
    """ "Who is my class advisor and what is their email" gets one answer that names both."""
    asked = " ".join(piece.lower().split())
    if _WHO_IS_IT.match(asked) and _WITH_TEACHER.search(before):
        return True
    if _IS_FREE_THEN.match(asked) and _SAYS_FREE.search(before):
        return True
    if _HOW_MUCH_IS_IT.match(asked) and "\u20b9" in before:
        return True
    if _WHAT_TIME.match(asked) and _CLOCK.search(before):
        return True
    if (_WHERE_IS_IT.match(asked) and "rooms without a class" in before) or (
        _WHICH_TIMETABLE.match(asked) and re.search(r"\bfollows\b[^.]*\btimetable\b", before)
    ):
        return True
    if (_OF_THE_MARKS.match(asked) and "Marks out of 100" in before) or (
        _WITH_LESS.match(asked) and re.search(r"\bWith less\b", before)
    ):
        return True
    bare = (_WHEN_IS_IT, _WHERE_IS_IT, _WHO_IS_IT, _WHICH_IS_IT, _HOW_MUCH_IS_IT, _WHAT_TIME)
    if _NOTHING_THERE.match(before) and any(pattern.match(asked) for pattern in bare):
        return True
    if _CLASS_LINE.search(before):
        listed = _WHEN_IS_IT.match(asked) or _WHICH_IS_IT.match(asked)
        return bool(listed or (_WHERE_IS_IT.match(asked) and not _NO_ROOM.search(before)))
    refers = question_parts.points_back(asked) or bool(
        re.search(r"\bthe (?:e-?mail|phone|contact|number)", asked) or _ONLY_CONTACT.match(asked)
    )
    return refers and any(re.search(rf"\b(?:{asks})\b", asked) and re.search(given, before) for asks, given in _SAID)


async def _piece(
    ask: Ask, piece: str, before: list[ChatMessage], meant: question_parts.Meant, words: _Words
) -> list[Part]:
    """One part, in the first reading that the records answer."""
    plain = plain_words.plain(piece)
    readings = question_parts.carried(plain, meant, words.short) if meant.question else [piece]
    said = _text_before(before)
    if _ROOM_UNKNOWN.search(said) and question_parts.needs_the_place(plain):
        lost = copy.copy(await ask(piece, before))
        reason = "I can't describe the way, because the room isn't known."
        lost.ready = Answer(answer=None, abstained=True, abstention_reason=reason, intent="place", lookups=[]), []
        return [Part(piece, piece, lost, before)]
    first: list[Part] | None = None
    same: list[Part] | None = None
    for reading in readings[:READINGS]:
        if same and reading == plain:
            break  # Without what was named before, it would be about everything.
        parts = await _things(ask, reading, before, words)
        if len(parts) == 1:
            parts[0].title = piece
        if all(part.known.answered for part in parts):
            if len(parts) > 1 or _text(parts[0].known) != said or _CLASS_LINE.search(said):
                return parts
            same = same or parts  # The answer that was given already, so the question was hardly understood.
        first = first or parts
    more = same is not None and _asks_more(plain, f"{said} {meant.question}")
    if same and not more:
        return same
    # A model gets the words as they were typed, and the conversation with the part before.
    own = await ask(piece, before)
    if more and _text(own) == said:
        # "When is mid sem and what are the subjects": saying the date again would hide that nothing was found.
        own = copy.copy(own)
        own.ready = None
    return [Part(piece, piece, own, before)] if first is None or len(first) == 1 or more else first


_ASKING = set(
    """what which when where who whom whose why how the and are was were does did can could will would should may has
    have had this that these those them they their there its his her him she you your our any all about tell show give
    list find get please also then one ones much many long far same other next last first right now today tomorrow for
    from with into exactly date time held come coming start starts end ends happen happening going else more kind
    name called said say mean okay know need want see""".split()
)


def _asks_more(piece: str, before: str) -> bool:
    """Whether a question has a word that the answer before it doesn't say anything about."""
    said = {word[:4] for word in re.findall(r"[a-z]{3,}", before.lower())}
    asked = [word for word in re.findall(r"[a-z]{3,}", piece.lower()) if word not in _ASKING]
    return any(word[:4] not in said for word in asked)


def _text_before(history: Sequence[ChatMessage]) -> str:
    return history[-1].content if history and history[-1].role == "assistant" else ""


async def _things(ask: Ask, question: str, history: list[ChatMessage], words: _Words, deep: bool = True) -> list[Part]:
    """A question, or one question for each of the things that it names."""
    whole = await ask(question, history)
    alone = [Part(question, question, whole, history)]
    if whole.compared:
        return alone
    text = question_parts.kept(plain_words.plain(question), words.names)
    for listed in map(_loose, question_parts.typed(text, words.short)):
        parts: list[Part] = []
        for one, label in zip(listed.questions, listed.labels, strict=True):
            inner = await _things(ask, one, history, words, deep=False) if deep else []
            if len(inner) > 1:
                parts += [Part(f"{label}, {part.title}", part.question, part.known, history) for part in inner]
            else:
                parts.append(Part(label, one, inner[0].known if inner else await ask(one, history), history))
        if any(part.known.answered for part in parts):
            return alone if _covered(whole, parts) else _without_repeats(parts)[: question_parts.MOST]
    pieces, complete = question_parts.phrases(text) if deep else ([], False)
    if complete and (parts := await _phrases(ask, pieces, history, words)):
        return alone if _covered(whole, parts) else _without_repeats(parts)
    untyped = [*question_parts.named_last(text), *question_parts.untyped(text), *question_parts.each_of(text)]
    for listed in map(_loose, untyped):
        parts = []
        for one, label in zip(listed.questions, listed.labels, strict=True):
            known = await ask(one, history)
            if known.ready is None or known.locate:
                break
            parts.append(Part(label, one, known, history))
        # One of them may have nothing printed, which is an answer as well.
        if len(parts) == len(listed.questions) and any(part.known.answered for part in parts):
            if all(part.known.answered for part in parts) or not whole.ready or whole.answered:
                return alone if _covered(whole, parts) else _without_repeats(parts)
    if pieces and not complete and (parts := await _phrases(ask, pieces, history, words)):
        return alone if _covered(whole, parts) else _without_repeats(parts)
    return alone


async def _phrases(ask: Ask, pieces: Sequence[str], history: list[ChatMessage], words: _Words) -> list[Part]:
    """The parts of "syllabus of os and its credits", when the records can say something to each."""
    parts = await _in_turn(ask, [question_parts.Piece(question_parts.loose(one)) for one in pieces], history, words)
    ready = all(part.known.ready and not part.known.locate for part in parts)
    return parts if len(parts) > 1 and ready and any(part.known.answered for part in parts) else []


def _loose(listed: question_parts.Listed) -> question_parts.Listed:
    return question_parts.Listed(
        tuple(map(question_parts.loose, listed.questions)), tuple(map(question_parts.loose, listed.labels))
    )


def _covered(whole: Known, parts: Sequence[Part]) -> bool:
    """The answer to the whole message says all that the answers to its parts say."""
    return (
        whole.answered
        and all(part.known.answered for part in parts)
        and question_parts.covers(_text(whole), [_text(part.known) for part in parts])
    )


def _text(known: Known) -> str:
    if known.ready is None:
        return ""
    return known.ready[0].answer or known.ready[0].abstention_reason or ""


def _without_repeats(parts: list[Part]) -> list[Part]:
    """Two questions with one answer, such as "last date for hackforge and when is it", get it once."""
    kept: list[Part] = []
    for part in parts:
        text = _text(part.known)
        if text and any(_same(_text(one.known), text) for one in kept):
            continue
        # "Where is it" adds a line to the answer that names the class.
        kept = [one for one in kept if not text or not _text(one.known) or not _within(_text(one.known), text)]
        kept.append(part)
    return kept


def _within(text: str, other: str) -> bool:
    """An answer that another one repeats word for word. The numbers of the sources differ."""
    bare, around = (" ".join(re.sub(r"\s*\[\d+\]", "", one).split()) for one in (text, other))
    return bare in around


def _same(before: str, text: str) -> bool:
    """CGPA and SGPA are explained together, in another order for each of them."""
    alike = question_parts.covers(before, [text]) and question_parts.covers(text, [before])
    return _within(text, before) or (len(question_parts.facts(text)) > 2 and alike)


_PEOPLE = re.compile(r"\*\*((?:Dr|Prof|Mr|Mrs|Ms)\.? ?[^*]+)\*\*")


_MOMENT = re.compile(r"\b(?:right )?now\b")


def _meant(part: Part, asked: str | None = None) -> question_parts.Meant:
    """What "it", "him" and "there" can stand for after this part, and the day that was named."""
    return _named_in(asked or part.question, _text(part.known), _lookups(part.known))


def _talk(history: Sequence[ChatMessage]) -> question_parts.Meant:
    """The same for a conversation. What was named last comes first, and a day holds for one question."""
    meant = question_parts.Meant()
    for question, answer in list(pairwise(history))[-6:]:
        if question.role == "user" and answer.role == "assistant":
            known = answer.evidence or {}
            asked = known.get("asked") or question.content
            meant = _named_in(asked, answer.content, known.get("lookups") or []).after(replace(meant, day=None))
    return meant


def _named_in(asked: str, text: str, lookups: Sequence[dict[str, Any]]) -> question_parts.Meant:
    question = plain_words.plain(asked)
    people = tuple(re.sub(r"\s*\(.*", "", one).lower() for one in _PEOPLE.findall(text)[:1])
    course = next((str(one["course"]) for one in lookups if one.get("course")), None)
    blocks = _blocks_in(text)
    place = blocks.pop() if len(blocks) == 1 else None
    things = tuple(question_parts.thing(question))
    if place_named := next((called(str(one["place"])) for one in lookups if one.get("place")), None):
        things = tuple(dict.fromkeys([place_named, *things]))  # "How far from ab1" is about the place before.
    first = text.split("\n")[0].lower()
    if (rest := _A_BREAK.search(first)) and re.search(r"\b(?:holidays?|breaks?|vacations?|leaves?|it)\b", question):
        things = tuple(dict.fromkeys([rest[0], *things]))  # "When do we come back" after "when does it end".
    shown = _DATE.search(first)
    day, until = shown[0] if shown else None, None
    if next_class := _NEXT_CLASS.findall(text):
        # "And after that" means after this one class, on its day.
        when, until = next_class[-1][:2]
        day = next((one for one in ("today", "tomorrow") if one in when), when.strip().lower().removeprefix("on "))
    return question_parts.Meant(question, things, course, people, _day_in(question), place, day, until)


_A_BREAK = re.compile(r"\b(?:winter|summer|semester|christmas|onam|pongal|dussehra) (?:break|vacation|holidays)\b")
_BLOCK = re.compile(r"\bAB[ -]*(III|II|I|[1-3])\b")


def _blocks_in(text: str) -> set[str]:
    """The academic blocks of the rooms that an answer names: "ABIII - A103" is in AB3."""
    return {f"ab{len(one) if one[0] == 'I' else one}" for one in _BLOCK.findall(text)}


_DATE = re.compile(rf"\b(?:{question_parts.DATE})\b")
_NEXT_CLASS = re.compile(
    r"The next (?:class|lab) is (today|tomorrow|on \w+day)\b[^:\n]*: [^\n]*?\d\d:\d\d to (\d\d:\d\d)"
)


def _day_in(question: str) -> str | None:
    """ "Is saturday 2 january a holiday" names the second of January."""
    day = _DATE.search(question) or question_parts.DAY.search(question) or _MOMENT.search(question)
    return day[0] if day else None


def _told(preface: str) -> question_parts.Meant:
    """The same for a statement: "I missed the daa class today"."""
    text = plain_words.plain(preface)
    day = _day_in(text)
    return question_parts.Meant(text, tuple(question_parts.thing(text)), None, (), day if day != "now" else None)


def _lookups(known: Known) -> list[dict[str, Any]]:
    return known.ready[0].lookups if known.ready else []


def _turn(part: Part) -> list[ChatMessage]:
    """The part as if it had been asked and answered before the next one."""
    if part.known.ready is None:
        return [ChatMessage(role="user", content=part.question)]
    answer = part.known.ready[0]
    said = answer.model_dump(mode="json", include={"lookups", "questions"})
    return [
        ChatMessage(role="user", content=part.question),
        ChatMessage(role="assistant", content=_text(part.known), evidence=said),
    ]


# ---------------------------------------------------------------------------------------------------------------------
# One answer from several


_ASKS = re.compile(rf"^{question_parts.START}", re.IGNORECASE)
_LETTERS = set("os daa coa dbms cn ai ml toc pfl dsa oop iot ab1 ab2 ab3 asb cgpa sgpa nptel hod cir ug pg id".split())
NO_LETTERS = set(
    "is it are arts am in on or us so he we be as at by if of to up an no go my me do dr all new hi ok for the and can "
    "has had how his her its may not now off one our out own per see she too two use was way who why you any ma".split()
)


def titled(text: str, short: set[str]) -> str:
    """ "when is the os quiz" is "When is the OS quiz?"."""
    words = []
    text = re.sub(r"^(?:please|pls|plz)\s+|\s+(?:please|pls|plz)$", "", text.strip(" ?.!,"), flags=re.IGNORECASE)
    text = re.sub(r"^(?:tell me|give me|show me|i want to know)\b[^:]{1,60}: (?=\w)", "", text, flags=re.IGNORECASE)
    for word in text.split():
        plain = word.lower().strip("?.!,")
        if plain not in short | _LETTERS and re.fullmatch(r"[a-z]{2,}", meant := plain_words.WRITTEN.get(plain, "")):
            word = plain = meant  # "Whn is the mid sem".
        if plain not in NO_LETTERS and (plain in short | _LETTERS or (plain in NAMES and len(plain) <= 4)):
            word = word.upper()
        elif re.fullmatch(r"pyqs?", plain):
            word = "PYQs" if plain.endswith("s") else "PYQ"
        elif re.fullmatch(r"(?:sun|mon|tues|wednes|thurs|fri|satur)day|dr|mr|ms|mrs|prof", plain) or word == "i":
            word = word.capitalize()
        words.append(word)
    # The letter of a section belongs to the programme before it.
    said = re.sub(r"\b([A-Z]{2,5}|[Ss]ection) ([a-h])\b", lambda one: f"{one[1]} {one[2].upper()}", " ".join(words))
    said = said[:1].upper() + said[1:]
    return f"{said}?" if _ASKS.match(said) and not _TOLD_TO.match(said) else said


_TOLD_TO = re.compile(
    r"(?i)(?:show|give|list|tell|find|get|compare|explain|teach|plan|make|suggest|describe|define|summari[sz]e|calculate"
    r"|need|want|send|open|check|search|help|i (?:also |just |really )?(?:need|want))\b"
)


def _numbered_on(text: str, after: int) -> str:
    """The questions of a second list go on counting, because "answer question 12" has to mean one question."""
    return re.sub(r"(?m)^(\d+)\. ", lambda found: f"{int(found[1]) + after}. ", text)


def together(parts: Sequence[tuple[str, Answer, list[Evidence]]], short: set[str]) -> tuple[Answer, list[Evidence]]:
    """One answer with a heading for each part. The sources are numbered through."""
    texts: list[str] = []
    joined = Answer(answer=None, intent="several")
    evidence: list[Evidence] = []
    for title, answer, sources in parts:
        text = shifted(answer.answer or answer.abstention_reason or "", len(joined.citations))
        if answer.questions and joined.questions:
            text = _numbered_on(text, len(joined.questions))
        notes = [one for one in text.split("\n\n")[1:] if not re.search(r"\[\d+\]|^(?:[-|*#]|\d+\.)|:$", one)]
        # "This is the 2025 mess menu" is said once, under the last part it is true for.
        texts = ["\n\n".join(one for one in before.split("\n\n") if one not in notes) for before in texts]
        texts.append(f"**{titled(title, short)}**\n\n{text}")
        by = len(joined.citations)
        joined.citations += [one.model_copy(update={"number": one.number + by}) for one in answer.citations]
        joined.questions += answer.questions
        joined.lookups = [*answer.lookups, *joined.lookups]
        joined.suggestions += [one for one in answer.suggestions if one not in joined.suggestions]
        joined.for_gemini = joined.for_gemini or answer.for_gemini
        joined.gemini_question = joined.gemini_question or answer.gemini_question
        evidence += sources
    ranks = ("high", "medium", "low")
    known = [answer.confidence for _, answer, _ in parts if answer.confidence]
    joined.confidence = max(known, key=ranks.index) if known else None
    joined.partial = any(answer.abstained or answer.partial for _, answer, _ in parts)
    joined.suggestions = joined.suggestions[:CHOICES]
    joined.answer = "\n\n".join(texts)
    if all(answer.abstained for _, answer, _ in parts):
        joined.abstained, joined.partial = True, False
        joined.abstention_reason, joined.answer = joined.answer, None
    return joined, evidence
