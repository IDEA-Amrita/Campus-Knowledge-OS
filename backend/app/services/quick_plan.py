"""Understands plain questions without a language model, whose free allowance is about a hundred questions a day.

Every word has to be accounted for. Anything else goes to the planning model, so a clever question is never
answered as if it were a simple one.
"""

import re
from typing import Any

from app.schemas.chat import Lookup
from app.services.lookup_service import FINAL_PROJECT
from app.services.programmes import ALIASES, SHORT_CODES, year_of_study

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8}
_NAMES = {name.lower(): name for name in ALIASES} | {short.lower(): code for short, code in SHORT_CODES.items()}
# Programmes that are only in the class timetables, under the codes printed there.
_NAMES |= {code.lower(): code for code in "ACSS AEL ASDA ATE BME DAS DLS EBS FSN MFA PHY SCE VLD".split()}
_NAMES |= {code.lower(): code for code in "MSW BSW EAC CPSS AARS QT".split()} | {"btech-are": "ARE"}


class _Codes(dict[str, str]):
    """A code such as "mtech-vlsi-design" is written by programmes.with_codes and stands for itself."""

    def __missing__(self, name: str) -> str:
        return name.upper()


_NAMES = _Codes(_NAMES)
# "are" is a word far more often than Automation and Robotics Engineering.
_CODES = "|".join(sorted(_NAMES.keys() - {"are"}, key=len, reverse=True))
_CODES = rf"(?:mtech|imsc|msc|bsc|ma|ba|pgd|minor)(?:-[a-z]{{2,12}})+|{_CODES}"
_PROGRAMME = re.compile(rf"\b({_CODES})(?:[\s-]*(?:sec(?:tion)?\s*)?([a-h]))?\b")
_SECTION = re.compile(r"\bsec(?:tion)?\s*-?\s*([a-h])\b|\b([a-h])\s*sec(?:tion)?\b")
_SEMESTER = re.compile(
    r"\bsem(?:ester)?\s*-?\s*([1-8]|viii|vii|vi|iv|v|iii|ii|i)\b|\b([1-8])\s*(?:st|nd|rd|th)?\s*sem(?:ester)?\b|\bs([1-8])\b"
)
PROGRAMME, SECTION, SEMESTER, NAMES, CODES = _PROGRAMME, _SECTION, _SEMESTER, _NAMES, _CODES


def number_of(value: str) -> int:
    """4 for "4" and "iv"."""
    return _ROMAN.get(value) or int(value)


def semester_in(text: str) -> int | None:
    found = _SEMESTER.search(text)
    value = next(filter(None, found.groups())) if found else None
    return number_of(value) if value else None


_DAY = re.compile(
    r"\b(?:sun|mon|tue|wed|thu|fri|sat)(?:day|s|sday|nesday|r|rs|rsday|urday)?s?\b|\b(?:today|tomorrow|tomorow|tmrw|tmr|tmw)\b"
)
CLOCK = _CLOCK = r"(\d{1,2}(?:[:.]\d{2})?(?:\s*[ap]\.?m\b\.?)?)"
_TIMES = (("after", re.compile(rf"\bafter\s+{_CLOCK}")), ("before", re.compile(rf"\bbefore\s+{_CLOCK}")))
# What settle() reads by itself: slot numbers, "at 3", "2nd year" and "which sections".
_SETTLED = re.compile(
    rf"\bslot\s*\d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)\s+(?:slot|hour|period)\b|\bat\s+{_CLOCK}"
    r"|\b(?:which|what|any|all)(?: \w+)? (?:sec|secs|sections?|sessions?)\b"
)
_YEAR = re.compile(r"\b(?:[1-5]\s?(?:st|nd|rd|th)|first|second|third|fourth|final|fifth)[\s-]+years?\b")
YEAR = _YEAR
_EXAMS = (
    ("missed_midterm", re.compile(r"\bmissed\s+mid[\s-]*(?:term|sem(?:ester)?)?s?\b")),
    ("midterm", re.compile(r"\bmid[\s-]*(?:terms?|sems?|semesters?)\b|\bmids?\b")),
    ("end_semester", re.compile(r"\bend[\s-]*(?:sems?|semesters?)\b")),
)
_CUES = (
    ("contact", re.compile(r"\b(?:how (?:can|do) (?:i|we) )?contact\b|\b(?:email|phone)(?: (?:id|number))?\b")),
    (
        "faculty",
        re.compile(
            r"\bwho(?:'?s| is)?\s+(?:teach(?:es|ing)?|handl(?:es|ing)|tak(?:es|ing))\b"
            r"|\b(?:faculty|teacher|sir|mam)\b"
        ),
    ),
    ("prerequisites", re.compile(r"\bpre-?\s?requisites?\b|\bprereqs?\b")),
    (
        "textbooks",
        re.compile(r"\b(?:text\s?-?books?|reference books?|(?:prescribed |recommended )?books?|references)\b"),
    ),
    (
        "syllabus",
        re.compile(
            r"\bsyllabus\b|\bsyllabi\b|\btopics?\b|\bportions?\b|\b(?:contents?|covered)\b"
            r"|\bwhat (?:do (?:they|we|you) (?:teach|learn|study)|is taught)\b"
        ),
    ),
    ("outcomes", re.compile(r"\bcourse outcomes?\b|\boutcomes\b")),
    ("objectives", re.compile(r"\b(?:course )?objectives?\b")),
    (
        "evaluation",
        re.compile(r"\b(?:evaluation|assessment)(?: (?:pattern|scheme|method))?\b|\bmarks? split(?: ?up)?\b"),
    ),
    ("credits", re.compile(r"\bcredits?\b|\bl-?t-?p(?:-?c)?\b|\b(?:which|what) sem(?:ester)?\b")),
    ("exams", re.compile(r"\bexam(?:ination)?s?\b")),
    ("subjects", re.compile(r"\b(?:subjects|courses)\b")),
    (
        "timetable",
        re.compile(
            r"\btime\s?tables?\b|\bclass(?:es)?\b|\blab(?:oratory|s)?\b|\bfree\b|\bslots?\b"
            r"|\bhours?\b|\bhrs\b|\brooms?\b|\bvenues?\b"
        ),
    ),
)
_PLAIN = set(
    "a about all am and any are at can day days date dates did do does for from give has have having how i in is it "
    "know list many me my need no not of on our ours out please pls plz show tell that the total their them there "
    "these they this time timing timings to us want was we what whats when whens where which will with you "
    "follow follows followed prescribed".split()
)
_COURSE_PARTS = {"textbooks", "syllabus", "outcomes", "objectives", "evaluation"}
_UNIT = re.compile(r"\b(?:unit|module)\s*-?\s*([1-9]|viii|vii|vi|iv|v|iii|ii|i)\b")
_CLASS = ("degree", "programme", "section", "semester")


_LIST_NOTICES = re.compile(
    r"(?:(?:are there |is there )?any |show |list |give |tell |see |what are |what's |whats )?(?:me )?(?:all )?"
    r"(?:the |my )?(?:(?:new|newest|latest|recent|current|active|upcoming|important|open|pending) )?"
    r"(?:notices?|circulars?|announcements?|deadlines|due dates)"
    r"(?: (?:for me|now|today|this week|this month|right now))?"
)
_TEACHES = re.compile(
    r"(?:in )?(?:which|what) (?:courses?|subjects?|paper) (?:is |are |will |do |does |can )?(?:i |we )?"
    r"(?:teach(?:es)?|cover(?:s)?|includes?|has|have|deals? with|learn(?:s)?|study|contains?)(?: about)? (?P<topic>.+?)"
    r"(?: taught| covered)?"
)
_TAUGHT = re.compile(
    r"(?:in )?(?:which|what) (?:courses?|subjects?|paper) (?:is|are|will) (?P<topic>.+?) "
    r"(?:be )?(?:taught|covered)(?: in)?"
)
_PERMISSION = re.compile(
    r"(?:can|could|may) (?:i|we|students?|one) (?:take|do|study|choose|opt(?: for)?|register for|enrol(?:l)? in) "
    r"(?P<course>.+?) (?:without|before) .+"
)
_PAPERS = re.compile(
    r"\b(?:pyqs?|p\.y\.q|(?:previous|prev|past|last|old)[\s-]*(?:years?'?s?)?[\s-]*(?:exam )?"
    r"(?:questions?(?: ?papers?)?|papers?|qps?)|question ?papers?|qps?|(?<=sem )papers?|(?<=semester )papers?"
    r"|(?<=term )papers?|(?<=exam )papers?|(?<=\b20\d\d )(?:questions?|papers?)|(?<=sem )questions?"
    r"|(?<=semester )questions?|(?<=term )questions?)\b"
)
# Asking about the papers, and not for questions from them.
_ABOUT_PAPERS = re.compile(r"\b(?:who|how|when|why|pattern|leak\w*|model|format|difficult|easy|valuation|scheme)\b")
# These want a lesson, advice or a count and not a list of questions.
_MORE_THAN_A_LIST = re.compile(
    r"\b(?:teach\w*|explain\w*|learn\w*|understand\w*|help\w*|stud(?:y|ying)|prepar\w*|revis\w*|us(?:e|ing)|through"
    r"|solv\w*|solutions?|answers?|practi[cs]e|quiz\w*|mock|mcqs?|similar|like|important|imp|repeat\w*|frequent\w*"
    r"|most|often|usually|likely|expect\w*|predict\w*|unit[\s-]*wise|topic[\s-]*wise|each|every|marks?|then|so|because"
    r"|if|should|must|best|good|enough|only|not|no|don'?t|without|between|vs|versus|and then|summar\w*|notes?)\b"
)
_PAPER_WORDS = re.compile(
    r"(?<!- )\b(?:show|give|get|find|see|list|want|need|have|share|send|tell|search|me|us|i|you|can|could|do|does|is"
    r"|are|was|were|there|any|all|some|the|a|an|please|pls|plz|what|which|came|come|asked|ask|exams?|on|about|from"
    r"|regarding|related to|with|subject|course|topics?|questions?)\b"
)
_FINAL_PROJECT = re.compile(r"\b(?:final[\s-]+year|major|main|capstone) projects?\b")
# Only the B.Tech programmes have short codes, so "mtech ai" must not be read as B.Tech AI.
_OTHER_DEGREE = re.compile(r"\b(?:m\.?\s?tech|i?m\.?\s?sc|b\.?\s?sc|b\.?a|m\.?a|ph\.?d|integrated)\b(?!-)")
# A programme written out at the end, where it can't be part of a course name.
_WRITTEN_OUT = re.compile(r"\b(mechanical|chemical|aerospace|computer science)(?: engineering)?(?=(?: 20\d\d)?\W*$)")
_SHORT = {"mechanical": "mech", "chemical": "chem", "aerospace": "aero", "computer science": "cse"}


_LEARNING = re.compile(r"\b(?:machine|deep|reinforcement|statistical|federated)[\s-]+learning\b")

_QUESTIONS = r"(?:questions?|qns?|qs|pyqs?)"
_ASKED_FOR = (
    r"(?:(?:please |pls |can you |could you )?(?:give|show|get|list|find|tell|send|i want|i need|want|need|what are)"
    r"(?: me| us)? )?(?:the |all |some |any |few |a few )*"
)
_IMPORTANT_IN = re.compile(
    rf"{_ASKED_FOR}(?:most )?(?:important|imp|repeated|frequently asked|frequent|asked|expected)"
    rf" (?:topics?|{_QUESTIONS}|chapters?|units?) (?:of|for|in|from) (?P<course>.+)"
)
_UNIT_QUESTIONS = re.compile(
    rf"{_ASKED_FOR}(?:unit|module)[\s-]*(?P<unit>[1-9]|viii|vii|vi|iv|v|iii|ii|i) {_QUESTIONS}"
    r" (?:of|for|in|from|on) (?P<course>.+)"
)
_MARK_QUESTIONS = re.compile(
    rf"{_ASKED_FOR}(?P<marks>\d{{1,2}}|two|five|ten)[\s-]*marks? {_QUESTIONS} (?:of|for|in|from|on) (?P<course>.+)"
)
_ON_A_TOPIC = re.compile(
    rf"(?:i want|i need|give me|show me|find me|get me|want|need) (?:the |all |some |any |few |a few )*{_QUESTIONS}"
    r" (?:from|on|about|regarding|of) (?P<topic>.+)"
    rf"|{_QUESTIONS} (?:from|on|about) (?P<within>.+ (?:in|of|from) .+)"
)
# The course is not named, or more than a list of past questions is wanted.
_NOT_A_COURSE = re.compile(
    r"\b(?:it|this|that|them|these|those|same|my|our|each|every|exams?|tests?|tomorrow|today|evals?|quiz\w*|with"
    r"|and then|answers?|solutions?|solve\w*|teach|explain|practi[cs]e|mcqs?|similar|marks?|unit|module|sem|semester"
    r"|topics?|subjects?|courses?|now|please|pls|if|because|so|not|without)\b|[,;?!]"
)
_COUNTED = {"two": 2, "five": 5, "ten": 10}


def _from_a_course(text: str) -> Lookup | None:
    """ "Unit 2 questions from dbms", "10 mark questions of os" and "important topics for daa"."""
    exam: dict[str, Any] = {}
    for kind, pattern in _EXAMS[1:]:
        if pattern.search(text):
            exam, text = {"exam_type": kind}, " ".join(pattern.sub(" ", text).split())
    found: dict[str, Any]
    if match := _IMPORTANT_IN.fullmatch(text):
        found = {"about": "important_topics", "course": match["course"]}
    elif match := _UNIT_QUESTIONS.fullmatch(text):
        found = {"unit": _ROMAN.get(match["unit"]) or int(match["unit"]), "course": match["course"]}
    elif match := _MARK_QUESTIONS.fullmatch(text):
        found = {"marks": _COUNTED.get(match["marks"]) or int(match["marks"]), "course": match["course"]}
        if unit := _UNIT.match(match["course"]):
            found["unit"] = _ROMAN.get(unit[1]) or int(unit[1])
            found["course"] = re.sub(r"^\s*(?:of|in|from|for)\b", "", match["course"][unit.end() :]).strip()
    elif match := _ON_A_TOPIC.fullmatch(text):
        found = {
            "query": match["topic"] or match["within"]
        }  # The papers know where the topic ends and the course begins.
    else:
        return None
    name = str(found.get("course") or found.get("query") or "")
    if not name or _NOT_A_COURSE.search(name) or len(name.split()) > 14:
        return None
    return Lookup(tool="papers", **found, **exam)


def _papers(text: str) -> Lookup | None:
    """ "dbms 2022 question paper" and "previous year questions on deadlocks in os"."""
    said = _LEARNING.sub(" ", text)
    if not _PAPERS.search(text) or _ABOUT_PAPERS.search(text) or _MORE_THAN_A_LIST.search(said):
        return None
    text = _PAPERS.sub(" ", text)
    found: dict[str, Any] = {}
    for exam, pattern in _EXAMS[1:]:
        if pattern.search(text):
            found["exam_type"], text = exam, pattern.sub(" ", text)
    if year := re.search(r"\b(19[89]\d|20[0-4]\d)\b", text):
        found["paper_year"], text = int(year[1]), text.replace(year[0], " ")
    if unit := _UNIT.search(text):
        found["unit"], text = _ROMAN.get(unit[1]) or int(unit[1]), text.replace(unit[0], " ")
    rest = " ".join(re.findall(r"[a-z0-9&+#/'-]+", _PAPER_WORDS.sub(" ", text)))
    for word in rest.split():
        code = SHORT_CODES.get(word.upper(), word.upper())
        # "AI" and "cyber security" are more often the course than the branch.
        if code in ALIASES and word not in ("ai", "cyber"):
            found["programme"], rest = code, " ".join(re.sub(rf"\b{word}\b", " ", rest).split())
            break
    rest = re.sub(r"^(?:(?:in|of|for)\s+)+|(?:\s+(?:in|of|for))+$", "", rest)
    if re.search(r"\b(?:it|that|this|them|these|those|same)\b", rest):
        return None  # What was talked about, which only the conversation says.
    if len(rest.split()) > 8:
        return None
    return Lookup(tool="papers", query=rest or None, **found)


def _whole_question(text: str) -> Lookup | None:
    """Questions with one clear shape, whatever course or topic they name."""
    plain = text.strip(" ?.!")
    if papers := _papers(plain):
        return papers
    if asked := _from_a_course(plain):
        return asked
    if _LIST_NOTICES.fullmatch(plain):
        return Lookup(tool="notices")
    if match := _TAUGHT.fullmatch(plain) or _TEACHES.fullmatch(plain):
        topic, programme = match["topic"], None
        if named := re.search(rf"\s+(?:in|for|of)\s+({_CODES})$", topic):
            topic, programme = topic[: named.start()], _NAMES[named[1]]
        # A longer phrase is a question of its own, such as one about a semester or about marks.
        if len(topic.split()) <= 4 and not re.search(r"\d|\b(?:credits?|labs?|sem\w*|marks?|exams?)\b", topic):
            return Lookup(tool="courses", topic=topic, programme=programme)
    if match := _PERMISSION.fullmatch(plain):
        course = re.sub(r"^the | (?:course|subject|elective)$", "", match["course"])
        return Lookup(tool="courses", course=course, about="prerequisites")
    return None


_ELECTIVES = re.compile(r"\b(?:(professional|open|free) )?electives?\b|\bpes\b")
_LANGUAGES = re.compile(
    r"(?<!programming )\b(?:(?:indian|foreign|regional) )?languages? (?:courses?|subjects?|papers?|options?|list)\b"
    r"|\b(?:indian|foreign|regional) languages\b"
    r"|\blanguages? (?:can|do|could) (?:i|we) (?:learn|study|take|choose|pick)\b"
    r"|\blanguages? (?=(?:are|is) (?:there|offered|available)\b)"
)
# These ask about a circular, a rule or one course, not for a list.
_NOT_A_LIST = re.compile(
    r"\b(?:chang\w*|last|dates?|when|regist\w*|drop|switch|how|why|credits?|is|can|should|must|who|class|exams?"
    r"|time\s?tables?|slots?|today|tomorrow|syllabus|books?|best|easy|easiest|suggest\w*|recommend\w*|vs|or|not"
    r"|without)\b"
)
_ELECTIVE_FILLER = set(
    """next coming upcoming take pick
    available offered offer related relating regarding under based field fields area areas domain stream option
    options choose take taken there students student course courses subjects regulation batch get some every
    btech""".split()
)


_MINE = re.compile(
    r"(?:(?:when|what|whats|what's|tell|show|give|get|is|are|will|do|does|i|me|we|us|have|the|my|our|next|upcoming|coming"
    r"|please|pls|start|starts|begin|begins|be|there|any|this|semester|sem|for|of|date|dates|day|schedule|time ?table"
    r"|timings?|exams?|examinations?|mid[ -]?(?:terms?|sems?)|mids?|end[ -]?(?:sems?|semesters?)|full|details?) ?)+"
)
_MY_CLASSES = re.compile(
    r"(?:(?:show|give|tell|what(?:'s| is)?|me|see|is) )*(?:my|our) (?:class )?(?:time ?table|schedule)"
)
_MY_ADVISOR = re.compile(
    r"(?:who(?:'s| is)? |contact |email of |tell me )*(?:my |our |the )"
    r"(?:class|faculty|batch) advis[eo]r(?: contact| email)?"
)


_DEGREE_CREDITS = re.compile(
    r"(?:(?:what|how many|is|are|the|do|does|i|we|you|tell me|of|my) )*"
    r"(?:(?:minimum|min|total|overall|required|number of) )*credits? "
    r"(?:(?:is|are|do|does|i|we|you|have|to|need|needed|required|in total|for|in|of|the|my|a|earn|there|whole|entire"
    r"|full|complete|all) )*"
    r"(?:graduate|graduation|pass(?: out)?|(?:4|four|all) years"
    r"|(?:complete |finish |get )?(?:the |my |a )?(?:degree|b\.?\s?tech(?: degree)?"
    r"|course|programme|program))"
    rf"(?: (?:in |for |of )?(?P<programme>{_CODES}))?(?: (?P<year>20[12]\d)(?: (?:batch|regulation))?)?"
)


# "Does cse have 162 credits" and "how many credits are there in total".
_CREDITS_IN_ALL = re.compile(
    rf"(?:does|do|is|has) (?:the )?(?P<programme>{_CODES})(?: (?:degree|programme|course|b\.?\s?tech))? "
    r"(?:have |has |need )?(?:a total of |total )?\d{2,3} credits(?: in (?:total|all))?"
    r"|how many credits (?:are there|do (?:i|we) (?:have|need)|is there)(?: (?:in|for) (?:the )?(?P<of>"
    rf"{_CODES}))? (?:in total|in all|totally|altogether|overall)"
)


def _degree_credits(text: str) -> Lookup | None:
    """ "Minimum credits to graduate"."""
    if known := _CREDITS_IN_ALL.fullmatch(text.strip(" ?.!")):
        code = known["programme"] or known["of"]
        return Lookup(tool="courses", about="total_credits", programme=_NAMES[code] if code else None)
    asked = _DEGREE_CREDITS.fullmatch(text.strip(" ?.!"))
    if not asked:
        return None
    programme, year = asked["programme"], asked["year"]
    return Lookup(
        tool="courses",
        about="total_credits",
        programme=_NAMES[programme] if programme else None,
        regulation_year=int(year) if year else None,
    )


_DAY_WORDS = set(
    """a about after all am and any are at be begin begins class classes college come coming current currently day do
    does end ends finish finishes first for free get gets got have having hour hours how i in is it lab laboratory labs
    last lecture lectures leave leaves long me my next no now of on our over period periods please pls right room s
    schedule show start starts tell the there this till timetable to until upcoming us we what whats when which will
    with get's what's when's i'm""".split()
)
_DAY_CUE = re.compile(r"\b(?:class(?:es)?|labs?|laboratory|lectures?|hours?|periods?|free|college|timetable)\b")
_MOMENT = re.compile(
    r"\b(?:now|currently|current|next|first|last|free|start|starts|begin|begins|end|ends|over|finish)\b"
)


def _my_day(text: str) -> Lookup | None:
    """ "What is my next class", "am I free tomorrow afternoon" and "last hour on friday", of the reader's own class."""
    plain = text.strip(" ?.!")
    days = _DAY.search(plain)
    rest, found = _DAY.sub(" ", plain), dict[str, Any]()
    for name, pattern in _TIMES:
        if clock := pattern.search(rest):
            found[name], rest = Lookup.clock(clock[1]), pattern.sub(" ", rest)
    rest = _SETTLED.sub(" ", rest) if re.search(rf"\bat\s+{_CLOCK}|\b\d(?:st|nd|rd|th) (?:hour|period)", rest) else rest
    for name, start in (("afternoon", "after"), ("morning", "before")):
        if re.search(rf"\b{name}\b", rest):
            found[start], rest = "13:00", rest.replace(name, " ")
    if set(re.findall(r"[a-z0-9']+", rest)) - _DAY_WORDS or not _DAY_CUE.search(plain):
        return None
    if not days and not found and not _MOMENT.search(plain) and not re.search(r"\b(?:my|our|i|we)\b", plain):
        return None
    # "When does college start" without a day is about the semester.
    if not days and re.search(r"\bcollege\b|\bwhen (?:do|does|will)\b", plain):
        return None
    lab = re.search(r"\blab(?:oratory|s)?\b", plain) is not None
    return Lookup.model_validate({"tool": "timetable", "labs_only": lab, **found})


_WHO_TEACHES_US = re.compile(
    r"(?:who(?:'?s| is| will)?(?: the)? (?:teach(?:es|ing)?|handl(?:es|e|ing)|tak(?:es|e|ing))(?: us)?|(?:our|my)) "
    r"(?P<course>[a-z0-9&+ -]{2,50}?)(?: (?:for|to) (?:us|our class|my class|me))?"
    r"(?: (?:faculty|teacher|sir|mam|prof))?"
)


def _my_teacher(text: str) -> Lookup | None:
    """ "Who teaches daa", when no class is named: the reader's own."""
    asked = _WHO_TEACHES_US.fullmatch(text.strip(" ?.!"))
    if not asked or not re.search(r"\bwho\b|\b(?:faculty|teacher|sir|mam|prof)\b", text):
        return None
    course = re.sub(r"^us |^the ", "", asked["course"])
    if re.search(r"\b(?:it|this|that|them|these|those)\b", course):
        return None
    if _PROGRAMME.search(course) or _SEMESTER.search(course) or _CAMPUS.search(course) or _YEAR.search(course):
        return None
    return Lookup(tool="timetable", course=course, about="faculty")


_THEORY_OR_LAB = re.compile(
    r"(?:is|does|do) (?:the )?(?P<course>[a-z0-9&+ -]{2,60}?)(?: (?:course|subject|paper))? (?:an? |have |has |with )*"
    r"(?:theory|lab|practicals?)(?: (?:or|and|/) (?:an? )?(?:theory|lab|practicals?))?(?: (?:course|subject|paper))?"
)
_IN_CURRICULUM = re.compile(
    rf"(?:do|does|is|are) (?:we|i|there|you|(?P<programme>{_CODES}))(?: \w+)? ?(?:have|has|got|get|learn|study)? ?"
    r"(?:any |a )?(?:(?:subjects?|courses?|papers?|electives?) (?:on|in|about|for|related to) )?"
    r"(?P<topic>[a-z0-9&+ -]{3,40}?)"
    rf"(?: (?:as )?(?:an? )?(?:subjects?|courses?|papers?|electives?))?(?: (?:in|for) (?P<later>{_CODES}))?"
)


_LABS_OF_SEMESTER = re.compile(
    rf"(?:how many|which|what|list)(?: all)?(?: the)? (?:labs?|lab (?:courses|subjects)|practicals)"
    rf"(?: (?:are|do|we|i|there|have|in|for|of|the))*(?: (?P<programme>{_CODES}))?(?: in)? (?P<semester>.+)"
)


def _of_the_curriculum(text: str) -> Lookup | None:
    plain = text.strip(" ?.!")
    if (asked := _LABS_OF_SEMESTER.fullmatch(plain)) and _SEMESTER.fullmatch(asked["semester"]):
        code = _NAMES[asked["programme"]] if asked["programme"] else None
        return Lookup(tool="courses", semester=semester_in(plain), programme=code, labs_only=True)
    if (asked := _THEORY_OR_LAB.fullmatch(plain)) and not re.search(
        r"\b(?:there|we|i|it|this|that)\b", asked["course"]
    ):
        if not _PROGRAMME.fullmatch(asked["course"]) and not _SEMESTER.search(asked["course"]):
            return Lookup(tool="courses", course=asked["course"])
    asked = _IN_CURRICULUM.fullmatch(plain)
    # "Does cse have chemistry" says as much as "do we have any subject on chemistry".
    if asked and (asked["programme"] or re.search(r"\b(?:subjects?|courses?|papers?|electives?)\b", plain)):
        code = asked["programme"] or asked["later"]
        topic = asked["topic"]
        words = set(topic.split())
        others = {"lab", "labs", "exam", "exams", "question", "good", "previous", "section", "sections", "scope"}
        others |= {"free", "busy", "now", "leave", "holiday", "common", "same", "available"}
        plainly = not (_CAMPUS.search(topic) or _DAY.search(topic) or re.search(r"\d", topic))
        if plainly and not words & (_PLAIN | _ELECTIVE_FILLER | others):
            return Lookup(tool="courses", topic=topic, programme=_NAMES[code] if code else None)
    return None


def _mine(text: str) -> Lookup | None:
    """Questions that name no class, so they are about the reader's own: "exam dates", "my timetable"."""
    plain = text.strip(" ?.!")
    if _MY_CLASSES.fullmatch(plain):
        return Lookup(tool="timetable")
    if _MY_ADVISOR.fullmatch(plain):
        return Lookup(tool="timetable", about="contact")
    kinds = [kind for kind, pattern in _EXAMS if pattern.search(plain)]
    if (kinds or re.search(r"\bexam", plain)) and _MINE.fullmatch(plain):
        return Lookup.model_validate({"tool": "exams", "exam_type": kinds[0] if kinds else None})
    return None


def _electives(text: str) -> Lookup | None:
    """ "Electives in networking and vision" and "which electives are there in sem 5"."""
    text = re.sub(r"(?<=electives )can (?:i|we) (?:take|choose|pick|do)\b", " ", text)
    text = _LANGUAGES.sub(" language electives ", re.sub(r"\bnext sem(?:ester)?\b", " ", text))
    kind = _ELECTIVES.search(text)
    if not kind or _NOT_A_LIST.search(text):
        return None
    found: dict[str, Any] = {"course_type": "NPE" if kind[1] in ("open", "free") else "PE"}
    text = _ELECTIVES.sub(" ", text)
    if semester := _SEMESTER.search(text):
        value = next(filter(None, semester.groups()))
        found["semester"], text = _ROMAN.get(value) or int(value), _SEMESTER.sub(" ", text)
    # "Cyber" and "ai" name fields here, "cse" does not.
    if (programme := _PROGRAMME.search(text)) and (len(programme[1]) in (3, 4) or "-" in programme[1]):
        if programme[2]:
            return None
        found["programme"], text = _NAMES[programme[1]], text.replace(programme[0], " ", 1)
    if year := re.search(r"\b(20[12]\d)\b", text):
        found["regulation_year"], text = int(year[1]), text.replace(year[1], " ")
    fields = []
    for part in re.split(r"\band\b|[&,/]", text):
        words = [word.strip(".") for word in re.findall(r"[a-z0-9.+#]+", part)]
        fields.append(" ".join(word for word in words if word and word not in _PLAIN | _ELECTIVE_FILLER))
    topic = " and ".join(filter(None, fields))
    if len(topic.split()) > 6 or re.search(r"\d", topic):
        return None
    if topic:
        found["topic"] = topic
    return Lookup.model_validate({"tool": "courses", **found})


# Words of questions that the stored records answer, or that need the conversation to be understood.
_RECORDS = re.compile(
    rf"\b(?:{_CODES})\b|\d{{2}}[a-z]{{2,4}}\d{{3}}|\bsem(?:ester)?s?\b|\bs[1-8]\b"
    r"|\b(?:exams?|mid\w*|end ?sem|time ?tables?|class(?:es)?"
    r"|labs?|slots?|free|teach\w*|taught|faculty|sir|mam|professor|dr|who|syllab\w*|units?|modules?|topics?|electives?"
    r"|subjects?|courses?|credits?|pre-?\s?req\w*|text ?books?|references?|outcomes?|objectives?"
    r"|evaluation|papers?|pyqs?"
    r"|notices?|circulars?|today|tomorrow|vs|versus|difference|compared?|it|its|that|those|these|them|this"
    r"|hard|easy|difficult|learn|study)\b"
)


_HOW_HARD = re.compile(
    r"(?:is|how|are) (?:hard |easy |tough |difficult )?(?:is |are )?(?:the )?"
    r"(?:course |subject )?(?P<course>[a-z0-9&+ -]{3,60}?)"
    r"(?: course| subject)?(?: (?:very |too |so |really )?(?:hard|easy|tough|difficult)"
    r"(?: or (?:hard|easy|tough|difficult))?)?"
)


_BEFORE_IT = re.compile(
    r"^what (?:should|must|do) (?:i|we) (?:need to |have to )?"
    r"(?:know|learn|study|finish|complete) before (?:taking |doing )?"
)
_IS_ELECTIVE = re.compile(
    r"is (?:the )?(?P<course>[a-z0-9&+ -]{3,60}?)(?: course)? (?:an?|the) "
    r"(?:(?:open|professional|free|program) )?(?:elective|core)(?: (?:course|subject|or (?:an? )?(?:elective|core)))*"
)


def course_judged(message: str) -> str | None:
    """The course of "is computer networks hard". No document rates it, but its units and hours help to decide."""
    text = " ".join(message.lower().split()).strip(" ?.!")
    if not re.search(r"\b(?:hard|easy|tough|difficult)\b", text) or re.search(r"\b(?:to|it|that|this)\b", text):
        return None
    asked = _HOW_HARD.fullmatch(text)
    return asked["course"] if asked else None


# Only matters of the campus are looked for in its documents. "How does Dijkstra work" is no such matter.
_CAMPUS = re.compile(
    r"\b(?:hostels?|wardens?|mess|library|books?|bus(?:es)?|shuttle|transport|wi-?fi|internet|laptops?|fees?|refund\w*"
    r"|scholarships?|attendance|leave|od|on duty|condonation|cgpa|gpa|sgpa|grad(?:e|es|ing)|results?|revaluation"
    r"|arrears?|supplementary|backlogs?|registration|register|certificates?|bonafide|transcripts?|id ?card|aums"
    r"|admissions?|convocation|placements?|internships?|clubs?|sports?|gym|pool|hospital|clinic|medical|doctor|counsell?\w*"
    r"|ragging|dress ?code|rules?|regulations?|polic(?:y|ies)|holidays?|vacation|visitors?|parking|vehicles?|bikes?"
    r"|canteen|curfew|out ?pass|gate ?pass|insurance|forms?|branch change|withdraw\w*|malpractice|ombuds\w*|grievance"
    r"|campus|amrita|college|university)\b"
)


_HOW = re.compile(
    r"^(?:how (?:to|do|does|can|should)|what (?:is|are)|why|explain|tips|guide|roadmap|steps|difference)\b"
)


def names_campus(message: str) -> bool:
    text = message.lower()
    return bool(_CAMPUS.search(text) or _RECORDS.search(text))


def is_short_and_open(message: str) -> bool:
    """Whether passages that sound alike may be shown as they are, when no model is free to read the question."""
    text = message.lower()
    return 2 <= len(text.split()) <= 14 and not _RECORDS.search(text)


def is_general(message: str) -> bool:
    """ "How to become a data scientist" is about no matter of the campus, so no document will answer it."""
    text = message.lower().strip()
    return bool(_HOW.search(text)) and not names_campus(text)


# These have records of their own. In plain words the question may be answered by them, and never by a page that only
# mentions a bus.
_HAS_A_READER = re.compile(
    r"\b(?:shuttles?|bus(?:es)?|mess|canteens?|menus?|breakfast|lunch|dinner|holidays?|vacations?|breaks?|leave|gpa"
    r"|cgpa|sgpa)\b"
)


def is_plain_search(message: str) -> bool:
    """Whether a first question can be searched for as it is, without a model that words it again."""
    text = message.lower()
    if _HAS_A_READER.search(text) or _RECORDS.search(text):
        return False
    return 2 <= len(text.split()) <= 14 and bool(_CAMPUS.search(text))


_THIS_SEMESTER = re.compile(r"\b(?:(?:in|for|of) )?(?:the )?(?:this|current|present) sem(?:ester)?\b")


def with_semester(message: str, current: int) -> str:
    """ "My subjects next sem" with the number of the reader's semester. Another class has its own."""
    text = message.lower()
    if _ELECTIVES.search(text) and not (_SEMESTER.search(text) or _YEAR.search(text) or current > 7):
        ahead = r"\b(?:(?:in|for|of) )?(?:the )?(?:next|coming|upcoming) sem(?:ester)?\b"
        if re.search(ahead, text):
            return re.sub(ahead, f"in sem {current + 1}", text)
        # "My elective this sem" is the one in the timetable.
        if re.search(
            r"\b(?:can|could|should|to) (?:i |we )?(?:take|choose|pick|do|select)\b|\b(?:available|offered)\b", text
        ):
            return re.sub(_THIS_SEMESTER, f"in sem {current}", text)
        if re.search(r"\b(?:my|our)\b", text):
            return " ".join(_THIS_SEMESTER.sub(" ", text).split())
        return _THIS_SEMESTER.sub(f"in sem {current}", text)
    asked = re.search(r"\b(?:subjects?|courses?|labs?|credits)\b", text)
    # A list of electives has no semester, and "this sem timetable" is the reader's timetable anyway.
    if not asked or _PROGRAMME.search(text) or _ELECTIVES.search(text) or _SEMESTER.search(text) or _YEAR.search(text):
        return message
    text = re.sub(r"\b(?:next|coming|upcoming) sem(?:ester)?\b", f"sem {min(current + 1, 8)}", text)
    text = re.sub(r"\b(?:this|current|present|my) sem(?:ester)?\b", f"sem {current}", text)
    return text if _SEMESTER.search(text) else message


def assumes_own_class(wanted: Lookup) -> bool:
    """Whether the lookup says nothing about the class and so needs the reader's own."""
    if wanted.programme or wanted.teacher:
        return False
    if wanted.tool == "timetable":
        return wanted != Lookup(tool="timetable") and wanted.about != "contact"
    return wanted.tool == "courses" and wanted.semester is not None and not wanted.course


def _plain_course(rest: list[str]) -> bool:
    """Whether the words left over can be the short name of a course, and not a matter of the campus."""
    return 0 < len(rest) <= 5 and not rest[0][0].isdigit() and not _CAMPUS.search(" ".join(rest).lower())


def read(message: str, previous: dict[str, Any] | None) -> Lookup | None:
    """The lookup a plain message asks for, or None when a language model should read it."""
    text = " ".join(message.lower().replace("\u2019", "'").split())
    if _OTHER_DEGREE.search(text):
        return None
    said = text
    text = _BEFORE_IT.sub("prerequisites of ", text)
    text = _WRITTEN_OUT.sub(lambda name: _SHORT[name[1]], text)
    found: dict[str, Any] = {}
    if whole := _whole_question(text):
        return whole
    if (asked := _IS_ELECTIVE.fullmatch(text.strip(" ?.!"))) and asked["course"] not in ("it", "that", "this"):
        return Lookup(tool="courses", course=asked["course"])
    if electives_of := _electives(text):
        return electives_of
    if degree_credits := _degree_credits(text):
        return degree_credits
    if of_curriculum := _of_the_curriculum(text):
        return of_curriculum
    if not (previous and previous.get("programme")) and (mine := _mine(text) or _my_day(text) or _my_teacher(text)):
        return mine
    if previous and previous.get("tool") == "timetable" and previous.get("programme") and (moment := _my_day(text)):
        # "Next class" after a question about ECE B is that class's. "My next class" is the reader's.
        if re.search(r"\bmy\b|\b(?:am|do) i\b", text):
            return moment
        if not re.search(r"\b(?:we|our|us)\b", text) and _MOMENT.search(text):
            same = {key: previous[key] for key in _CLASS if previous.get(key)}
            return moment.model_copy(update=same)
    project = _FINAL_PROJECT.search(text) is not None
    text = _FINAL_PROJECT.sub(" ", text)
    # "professional electives in cse 2023" asks for a list. "is X an elective" does not.
    if electives := re.search(r"\b(professional|open|free) electives\b", text):
        found["course_type"] = "PE" if electives[1] == "professional" else "NPE"
        text = text.replace(electives[0], " courses ")

    twice = False  # "When are cse b and cse e free" is about more than one lookup can hold.

    def take(pattern: re.Pattern[str]) -> re.Match[str] | None:
        nonlocal text, twice
        match = pattern.search(text)
        if pattern in (_PROGRAMME, _SECTION, _SEMESTER, _UNIT):
            named = zip(*(one.groups() for one in pattern.finditer(text)), strict=True)
            if pattern in (_PROGRAMME, _UNIT):
                twice = twice or any(len(set(filter(None, group))) > 1 for group in named)
            else:
                twice = twice or len({next(filter(None, one.groups())) for one in pattern.finditer(text)}) > 1
        text = pattern.sub(" | ", text) if match else text
        return match

    corrected = take(re.compile(r"^\W*(?:i mean|i meant|sorry|no i)\b")) is not None
    year = year_of_study(text) is not None and take(_YEAR) is not None
    for exam, pattern in _EXAMS:
        if take(pattern):
            found.setdefault("exam_type", exam)
    if unit := take(_UNIT):
        found["unit"] = _ROMAN.get(unit[1]) or int(unit[1])
    if semester := take(_SEMESTER):
        value = next(filter(None, semester.groups()))
        found["semester"] = _ROMAN.get(value) or int(value)
    if programme := take(_PROGRAMME):
        found["programme"] = _NAMES[programme[1]]
        if programme[2]:
            found["section"] = programme[2].upper()
    sections = bool(re.search(r"\b(?:which|what)\b.*\b(?:secs?|sections?|sessions?)\b", text))
    take(_SETTLED)
    if section := take(_SECTION):
        found["section"] = next(filter(None, section.groups())).upper()
    if admitted := take(re.compile(r"\b(20[12]\d)(?:\s+(batch|regulation|admissions?))?\b")):
        found["year"] = (int(admitted[1]), admitted[2] or "")
    for name, pattern in _TIMES:
        if clock := take(pattern):
            found[name] = Lookup.clock(clock[1])
    for name, start in (("afternoon", "after"), ("morning", "before")):
        if take(re.compile(rf"\b{name}\b")):
            found[start] = "13:00"
    if re.search(r"\bcredits?\b|\bsyllabus\b|\bltpc?\b|\bbooks?\b", text):
        text = re.sub(r"(?<=[a-z] )laboratory\b", "labcourse", text)  # Part of the printed name.
    named_day = take(_DAY) is not None
    same_day = take(re.compile(r"\b(?:that|the same|same) day\b|\bthen\b")) is not None
    lab = re.search(r"\blab(?:oratory|s)?\b", text) is not None
    cues = [cue for cue, pattern in _CUES if take(pattern)]
    if "unit" in found and not cues:
        cues = ["syllabus"]
    if sections:
        take(re.compile(r"\b(?:secs?|sections?|sessions?)\b"))
    # The number of "hindi i credits" is part of the name, the "i" of "do i need" is not.
    text = re.sub(r"\b([a-z]{3,}) i(?=\s*(?:\||$))", lambda m: m[0] if m[1] in _PLAIN else f"{m[1]} 1st", text)
    rest = [word for word in re.findall(r"[a-z0-9&]+", text) if word not in _PLAIN]
    rest = [{"1st": "i", "labcourse": "laboratory"}.get(word, word) for word in rest]
    if len(rest) > 6 or twice:
        return None

    if project:
        if rest or set(cues) - {"credits"}:
            return None
        return Lookup(tool="courses", course=FINAL_PROJECT, programme=found.get("programme"))

    before = previous if previous and previous.get("tool") in ("timetable", "exams", "courses") else None
    details = {key: value for key, value in found.items() if key != "year"}
    if not cues and "exam_type" not in found:
        # Only a detail, such as "cse g??" or "what about monday": the question before, with that changed.
        if before is None or rest or before["tool"] != "timetable" or not (details or named_day):
            return None
        if details.keys() <= {"programme"} and not named_day:
            return None  # "what is cse" is a new question.
        kept_all = "section" not in found and before.get("all_sections", False)
        return Lookup.model_validate({**before, **details, "all_sections": sections or kept_all})

    kept = {key: before[key] for key in _CLASS if before and before.get(key)}
    # Codes are written in capitals everywhere else.
    rest = [word.upper() if re.match(r"\d{2}[a-z]{2,4}\d{3}", word) else word for word in rest]
    course = " ".join(rest) or None
    year_named, kind = found.get("year", (None, ""))
    if "exam_type" in found or "exams" in cues:
        if set(cues) - {"exams"}:
            return None
        wanted = {"tool": "exams", "course": course, **details, "batch_year": year_named}
        exact = course and (re.search(r"\d{2}[A-Z]{2,4}\d{3}", course) or "programme" in found or year_named)
        # "When is daa end sem" is about the reader's own batch.
        exact = exact or (course and "exam_type" in found and "programme" not in found and _plain_course(rest))
        settled = exact or (not course and ("programme" in found and (year or year_named or "semester" in found)))
    elif ({"credits", "prerequisites", "subjects"} | _COURSE_PARTS) & set(cues):
        whole_semester = not course and {"programme", "semester"} <= found.keys()
        if (len(cues) > 1 and set(cues) != {"credits", "subjects"}) or (year and course):
            return None
        if not course and "subjects" not in cues and not (cues == ["credits"] and whole_semester):
            return None
        wanted = {"tool": "courses", "course": course, **details}
        wanted["batch_year" if kind == "batch" else "regulation_year"] = year_named
        wanted["about"] = cues[0] if cues[0] in _COURSE_PARTS | {"prerequisites"} else None
        listing = not course and "course_type" in found and "programme" in found
        its_semester = not course and "semester" in found and "programme" not in found and cues == ["subjects"]
        settled = whole_semester or listing or its_semester or (course and "subjects" not in cues)
    else:
        wanted = {"tool": "timetable", **kept, **details, "course": course, "labs_only": lab, "all_sections": sections}
        if "programme" in found and "section" not in found:
            wanted.pop("section", None)
        wanted["about"] = next((cue for cue in ("contact", "faculty") if cue in cues), None)
        if (corrected or same_day) and before:
            wanted["weekdays"] = before.get("weekdays", [])
        named = wanted.get("section") or sections
        settled = named and wanted.get("programme") and (wanted.get("semester") or year) and not year_named
        # "Cse b timetable" without a semester: the timetable takes the reader's own, or asks.
        settled = settled or (not rest and "programme" in found and "section" in found and not year_named)
        if _plain_course(rest) and not year_named and not kept:
            asks_teacher = "faculty" in cues or ("contact" in cues and re.search(r"\b(?:sir|mam|faculty)\b", said))
            one_class = {"programme", "section"} <= found.keys() or not {
                "programme",
                "section",
                "semester",
            } & found.keys()
            settled = settled or (one_class and (asks_teacher or named_day or sections))
    return Lookup.model_validate(wanted) if settled else None
