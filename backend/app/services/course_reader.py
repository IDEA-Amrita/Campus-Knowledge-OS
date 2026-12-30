"""Reads questions about courses, exams and past papers with the names of the courses.

Every word has to be accounted for: as the name of a course, as a cue or as filler. Only the topic of past questions
can be anything, and there the papers have to confirm it. What is not understood is left to the planning model.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import CurrentUser
from app.schemas.chat import Lookup
from app.services import (
    course_names,
    elective_facts,
    exam_facts,
    paper_facts,
    pyq_service,
    syllabus_facts,
    timetable_service,
)
from app.services.course_names import CODE, Course
from app.services.lookup_service import (
    Found,
    course_elsewhere,
    current_semester,
    listed,
    not_in,
    programme_titles,
    together,
)
from app.services.programmes import match_programme, year_of_study
from app.services.quick_plan import NAMES, PROGRAMME, SEMESTER, YEAR, number_of

# These ask for a lesson, advice or something written, which is no matter of the records.
_OTHER = re.compile(
    r"\b(?:teach|explain|solve|quiz me|practi[cs]e|mock|mcqs?|generate|create|make|similar|notes|cheat ?sheet"
    r"|summar\w*|interview|doubts?|plan|roadmap|tips|road ?map|how (?:to|do i|can i|should i)|why|hard|easy|difficult"
    r"|tough(?= (?:is|subject|course))|worth|useful|better|holiday|attendance|cgpa|sgpa|fees?)\b"
    r"|\b(?:should|can|may) i\b(?! (?:study|focus|concentrate|learn|read|prepare|revise|know))"
)
_NO_CURRICULUM = re.compile(r"\b(?:mba|mca|bca|bba|b\.?com|ph\.?d|llb|mbbs|bds|b\.?arch|b\.?ed)\b")
_NOUN = r"(?:questions?|qns?|qs|pyqs?|qps?|papers?|problems)"
_PAPER = re.compile(
    rf"\b(?:(?:previous|prev|past|last|old)[\s-]*(?:years?'?s?|sems?|semesters?)?[\s-]*)?"
    rf"(?:(?:exam|university|model|sample|question|end ?sem|mid ?sem)[\s-]*)?(?:{_NOUN}|question ?banks?)\b"
    r"|\b(?:previous|prev|past) years?\b"
)
_EXAM_TYPES = (
    ("missed_midterm", re.compile(r"\bmissed\s+mid[\s-]*(?:term|sem(?:ester)?)?s?\b")),
    ("midterm", re.compile(r"\bmid[\s-]*(?:terms?|sems?|semesters?)\b|\bmids?\b|\bperiodicals?\b|\binternal exams?\b")),
    ("end_semester", re.compile(r"\bend[\s-]*(?:sems?|semesters?)\b|\bfinal exams?\b|\bfinals\b")),
)
_IN_PAPERS = {"midterm": "mid_semester", "end_semester": "end_semester"}
_SUPPLY = re.compile(
    r"\b(?:suppl(?:y|ement[a-z]*|ies|i|is)|arrears?|backlogs?|re-?exams?)(?: (?:exams?|papers?|tests?))?\b"
)
_EXAM = re.compile(r"\bexam(?:ination)?s?\b|\btests?\b")
# Nothing was posted for it when the message gets here, and the papers are of the bigger exams.
_SMALL_EXAM = re.compile(r"\b(?:quiz(?:zes)?|vivas?|evaluations?|evals?|assignments?)(?: \d)?\b")
_COURSE_CUE = re.compile(
    r"\b(?:syllabus|syllabi|credits?|l-?t-?p(?:-?c)?|ltpc?|subjects?|courses?|curriculum|curricula|pre-?\s?req\w*|books?"
    r"|text ?books?|references?|outcomes?|objectives?|evaluat\w+|assess\w+|internals?|externals?|marks?|codes?|core"
    r"|electives?|compulsory|mandatory|sem(?:ester)?s?|units?|modules?|portions?|topics?|chapters?|labs?|theory"
    r"|projects?|regulations?|study|learn|need|department|branch|programme)\b"
)
_FACETS = (
    (
        "prerequisites",
        re.compile(r"\b(?:pre-?\s?requisites?|pre-?\s?reqs?|(?:know|learn|study|finish|complete) before)\b"),
    ),
    (
        "textbooks",
        re.compile(
            r"\b(?:(?:text|reference|refer|prescribed|recommended|good|best|standard)[\s-]?)*books?\b|\breferences?\b|\bauthors?\b"
        ),
    ),
    ("outcomes", re.compile(r"\b(?:course )?outcomes?\b")),
    ("objectives", re.compile(r"\b(?:course )?(?:objectives?|aims?)\b")),
    (
        "evaluation",
        re.compile(
            r"\b(?:evaluat\w+|assess\w+|internals?|externals?|marks?|marking|graded|grading|weight(?:age|ages|ing)?"
            r"|projects?|viva|quizz?(?:es)?|assignments?|continuous)"
            r"(?: (?:split(?: ?up)?|distribution|division|scheme|criteria|allocation|pattern|method|assessment"
            r"|marks?))*\b"
        ),
    ),
    (
        "syllabus",
        re.compile(r"\b(?:syllabus|syllabi|portions?|topics?|chapters?|modules?|units?|contents?|covered|covers?)\b"),
    ),
)
_CARD = re.compile(
    r"\b(?:(?:number of |total )?credits?|l-?\s?t-?\s?p(?:-?\s?c)?|ltpc?|(?:(?:subject|course|paper)[\s-])?codes?"
    r"|sem(?:ester)?s?|core|electives?|compulsory|mandatory|optional|theory|labs?|laboratory|practicals?|subjects?"
    r"|courses?|papers?|type|year|offered|hours a week)\b"
)
_LIST = re.compile(
    r"\b(?:subjects?|courses?|syllabus|curriculum|papers|theory|labs?|practicals?|(?:total )?credits?)\b"
)
_LABS = re.compile(r"\b(?:labs?|laborator(?:y|ies)|practicals?)\b")
_SUBJECTS = {
    "maths": "MAT",
    "math": "MAT",
    "mathematics": "MAT",
    "physics": "PHY",
    "chemistry": "CHY",
    "english": "ENG",
}
_SUBJECT = re.compile(rf"\b({'|'.join(_SUBJECTS)})\b")
_UNIT = re.compile(r"\b(?:unit|module|chapter)\s*-?\s*([1-9]|viii|vii|vi|iv|v|iii|ii|i)\b")
_EVERYWHERE = re.compile(
    r"\b(?:which|what|any|all|other) (?:departments?|depts?|branch(?:es)?|programmes?|programs?|streams?)\b"
)
_RELATIVE = re.compile(
    r"\b(?P<which>this|current|present|ongoing|my|next|coming|upcoming|last|previous|past)[\s-]sem(?:ester)?'?s?\b"
)
_REGULATION = re.compile(r"\b(20[12]\d)(?: ?(regulations?|scheme|curriculum|syllabus|batch|admissions?))?\b")
_NEEDED = re.compile(
    r"(?:do (?:i|we) need|is|are|should (?:i|we) (?:know|learn|study)|need) (?:to (?:know|learn|study) )?(?P<first>.+?)"
    r"(?: (?:necessary|needed|required|must|important|mandatory|a must))*"
    r" (?:for|before|to (?:take|study|learn|do)) (?P<then>.+)"
)
_WHEN_STUDIED = re.compile(r"\bwhen\b.*\b(?:study|learn|have|get|take|taught|come|comes)\b")
_IN_THE_WEEK = re.compile(
    r"\b(?:when|where|which days?|what days?|what time|today|tomorrow|now|venue|rooms?|slots?|periods?|timings?"
    r"|class(?:es)?|timetable|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b"
)
_STUDIED = re.compile(r"\b(?:study|studied|learn|learned|taught|registered|required|earn|earned)\b")
_WHAT_IS = re.compile(r"\b(?:what(?:'?s| is| are)?|about|details?|describe|info(?:rmation)?)\b")
# "What is os about", which the timetable and a lesson don't answer.
_WHAT_IT_COVERS = re.compile(
    r"^what(?:'?s| is| are)? .+ about$|^what (?:do|will|would|can) (?:i|we|you) (?:learn|study) (?:in|from) "
    r"|^what (?:all )?(?:does|do|will) .+ (?:cover|contain|include|deal with)$|^what (?:is|are) (?:taught|covered) in "
)
# Courses that no textbook explains: values, life skills and village projects. "What is os" wants a lesson instead.
_OF_THE_CAMPUS = re.compile(r"\d{2}(?:ADM|AVP|CUL|LIV|LSE|SSK|HUM)\d")
_WITH_ANSWERS = re.compile(
    r"\b(?:(?:with|and|along with) )?(?:the |their )?(?:answers?|solutions?|answer keys?|keys?|solved)\b"
)
_HOW_MANY = re.compile(r"\b(?:how many|number of|count of|total)\b")
_NEWEST = re.compile(r"\b(?:latest|newest|most recent|recent|last)(?: years?'?s?)?\b")
_PATTERN = re.compile(r"\b(?:pattern|format|structure|model|style|blueprint)\b")
_UNIT_WISE = re.compile(r"\b(?:unit|module|chapter)[\s-]*wise\b|\b(?:each|every|all) (?:unit|module|chapter)s?\b")
_IMPORTANT = re.compile(
    r"\b(?:(?:most|very|frequently|commonly|often|mostly) )*(?:important|imp|repeated|repeating|frequent|asked|common"
    r"|expected|likely|probable|predicted|high ?weightage|weightage)(?: most)?\b"
    r"|\b(?:comes?|coming|appears?|repeats?) (?:the )?(?:most|often|frequently)\b"
)
_WHICH_UNIT = re.compile(
    r"\b(?:which|what) (?:units?|modules?|chapters?)\b|\b(?:units?|modules?|chapters?) (?:is|are)\b"
)
_WANTS_TOPICS = re.compile(r"\b(?:topics?|areas?|concepts?|portions?|chapters?|units?|modules?)\b")
_WHAT_TO_STUDY = re.compile(
    r"\bwhat(?: all| topics?| chapters?| portions?)?(?: (?:should|do|must|can|to|shall|i|we|have|need))* "
    r"(?:study|focus(?: on)?|concentrate(?: on)?|prepare|learn|read|revise|cover)\b"
)
_MARKS = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|eight|ten|twelve|fifteen)[\s-]*marks?\b")
_NUMBERS = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11), strict=True))
_NUMBERS |= {"a": 1, "an": 1, "single": 1, "twelve": 12, "fifteen": 15, "couple of": 2, "few": 4}
_AMOUNT = re.compile(
    r"\b(\d{1,2}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|single|few|couple of)\b"
    rf"(?= (?:[a-z0-9+|@-]+ ){{0,3}}?{_NOUN}\b)"
)
# "A sample question paper" is one paper, and "a question" is one question.
_ONE_PAPER = re.compile(r"\b(?:a|an|one|single|any) (?:[a-z0-9-]+ ){0,4}?(?:papers?|qps?)\b(?! questions?)")
_YEARS = re.compile(
    r"\b(?:from |between )?((?:19|20)\d\d)(?:\s*(?:-|to|till|until|and|\u2013)\s*((?:19|20)\d\d))?(?: batch)?\b"
)
_LAST_YEARS = re.compile(r"\b(?:last|past|previous|recent) (\d{1,2}|two|three|four|five|ten) years?'?s?\b")
_DIFFICULT = re.compile(r"\b(?:tough|tougher|toughest|hard|hardest|difficult|challenging|tricky|big|long)\b")
_TIMES = re.compile(
    r"\b(?:(?:what|which|at what) time|times?|timings?|duration|how long|how many hours|hours?|start time|end time"
    r"|reporting time|forenoon|afternoon|sessions?|slots?)\b"
)
_HALL = re.compile(
    r"\b(?:halls?|rooms?|venues?|where|seating|seats?|seat|sit|block|class ?rooms?|allotments?|allocations?"
    r"|arrangements?)\b"
)
# "Which electives are about ai" names a field and no course, while "is ml an elective" names a course.
_ELECTIVES = re.compile(
    r"\b(?P<kind>free|open|professional|humanities|management) electives?\b(?: (?P<number>[1-6]|vi|iv|v|iii|ii|i)\b)?"
    r"|\belectives\b"
)
_MY_ELECTIVES = re.compile(
    r"^(?:(?:which|what|when|where)(?:'s| is| are| all)? )?(?:my|our) electives?"
    r"(?: (?:class(?:es)?|timings?|rooms?|slots?|hours?|time))?(?: (?:this|now|current)(?: sem\w*)?)?$"
    r"|^electives? (?:class(?:es)?|timings?|rooms?|slots?|hours?|time)$"
    r"|\belectives? (?:am i|are we|do i|do we|i|we)(?: am| are)? (?:have|having|doing|taking|studying|got)\b(?! to\b)"
    r"(?!.*\b(?:next|sem\w* \d|\d\w* sem))"
)
_APART = re.compile(r"\b(?:differences?(?: between)?|differ|compare|vs|versus|same|or|mean(?:s|t|ing)?)\b")
_NPTEL = re.compile(r"\bnptel\b")
_CHOSEN = re.compile(r"\b(?:compulsory|mandatory|optional|necessary|required|must|need|choice)\b")
_FILLER = frozenset(
    """a about above actually after again all also am among an and any are asked at available be been before being bro
    btech by can check come comes coming complete could cover cse date dates day days did display do does during each
    every exact exactly find follow following for from full get give given go going got had has have having held hello
    help here hey hi how i i'm i've if in including info information into is it its just kindly know known let like
    list listed looking many me mean mention mentioned much must my name named names need needed now of off offered ok
    okay on one ones only or our out paper papers pdf per please pls plz provide regarding related same say search see
    send share should show shown sir some start starts still student students such take taken taking tell than that the
    their them then there these they thing things this those through till to total u under up upto us use used want
    was we well were what what's whats when where which who whose will with within would year years yes you your
    first schedule timetable schedules timetables next upcoming conducted conduct happen happening begin begins
    commence end ends finish exam exams tests test semester sem college amrita university department dept branch
    programme program regulation curriculum course courses subject subjects""".split()
)
_TOPIC_FILLER = _FILLER - {"paper", "papers", "first", "timetable", "schedule"}


@dataclass
class _Asked:
    text: str  # What is left to be recognised, with "|" where something was and "@" for the course.
    said: str
    today: date
    user: CurrentUser
    semester: int | None = None
    semester_named: bool = False
    year: int | None = None  # Of study.
    programme: str | None = None
    named: str | None = None  # The programme as it was written.
    courses: list[Course] = field(default_factory=list)
    found: list[Course] = field(default_factory=list)  # Those that the phrase can mean, before the choice.
    phrase: str = ""
    sure: int = 0
    supplementary: bool = False

    def says(self, pattern: re.Pattern[str]) -> bool:
        return pattern.search(self.said) is not None

    def take(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        found = pattern.search(self.text)
        if found:
            self.text = " ".join(pattern.sub(" | ", self.text).split())
        return found

    def rest(self, filler: frozenset[str] = _FILLER) -> list[str]:
        return [word for word in re.findall(r"[a-z0-9+#][a-z0-9+#'./-]*", self.text) if word not in filler]

    @property
    def course(self) -> Course | None:
        return self.courses[0] if len(self.courses) == 1 else None

    def own_semester(self) -> int | None:
        return current_semester(self.user.batch_year, self.today) if self.user.batch_year else None

    def wanted(self, tool: str, **more: Any) -> Lookup:
        kept = {name: value for name, value in more.items() if value is not None}
        if self.programme:
            kept["programme"] = self.programme
        return Lookup.model_validate({"tool": tool, **kept})


_BRANCH = (
    ("MEE", r"mechanical|mech|mee"),
    ("CIE", r"civil|cie"),
    ("CHE", r"chemical|chem|che"),
    ("AEE", r"aerospace|aero|aee"),
    ("ECE", r"electronics|ece"),
    ("EEE", r"electrical|eee"),
    ("CSE", r"computer science|cse"),
    ("CYS", r"cyber|cys"),
    ("AIE", r"aie"),
    ("AID", r"aid"),
    ("ARE", r"robotics"),
    ("CCE", r"cce"),
    ("ELC", r"elc"),
    ("EAC", r"eac"),
)
_ANY_BRANCH = "|".join(names for _, names in _BRANCH)
_LIKE_A_COURSE = r"(?:(?:the |an? |any )?(?:course|subject|paper)s? (?:called |named |on |in )?)?"
_HAS_IT = (
    re.compile(
        rf"^(?:does |do |did |will )(?:the )?(?P<branch>{_ANY_BRANCH})"
        r"(?: (?:engineering|students?|department|dept|branch|people|guys))*"
        rf" (?:have|has|study|learn|get|got|take) {_LIKE_A_COURSE}(?P<course>[a-z0-9&+ -]{{2,50}}?)"
        r"(?: (?:as a |a )?(?:course|subject))?(?: (?:too|also|as well))?$"
    ),
    re.compile(
        rf"^(?:is there |is |do they have |do we have |any )?{_LIKE_A_COURSE}(?P<course>[a-z0-9&+ -]{{2,50}}?)"
        rf"(?: there| taught| offered| available| a (?:course|subject))? (?:in|for) (?:the )?(?P<branch>{_ANY_BRANCH})"
        r"(?: (?:engineering|students?|department|dept|branch))*$"
    ),
)


async def _has_it(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Does mechanical have os", when that curriculum has no such course."""
    found = next((asks for pattern in _HAS_IT if (asks := pattern.match(text))), None)
    if found is None:
        return None
    code = next(code for code, names in _BRANCH if re.fullmatch(names, found["branch"]))
    own = await course_names.courses_of(db, user, code)
    everyone = await course_names.courses_of(db, user, None)
    if not own or course_names.find(found["course"], own, lambda word: False).sure >= 2:
        return None  # The curriculum has it, which the other readers know.
    match = course_names.find(found["course"], everyone, lambda word: False)
    if match.sure < 2 or match.text.strip() != "@":
        return None
    likely = course_names.meant(match.courses, user.regulation_year, None)
    return await not_in(db, user, code, likely[0].name)


async def _with_ai(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Btech ai and ml sem 3 courses": no programme has that name, though several have "AI" in theirs."""
    if not _AI_AND_ML.search(text) or not _DEGREE_CUE.search(text) or re.search(r"\bminors?\b", text):
        return None
    titles = await programme_titles(db, user)
    names = {code: max(titles[code].values()) for code in ("AIE", "AID", "AIM") if code in titles}
    if not names or any(re.search(r"machine learning", name, re.I) for name in names.values()):
        return None
    rest = " ".join(_AI_AND_ML.sub(" ", _BTECH.sub(" ", text)).split())
    choices = [f"{code} {rest}".strip() for code in names]
    said = "I have no B.Tech curriculum called AI and ML. These have AI in their name: "
    return Found(
        ask=said + listed([f"{name} ({code})" for code, name in names.items()]) + ". Which one?", choices=choices
    )


_AI_AND_ML = re.compile(r"\b(?:ai|artificial intelligence)(?: ?(?:and|&|/|-) ?| )?(?:ml|machine learning)\b")
_BTECH = re.compile(r"\bb\.? ?tech\b\.?(?: in\b)?")
_DEGREE_CUE = re.compile(
    r"\bb\.? ?tech\b|\bsem(?:ester)?\b|\bs[1-8]\b|\b(?:branch|department|dept|programme|program|curriculum)\b"
    r"|\b(?:first|second|third|fourth|final|[1-4](?:st|nd|rd|th)) year\b"
)


async def read(
    db: AsyncSession, user: CurrentUser, message: str, today: date, first: bool = True
) -> Lookup | Found | None:
    """The lookup, or a finished answer. None when a language model should read the message."""
    text = re.sub(r"[?!,;:()\"\[\]]+", " ", message.lower().replace("\u2019", "'"))
    text = " ".join(text.split()).strip(" .")
    if not text or len(text.split()) > 18:
        return None
    if elsewhere := await _has_it(db, user, text) or await _with_ai(db, user, text):
        return elsewhere
    electives = _ELECTIVES.search(text) or _NPTEL.search(text) or _MY_ELECTIVES.search(text)
    if electives and not (_PAPER.search(text) or _EXAM.search(text)):
        return await _electives(db, _Asked(text, text, today, user))
    if _OTHER.search(text) or len({year_of_study(one[0]) for one in YEAR.finditer(text)}) > 1:
        return None
    if (absent := _NO_CURRICULUM.search(text)) and _COURSE_CUE.search(text) and not _PAPER.search(text):
        said = f"No curriculum of the {absent[0].replace('.', '').upper().replace('PHD', 'Ph.D.')} has been added"
        return Found(missing=f"{said}. I have those of the B.Tech, M.Tech, B.Sc. and M.Sc. programmes", final=True)
    # "Which unit is important" is answered by the papers, whatever it calls them.
    past = _PAPER.search(text) or (_WHAT_TO_STUDY.search(text) and not _WHAT_IT_COVERS.search(text))
    past = past or (_IMPORTANT.search(text) and _WANTS_TOPICS.search(text))
    kind = "papers" if past and not _RELATIVE.search(text.partition("study")[2]) else None
    if kind is None and _PATTERN.search(text) and _is_about_an_exam(text):
        kind = "papers"  # "Exam pattern of os": what its papers look like.
    kind = kind or ("exams" if _SUPPLY.search(text) or _is_about_an_exam(text) else None)
    kind = kind or ("courses" if _COURSE_CUE.search(text) or CODE.search(text) else None)
    if kind is None and (len(text.split()) > 7 or not (first or _WHEN_STUDIED.search(text))):
        return None
    asked = _Asked(text, text, today, user)
    await _read_class(db, asked, kind)
    if len(asked.courses) > 1:
        if kind == "courses" and asked.take(_EVERYWHERE):
            return await course_elsewhere(db, user, asked.phrase, [course.name for course in asked.courses])
        if kind == "papers" and (of_topic := await _as_a_topic(db, asked)):
            return of_topic
        return _which(asked)
    reader = _papers if kind == "papers" else _exams if kind == "exams" else None
    found = await reader(db, asked) if reader else await _courses(db, asked, first)
    if isinstance(found, Found) and asked.course and not found.noted:
        # "Important topics" after its past papers is about the same course.
        found.noted = {"tool": "papers" if kind == "papers" else "courses", "course": asked.course.name}
    return found


def _is_about_an_exam(text: str) -> bool:
    """ "Os mid sem date", but not "os mid sem portions"."""
    if not (_EXAM.search(text) or any(pattern.search(text) for _, pattern in _EXAM_TYPES)):
        return False
    return not re.search(r"\b(?:portions?|syllabus|topics?|marks?|weight\w*|evaluat\w+|units?|chapters?)\b", text)


async def _electives(db: AsyncSession, asked: _Asked) -> Found | None:
    """ "What is free elective 1", "how many electives do I have" and "can I take nptel courses". The lists of
    electives, of a semester or a field, have a reader of their own."""
    # "How many electives do i have" is about the whole degree, unless it names this semester.
    whole = re.search(r"\bhow many\b", asked.said) and not re.search(r"\b(?:this|now|current\w*)\b", asked.said)
    if _MY_ELECTIVES.search(asked.said) and not whole:
        return await _own_electives(db, asked)
    await _read_programme(db, asked)
    found = _ELECTIVES.search(asked.text)
    asked.take(_ELECTIVES)
    kinds = {re.sub("^open", "free", one["kind"]) for one in _ELECTIVES.finditer(asked.said) if one["kind"]}
    kinds |= {"free"} if re.search(r"\b(?:free|open)\b", asked.said) else set()  # "Professional and free electives".
    kinds |= {"professional"} if "professional" in asked.said else set()
    if asked.take(_APART) and {"free", "professional"} <= kinds:
        asked.take(re.compile(r"\b(?:professional|free|open)\b"))
        asked.take(_WHAT_IS)
        both = None if asked.rest() else await elective_facts.kinds(db, asked.user, asked.programme)
        return replace(both, compared=True) if both else None
    about_nptel = asked.take(_NPTEL) is not None
    counted, asks = asked.take(_HOW_MANY) is not None, asked.take(_WHAT_IS) is not None
    asked.take(re.compile(r"\b(?:allowed|limit|maximum|max|instead|place|slots?|total|meaning|mean|cgpa)\b"))
    if asked.rest():
        return None
    if about_nptel:
        return await elective_facts.nptel(db, asked.user, asked.programme)
    number = number_of(found["number"]) if found and found["number"] else None
    kind = {"open": "free"}.get((found and found["kind"]) or "", (found and found["kind"]) or None)
    single = found is not None and found["kind"] is not None
    if kind not in (None, "free", "professional") or not (counted or (single and (asks or number))):
        return None
    return await elective_facts.places(db, asked.user, asked.programme, kind, number, counted)


async def _own_electives(db: AsyncSession, asked: _Asked) -> Found | None:
    """ "Which electives am i having": the places of the class timetable. It doesn't know who chose what."""
    if not (asked.user.department_code and asked.user.batch_year and asked.user.section):
        return None
    weeks, _ = await timetable_service.class_of(db, asked.user, Lookup(tool="timetable"), asked.today)
    return elective_facts.in_the_week(weeks[0]) if weeks else None


async def _read_class(db: AsyncSession, asked: _Asked, kind: str | None) -> None:
    """Takes the semester, the programme and the course out of the text."""
    if kind == "exams":
        asked.supplementary = asked.take(_SUPPLY) is not None
    await _read_programme(db, asked)
    await _read_course(db, asked, kind)


async def _read_programme(db: AsyncSession, asked: _Asked) -> None:
    now = asked.own_semester()
    if named := asked.take(SEMESTER):
        asked.semester = number_of(next(filter(None, named.groups())))
        asked.semester_named = True
    elif relative := asked.take(_RELATIVE):
        steps = {"next": 1, "coming": 1, "upcoming": 1, "last": -1, "previous": -1, "past": -1}
        asked.semester = now + steps.get(relative["which"], 0) if now else None
    if (year := year_of_study(asked.said)) and asked.take(YEAR):
        asked.year = year
    # "Ai" and "cyber security" are courses as well, so a programme needs more than its name.
    of_programme = re.search(r"\b(?:subjects|courses|curriculum|sem\w*|department|branch|dept|b\.?tech)\b", asked.said)
    for found in PROGRAMME.finditer(asked.text):
        if found[1] in ("ai", "cyber", "civil", "chem", "aero") and not (of_programme or asked.semester):
            continue
        asked.named = found[1]
        asked.text = f"{asked.text[: found.start()]} | {found[2] or ''} {asked.text[found.end() :]}"
        break
    if asked.named:
        await _set_programme(db, asked, asked.named)


async def _set_programme(db: AsyncSession, asked: _Asked, named: str) -> None:
    titles = await programme_titles(db, asked.user)
    asked.named = named
    asked.programme = match_programme(NAMES[named], {code: max(years.items())[1] for code, years in titles.items()})


async def _read_course(db: AsyncSession, asked: _Asked, kind: str | None) -> None:
    now = asked.own_semester()
    own = asked.programme or asked.user.department_code

    def filler(word: str) -> bool:
        return word in _FILLER and word not in ("programming",)

    known_courses = await course_names.courses_of(db, asked.user, own)
    match = course_names.find(asked.text, known_courses, filler)
    if own is None and match.courses:
        # For staff without a department "dbms" is what most programmes call so.
        name, count = Counter(course.name for course in match.courses).most_common(1)[0]
        if 2 * count >= len(match.courses):
            named = [course for course in match.courses if course.name == name]
            match = course_names.Match(named, match.phrase, match.text, match.sure)
    if not match.courses and (subject := _SUBJECT.search(asked.text)):
        # "Maths" is Probability and Random Processes in the fourth semester.
        letters, when = _SUBJECTS[subject[1]], asked.semester or now
        of_subject = [one for one in known_courses if one.semester == when and one.code[2:5] == letters]
        match = course_names.Match(of_subject, subject[1], asked.text.replace(subject[1], "@", 1), 2)
    if not match.courses and _may_name_a_course(asked.text):
        everywhere = await course_names.courses_of(db, asked.user, None)
        # Another programme's course has to be named in full. Half a name can be a topic or a campus matter.
        match = course_names.find(asked.text, everywhere, filler)
        phrase = match.phrase
        if " " not in phrase and not CODE.fullmatch(phrase) and phrase not in {one.plain for one in match.courses}:
            # "Does ece have dbms": the reader's own programme knows what dbms is.
            own_names = await course_names.courses_of(db, asked.user, asked.user.department_code) if own else []
            match = course_names.find(asked.text, own_names if asked.programme else [], filler)
    if match.courses:
        asked.found, asked.phrase, asked.sure = match.courses, match.phrase, match.sure
        asked.courses = course_names.meant(match.courses, asked.user.regulation_year, asked.semester or now)
        asked.text = " ".join(match.text.split())
    if kind != "papers" and not asked.named and (again := asked.take(PROGRAMME)):
        # "Syllabus of os in ai": with the name of a course beside it, "ai" is the programme.
        await _set_programme(db, asked, again[1])
        theirs = await course_names.courses_of(db, asked.user, asked.programme) if asked.programme else []
        if (match := course_names.find(asked.phrase, theirs, filler)).courses and asked.programme != own:
            asked.found, asked.sure = match.courses, match.sure
            asked.courses = course_names.meant(match.courses, asked.user.regulation_year, asked.semester)


def _may_name_a_course(text: str) -> bool:
    return any(len(word) > 2 and word not in _FILLER for word in re.findall(r"[a-z0-9]+", text))


def _which(asked: _Asked) -> Found:
    names = list(dict.fromkeys(course.name for course in asked.courses))[:6]
    return Found(
        ask=f"Which course do you mean by {asked.phrase}?",
        choices=[re.sub(rf"\b{re.escape(asked.phrase)}\b", name, asked.said, count=1) for name in names],
    )


# ---------------------------------------------------------------------------------------------------------------------
# Past papers


async def _as_a_topic(db: AsyncSession, asked: _Asked) -> Found | None:
    """ "Fourier transform" is a topic of the papers, though several courses have "transforms" in their names."""
    text = re.sub(r"\b(?:differences? between|compar\w+)\b", " | ", asked.text.replace("@", asked.phrase))
    for pattern in (_LAST_YEARS, _YEARS, _AMOUNT, _PAPER, _EXAM):
        text = pattern.sub(" | ", text)
    topic = _topic(text)
    if not topic or topic == asked.phrase:
        return None
    now = await _studied_now(db, asked)
    return await pyq_service.naming(db, asked.user, topic, None, now, None, as_phrase=True)


async def _papers(db: AsyncSession, asked: _Asked) -> Lookup | Found | None:
    course = asked.course
    exam_type = next((kind for kind, pattern in _EXAM_TYPES[1:] if asked.take(pattern)), None)
    study = asked.take(_WHAT_TO_STUDY) is not None
    asked.take(_WITH_ANSWERS)
    unit_wise = asked.take(_UNIT_WISE) is not None
    unit = asked.take(_UNIT)
    marks = asked.take(_MARKS)
    last_years, years = asked.take(_LAST_YEARS), asked.take(_YEARS)
    important = asked.take(_IMPORTANT) is not None or study
    which_unit = important and asked.says(_WHICH_UNIT)
    amount = asked.take(_AMOUNT)
    whole = amount is not None and _amount(amount) == 1 and asked.says(_ONE_PAPER)
    counted, pattern = asked.take(_HOW_MANY) is not None, asked.take(_PATTERN) is not None
    newest, difficult = asked.take(_NEWEST) is not None, asked.take(_DIFFICULT) is not None
    papers_named = re.search(r"\b(?:papers?|qps?|question ?banks?)\b", asked.said) is not None
    asked.take(_PAPER)
    asked.take(_EXAM)
    asked.take(_SMALL_EXAM)
    if important:
        asked.take(_WANTS_TOPICS)
    topic = _topic(asked.text)
    if topic and (topic in _NO_TOPIC or not _WANTS_TOPICS.sub(" ", topic).strip()):
        return None  # "Questions on the topics" leaves open which.
    span = _span(asked, last_years, years)
    kind = _IN_PAPERS.get(exam_type or "")
    worth = (_NUMBERS.get(marks[1]) or int(marks[1])) if marks else None
    number = number_of(unit[1]) if unit else None

    async def naming(wanted: str, name: str | None, first: Sequence[str], as_phrase: bool = False) -> Found | None:
        for only in dict.fromkeys((worth, None)):
            found = await pyq_service.naming(
                db,
                asked.user,
                wanted,
                name,
                first,
                _amount(amount),
                exam_type=kind,
                years=span,
                unit=number,
                marks=only,
                heaviest=difficult,
                as_phrase=as_phrase,
            )
            if found and only != worth:
                found.direct = f"No past question on {wanted} has exactly {worth} marks. {found.direct}"
            if found:
                return found
        return None

    if topic and course and asked.sure < 2:
        # "Dynamic programming" is a topic, though a course has "dynamics" in its name.
        together = _topic(asked.text.replace("@", asked.phrase))
        if found := await naming(together, None, await _studied_now(db, asked), as_phrase=True):
            return found
    if topic and (important or pattern or counted or unit_wise or len(topic.split()) > 6):
        return None
    if course is None and not topic:
        if (important or marks) and not (unit or asked.phrase) and (now := await _studied_now(db, asked)):
            what = "The important topics" if asked.says(_WANTS_TOPICS) else "The important questions"
            wants = "Important topics"
            if marks:
                what, wants = f"Past questions with {marks[1]} marks", f"{marks[1]} mark questions"
            return Found(ask=f"{what} of which course?", choices=[f"{wants} of {name}" for name in now[:6]])
        if marks or unit or amount or important or pattern or newest or difficult or asked.phrase:
            return None
        return await _of_a_semester(db, asked)
    if course is None:
        found = await naming(topic, None, await _studied_now(db, asked))
        return found or await syllabus_facts.not_in_papers(db, asked.user, topic, None)
    about = paper_facts.Asked(course.name, kind, *span)
    if topic:
        found = await naming(topic, course.name, [])
        return found or await syllabus_facts.not_in_papers(db, asked.user, topic, course.name)
    facts: Found | None = None
    if which_unit:
        facts = await paper_facts.units(db, asked.user, about)
    elif pattern:
        facts = await paper_facts.pattern(db, asked.user, about)
    elif counted and not (unit or marks):
        facts = await paper_facts.overview(db, asked.user, about)
    elif (newest or whole) and not (marks or unit or important or unit_wise):
        facts = await paper_facts.newest(db, asked.user, about)
    if facts:
        return facts
    if difficult:
        return await pyq_service.of_course(
            db, asked.user, course.name, _amount(amount), exam_type=kind, years=span, heaviest=True
        )
    wanted = {
        "course": course.name,
        "exam_type": exam_type,
        "unit": number,
        "marks": worth,
        "about": "by_unit" if unit_wise else "important_topics" if important else None,
        "paper_year": span[0] if span[0] == span[1] else None,
    }
    lookup = Lookup.model_validate({"tool": "papers", **{key: value for key, value in wanted.items() if value}})
    plain = not (lookup.about or lookup.unit or lookup.marks)
    if plain and papers_named and not amount and span == (None, None):
        # The papers themselves are wanted, and a table of them opens each one.
        return await paper_facts.overview(db, asked.user, about) or lookup
    if plain and (amount or span != (None, None)):
        return await pyq_service.of_course(db, asked.user, course.name, _amount(amount), exam_type=kind, years=span)
    return lookup


def _amount(found: re.Match[str] | None) -> int | None:
    return min(_NUMBERS.get(found[1]) or int(found[1]), 20) if found else None


def _span(
    asked: _Asked, last_years: re.Match[str] | None, years: re.Match[str] | None
) -> tuple[int | None, int | None]:
    if last_years:
        count = _NUMBERS.get(last_years[1]) or int(last_years[1])
        return asked.today.year - count + 1, asked.today.year
    if years:
        return int(years[1]), int(years[2] or years[1])
    return None, None


_NO_TOPIC = frozenset("study it that this them these those exam test quiz something anything".split())


def _topic(text: str) -> str:
    """The words between those that were recognised: "er diagram" in "dbms er diagram questions"."""
    parts = []
    for part in re.split(r"[|@]", text):
        words = re.findall(r"[a-z0-9+#][a-z0-9+#'./-]*", part)
        while words and words[0] in _TOPIC_FILLER | {"and"}:
            words.pop(0)
        while words and words[-1] in _TOPIC_FILLER | {"and"}:
            words.pop()
        if words:
            parts.append(" ".join(words))
    return " ".join(parts)


async def _studied_now(db: AsyncSession, asked: _Asked) -> list[str]:
    """The courses of the reader's semester, whose questions come first."""
    now = asked.own_semester()
    if not now or not asked.user.department_code:
        return []
    known = await course_names.courses_of(db, asked.user, asked.user.department_code)
    regulation = asked.user.regulation_year or max((course.regulation for course in known), default="")
    return [course.name for course in known if course.semester == now and course.regulation == regulation]


async def _of_a_semester(db: AsyncSession, asked: _Asked) -> Found | None:
    """ "Third sem question papers", and "pyq" alone, which means the courses of now."""
    programme = asked.programme or asked.user.department_code
    semesters = [asked.semester or asked.own_semester()] if not asked.year else [2 * asked.year - 1, 2 * asked.year]
    if asked.programme and not (asked.semester or asked.year) and asked.programme != asked.user.department_code:
        return None
    if not programme or None in semesters:
        return None
    known = await course_names.courses_of(db, asked.user, programme)
    own = programme == asked.user.department_code
    regulation = asked.user.regulation_year if own else None
    regulation = regulation or max((course.regulation for course in known), default="")
    names = [course.name for course in known if course.semester in semesters and course.regulation == regulation]
    if not names:
        return None
    which = f"semester {listed(semesters)} of {programme}"
    return await paper_facts.of_courses(db, asked.user, list(dict.fromkeys(names)), which)


# ---------------------------------------------------------------------------------------------------------------------
# Exams


_DAYS_LEFT = re.compile(
    r"\bhow (?:many (?:more )?(?:days?|weeks?)|long|far)(?: (?:are|is))?(?: there)?(?: (?:left|more|remaining|to go))?"
    r"(?: (?:for|until|till|to|before))?\b"
)


async def _exams(db: AsyncSession, asked: _Asked) -> Lookup | Found | None:
    course = asked.course
    exam_type = next((kind for kind, pattern in _EXAM_TYPES if asked.take(pattern)), None)
    asked.take(_EXAM)
    batch = asked.take(re.compile(r"\b(20[12]\d)(?: (?:batch|admissions?))?\b"))
    times, hall = asked.take(_TIMES) is not None, asked.take(_HALL) is not None
    asked.take(_DAYS_LEFT)
    if asked.rest() or (asked.phrase and not course):
        return None
    if asked.supplementary:
        name = (course.code if CODE.fullmatch(asked.phrase) else course.name) if course else None
        return await exam_facts.supplementary(db, asked.user, name, asked.today)
    if hall:
        return await exam_facts.halls(db, asked.user)
    if times and not course and not asked.programme:
        return await exam_facts.hours(db, asked.user, exam_type)
    semester = asked.semester or (2 * asked.year if asked.year else None)
    own = asked.own_semester()
    return asked.wanted(
        "exams",
        exam_type=exam_type,
        course=course.name if course else None,
        # "This sem" is the reader's own batch, which needs no saying.
        semester=semester if semester != own or asked.programme else None,
        batch_year=int(batch[1]) if batch else None,
    )


# ---------------------------------------------------------------------------------------------------------------------
# Courses


async def _courses(db: AsyncSession, asked: _Asked, first: bool) -> Lookup | Found | None:
    if asked.says(_IN_THE_WEEK) and not asked.says(_WHEN_STUDIED):
        return None  # "When is my os lab" is a question for the timetable.
    if (needed := _NEEDED.fullmatch(asked.said)) and (found := await _is_needed(db, asked, needed["then"])):
        return found
    exam_type = next((kind for kind, pattern in _EXAM_TYPES[1:] if asked.take(pattern)), None)
    if asked.course is None:
        if (only := _UNIT.fullmatch(asked.said)) and (now := await _studied_now(db, asked)):
            named = f"Unit {number_of(only[1])}"
            return Found(ask=f"{named} of which course?", choices=[f"{named} of {name}" for name in now[:6]])
        return None if asked.phrase or exam_type else await _without_a_course(db, asked)
    course = asked.course
    unit, everywhere = asked.take(_UNIT), asked.take(_EVERYWHERE) is not None
    regulation = asked.take(_REGULATION)
    portion = exam_type and re.search(r"\b(?:portions?|syllabus|topics?|units?|chapters?|covered|study)\b", asked.said)
    facets = [name for name, pattern in _FACETS if asked.take(pattern)]
    card = asked.take(_CARD) is not None or asked.semester_named
    later = asked.says(_WHEN_STUDIED) and course.semester != asked.own_semester()
    asked.take(re.compile(r"\b(?:study|studied|learn|learned|taught|teach)\b"))
    if not facets and asked.says(_WHAT_IT_COVERS):
        asked.take(re.compile(r"\b(?:contains?|includes?|deals?)\b"))
        facets = ["syllabus"]
    about_it = asked.says(_WHAT_IS) and _OF_THE_CAMPUS.match(course.code) is not None
    if "LIV" in course.code and not facets and (about_it or asked.says(_CHOSEN)):
        return await elective_facts.live_in_labs(db, asked.user, asked.programme, [one.code for one in asked.found])
    asked.take(_WHAT_IS)
    asked.take(_EXAM)
    if asked.rest():
        return None
    if portion:
        about = paper_facts.Asked(course.name, _IN_PAPERS.get(str(exam_type)))
        if known := await paper_facts.units(db, asked.user, about, portion=True):
            return known
        facets = ["syllabus"]
    if everywhere:
        return await course_elsewhere(db, asked.user, course.name)
    if exam_type and not facets:
        return None
    if unit and not facets:
        facets = ["syllabus"]
    alone = asked.said in (asked.phrase, f"about {asked.phrase}") and first
    # "Does ece have dbms" names nothing else than a programme and a course.
    if not (facets or card or later or alone or about_it or asked.programme or CODE.fullmatch(asked.phrase)):
        return None
    year = int(regulation[1]) if regulation else None
    batch = regulation is not None and re.match(r"batch|admission", regulation[2] or "") is not None
    return asked.wanted(
        "courses",
        course=course.code if CODE.fullmatch(asked.phrase) else course.name,
        semester=asked.semester if asked.semester_named else None,
        about=facets[0] if facets else None,
        unit=number_of(unit[1]) if unit else None,
        regulation_year=None if batch else year,
        batch_year=year if batch else None,
    )


async def _is_needed(db: AsyncSession, asked: _Asked, then: str) -> Lookup | None:
    """ "Do I need dsa for daa" asks for the prerequisites of the second course."""
    known = await course_names.courses_of(db, asked.user, asked.user.department_code)
    match = course_names.find(then, known, lambda word: word in _FILLER)
    if not match.courses or set(re.findall(r"[a-z0-9]+", match.text)) - _FILLER or not asked.phrase:
        return None
    likely = course_names.meant(match.courses, asked.user.regulation_year, asked.own_semester())
    return Lookup(tool="courses", course=likely[0].name, about="prerequisites") if len(likely) == 1 else None


_SYLLABUS_OF_ALL = re.compile(
    r"(?:(?:show|give|tell|send|i want|i need)(?: me)? )?(?:the |full |whole |entire )*(?:syllabus|portions?)"
    r"(?: (?:and|with|n) (?:the )?credits?)?"
    r"(?: (?:of|for)(?: (?:all|my|our|the|every|each|this|current))*(?: (?:subjects?|courses?|papers))?"
    r"(?: (?:in |of |for )?(?:this|my|our|the|current) sem(?:ester)?)?)?"
)


async def _without_a_course(db: AsyncSession, asked: _Asked) -> Lookup | Found | None:
    """ "My subjects", "how many credits next sem" and "third year subjects cse"."""
    listing = asked.take(_LIST) is not None or (asked.semester is not None and asked.says(_STUDIED))
    # "Semester 5 of cse 2019" and "minor in data science".
    listing = listing or (asked.programme or "").startswith("MINOR-")
    listing = listing or (asked.semester_named and asked.programme is not None)
    labs = re.search(r"\b(?:labs?|laborator(?:y|ies)|practicals?)\b", asked.said) is not None
    if re.search(r"\belectives?\b|\bcodes?\b", asked.said) or not listing:
        return None
    if _SYLLABUS_OF_ALL.fullmatch(asked.said) and (now := await _studied_now(db, asked)):
        return Found(ask="The syllabus of which course?", choices=[f"Syllabus of {name}" for name in now[:8]])
    regulation, counted = asked.take(_REGULATION), asked.take(_HOW_MANY) is not None or asked.says(_HOW_MANY)
    studied = asked.take(_STUDIED) is not None
    asked.take(re.compile(r"\b(?:core|list|all|whole|entire)\b"))
    if asked.rest():
        return None
    credits = re.search(r"\bcredits?\b", asked.said) is not None
    mine = re.search(r"\b(?:my|our|i|we)\b", asked.said) is not None
    semester = asked.semester
    year = int(regulation[1]) if regulation else None
    batch = regulation is not None and re.match(r"batch|admission", regulation[2] or "") is not None
    of = {"regulation_year": None if batch else year, "batch_year": year if batch else None}
    if credits and semester is None and asked.year is None:
        return asked.wanted("courses", about="total_credits", **of) if asked.programme or counted else None
    if semester is None and asked.year is None and not asked.programme:
        if not (mine or counted or studied) or not (semester := asked.own_semester()):
            return None
    wanted = [semester] if semester or not asked.year else [2 * asked.year - 1, 2 * asked.year]
    lookups = [
        asked.wanted(
            "courses",
            semester=one,
            labs_only=(labs and not re.search(r"\b(?:subjects?|courses?) .*\band labs?\b", asked.said)) or None,
            **of,
        )
        for one in wanted
        if one is None or 1 <= one <= 10
    ]
    if len(lookups) == 1:
        return lookups[0]
    return await together(db, asked.user, lookups, asked.today) if lookups else None
