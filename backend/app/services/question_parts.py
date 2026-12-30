"""Finds the separate questions in one message.

"When is the os quiz and what's for lunch" are two questions, "who teaches daa and os" asks one thing about two courses.
Everything here works on the words alone. Whether a division makes sense shows when the records are asked with it.
"""

import re
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace

from app.services.quick_plan import CODES

MOST = 6
LONGEST = 80  # Words. Longer messages are pasted texts.

_ASK = r"(?:what|wat|which|when|wen|where|whr|who|whom|whose|why|how)(?:'?s|'re)?"
_HELPING = r"(?:is|are|was|were|do|does|did|can|could|will|would|should|may|has|have|am)"
_COMMAND = (
    r"(?:show|give|list|tell|find|get|compare|explain|teach|plan|make|suggest|describe|define|summari[sz]e|calculate"
    r"|need|want|send|open|check|search|help)"
)
# "Which room is free and has a projector" goes on about the room.
_GOES_ON = (
    r"(?:free|open|closed|available|valid|possible|compulsory|mandatory|allowed|good|bad|better|hard|easy|taught|held"
    r"|given|used|needed|required|done|made|from|in|on|at|for|to|by|with|not|and|or|also|more|less|enough|a|an|been)"
)
START = (
    rf"(?:{_ASK}\s+\w|{_HELPING}\s+(?!{_GOES_ON}\b)\w|{_COMMAND}\s+(?!and\b|or\b)\w|any\s+\w"
    r"|i\s+(?:(?:also|just|really)\s+)?(?:need|want)\s+\w)"
)
_POLITE = r"(?:also|then|please|pls|can you(?: also)?(?: please)?|could you(?: also)?)"
_JOINT = re.compile(
    rf"(?:\s*[,;&+]\s*|\s+)(?:and|nd|n|also|then|plus|or|but|aur)\s+(?:{_POLITE}\s+)*(?={START})"
    rf"|\s*[,;]\s*(?:{_POLITE}\s+)*(?={START})",
    re.IGNORECASE,
)
_SENTENCE = re.compile(rf"(?<=[?!])\s+|\s*\n+\s*|(?<=\w\w)\.\s+(?={START})", re.IGNORECASE)
_LEAD = re.compile(
    r"^(?:(?:and|also|then|ok|okay|so|hi+|hello|hey|hai|bro|sir|mam|ma'am|please|pls|if (?:not|so|yes|no)|otherwise"
    r"|else|or else|\d{1,2}[.)]|[-*\u2022])[\s,!.]+)+",
    re.IGNORECASE,
)
# "If I fail in os, what should I do" and "I have a quiz tomorrow. What should I study" are one question each.
_CONDITION = re.compile(
    r"^(?:if|suppose|assuming|since|because|as|after|before|while|though|when i|once)\b", re.IGNORECASE
)
_STATEMENT = re.compile(
    r"^(?:i|we|my|our|he|she|they|there)\b.*\b(?:have|has|am|is|are|was|were|got|missed|failed|finished|completed|will"
    r"|had|can't|cannot|couldn't|don't|didn't|lost|forgot|scored|attended|need|want)\b",
    re.IGNORECASE,
)
_QUESTION = re.compile(rf"^(?:{START})", re.IGNORECASE)
# "Do I have class at 10, if yes where".
_IF_SO = re.compile(r"[?,;.]*\s+(?:and\s+)?if (?:yes|so),?\s+(?=\w)", re.IGNORECASE)
_IF_SO_WHERE = re.compile(
    rf"{_IF_SO.pattern}(?=(?:where|when|who|which (?:room|class|lab|one)|(?:at )?what time)[ ?.!]*$)", re.IGNORECASE
)


_KEPT = "\ue000"  # Stands for the spaces around an "and" that belongs to a name.
_JOINED_NAMES = re.compile(
    r"\b(electronics|electrical|computer science|robotics|arts?|humanities|health|artificial intelligence|lost|rules"
    r"|terms|theory|search|school of arts) (and|&) (communication|electronics|computer|engineering|automation|science"
    r"|sciences|social|wellness|data|found|regulations?|conditions|practicals?|rescue|commerce|humanities)\b"
)


# "Btech ai and data science sem 3 courses" names one degree.
_DEGREES = re.compile(
    r"\b(?:(?:ai|artificial intelligence) (?:and|&|n) data science"
    r"|(?:automation|robotics|manufacturing|control) (?:and|&|n) (?:automation|robotics)"
    r"|(?:computer|electronics|electrical) (?:and|&|n) (?:communication|computer|electronics)"
    r"|(?:computer|materials?|food) science (?:and|&|n) (?:engineering|nutrition)|aerospace (?:and|&|n) engineering"
    r"|(?:applied )?statistics (?:and|&|n) data analytics|(?:english )?language (?:and|&|n) literature"
    r"|(?:geoinformatics|geo informatics) (?:and|&|n) earth|mathematics (?:and|&|n) computing"
    r"|nano ?(?:science|technology) (?:and|&|n) (?:technology|renewable)|power (?:and|&|n) energy"
    r"|structural (?:and|&|n) construction|thermal sciences? (?:and|&|n) energy|wireless networks? (?:and|&"
    r"|n) applications?"
    r"|(?:instrumentation|communication engineering) (?:and|&|n) signal|systems (?:and|&|n) networks"
    r"|logistics? (?:and|&|n) supply"
    r"|(?:b\.?tech|m\.?tech|cse|minors?)(?: in)? (?:ai|artificial intelligence) (?:and|&|n) (?:ml|machine learning))\b",
    re.IGNORECASE,
)


# "Am i free between 2 and 4" is one question.
_BETWEEN_TIMES = re.compile(
    r"\b(?:between|btw) \d{1,2}(?:[:.]\d\d)?(?: ?[ap]\.?m)? (?:and|&|n) \d{1,2}(?:[:.]\d\d)?(?: ?[ap]\.?m)?\b",
    re.IGNORECASE,
)


def kept(text: str, names: Iterable[tuple[str, str]]) -> str:
    """Ties the "and" inside a name to its neighbours, so that "design and analysis of algorithms" stays one course."""
    text = _JOINED_NAMES.sub(lambda found: f"{found[1]}{_KEPT}{found[2]}{_KEPT}{found[3]}", text)
    for joined in (_DEGREES, _BETWEEN_TIMES):
        text = joined.sub(lambda found: re.sub(r" (and|&|n) ", rf"{_KEPT}\1{_KEPT}", found[0], flags=re.I), text)
    known = set(names)

    def tie(found: re.Match[str]) -> str:
        together = (found[1].lower(), found[3].lower()) in known
        return f"{found[1]}{_KEPT}{found[2]}{_KEPT}" if together else found[0]

    return re.sub(r"([\w'-]+)\s+(and|nd|n|&|of)\s+(?=([\w'-]+))", tie, text, flags=re.IGNORECASE)


def loose(text: str) -> str:
    return text.replace(_KEPT, " ")


def _worth_asking(part: str) -> bool:
    return len(part.split()) > 1


@dataclass(frozen=True)
class Piece:
    """One question of a message, and what was said before it, such as "I have a quiz tomorrow"."""

    text: str
    preface: str = ""

    @property
    def whole(self) -> str:
        return f"{self.preface}, {self.text}" if self.preface else self.text


def needs_the_place(text: str) -> bool:
    """ "How do i get there" depends on a place that was named before."""
    return _THERE.search(_LEFT_OUT.sub(" ", text.lower())) is not None


def with_where(message: str) -> str:
    """ "Do i have a class at 10, if yes where" as one question: "do i have a class at 10 where"."""
    return _IF_SO_WHERE.sub(" ", message)


def split(message: str) -> list[Piece]:
    """The questions of a message in their order, or the whole message when it is one question."""
    whole = [Piece(message)]
    if len(message.split()) > LONGEST:
        return whole
    message = _IF_SO.sub(" and ", message)
    segments: list[str] = []
    for sentence in _SENTENCE.split(message):
        end = 0
        for joint in _JOINT.finditer(sentence):
            before = _LEAD.sub("", sentence[end : joint.start()]).strip()
            if _worth_asking(before) and not _CONDITION.match(before):
                segments.append(before)
                end = joint.end()
        segments.append(_LEAD.sub("", sentence[end:]).strip())
    found: list[Piece] = []
    preface = ""
    segments = [segment for segment in segments if segment]
    for number, segment in enumerate(segments):
        wish = _WISH.match(segment) and number + 1 < len(segments) and points_back(segments[number + 1])
        if wish or _is_statement(segment):
            preface = f"{preface} {segment}".strip()
        elif found and not preface and (not _worth_asking(segment) or _CONDITION.match(found[-1].text)):
            # "What is deadlock? Explain" stays together.
            found[-1] = Piece(f"{found[-1].text} {segment}", found[-1].preface)
        else:
            found.append(Piece(segment, preface))
            preface = ""
    if not found or len(found) > MOST or (len(found) == 1 and not found[0].preface):
        return whole
    if preface:  # "What should I study? I have a quiz tomorrow".
        if len(found) == 1:
            return whole
        found[-1] = Piece(f"{found[-1].text} {preface}", found[-1].preface)
    return found


_WISH = re.compile(
    r"^(?:i|we) (?:want|need|have|would like|wish)(?: to)? (?:meet|see|talk|speak|contact|visit|go|reach)\b",
    re.IGNORECASE,
)


def _is_statement(part: str) -> bool:
    return bool(_STATEMENT.match(part)) and not _QUESTION.match(part) and "?" not in part


# ---------------------------------------------------------------------------------------------------------------------
# "It", "there" and what a second question leaves out


_FRAME = re.compile(
    r"^(?:(?:can|could|will|would) (?:you|u) )?"
    r"(?:(?:tell|show|give|get|find|list|send|explain|i want|i need)(?: me| us)? )?"
    r"(?:(?:till |until |from |since )?(?:what|which|when|where|who|whom|whose|how|why)(?:'s)?\b ?)?"
    r"(?:(?:many|much|long|far|do|does|did|is|are|was|were|will|can|has|have|teaches|takes|handles|taking|teaching|i|we"
    r"|you|to|go|get|reach|there|it|on|in|of|for|about|the|a|an|any) )*"
)
# "I missed the daa class" and "my os lab is on thursday right" are about what stands between.
_TOLD = re.compile(
    r"^(?:i|we)(?:'ve|'m| am| was| have| had| has| got| missed| attended| finished| lost| forgot| need| want"
    r"| would like)+"
    r"(?: to)?(?: (?:meet|know|see|find|talk to|contact|attend|write|apply for|register for|join))?"
    r"(?: (?:the|a|an|my|our|some))* (?P<what>.+)$"
)
_SUBJECT = re.compile(
    r"^(?:the |my |our )?(?P<what>.+?) (?:is|are|was|were) (?:on|at|in|from|by|free|today|tomorrow)\b"
)
_TAIL = re.compile(
    r"(?: (?:is|are|be|open|opens|close|closes|start|starts|end|ends|located|situated|held|conducted|happening|coming"
    r"|calculated|computed|done|given|decided|fixed|found|now|today|tomorrow|tonight|again|this week|next week"
    r"|this month|on (?:sun|mon|tues|wednes|thurs|fri|satur)day|(?:sun|mon|tues|wednes|thurs|fri|satur)day"
    r"|on campus|on the campus|here|please|right))+$"
)
_OBJECT = re.compile(r"\b(?:has|have|sells?|lists?|teaches|takes|handles|for|of|about|to|on|in|called|named)\b ")
# "I am free now" names nothing that a later question could be about.
_NOTHING = re.compile(r"(?:very |so )?(?:free|busy|late|hungry|sick|absent|new|confused|bored|done|here|there|now)")
_NOUN = (
    r"(?:(?:course |subject )?(?:syllabus|credits?|prerequisites?|codes?|outcomes?|teachers?|faculty|timings?|hours"
    r"|portions?|chapters?|room|marks|email|mail(?: id)?|cabin|duration|eligibility|evaluation(?: pattern)?"
    r"|time|phone number|number|contact|location|price|cost|rate|menu|venue|date|last date|details|fee|unit \d|units)"
    r"|(?:text ?books?|books|(?:important )?(?:topics|questions)|pyqs?|exam dates?"
    r"|(?:(?:exam|question|paper|question paper) )?pattern"
    r"|(?:past |previous |old )?(?:year )?(?:question )?papers))"
)
# "It" after "the prerequisites of machine learning" is the course.
_ATTRIBUTE = re.compile(rf"^{_NOUN} (?:of|for|on|in|at|from) (?:the |a |an |my |our )?(?P<of>.+)$")
_OWNER = re.compile(rf"^(?P<of>.+) {_NOUN}$")  # "Os quiz topics".
# "Give me questions" after "I have the os quiz tomorrow" means those of the quiz.
_BARE = re.compile(
    r"^(?:(?:can|could) you )?"
    r"(?:(?:show|give|tell|list|get|find|send|i want|i need)(?: me)?|what(?:'s| is| are)?|which|any)?"
    rf"(?: ?\b(?:some|the|all|any|of))* ?(?:{_NOUN})(?: too| also| please)*$"
)
_POSSESSIVE = re.compile(r"\b(?:its|their|his|her)\b(?= \w)")
_PRONOUN = re.compile(r"\b(?:it|that|this|them|they|he|she|him|her)\b(?! (?:week|month|semester|year|sem|day|time)\b)")
_SEVERAL_PEOPLE = re.compile(r"\b(?:advisors?|counsell?ors?|mentors?)\b")
_THERE = re.compile(r"\bthere\b(?! (?:any|a|an|is|are|be)\b)")
_LEFT_OUT = re.compile(r"\b(?:is|are|was|do|does) there\b")
_OF_A_PERSON = re.compile(r"\b(?:he|she|him|his|her)\b")
DAY = re.compile(
    r"\b(?:today|tonight|tomorrow|day after tomorrow|(?:(?:this|next|coming) )?(?:sun|mon|tues|wednes|thurs|fri"
    r"|satur)days?|(?:this|next) week)\b"
)
_TIMED = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\b|\bnow\b|\b(?:january|february|march|april|may|june|july)\b")
# What there is anew every day, so a day that was named goes on to hold.
_DAILY = re.compile(
    r"\b(?:class(?:es)?|time ?table|schedule|periods?|labs?|free|busy|available|mess|menu|breakfast|lunch|dinner"
    r"|snacks|first hour"
    r"|last hour|slots?|(?:what|which) (?:do|will) (?:i|we) have|(?:do|will|am|are) (?:i|we) (?:have|free)|holiday"
    r"|working day|librar(?:y|ies)|open|close|closes|canteen|gym|pool)\b"
)


# "What classes does cse a have now" is about that class.
_WHO_HAS = re.compile(
    r"^(?:what|which|how many)(?: [a-z]+){0,3} (?:do|does|did|is|are) "
    r"(?P<who>(?!i\b|we\b|you\b|the\b|there\b)[a-z0-9 .]+?) (?:have|having|has|teach|handle|take|get|learn|study)\b"
)
_MY_CLASS = re.compile(
    r"^(?:which|what|when)(?: is| are)? (?:the |my |our )?(?P<what>(?:(?:first|last|next) )?(?:class|lab|lecture|period"
    r"|hour|subject))\b(?: (?:do|did|will) (?:i|we) have)?(?P<when>.*)$"
)


# The syllabus after "the daa class" is that of daa.
_CLASS_OF = re.compile(
    r"(?P<of>(?!(?:next|first|last|extra|free|any|no|our|my|other)\b)\S.*?) (?:class|lecture|course|subject|theory)"
)


# "My os teacher" is what "my os teacher free tomorrow at 10" is about.
_HAS_TIME = re.compile(r"(?<=\w) (?:free|busy|available|occupied|engaged)\b.*$")


def thing(question: str) -> list[str]:
    """What "it" can mean after a question, the likeliest first: "daa" after "who teaches daa"."""
    text = " ".join(re.sub(r"[?!.,]|(?<=[a-z])'s\b", " ", question.lower()).split())
    if mine := _MY_CLASS.match(text):
        return [f"my {mine['what'].replace('subject', 'class')}{mine['when']}"]
    if holder := _WHO_HAS.match(text):
        return [holder["who"]]
    if told := _TOLD.match(text) or (None if _QUESTION.match(text) else _SUBJECT.match(text)):
        text = told["what"]
    named = _TAIL.sub("", _FRAME.sub("", text)).strip()
    named = _HAS_TIME.sub("", named)
    found = [named] if named else []
    if of_class := _CLASS_OF.fullmatch(named):
        found.append(of_class["of"])
    if about := _ATTRIBUTE.match(named) or _OWNER.match(named):
        found.insert(0, about["of"])
    for link in re.finditer(r" (?:for|of|in|to|on|at|from) ", named):
        if _names_nothing(named[: link.start()]):
            found.insert(0, re.sub(r"^(?:the|a|an|my|our) ", "", named[link.end() :]))  # "Cgpa needed for a minor".
            break
    # "Where does it stop" after "the next shuttle from ab3" is about every shuttle.
    found.append(re.sub(r"^(?:next|first|last|nearest) | (?:from|to|at|near) .+$", "", named))
    pieces = _OBJECT.split(named)
    if len(pieces) > 1 and pieces[-1].strip():
        found.append(re.sub(r"^(?:the|a|an|my|our) ", "", pieces[-1].strip()))
    found = [item for item in found if 0 < len(item.split()) <= 7 and not _NOTHING.fullmatch(item)]
    return list(dict.fromkeys(found))


_NAMED_LAST = re.compile(
    rf"^(?:the |its )?{_NOUN} (?!(?:of|for|on|in|at|from|and|is|are)\b)(?P<of>[a-z0-9&. -]{{2,50}})$"
)


def at_the_end(text: str) -> str | None:
    """ "Os" of "pyqs of os" and of "pyqs os"."""
    lower = " ".join(re.sub(r"[?!,]", " ", text.lower()).split())
    found = _ATTRIBUTE.match(lower) or _NAMED_LAST.match(lower)
    return found["of"] if found else None


def points_back(part: str) -> bool:
    """Whether a question says "it", "their" or "there" for what came before it."""
    lower = part.lower()
    left = _LEFT_OUT.sub(" ", lower)
    return bool(_POSSESSIVE.search(lower) or _PRONOUN.search(left) or _THERE.search(left))


@dataclass(frozen=True)
class Meant:
    """What a question can leave out because the one before it said so."""

    question: str = ""
    things: tuple[str, ...] = ()
    course: str | None = None
    people: tuple[str, ...] = ()
    day: str | None = None
    place: str | None = None  # The block of the room that the last answer names.
    shown: str | None = None  # The day that the last answer names, for "that day".
    until: str | None = None  # When the one class that the last answer names is over.
    earlier: tuple[str, ...] = ()  # The questions before it, the last one first.

    def after(self, earlier: "Meant") -> "Meant":
        """What was named earlier stays known, behind what the last question was about."""
        things = tuple(dict.fromkeys([*self.things, *earlier.things]))[:4]
        course, people = self.course or earlier.course, self.people or earlier.people
        before = tuple(filter(None, (earlier.question, *earlier.earlier)))[:3]
        day = self.day or earlier.day
        return Meant(self.question, things, course, people, day, self.place, self.shown, self.until, before)


# "Is the library open on pongal and on sunday" goes on with another day.
_OTHER_ONE = re.compile(r"^(?P<link>on|in|at|for|from|to|by|during) \S+(?: \S+){0,3}$")
_WHAT_ABOUT = re.compile(r"^(?:(?:what|how) about|and|same for) (?:(?:on|in|for|of|the) )*(?P<new>.+)$")
_OF_WHICH = (
    r"has|have|is|are|teaches|takes|goes|stops|covers|passes|reaches|starts|leaves|comes|sells|gives|offers|ends|gets"
)
_WHICH_HAS = re.compile(rf"^which(?: one| other)? (?P<verb>{_OF_WHICH}) (?P<rest>.+)$")
_WHICH_NOUN = re.compile(rf"^(?:in |on |at )?(?:which|what) (?P<noun>[a-z]+(?: [a-z]+)?) (?P<verb>{_OF_WHICH}) ")
_NEXT_ONE = re.compile(r"\b(?:the |another |a )?(next|last|first|other) one\b")
_NUMBERED = re.compile(r"^(?:(?:my|our|the) )?(?:next|last|first) ")
# "Which rooms are free now, tomorrow at 10 and on friday at 2" asks the same for other times.
_CLOCK = r"\d{1,2}(?:[:.]\d\d)?(?: ?[ap]\.?m)?"
_TIME = (
    rf"(?:(?:(?:on|for|by) )?(?:{DAY.pattern}|yesterday)|(?:at|from|after|before|till|until|around|by) {_CLOCK}"
    r"|(?:after|in) (?:\d{1,2}|an?|one|two|half an) (?:hours?|minutes?)"
    rf"|\d{{1,2}}(?:[:.]\d\d)? ?[ap]\.?m|\d{{1,2}}[:.]\d\d|(?:right )?now|currently"
    r"|(?:(?:in )?(?:the )?)?(?:morning|afternoon|evening)|(?:after|before) lunch|slot \d{1,2})(?!\w)"
)
_ONLY_WHEN = re.compile(rf"^(?:(?:and|also|then) )?{_TIME}(?:,? {_TIME})*$")
_NO_HOUR = (
    r"(?! ?(?:hours?|minutes?|days?|weeks?|months?|marks?|class\w*|books?"
    r"|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))"
)
_ONE_DAY = re.compile(rf"\b(?:(?:on|for|by) )?(?:{DAY.pattern}|yesterday)(?!\w)")
_ONE_HOUR = re.compile(
    rf"\b(?:(?:between|btw) {_CLOCK} (?:and|n|&|to) {_CLOCK}"
    rf"|(?:at|from|after|before|till|until|around|by) {_CLOCK}(?: ?(?:to|till|until|-) ?{_CLOCK})?"
    r"|\d{1,2}(?:[:.]\d\d)? ?[ap]\.?m|\d{1,2}[:.]\d\d|slot \d{1,2}|\d(?:st|nd|rd|th) (?:hour|slot|period)"
    rf"|(?:after|before) lunch|(?:in the )?(?:morning|afternoon|evening))(?!\w){_NO_HOUR}"
)
_HOUR = re.compile(
    rf"\b(?:slot \d{{1,2}}|\d(?:st|nd|rd|th) (?:hour|slot|period)|(?:at|after|before|from) {_CLOCK})(?!\w)" + _NO_HOUR
)
_ASKS_WHEN = re.compile(r"\b(?:when|what time|(?:what|which) (?:slots?|hours?|times?|days?)|timings?|whole|full|all)\b")
_WITH_TIME = re.compile(rf"(?:^| )(?:and )?{_TIME}")
_THEN = re.compile(r" (?:(?:then|that day|on that day|the same day|on the same day))(?=$| )")
_TILL_THEN = re.compile(r"\b(till|until|before|by|after) then\b")
_DAY_BESIDE = re.compile(
    r"\b(?:on )?(?:the )?(?:(?P<next>next|following)|(?P<last>previous)) day\b|^(?:the )?day after$"
    r"|\b(?:on )?the day (?P<side>after|before)(?: (?:that|it))?(?=$|[ ?.!]*$)"
)
# "Can i do a minor and what cgpa do i need": without the minor it would be another question.
_NEEDS = re.compile(
    r"^(?:what|which|how (?:much|many)) .*\b(?:(?:do|will|would|should) (?:i|we|you) (?:need|have)"
    r"|(?:is|are) (?:needed|required|necessary)|needed|required)$"
)
_WHICH_ARE = re.compile(r"^which(?: one| ones)? (?P<state>(?:is|are) (?:free|open|available|empty)\b.*)$")
_SOME_PLACE = re.compile(r"\b(?:computer labs?|labs?|class ?rooms?|rooms?|halls?|canteens?|buses|bus|teachers?)\b")
_WHAT_TIME = re.compile(r"^(?:at |and )?(?:what time|when|(?:what|which) timings?|timings?)$")
_COMES_BACK = re.compile(r"\b(?:again|re-?opens?|resumes?|restarts?|come back|back to)\b")
# "Who teaches daa and when is the class": the class of that course.
_THE_THING = re.compile(
    r"\bthe (?=(?:class(?:es)?|lab|exam(?: dates?)?|quiz|test|syllabus|teacher|faculty|papers?|pyqs|timings?|venue"
    r"|fee|price|phone number|contact(?: number)?|email|location|topics|credits|questions|portions|last date|date"
    r"|time)"
    r"(?: (?:today|tomorrow|now|held|conducted|start|starts|end|ends|please))*$)"
)


# "And", "ok" and "thanks" before a question that goes on with the talk.
_OPENS = re.compile(
    r"^(?:(?:and|also|then|ok|okay|so|but|oh|hmm+|alright|right|fine|yes|yeah|cool|nice|great|thanks|thank you|no|nope"
    r"|sorry|actually|wait|i (?:mean|meant|said|asked)|i(?:'m| am| was) asking(?: about| for)?|im asking)[ ,]+)+"
)
# "It" stands for nothing in these.
_DUMMY = re.compile(
    r"^(?:what|which) (?:time|day|date|month) (?:is|was) (?:it|this|that)\b"
    r"|\bis (?:it|this|that) (?:a |an )?(?:holiday|working|leave|(?:sun|mon|tues|wednes|thurs|fri|satur)day)\b"
    r"|^(?:that|it|this)(?:'s| is)? (?:all|fine|ok|okay|good|great|it|nice|wrong|not|bad|enough|correct|right)\b"
)
_FRAGMENT = re.compile(
    r"^(?:where|who|when|how much|how long|how far|from where|where from|(?:till|until|from|since) when|which one"
    r"|(?:which|what|whose|on which|in which|on what|at what) (?:class ?)?(?:rooms?|labs?|block|floor|teacher|days?"
    r"|topics?"
    r"|time ?table|schedule"
    r"|portions?|chapters?|units?|dates?|sections?|stops?|building|counter|price|venue|hall|time|sem(?:ester)?)"
    r"|(?:how many|how much) (?:days?|time|marks?|class(?:es)?|hours|questions?|credits?|units?)"
    r"(?: (?:is it|are there|left|more|remaining|for it|does it have))*"
    r"|how many(?: (?:are there|is there|in total|in all|totally|total))?"
    r"|(?:only|just) (?:the |for |in |on |from )*\S+(?: \S+){0,3})$"
)
_ONLY = re.compile(r"^(?:only|just) (?:the )?")
_OF_A_COURSE = re.compile(
    r"\b(?:syllabus|credits?|prerequisites?|outcomes?|text ?books?|books|pyqs?|papers|important|questions|pattern"
    r"|units)\b"
)
# "Most repeated" after "daa pyqs" and "cheapest" after "is the canteen open".
_COMES_MOST = re.compile(
    r"^(?:which|what) (?:topics?|ones?|units?|chapters?|questions?) (?:(?:do|does|will|are|is|they) )*"
    r"(?:come|comes|coming|asked|ask|repeat(?:ed|s)?|appear\w*)"
    r"(?: (?:the |very )?(?:most|often|frequently|usually|more|a lot|always))*$"
)
_OF_THEM = re.compile(
    r"^(?:the |which is (?:the )?|what is (?:the )?|which are (?:the )?|any )?"
    r"(?P<which>most (?:repeated|asked|important|frequent(?:ly asked)?)|frequently asked|repeated|important"
    r"|difficult|tough"
    r"|hard(?:est)?|toughest|cheap(?:est)?|costliest|nearest|closest|latest|newest|oldest)(?: ones?| of (?:them|it"
    r"|these))?$"
)
_ONES = re.compile(r"^(?:(?:the|only|just|show|give|me|any) )*(?P<which>.+?) (?:ones?|papers?|questions?|qns)$")
_NTH = r"(?:first|last|second|third|fourth|fifth|2nd|3rd|4th|5th)"
_FIRST_LAST = re.compile(rf"^(?:the |my |our )?{_NTH} (?:class|period|hour|lab|lecture)$")
# "Who takes the first one" after the classes of a day.
_ONE_OF_THE_DAY = re.compile(
    r"^(?P<asks>who (?:takes|teaches|handles)|where is|which room is|what time is|when is|what is|which is)"
    rf" (?:the |my |our )?(?P<which>{_NTH}) (?P<what>one|class|period|hour|lecture)$"
)
_AFTER_IT = re.compile(
    r"^(?:(?:what|which class|what class|what do (?:i|we) have|anything|any class|class|classes|is|the|one|next) )*"
    r"(?:after (?:that|it|this)(?: (?:class|one|period))?|next(?: one| class| period)?|then(?: what)?)$"
)
# "Both free?" after the free slots of one class and of another.
_BOTH = re.compile(
    r"^(?:when (?:are|is) )?(?:both|the two|together|common|we both|both of (?:them|us)|(?:at )?(?:the )?same time)"
    r"(?: (?:classes|of them|are))?"
    r"(?: free)?(?: (?:time|slots?|hours?|periods?))?$"
)
_SOMEBODY = re.compile(
    r"\b(?:teachers?|faculty|advisors?|counsell?ors?|mentors?|sir|mam|madam|hod|chairperson|dean|principal|director"
    r"|warden|registrar|coordinator|in-?charge|librarian|controller|head|officer|doctor|manager|secretary|dr|mr|mrs|ms"
    r"|prof(?:essor)?|chancellor)\b"
)
_DATE_OF = re.compile(
    r"^(?:the |my )?(?P<what>exams?|quiz|test|lab eval\w*) (?:dates?|schedule|timetable) (?:of|for) (?P<of>.+)$"
)
_A_CLASS = re.compile(rf"(?:{CODES})[\s-]*[a-h]")
_ITS_DATE = re.compile(
    r"^when (?:is|are|does|do|will) (?:the )?|\b(?:dates?|schedule|timetable)\b(?: of| for)?|\b(?:starts?|begins?)$"
)


# "A in all subjects" names every course, so none keeps the grade that it had before.
_SAME_GRADE = re.compile(
    r"^(?:(?:what )?if i get |with )?(?:all |straight )?[oabcpf]\+? (?:in|for) (?:all|every|each)\b"
)


def leaning(text: str, short: Iterable[str] = ()) -> str | None:
    """A message of a conversation that goes on with the question before it, such as "and on friday" or "his cabin".
    None when it stands on its own."""
    lower = " ".join(text.lower().split()).strip(" ?.!,")
    bare = _OPENS.sub("", lower)
    if not bare or _DUMMY.search(bare) or _SAME_GRADE.match(bare) or len(bare.split()) > 14:
        return None
    about = _WHAT_ABOUT.match(lower)
    for one in (bare, about["new"] if about else bare):
        if _ONLY_WHEN.match(one) or _DAY_BESIDE.fullmatch(one):
            return one
    if bare in short or any(re.fullmatch(kind, bare) for kind in _KINDS):
        return f"what about {bare}"
    if bare in ("next", "the next", "next what"):
        return "next one"
    if (ones := _ONES.match(bare)) and any(re.fullmatch(kind, ones["which"]) for kind in _KINDS):
        return f"what about {ones['which']}"  # "Mid sem ones" after the papers of the end sem.
    if bare in _FOR_WHOM:
        return f"what about {bare}"
    if _PART_OF_A_TERM.match(bare) or _WHO_TEACHES.match(bare):
        return bare
    parts = (
        *(_OTHER_ONE, _BARE, _WHAT_TIME, _WHICH_ARE, _FRAGMENT, _WHICH_MORE, _OF_THEM),
        *(_FIRST_LAST, _ONE_OF_THE_DAY, _AFTER_IT, _BOTH, _COMES_MOST),
    )
    if any(pattern.match(bare) for pattern in parts) or _names_nothing(bare):
        return bare
    if about and len(about["new"].split()) <= 6 and not _QUESTION.match(about["new"]):
        return f"what about {about['new']}"
    leans = points_back(bare) or _NEXT_ONE.search(bare) or _TILL_THEN.search(bare) or _THEN.search(f" {bare}")
    return bare if leans else None


# What nearly every subject has, and the words that ask for it.
_GENERAL = frozenset(
    """fee fees cost price charge charges amount timing timings time date dates deadline duration place venue location
    floor number phone contact mail email id website link form forms document documents proof requirement requirements
    eligibility eligible criteria rule rules cgpa credit credits course courses subject subjects lab labs unit units
    topic topics marks minimum maximum limit seats name names process procedure steps apply pay submit collect register
    go contact ask meet open closed available allowed days hours weeks""".split()
)
_ASKING_WORDS = frozenset(
    """what which who whom whose where when how much many long far often is are was were will do does did can could
    should shall would may must i we you one to the a an any some all for of in on at from by with and or there have has
    had need needed needs required require get give take takes taken come send bring find reach show tell me us be been
    last first next left more please exactly details about total only have to""".split()
)


_FOR_WHOM = frozenset("boys girls ladies gents".split())
_WHO_TEACHES = re.compile(r"^who(?: all)? (?:teach(?:es)?|takes?|handles?)$")
_PART_OF_A_TERM = re.compile(
    r"^(?:the |all |only |any |and )*(?:(?:professional |free )?electives?|(?:core|theory|lab|elective)(?: (?:courses?"
    r"|subjects?|papers?))?|labs|projects?|subjects|courses)$"
)
# What a hostel has rules of its own for, so "visitors allowed?" after the hostel rules means the hostel.
_OF_A_HOSTEL = re.compile(
    r"\b(?:visitors?|guests?|parents?|friends?|late|outing|laundry|washing|cook\w*|heaters?|kettles?|iron\w*|fridge"
    r"|laptops?|food|wi-?fi|rules?|room ?mates?|rooms?|single|double|ac|rent|bikes?|leave|night|permission|warden"
    r"|office|facilities|items?|things|bring|check ?-?out|vacate|vacating|birthdays?|music|phones?)\b"
)


def in_the_hostel(text: str, meant: "Meant") -> str | None:
    """ "Visitors allowed" with the hostel that the question before was about."""
    lower = " ".join(text.lower().split()).strip(" ?.!,")
    if "hostel" not in meant.question or "hostel" in lower or len(lower.split()) > 5 or not _OF_A_HOSTEL.search(lower):
        return None
    return f"{lower} in hostel"


_A_HOLIDAY = re.compile(
    r"^(?:so |and |but )?(?:is|will) (?:it|that|this|that day)(?: be)? (?:also )?(?:a |an )?"
    r"(?:holiday|working day|working|leave|off)\b"
)


def of_a_day(text: str, meant: "Meant") -> str | None:
    """ "Is it a holiday" after "when is ugadi" is about that day, and not about today."""
    lower = " ".join(text.lower().split()).strip(" ?.!,")
    if meant.things and re.search(r"\b(?:break|vacation|holidays)$", meant.things[0]) and _COMES_BACK.search(lower):
        return lower  # "So when do we come back" after the winter break.
    asked_when = re.match(r"(?:when|(?:which|what) (?:day|date)|is) ", meant.question.lower())
    return lower if asked_when and meant.things and _A_HOLIDAY.match(lower) else None


def _names_nothing(text: str) -> bool:
    """ "What cgpa is needed" and "where should i go" say nothing about what for."""
    words = re.findall(r"[a-z0-9'-]+", text)
    return (
        0 < len(words) <= 8
        and all(word in _GENERAL or word in _ASKING_WORDS for word in words)
        and any(word in _GENERAL for word in words)
    )


def of_a_person(text: str) -> bool:
    return _OF_A_PERSON.search(text.lower()) is not None


_SOMEONE = re.compile(
    r"\b(?:dr|mr|mrs|ms|prof|professor|hod|chairperson|chairman|dean|warden|principal|director|registrar|librarian"
    r"|doctor|friends?|brother|sister|roommate|classmate|student|someone|somebody|anyone)\b"
)


def names_somebody(text: str) -> bool:
    """Whether "he" or "she" can be somebody that this text speaks of. "Os teacher" alone is no name yet."""
    return _SOMEONE.search(text.lower()) is not None


def _parallel(
    lower: str, question: str, things: Sequence[str], courses: Collection[str] = (), earlier: Sequence[str] = ()
) -> str | None:
    """ "Is 15 january a holiday and what about 26 january", "which semester has ml and which has cn"."""
    if (short := _WHICH_HAS.match(lower)) and (noun := _WHICH_NOUN.match(question)) and noun["verb"] == short["verb"]:
        return f"which {noun['noun']} {short['verb']} {short['rest']}"
    if not (about := _WHAT_ABOUT.match(lower)):
        return None
    new = about["new"].strip(" ?.!")
    question = question.replace("'s ", " ").strip(" ?.!")  # "Ece's number" becomes "eee number".
    for kind in _KINDS:
        if re.fullmatch(kind, new) and (old := re.search(rf"\b(?:{kind})\b", question)):
            return f"{question[: old.start()]}{new}{question[old.end() :]}".strip(" ?")
    link = next((link for kind_of, link in _LINKED_BY if kind_of.fullmatch(new)), None)
    if question and new not in courses and link is not None:
        return f"{question} {link}{new}"  # "Sem 4" after "credits of ece", and "unit 3" after "daa pyqs".
    if new in courses:
        # "What about daa" is about the last question that names a course.
        in_full = next((one.lower() for one in things if len(one) > 5 and one.lower() in question), None)
        for asked in (question, *earlier):
            if old_course := next((word for word in re.findall(r"[a-z0-9]+", asked) if word in courses), None):
                return re.sub(rf"\b{old_course}\b", new, asked, count=1).strip(" ?")
            if asked == question and in_full and in_full != question:
                return question.replace(in_full, new)  # "Who teaches operating systems", then "and daa".
        return None
    old_thing = next((one for one in things if one in question and one != question), None)
    return question.replace(old_thing, new).strip(" ?") if old_thing and len(new.split()) <= 6 else None


# "Which has more" after "credits of ml" and "credits of cn".
_TODAY = re.compile(r"\b(?:now|today|next|current|currently)\b")
_NEXT = re.compile(r"\b(?:next|current) (?=(?:class|period|lecture|lab)\b)")
_SHARE = re.compile(r"(?<=\battendance is )\d{1,2}\b|\b\d{1,2}(?= ?(?:%|percent)? attendance\b)")
_MAY_WRITE = re.compile(r"\b(?:exams?|eligible|allowed|write|enough|debarred|condon\w*|problem|issue|safe|ok(?:ay)?)\b")
_TERM = re.compile(r"\b(?:sem(?:ester)? ?\d|\d(?:st|nd|rd|th) sem(?:ester)?|(?:this|next|last) sem(?:ester)?)\b")
_OF_A_TERM = re.compile(r"\b(?:credits?|labs?|electives?|subjects?|courses?|core|theory|projects?|papers?)\b")
_WHICH_ARE_THE = re.compile(r"^(?:which|what)(?: ones?| of them)? (?:are|is|have|has|got)(?: the)? ")
_A_MINOR = re.compile(r"\bminor in [a-z]+(?: (?:and |& )?[a-z]+)*?(?= (?:credits?|courses?|cgpa|syllabus)\b|[ ?.!]*$)")
_A_DEGREE = re.compile(rf"\b(?:{CODES})\b(?![\s-]*[a-h]\b)")
_COUNTED = re.compile(r"\b(?:credits|classes|hours|units|labs|questions|papers|lectures|slots)\b")
_WHICH_MORE = re.compile(
    r"^which (?:one |of them |course |subject |class |section )?(?:has|have|is) "
    rf"(?P<more>more|less|fewer|higher|lower|the most|most)(?: (?P<what>{_COUNTED.pattern}))?$"
)


def _at_another_time(lower: str, whole: str, day: str | None) -> str | None:
    """ "At 3" after "is he free on monday at 11" keeps the day, and "on friday" keeps the hour."""
    if re.search(r"\b(?:now|currently)\b", f"{lower} {whole}"):
        return None
    day = day if day not in (None, "now", "right now") else None
    if day and not _ONE_DAY.search(whole):
        whole = f"{whole} {day if re.match(r'to', day) else f'on {day}'}"
    changed = False
    for kind in (_ONE_DAY, _ONE_HOUR):
        new, old = kind.search(lower), kind.search(whole)
        if new and old:
            named = f"on {new[0]}" if re.match(r"(?:sun|mon|tue|wed|thu|fri|sat)", new[0]) else new[0]
            whole = f"{whole[: old.start()]} {named} {kind.sub(' ', whole[old.end() :])}"
        elif new:
            whole = f"{whole} {new[0]}"
        changed = changed or old is not None
    return " ".join(whole.split()) if changed else None


_AVERAGE = re.compile(r"\b(?:cgpa|sgpa|gpa|percentage|first class|distinction)\b")
_ITS_POINTS = re.compile(r"(?<![\d.])(?:10(?:\.0+)?|\d\.\d{1,2})(?![\d.])")
_ITS_SHARE = re.compile(r"(?<![\d.])[1-9]\d(?:\.\d+)?(?![\d.])(?! ?(?:marks?|days?|classes|credits?|questions?)\b)")


def _with_the_number(lower: str, questions: Sequence[str]) -> list[str]:
    """ "If im having 70" after the attendance rule, and "is that first class" after "8.2 cgpa in percentage"."""
    before = questions[0] if questions else ""
    if "attendance" in before and (share := _ITS_SHARE.search(lower)) and len(lower.split()) <= 7:
        return [f"is {share[0]}% attendance enough"]
    held = next((one for one in questions[:3] if _AVERAGE.search(one)), None)
    if held is None or len(lower.split()) > 7:
        return []
    asks = next((one for one in (lower, before, held) if re.search(r"percentage|first class|distinction", one)), "")
    kind = "in percentage" if "percentage" in asks else "first class" if asks else ""
    points = _ITS_POINTS.search(lower)
    if points is None and _AVERAGE.search(lower) and points_back(lower):
        points = next((found for one in questions[:3] if (found := _ITS_POINTS.search(one))), None)
    if points is None or not kind:
        return []
    return [f"{points[0]} cgpa {kind}" if kind == "in percentage" else f"is {points[0]} cgpa {kind}"]


def carried(part: str, meant: Meant, short: Collection[str] = ()) -> list[str]:
    """The readings of a later question, the likeliest first, with what it takes from the question before."""
    text = " ".join(part.split())
    lower = text.lower().rstrip(" ?.!")
    # "How many credits" after "is os hard" is about the course, too.
    in_short = [word for word in re.findall(r"[a-z0-9]+", meant.question.lower()) if word in short]
    if in_short and not meant.course:
        meant = replace(meant, course=in_short[0])
    things = list(dict.fromkeys([*meant.things, *([meant.course] if meant.course else [])]))
    readings: list[str] = []
    if parallel := _parallel(lower, meant.question.lower(), things, short, [one.lower() for one in meant.earlier]):
        readings.append(parallel)
    if other := _OTHER_ONE.match(lower):
        whole = meant.question.lower().rstrip(" ?.!")
        start, link, _ = whole.rpartition(f" {other['link']} ")
        if link or not _ONLY_WHEN.match(lower):
            readings.append(f"{start if link else whole} {lower}")
    if _ONLY.match(lower) and meant.question:
        readings.append(f"{meant.question.lower().rstrip(' ?.!')} {_ONLY.sub('', lower)}")
    if meant.until and _AFTER_IT.match(lower):
        # "And after that" after the next class.
        when = meant.shown if meant.shown in ("today", "tomorrow") else f"on {meant.shown}" if meant.shown else "today"
        return [f"my classes after {meant.until} {when}", text]
    if _FIRST_LAST.match(lower) and not DAY.search(lower) and (day := meant.day or meant.shown):
        readings.append(f"{lower} {day}" if day in ("today", "tomorrow") else f"{lower} on {day}")
    if (nth := _ONE_OF_THE_DAY.match(lower)) and (day := meant.day or meant.shown):
        of_class = _A_CLASS.search(meant.question.lower())
        whose = f"the {nth['which']} {{}} of {of_class[0]}" if of_class else f"my {nth['which']} {{}}"
        whose = whose.format("class" if nth["what"] == "one" else nth["what"])
        readings.append(f"{nth['asks']} {whose} {'' if day in ('today', 'tomorrow') else 'on '}{day}")
    if _COMES_MOST.match(lower) and (meant.course or things):
        readings.append(f"important topics of {meant.course or things[0]}")
    readings = [*_with_the_number(lower, [one.lower() for one in (meant.question, *meant.earlier)]), *readings]
    if (which := _OF_THEM.match(lower)) and things:
        of, kind = meant.course or things[0], which["which"]
        if re.search(r"repeated|asked|important", kind):
            readings.append(f"most repeated questions of {of}")
        elif kind in ("nearest", "closest"):
            readings.append(f"nearest {things[0]}")
        elif kind.startswith(("cheap", "costl")):
            readings += [f"{kind} in {things[0]}", f"{kind} {things[0]}"]
        else:
            readings.append(f"{kind} {things[0]}")
    if re.match(r"how many\b", lower) and _FRAGMENT.match(lower) and len(lower.split()) in (2, 4) and things:
        named = [] if _QUESTION.match(meant.question) else [meant.question.lower().strip(" ?.!")]
        readings += [f"how many {one}" for one in dict.fromkeys([*named, *things[:2]])]
    if _NEXT_ONE.search(lower) and things:
        readings.append(_NEXT_ONE.sub(rf"the \1 {_NUMBERED.sub('', things[0])}", lower))
    if meant.question and _ONLY_WHEN.match(lower):
        whole = meant.question.lower().rstrip(" ?.!")
        asked = " ".join(_WITH_TIME.sub(" ", whole).split())
        if len(asked.split()) > 1 and (moved := _at_another_time(lower, whole, meant.day)):
            readings.insert(0, moved)
        if meant.day in (None, "now", "right now") and not DAY.search(lower) and _TODAY.search(meant.question.lower()):
            # "After lunch" after "my next class" means today.
            meant = replace(meant, day=None)
            readings += [f"{_NEXT.sub('', asked)} {lower} today"] if "now" not in lower else []
        readings += [f"{asked} {lower}"] if len(asked.split()) > 1 else []
    if (then := _THEN.search(f" {lower}")) and (day := meant.day or meant.shown):
        on = "" if DAY.fullmatch(day) else "on "
        return [f" {lower}"[: then.start()].strip() + f" {on}{day}" + f" {lower}"[then.end() :], text]
    if (share := _SHARE.search(meant.question.lower())) and _MAY_WRITE.search(lower) and "attendance" not in lower:
        readings.append(f"{lower} with {share[0]} attendance")
    if _OF_A_TERM.search(lower) and not _TERM.search(lower):
        # "Labs" after "ece sem 6 subjects" are those of ECE as well.
        before = meant.question.lower()
        term, degree = _TERM.search(before), _A_MINOR.search(before) or _A_DEGREE.search(before)
        within = " ".join(one[0] for one in (None if _A_DEGREE.search(lower) else degree, term) if one)
        readings += [f"{lower} in {within}", f"{_WHICH_ARE_THE.sub('', lower)} in {within}"] if within else []
    if _BOTH.match(lower) and meant.earlier and "free" in f"{meant.question} {lower}".lower():
        two = [_A_CLASS.search(one.lower()) for one in (meant.earlier[0], meant.question)]
        first, second = (one[0] if one else "my class" for one in two)
        on = "" if not meant.day or DAY.fullmatch(meant.day) else "on "
        readings += [f"when are {first} and {second} both free {on}{meant.day or ''}".strip()] * (first != second)
    since = meant.day or (things[0] if things else "")
    if since and _TILL_THEN.search(lower):
        return [_TILL_THEN.sub(rf"\1 {things[0] if things else since}", lower), text]
    if since and (beside := _DAY_BESIDE.search(lower)):
        side = "before" if beside["last"] or beside["side"] == "before" else "after"
        that_day = f"{lower[: beside.start()]}the day {side} {since}{lower[beside.end() :]}"
        if beside[0] == lower:
            undated = " ".join(_WITH_TIME.sub(" ", meant.question.lower().rstrip(" ?.!")).split())
            that_day = f"{undated} {that_day}"
        return [that_day, text]
    if (more := _WHICH_MORE.match(lower)) and meant.earlier:
        counted = more["what"] or next(iter(_COUNTED.findall(meant.question.lower())), None)
        both = list(dict.fromkeys(next(iter(thing(one)), "") for one in (meant.earlier[0], meant.question)))
        if counted and len(both) == 2 and all(both):
            readings.append(f"which has {more['more']} {counted} {both[0]} or {both[1]}")
    if meant.course and _WHO_TEACHES.match(lower):
        readings.append(f"{lower} {meant.course}")
    if things and _NEEDS.match(lower):
        readings += [f"{lower} for {one}" for one in things[:2]]
    if (which := _WHICH_ARE.match(lower)) and (place := _SOME_PLACE.search(meant.question.lower())):
        noun = re.sub(r"(?<!s)$", "s", "buse" if place[0] == "bus" else place[0])
        readings.append(f"which {noun} {re.sub('^is', 'are', which['state'])}")
    refers = points_back(lower)
    if meant.place and _THERE.search(_LEFT_OUT.sub(" ", lower)):
        # "Where is my next class and how do i get there".
        readings.append(_THERE.sub(meant.place, lower, count=1))
    several_people = next((one for one in things if _SEVERAL_PEOPLE.search(one)), None)
    if refers and several_people and re.search(r"\b(?:they|them|their)\b", lower):
        # A class has two advisors, and "are they free" means both.
        readings.append(_POSSESSIVE.sub(several_people, _PRONOUN.sub(several_people, lower, count=1), count=1))
    if refers:
        people = list(meant.people)
        of_people = _OF_A_PERSON.search(lower) or (people and re.search(r"\b(?:they|them|their)\b", lower))
        named = things
        if _OF_A_PERSON.search(lower):
            named = [one for one in things if _SOMEBODY.search(one)]  # A class is no "he".
        for one in [*people, *named] if of_people else [*named, *people]:
            reading = _POSSESSIVE.sub(one, lower, count=1)
            if of_people and reading != lower and not re.search(r"'s?$", one):
                readings.append(_POSSESSIVE.sub(f"{one}'s", lower, count=1))
            if reading == lower:
                kept_there = _LEFT_OUT.sub(lambda found: found[0].replace("there", "\0"), lower)
                reading = _PRONOUN.sub(one, kept_there, count=1)
                goes = re.search(
                    r"\b(?:go|get|reach|walk|to|from|near|in|at|open|closed?|lives?|works?) there\b", kept_there
                )
                there = f"in {one}" if _A_CLASS.fullmatch(one) else one if goes else f"near {one}"
                reading = _THERE.sub(there, reading, count=1) if reading == kept_there else reading
                reading = reading.replace("\0", "there")
            readings.append(reading)
    elif things and _COMES_BACK.search(lower):
        readings.append(f"{lower} after {things[0]}")
    elif things and _BARE.match(lower):
        noun = re.sub(r"^(?:what|which) (?!is |are )", "", lower)
        noun = re.sub(r"(?<!exam )(?<!question )(?<!paper )(?<!evaluation )\bpattern\b", "exam pattern", noun)
        # "Important topics" after "os syllabus for the mid sem" are those of the course.
        course = [meant.course] if meant.course and _OF_A_COURSE.search(noun) else []
        readings += [f"{noun} {link} {one}" for one in [*course, *things][:2] for link in ("of", "for")]
    elif things and _FRAGMENT.match(lower) and not _ONLY.match(lower):
        if re.search(r"\bdays?\b.*\b(?:left|more|remaining)$", lower):
            until = _DATE_OF.sub(r"\g<of> \g<what>", meant.question.lower().rstrip(" ?.!"))
            readings.append(f"{lower} for {_ITS_DATE.sub('', until).strip()}")
        readings += [f"{lower} {link} {one}" for one in things[:2] for link in ("is", "for")]
        if re.match(r"(?:from where|where from|which stops?)$", lower):
            readings.insert(0, meant.question)  # A bus route is shown with all its stops.
    elif things and _THE_THING.search(lower):
        readings += [
            _THE_THING.sub(f"the {one} ", lower) for one in dict.fromkeys([meant.course or things[0], *things])
        ]
    # "Is he free on friday at 10" goes on with "does he have a class" at the same hour.
    hour = _HOUR.search(meant.question.lower()) if of_a_person(lower) and not _ASKS_WHEN.search(lower) else None
    if (meant.day or hour) and not DAY.search(lower) and not _TIMED.search(lower) and _DAILY.search(lower):
        on = "on " if re.match(r"\d|[a-z]+ \d", meant.day or "") else ""
        when = " ".join(filter(None, (f"{on}{meant.day}" if meant.day else "", hour and hour[0])))
        dated = [_THEN.sub("", f" {reading.rstrip(' ?.!')}").strip() for reading in [*readings, text]]
        readings = [reading if DAY.search(reading) else f"{reading} {when}" for reading in dated] + readings
    if things and _WHAT_TIME.match(lower):
        return [f"{lower} is {one}" for one in things[:2]]  # And not the time of now.
    if not refers:
        links = ("to ", "for ") if re.search(r"\b(?:go|reach|get)$", lower) else ("for ", "of ", "in ")
        links = ("in ", "at ") if re.search(r"\b(?:there|available|served|sold)$", lower) else links
        with_it = [f"{lower} {link}{one}" for one in things[:2] for link in links] if len(lower.split()) <= 9 else []
        readings += [*with_it, text] if _names_nothing(lower) else [text, *with_it]
    return list(dict.fromkeys(readings))


# ---------------------------------------------------------------------------------------------------------------------
# One question about several things


@dataclass(frozen=True)
class Listed:
    """One question for each thing that a message names, with a short label for it."""

    questions: tuple[str, ...]
    labels: tuple[str, ...]


AND = (
    r"(?:\s*(?:,|&|/|\+)\s*(?:and\s+|or\s+)?|\s+(?:and|n|or|vs\.?|versus|as well as)\s+)"
    r"(?:(?:also|for|of|in|the|on)\s+)*"
)
_BETWEEN = re.compile(
    r"\s*,\s*(?:and\s+)?|\s+(?:and|n|&|or|vs)\s+|(?<=[a-z]{2})\s*/\s*(?=[a-z]{2})(?<!tcp/)(?<!and/)(?<!client/)"
)
_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug"
    "|sept?|oct|nov|dec"
)
_DAYS = r"day after tomorrow|today|tomorrow|(?:sun|mon|tues|wednes|thurs|fri|satur)day"
_MID = r"(?:mid[\s-]?(?:sem(?:ester)?|terms?)|midterms?|periodicals?)"
_END = r"(?:end[\s-]?(?:sem(?:ester)?|terms?)|endsems?|finals?)"
_COUNTS = "one|two|three|four|five|six|seven|eight|nine|ten|fifteen"
PERSON = r"(?:dr|prof|mr|mrs|ms)\.?\s+[a-z][a-z.]*(?:\s+(?!(?:and|or|for|on|free|in|both|is|are)\b)[a-z][a-z.]*){0,3}"


DATE = rf"\d{{1,2}}(?:st|nd|rd|th)?(?: of)? (?:{_MONTHS})\b(?: \d{{4}})?|(?:{_MONTHS}) \d{{1,2}}\b(?:,? \d{{4}})?"
# Things of one kind can take each other's place in a question.
_KINDS = (
    DATE,
    DAY.pattern,
    rf"(?:{CODES})[\s-]*[a-h]",
    r"sem(?:ester)?\s*\d|\d(?:st|nd|rd|th) sem(?:ester)?",
    r"unit\s*\d",
    rf"{_MID}|{_END}",
    PERSON,
    r"(?:1st|2nd|3rd|4th|first|second|third|fourth|final) years?",
    _MONTHS,
    CODES,
    r"breakfast|lunch|snacks|dinner",
    r"ab\s?[1-4]|asb",
    r"20[012]\d",
    r"\d{1,2} ?marks?(?: (?:questions?|ones?))?",
)


# What a kind of thing is tied to a question with, when the question names nothing of that kind yet.
_LINKED_BY = (
    (re.compile(r"sem(?:ester)?\s*\d|\d(?:st|nd|rd|th) sem(?:ester)?"), "in "),
    (re.compile(r"unit\s*\d|breakfast|lunch|snacks|dinner|20[012]\d|\d{1,2} ?marks?(?: (?:questions?|ones?))?"), ""),
    (re.compile(rf"(?:{_MONTHS})|ab\s?[1-4]|asb"), "in "),
    (re.compile(r"(?:1st|2nd|3rd|4th|first|second|third|fourth|final) years?|boys|girls|ladies|gents"), "for "),
)


def _items(text: str, start: int, end: int, items: Sequence[str]) -> Listed | None:
    found = list(dict.fromkeys(items))
    if not 2 <= len(found) <= MOST:
        return None
    before = re.sub(r"\bboth\s*$", "", text[:start])
    questions = [" ".join(f"{before}{item}{text[end:]}".split()) for item in found]
    return Listed(tuple(questions), tuple(found))


def _classes(text: str) -> Listed | None:
    behind = r"\b[a-h]\s*sec(?:tion)?\b"
    if found := re.search(rf"{behind}(?:{AND}{behind})+", text):
        return _items(text, *found.span(), [f"section {one}" for one in re.findall(r"\b([a-h])\s*sec", found[0])])
    letter = r"(?:sec(?:tion)?\s*)?[a-h]\b(?!')"
    pattern = rf"\b(?:{CODES})[\s-]*{letter}(?:{AND}(?:(?:{CODES})[\s-]*)?{letter})+"
    if not (found := re.search(pattern, text)):
        pattern = rf"\bsec(?:tion)?s?\s*[a-h]\b(?:{AND}{letter})+"
        if not (found := re.search(pattern, text)):
            return None
        return _items(text, *found.span(), [f"section {one}" for one in re.findall(r"\b([a-h])\b", found[0])])
    items, code = [], ""
    for one in re.finditer(rf"(?:\b({CODES})[\s-]*)?(?:sec(?:tion)?\s*)?\b([a-h])\b", found[0]):
        code = one[1] or code
        items.append(f"{code} {one[2]}")
    return _items(text, *found.span(), items)


def _numbered(text: str) -> Listed | None:
    """Semesters, units and slots: "semester 4 and 5", "4th and 5th semester", "unit 1, 2 and 3"."""
    for word, name in ((r"sem(?:ester)?s?", "semester"), (r"(?:slot|unit|period|module|chapter)s?", "")):
        more = rf"(?:{AND}(?:{word}\s*-?\s*)?\d{{1,2}}\b(?!\s*marks?\b))+"
        if found := re.search(rf"\b{word}\s*-?\s*\d{{1,2}}\b{more}", text):
            called = name or re.match(r"[a-z]+?(?=s?\b)", found[0])[0]  # type: ignore[index]
            return _items(text, *found.span(), [f"{called} {one}" for one in re.findall(r"\d{1,2}", found[0])])
    ordinal = r"\d(?:st|nd|rd|th)?"
    if found := re.search(rf"\b{ordinal}(?:\s+sem(?:ester)?)?(?:{AND}\d(?:st|nd|rd|th)(?:\s+sem(?:ester)?s?)?)+", text):
        if "sem" in found[0]:
            return _items(text, *found.span(), [f"semester {one}" for one in re.findall(r"\d", found[0])])
        after = re.match(r"\s+(sem(?:ester)?s?|years?)\b", text[found.end() :])
        if after:
            word = "semester" if after[1].startswith("sem") else "year"
            items = [f"{one} {word}" for one in re.findall(ordinal, found[0])]
            return _items(text, found.start(), found.end() + after.end(), items)
    return None


def _years(text: str) -> Listed | None:
    """ "First and second years"."""
    order = r"(?:1st|2nd|3rd|4th|first|second|third|fourth|final)"
    found = re.search(rf"\b{order}(?:\s+years?)?(?:{AND}{order}(?:\s+years?)?)*{AND}{order}\s+years?\b", text)
    if not found:
        return None
    return _items(text, *found.span(), [f"{one} year" for one in re.findall(rf"\b{order}\b", found[0])])


def _named(pattern: str, text: str, tail: str = "") -> Listed | None:
    """A list of names of one kind. The tail is a word that may stand after each of them or only after the last."""
    after = rf"(?:\s+(?:{tail})\b)?" if tail else ""
    found = re.search(rf"\b(?:{pattern})\b{after}(?:{AND}(?:{pattern})\b{after})+", text)
    if not found:
        return None
    items = re.findall(rf"\b(?:{pattern})\b", found[0])
    closing = re.search(rf"\s+(?:{tail})$", found[0]) if tail else None
    end = found.end() - (len(closing[0]) if closing else 0)
    return _items(text, found.start(), end, items)


def _weeks(text: str) -> Listed | None:
    found = re.search(rf"\b(this|next|coming)(?: (week|month))?{AND}(this|next|coming|following) (week|month)\b", text)
    if not found:
        return None
    return _items(text, *found.span(), [f"{found[1]} {found[2] or found[4]}", f"{found[3]} {found[4]}"])


def _clocks(text: str) -> Listed | None:
    """ "Is he free at 2 or 3"."""
    found = re.search(rf"\bat {_CLOCK}(?:{AND}(?:at )?{_CLOCK})+(?![\w:]| ?(?:marks?|classes|labs?|credits?)\b)", text)
    if not found:
        return None
    return _items(text, *found.span(), [f"at {one.strip()}" for one in re.findall(_CLOCK, found[0])])


def _marks(text: str) -> Listed | None:
    count = rf"(?:\d{{1,2}}|{_COUNTS})"
    found = re.search(rf"\b{count}(?:[\s-]*marks?)?(?:{AND}{count})*{AND}{count}[\s-]*marks?\b", text)
    if not found:
        return None
    return _items(text, *found.span(), [f"{one} mark" for one in re.findall(rf"\b{count}\b", found[0])])


def _alike(text: str) -> Listed | None:
    """ "Unit 1 of os and unit 2 of daa": what stands after "and" begins like something before it."""
    pieces = [piece for piece in map(str.strip, _BETWEEN.split(text)) if piece]
    if not 2 <= len(pieces) <= MOST:
        return None

    def shape(words: Sequence[str]) -> list[str]:
        return ["#" if re.fullmatch(rf"\d+(?:st|nd|rd|th)?|{_COUNTS}", word) else word for word in words]

    first = pieces[0].split()
    opening = shape(pieces[1].split())[:2]
    if not opening or opening[0] in _SMALL:
        return None
    size = 2 if opening[0] == "#" else 1
    places = [n for n in range(len(first)) if shape(first)[n : n + size] == opening[:size]]
    if not places or any(shape(piece.split())[:size] != opening[:size] for piece in pieces[1:]):
        return None
    frame = " ".join(first[: places[-1]])
    whole = [" ".join(first[places[-1] :]), *pieces[1:]]
    return Listed(tuple(f"{frame} {one}".strip() for one in whole), tuple(whole))


_SMALL = set(
    "of for in on from to at with by about is are was were do does did has have the a an my our i you we and between "
    "both when where what which who whom how much many can will there any all me it".split()
)
# These belong together although an "and" stands between them.
_ONE_NAME = re.compile(
    r"\b(?:questions? and answers?|pros and cons|dos and donts|date and (?:time|venue|place)"
    r"|time and (?:date|venue|place)|when and where|where and when|how and why|again and again|both)\b"
)


# "Which is closer to ab3, the library or the canteen" is one question, and so is "does os have more credits than daa".
_CHOICE = re.compile(
    r"\b(?:closer|closest|nearer|nearest|farther|cheaper|cheapest|costlier|better|best|easier|easiest|harder|hardest"
    r"|tougher|toughest|more|most|less|least|fewer|earlier|later|first|bigger|biggest|longer|shorter|faster|same)\b.*"
    r"\b(?:or|vs|versus|than)\b"
    # "Is attendance 75 or 70 percent".
    r"|^(?:is|are|does|do)\b.*\b\d+ ?(?:%|percent)? or \d+ ?(?:%|percent|marks|credits|days|hours)"
)
_EVERY_DAY = re.compile(
    r"\b(?:class(?:es)?|time ?table|schedule|periods?|labs|mess|menu|breakfast|lunch|dinner|snacks|teachers? free"
    r"|free (?:slots?|hours?|time|periods?))\b"
)
_WHEN = re.compile(rf"{DAY.pattern}|{_TIMED.pattern}|\b(?:next|first|last|every|weekly) ")
_LAST_DAY = re.compile(rf" (?:on |for )?(?:{DAY.pattern})$")
_VERB = re.compile(r"^(?:teaches|takes|handles|teach|take|handle|has|have|is|are) ")


def _shorts(text: str, short: Iterable[str]) -> Listed | None:
    """ "Os daa coa credits" and "os/daa/coa teachers" with the short names of the reader's own courses."""
    known = "|".join(sorted(map(re.escape, short), key=len, reverse=True))
    if not known:
        return None
    found = re.search(rf"\b(?:{known})\b(?:(?:{AND}|\s+)(?:{known})\b)+", text)
    return _items(text, *found.span(), re.findall(rf"\b(?:{known})\b", found[0])) if found else None


def typed(text: str, short: Iterable[str] = ()) -> Iterator[Listed]:
    """The lists whose things can be told by their form, such as classes, semesters, units, months and people."""
    lower = " ".join(text.lower().split())
    papers = r"papers?|exams?|questions?|pyqs?"
    readers = (
        _classes,
        lambda one: _shorts(one, short),
        _numbered,
        _years,
        _weeks,
        _clocks,
        _marks,
        lambda one: _named(rf"{_MID}|{_END}", one, papers),
        lambda one: _named(PERSON, one),
        lambda one: _named(_MONTHS, one),
        lambda one: _named("breakfast|lunch|snacks|dinner", one),
        lambda one: _named(rf"(?:{CODES})(?![\s-]*[a-h]\b)", one),
        _alike,
        lambda one: _named(_DAYS, one),
    )
    for read in readers:
        if found := read(lower):
            yield found


def named_last(text: str) -> Iterator[Listed]:
    """ "Syllabus and pyqs os": the course is named once, and without an "of"."""
    lower = " ".join(re.sub(r"[?!]", " ", text.lower()).split())
    *first, last = (piece.strip() for piece in _BETWEEN.split(lower))
    if first and all(map(_BARE.match, first)) and _NAMED_LAST.match(last) and (of := at_the_end(last)):
        asked = [*first, last.removesuffix(of).strip()]
        yield Listed(tuple(f"{one} of {of}" for one in asked), tuple(asked))


def untyped(text: str) -> Iterator[Listed]:
    """Divisions of "phone number of security and ambulance". The shared words can stand before or after the list."""
    lower = " ".join(re.sub(r"[?!]", " ", text.lower()).split())
    if _ONE_NAME.search(lower) or _CHOICE.search(lower):
        return
    told = re.match(rf"(?P<noun>{_NOUN}) (?P<of>(?:of|for) .+?) (?:and|&|n) (?P<more>.+)$", lower)
    if told and _BARE.match(told["more"]):
        # "Syllabus of os and textbooks".
        both = f"{told['noun']} {told['of']}", f"{told['more']} {told['of']}"
        yield Listed(both, (both[0], told["more"]))
    # "My classes and the mess menu tomorrow" means tomorrow for both.
    if (day := _LAST_DAY.search(lower)) and not DAY.search(lower[: day.start()]):
        for one in untyped(lower[: day.start()]):
            yield Listed(tuple(f"{question}{day[0]}" for question in one.questions), one.labels)
        return
    pieces = [piece.split() for piece in _BETWEEN.split(lower)]
    if not 2 <= len(pieces) <= 4 or not all(pieces):
        return
    first, last = pieces[0], pieces[-1]
    if last[0] in _SMALL:
        # "Is the library open on pongal and on sunday", "who is the dean and the principal".
        for place in [n for n, word in enumerate(first) if word == last[0]][::-1]:
            whole = [" ".join(first[place:]), *(" ".join(piece) for piece in pieces[1:])]
            yield Listed(tuple(f"{' '.join(first[:place])} {one}".strip() for one in whole), tuple(whole))
    start = max((n for n, word in enumerate(first) if word in _SMALL), default=-1) + 1
    end = next((n for n, word in enumerate(last) if word in _SMALL), len(last))
    if start == len(first) or end == 0:
        return
    for before, after in ((0, 0), (0, 1), (1, 0), (0, 2), (1, 1)):
        left, right = start + before, end - after
        if left >= len(first) or right < 1:
            continue
        frame, tail = " ".join(first[:left]), " ".join(last[right:])
        items = [" ".join(first[left:]), *(" ".join(piece) for piece in pieces[1:-1]), " ".join(last[:right])]
        if tail and items[0].endswith(f" {tail}"):
            continue  # "Revaluation rules and attendance rules" says the shared word twice already.
        labels = tuple(_VERB.sub("", item) or item for item in items)
        yield Listed(tuple(" ".join(f"{frame} {item} {tail}".split()) for item in items), labels)


_LINKED = re.compile(r"^(?:its|their|his|her) \w|\w (?:of|for|about|with) (?:the |my |our )?\w")
_PLACED = re.compile(r"\w (?:in|on|from|to|at) (?:the |my |our )?\w")


def phrases(text: str) -> tuple[list[str], bool]:
    """Requests without a verb, and whether each says for itself what it is about.

    "Textbooks for os and past papers of daa" and "syllabus of os and its credits" do, "library timings and fine for
    late books", "contact of the dean and cse chairperson" and "price of tea and coffee in sopanam" may share a word.
    """
    lower = " ".join(re.sub(r"[?!]", " ", text.lower()).split())
    pieces = [piece.strip() for piece in _BETWEEN.split(lower)]
    if not 2 <= len(pieces) <= MOST or _ONE_NAME.search(lower) or _CHOICE.search(lower):
        return [], False
    if any(len(piece.split()) < 2 and not _BARE.match(piece) for piece in pieces):
        return [], False
    first, *later = pieces

    def whole(piece: str) -> bool:
        placed = _PLACED.search(piece) and (_PLACED.search(first) or not _LINKED.search(first))
        return piece.split()[0] not in _SMALL and bool(_LINKED.search(piece) or placed)

    alone = all(whole(piece) or _BARE.match(piece) for piece in later)
    says = _LINKED.search(first) or _PLACED.search(first) or _QUESTION.match(first) or _OWNER.match(first)
    return pieces, alone and bool(says)


def shared_day(first: str, last: str) -> str:
    """ "My classes and the mess menu tomorrow": the day of the last question, when it holds for the first as well."""
    asked, closing = (" ".join(re.sub(r"[?!.]", " ", one.lower()).split()) for one in (first, last))
    day = _LAST_DAY.search(closing)
    if day is None or len(closing.split()) < 2 or not _EVERY_DAY.search(asked) or _WHEN.search(asked):
        return ""
    return day[0].strip()


# "Compare the syllabus of os and coa" and "difference between cgpa and sgpa": the records may say something of each.
_SIDE_BY_SIDE = re.compile(
    r"^(?:(?:what|tell me|show me|explain|give me)(?: is| are)? )?(?:the |a )*(?:(?:main |major )?differences?"
    r"|comparison|compare|contrast|differentiate)(?: (?:the|between|of|in|among))* "
)
_IN_RECORDS = re.compile(
    r"\b(?:syllabus|credits?|exams?|rules?|fees?|fines?|timings?|prices?|papers?|pyqs?|electives?|books?|menus?"
    r"|class(?:es)?|time ?tables?|holidays?|bus(?:es)?|routes?|attendance|grades?|[cs]gpa|regulations?|curriculum"
    r"|outcomes?|marks|prerequisites?|hours|rooms?|labs?|units?|minor|honou?rs|library|hostels?)\b"
)


def each_of(text: str) -> Iterator[Listed]:
    """A comparison taken apart, for things that the records describe one by one."""
    lower = " ".join(re.sub(r"[?!]", " ", text.lower()).split())
    if not (asks := _SIDE_BY_SIDE.match(lower)) or not _IN_RECORDS.search(lower[asks.end() :]):
        return
    for one in untyped(re.sub(r"\s(?:vs\.?|versus|with|to)\s", " and ", lower[asks.end() :])):
        yield one
        yield Listed(tuple(f"what is {question}" for question in one.questions), one.labels)


# ---------------------------------------------------------------------------------------------------------------------
# Whether one answer says what the others say


_FACT = re.compile(
    r"\*\*(.+?)\*\*|(?<=\|)([^|\n]+)(?=\|)|\b((?:sun|mon|tues|wednes|thurs|fri|satur)day)\b"
    r"|(\u20b9\s?\d+|\b\d{1,2}[:.]\d{2}\b|\b\d{2}[a-z]{2,4}\d{3}\b|\b\d{2,}\b)",
    re.IGNORECASE,
)


_OPENING = re.compile(r"\b[A-Z][\w.&-]*(?: \d+)?|\b[a-z]+ \d+\b")


def facts(answer: str) -> set[str]:
    """The names, times and numbers that an answer gives. What its first line is about counts as well."""
    text = re.sub(r"\s*\[\d+\]", "", answer)
    found = [next(filter(None, one.groups()), "") for one in _FACT.finditer(text)]
    # The same date for second and for third years is said about both.
    found += re.findall(r"\b(?:first|second|third|fourth|final) year(?=s?\b)", text.lower())
    found += _OPENING.findall(text.strip().split("\n")[0])
    return {" ".join(one.lower().split()).rstrip(".") for one in found if re.search(r"\w", one)}


def covers(answer: str, others: Iterable[str]) -> bool:
    """Nothing that the answers to the parts say is left out of the answer to the whole."""
    said = " ".join(re.sub(r"\s*\[\d+\]|\*\*", "", answer).lower().split())
    return all(fact in said for other in others for fact in facts(other))
