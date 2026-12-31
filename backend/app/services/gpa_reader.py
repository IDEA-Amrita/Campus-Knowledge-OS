"""Reads "os A, daa B+, coa 88, my cgpa is 7.8, what will it be" and "what sgpa do i need for 8.5 cgpa".

Every word has to be a course, a grade, a number that is understood or filler. Otherwise the message is about
something else. A later message such as "what if os is A+" changes the grades that were named before.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import CurrentUser
from app.services import course_names, gpa_service, rule_facts
from app.services.course_names import Course
from app.services.gpa_service import Result, Row, Semester, said
from app.services.lookup_service import Found, evidence_from, listed
from app.services.quick_plan import CODES, NAMES
from app.services.search_service import Evidence
from app.services.timetable_service import table

LONGEST = 80
_AVERAGE = r"(?:c\.?g\.?p\.?a|s\.?g\.?p\.?a|g\.?p\.?a)"
_GRADES = {"o": "O", "a+": "A+", "a": "A", "b+": "B+", "b": "B", "c": "C", "p": "P", "f": "F"}
_NUMBER = r"\d{1,3}(?:\.\d{1,2})?"
_ANY_GRADE = r"(?:[ab]\+|[oabcpf])"
_THEM = r"(?:subjects?|courses?|papers?|of them)"
_ALL = re.compile(
    rf"\b(?P<one>{_ANY_GRADE})(?!\w)(?: grades?)? (?:in|for) (?:all|every|each|everything)\b"
    rf"(?: (?:the |my )?(?:other )?{_THEM})?"
    rf"|\b(?:all|straight|every {_THEM}) (?P<two>{_ANY_GRADE})(?: ?'?s)?(?![\w+])"
    rf"|\b(?:the )?(?:rest|others?|remaining)(?: {_THEM})?(?: (?:is|are|all|as|in|with))?"
    rf" (?P<three>{_ANY_GRADE})(?![\w+])"
)
_SEMESTER = re.compile(r"\b(?:sem(?:ester)?[ -]?([1-8])|([1-8])(?:st|nd|rd|th) sem(?:ester)?|s([1-8]))\b")
_WANTED = re.compile(
    r"\b(?:need|needed|required|reach|target|want|aim\w*|raise|increase|to (?:get|have|make|become|achieve))\b"
)
_WANTS = (
    r"(?:to (?:get|reach|have|make|achieve|score|become|raise|maintain|keep)|reach|target(?: of| is)?|want"
    r"|aim(?:ing)? (?:for|at)|need(?: a| an)?|raise|increase|for(?: a| an)?|to|at least|above|make it|get)"
)
# "What sgpa do i need for 8.5 cgpa", "to reach 8" and "target 8.5".
_TARGET = re.compile(
    rf"\b{_WANTS}(?: (?:my|it|the|a|an|cgpa|to|of|up|overall))* (?P<wanted>{_NUMBER})"
    r"(?! ?(?:sgpa|marks?|credits?|sem))(?![\w.])"
)
_SO_FAR = re.compile(
    rf"\bcgpa(?: (?:is|of|was|now|so far|till now|currently|right now|until now|at|as))* (?P<one>{_NUMBER})(?![\w.])"
    rf"|(?<![\w.+])(?P<two>{_NUMBER})(?: (?:as|is))?(?: (?:my|the|current|present|overall))* cgpa\b"
)
# "I have 7.8 now", when a CGPA is asked for.
_HAVE = re.compile(
    r"\b(?:i have|i've|ive|i am at|im at|i'm at|currently|now at|have|having)(?: (?:a|an|got))*"
    r" (?P<one>\d\.\d{1,2})(?![\w.])"
    r"|(?<![\w.+])(?P<two>\d(?:\.\d{1,2})?) (?:now|currently|so far|till now|until now|at present|right now)\b"
)
_THIS_TIME = re.compile(
    rf"\bsgpa(?: (?:is|of|was|as|this sem(?:ester)?))* (?P<one>{_NUMBER})(?![\w.])"
    rf"|(?<![\w.+])(?P<two>{_NUMBER}) sgpa\b"
)
_CREDITS = re.compile(r"\b(\d{2,3}) credits(?: (?:so far|done|completed|earned|till now))?\b")
_BARE = re.compile(r"(?:it is |its |it's |about )?(\d(?:\.\d{1,2})?)")
# The regulations have rules for these.
_RULES = re.compile(
    r"\bpercentages?\b|\bpercent\b|%|\bfirst class\b|\bdistinction\b|\bminors?\b|\bminimum\b|\beligib\w*"
)
_OPEN = re.compile(
    r"(?:(?:can (?:you|u)|please|how (?:do|can) i|i want to|help me(?: to)?|to) )*"
    r"(?:calculate|compute|find|predict|estimate|work out|check)"
    r"(?: (?:my|the|expected|future|next|this|sem(?:ester)?(?: \d)?|\d(?:st|nd|rd|th)?|probable|possible|estimated))*"
    rf" {_AVERAGE}|(?:my )?(?:expected )?{_AVERAGE} (?:calculator|calculation|predictor)"
)
_CUES = set(
    """calculate compute find predict estimate check work out what whats which will would should could can do does
    did be is are was were if i im i'm ive i've my me mine we the a an it its it's this that these for of in on at
    to with and or then so far now till until by from have has had having got get gets getting give gives given
    score scored scoring scores make makes made become becomes come comes sgpa cgpa gpa cg sg grade grades mark
    marks point points average expected expect new current present previous last next final overall total sem
    semester end mid course courses subject subjects paper papers exam exams credits credit how much many need
    needed needs required reach target want aim achieve maintain keep raise increase improve at least above below
    around about min max maximum possible all every each everything rest other others remaining straight while
    when after before tell show please pls bro using use you u your as same also only just still already say
    suppose assume lets let change changes changed instead not no like else any anything completed done earned out
    hundred assuming based btech branch department dept batch student am calculator calculation up low high higher
    lower than more less actually maybe probably think except but excluding apart bring push take takes taken""".split()
)


@dataclass
class _Asked:
    grades: dict[str, str] = field(default_factory=dict)  # By the key of the course.
    marks: dict[str, float] = field(default_factory=dict)
    all: str | None = None
    semester: int | None = None
    programme: str | None = None
    so_far: Decimal | None = None
    this_time: Decimal | None = None
    target: Decimal | None = None
    credits: Decimal | None = None
    strangers: list[str] = field(default_factory=list)  # Courses that are not in this semester.

    @property
    def named(self) -> bool:
        return bool(self.grades or self.marks or self.all)


def _tidy(message: str) -> str:
    text = message.lower().replace("\u2019", "'").replace("\u2013", "-")
    text = re.sub(r"\b([ab]) ?(?:plus|\+)(?!\w)", r"\1+", text)
    text = re.sub(r"[?!;:()\[\]\"=]+", " ", text)
    text = re.sub(r"(?<=[a-z+\d]) - (?=[a-z\d])|(?<=[a-z])-(?=\d|[ab]\+|[oabcpf]\b)", " ", text)
    return " ".join(re.sub(r",|\.(?=\s|$)", " , ", text).split())


def _number(value: str | None) -> Decimal | None:
    return Decimal(value) if value else None


def _average_in(text: str, pattern: re.Pattern[str]) -> tuple[Decimal | None, str]:
    """The average that a pattern finds, and the text without it. More than 10 is no average."""
    for found in pattern.finditer(text):
        value = _number(next((one for one in found.groups() if one), None))
        if value is not None and value <= 10:
            return value, f"{text[: found.start()]} , {text[found.end() :]}"
    return None, text


def _pairs(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """The courses with what stands beside them, such as ("os", "a") and ("coa", "88"), and the words that are left."""
    found: list[tuple[str, str]] = []
    left: list[str] = []
    words: list[str] = []
    first: str | None = None  # "A in os": the grade came before the course.

    def named() -> list[str]:
        return [word for word in words if word not in _CUES]

    def close(value: str | None) -> None:
        nonlocal words, first
        value, first = value or first, None
        if named() and value:
            found.append((" ".join(named()), value))
        else:
            left.extend(named())
        words = []

    tokens = text.split()
    for at, token in enumerate(tokens):
        value = token in _GRADES or re.fullmatch(_NUMBER, token) is not None
        after = tokens[at + 1] if at + 1 < len(tokens) else ""
        leads = after in ("in", "for", "on")
        if token in (",", "and", "&"):
            if named() and (first or after not in _GRADES):
                close(None)
        elif value and leads and not named():
            words, first = [], token
        elif value and named():
            if first is None:
                close(token)
            else:
                close(None)
                first = token if leads else None
        elif value and token not in _CUES:
            left.append(token)
        else:
            words.append(token)
    close(None)
    return found, left


def _row_for(words: str, rows: Sequence[Row], known: Sequence[Course]) -> Row | None:
    """The course of the semester that is meant, or the place for an elective."""
    match = course_names.find(words, known, lambda word: word in _CUES)
    if match.courses and not set(match.text.replace("@", " ").split()) - _CUES:
        codes = {course.code for course in match.courses}
        held = [row for row in rows if row.code in codes]
        if len(held) == 1:
            return held[0]

    def plain(text: str) -> set[str]:
        return {re.sub(r"^i$", "1", word.rstrip("s")) for word in re.findall(r"[a-z0-9]+", text.lower())}

    asked = plain(words) - {"amrita"}
    for row in rows:
        name = plain(row.name) | ({"avp"} if "value" in row.name.lower() else set())
        if row.code is None and asked and asked <= name | {"elective", "programme", "program"} and asked & name:
            return row
    return None


def _averages(asked: _Asked, text: str, before: Mapping[str, Any]) -> str:
    """Takes the averages and their credits out of the text."""
    if credits := _CREDITS.search(text):
        asked.credits = Decimal(credits[1])
        text = _CREDITS.sub(" ", text)
    asked.this_time, text = _average_in(text, _THIS_TIME)
    if _WANTED.search(text) or (before and re.match(r"(?:and |what about )?(?:for|to) \d", text)):
        asked.target, text = _average_in(text, _TARGET)
    asked.so_far, text = _average_in(text, _SO_FAR)
    if asked.so_far is None and (before or "cgpa" in text):
        asked.so_far, text = _average_in(text, _HAVE)
    if before and asked.so_far is None and (bare := _BARE.fullmatch(text)):
        asked.so_far, text = Decimal(bare[1]), ""  # The answer to "What is your CGPA so far?".
    return text


async def _read(
    db: AsyncSession, user: CurrentUser, text: str, before: Mapping[str, Any], today: date
) -> tuple[_Asked, Semester] | None:
    asked = _Asked()
    if named := _SEMESTER.search(text):
        asked.semester = int(next(one for one in named.groups() if one))
        text = _SEMESTER.sub(" ", text)
    if degree := re.search(rf"\b({CODES})\b(?!\s*[a-h]\b|['.+])", text):
        asked.programme = NAMES[degree[1]]
        text = f"{text[: degree.start()]} {text[degree.end() :]}"
    text = _averages(asked, " ".join(text.split()), before)
    if whole := _ALL.search(text):
        asked.all = _GRADES[next(one for one in whole.groups() if one)]
        text = f"{text[: whole.start()]} , {text[whole.end() :]}"
    regulation = None if asked.programme else before.get("regulation")
    programme, number = asked.programme or before.get("programme"), asked.semester or before.get("semester")
    plan = await gpa_service.semester(db, user, today, programme, regulation, number)
    if plan is None:
        return None
    pairs, left = _pairs(text)
    if set(left) - {","}:
        return None
    offered = await course_names.courses_of(db, user, plan.programme)
    courses = [one for one in offered if one.regulation == plan.regulation]
    here = [one for one in courses if one.code in {row.code for row in plan.rows}]
    for words, value in pairs:
        row = _row_for(words, plan.rows, here)
        if row is None:
            if course_names.find(words, courses, lambda word: word in _CUES).sure < 2:
                return None
            asked.strangers.append(words)
        elif value in _GRADES:
            asked.grades[row.key] = _GRADES[value]
        elif float(value) <= 100:
            asked.marks[row.key] = float(value)
    return asked, plan


async def asked_about(
    db: AsyncSession, user: CurrentUser, message: str, previous: Mapping[str, Any] | None, today: date
) -> Found | None:
    """None when no average is to be worked out."""
    text = _tidy(message)
    before = previous if previous and previous.get("tool") == "gpa" else {}
    about = re.search(rf"\b{_AVERAGE}\b", text) or _ALL.fullmatch(text.strip(" ,"))
    if not (before or about) or len(text.split()) > LONGEST or _RULES.search(text):
        return None
    if _OPEN.fullmatch(text.strip(" ,")):
        return await _how_to_ask(db, user, today)
    if (read := await _read(db, user, text, before, today)) is None:
        return None
    asked, plan = read
    if not (asked.named or asked.target is not None or asked.this_time is not None or (before and asked.so_far)):
        return None
    if (printed := await gpa_service.grade_points(db, user)) is None:
        return None
    book, points = printed
    grades, marks = _with_those_before(asked, plan, before)
    so_far = asked.so_far if asked.so_far is not None else _number(before.get("cgpa"))
    credits = asked.credits or _number(before.get("credits_before"))
    done = credits if credits is not None else plan.before
    if asked.this_time is not None:
        return _from_sgpa(plan, asked.this_time, so_far, done)
    # "8.1" after "What is your CGPA so far?" goes on with the target that was named.
    waits = bool(before) and not asked.named and before.get("cgpa") is None
    target = asked.target if asked.target is not None else _number(before.get("target")) if waits else None
    noted = _noted(plan, grades, marks, so_far, credits, target)
    if target is not None and so_far is None and plan.number > 1:
        return Found(ask="What is your CGPA so far?", choices=["7.0", "8.0", "9.0"], noted=noted)
    letters = {**gpa_service.grades_for(marks, book), **grades}
    result = gpa_service.calculate(plan, points, letters, so_far, credits, target, bool(marks))
    if target is not None and not asked.named:
        result.semester = result.overall = None  # The grades that were named before are known already.
    if not result.semester and not result.target:
        return None
    found = _written(plan, result, book, so_far, done, marks, asked.strangers)
    found.noted = noted
    return found


def _with_those_before(
    asked: _Asked, plan: Semester, before: Mapping[str, Any]
) -> tuple[dict[str, str], dict[str, float]]:
    """The grades and marks of this message with those of the messages before it."""
    if asked.all:
        named = {**asked.grades, **asked.marks}
        others = {row.key: asked.all for row in plan.rows if not row.optional and row.key not in named}
        return {**others, **asked.grades}, dict(asked.marks)
    same = plan.number == before.get("semester") and plan.programme == before.get("programme")
    grades, marks = (dict(before.get(kind) or {}) if same else {} for kind in ("grades", "marks"))
    grades = {key: grade for key, grade in grades.items() if key not in asked.marks}
    marks = {key: value for key, value in marks.items() if key not in asked.grades}
    return {**grades, **asked.grades}, {**marks, **asked.marks}


def _noted(
    plan: Semester,
    grades: Mapping[str, str],
    marks: Mapping[str, float],
    so_far: Decimal | None = None,
    credits: Decimal | None = None,
    target: Decimal | None = None,
) -> dict[str, Any]:
    kept: dict[str, Any] = {"tool": "gpa", "programme": plan.programme, "regulation": plan.regulation}
    kept |= {"semester": plan.number, "grades": dict(grades), "marks": dict(marks)}
    averages = {"cgpa": so_far, "credits_before": credits, "target": target}
    return kept | {name: str(value) for name, value in averages.items() if value is not None}


def _credits_of(plan: Semester) -> Evidence:
    lines = [f"{row.code or ''} {row.name}: {said(row.credits)} credits".strip() for row in plan.rows]
    held = "\n".join([f"Semester {plan.number}, {said(plan.credits)} credits", *lines])
    return evidence_from(plan.document, plan.rows[0].page if plan.rows else 1, f"Semester {plan.number}", held)


def _written(
    plan: Semester,
    result: Result,
    book: rule_facts.Book,
    so_far: Decimal | None,
    done: Decimal | None,
    marks: Mapping[str, float],
    strangers: Sequence[str],
) -> Found:
    lines: list[str] = []
    if now := result.semester:
        count = len(result.counted)
        few = "" if not result.missing else f" over the {count} courses you named" if count > 1 else " over one course"
        lines.append(f"**Expected SGPA: {now.value}**{few}, semester {plan.number} of {plan.title} {plan.regulation}.")
        if result.overall and so_far is not None and done:
            lines[0] += f" **Your CGPA would be {result.overall.value}**{' with these alone' if few else ''}."
        rows = []
        for row, grade, worth in result.counted:
            given = f"{grade} ({said(marks[row.key])} marks)" if row.key in marks else grade
            rows.append([row.name, said(row.credits), given, said(worth), said(row.credits * worth)])
        rows.append(["**Sum**", f"**{said(now.credits)}**", "", "", f"**{said(now.points)}**"])
        lines += ["", *table(["Course", "Credits [1]", "Grade", "Points [2]", "Credits \u00d7 points"], rows)]
    if target := result.target:
        lines += [""] if lines else []
        lines.append(_target_line(plan, target))
        if target.later is not None and target.needed > 0:
            reached = f"Over all semesters that are left you need {said(target.later)} on average."
            never = "Even the best grades until the end of the degree would not be enough for it."
            lines += ["", reached if target.later <= 10 else never]
    lines += ["", "**How it is worked out** [2]", ""]
    lines += [f"- {one}" for one in gpa_service.steps(plan, result, so_far, done)]
    if done and so_far is not None:
        lines.append(f"- {said(done)} are the credits of the semesters before it. [1] Tell me if yours differ.")
    if result.missing and result.semester:
        lines += ["", f"Not counted, because you named no grade: {listed([row.name for row in result.missing])}."]
    if strangers:
        lines += ["", f"Not a course of semester {plan.number}: {listed(list(strangers))}."]
    if result.estimated and result.semester:
        estimate = "**The grades for marks are an estimate.** Regular courses are graded relative to the class."
        lines += ["", f"{estimate} The regulations print the marks for each grade only for online courses. [2]"]
    held = [words for page in sorted(book.quoted) for words in book.quoted[page]]
    evidence = [_credits_of(plan)]
    evidence.append(evidence_from(book.document, min(book.quoted, default=1), "Grades", "\n".join(held)))
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True, compared=True)


def _target_line(plan: Semester, target: gpa_service.Target) -> str:
    wanted = said(target.wanted)
    if target.needed <= 0:
        return f"You keep a CGPA of {wanted} with any passing grades in semester {plan.number}."
    if target.needed > 10:
        return (
            f"**A CGPA of {wanted} can't be reached in semester {plan.number} alone.** It would take an SGPA of"
            f" {said(target.needed)}. With 10 points in every course you get to **{said(target.best)}**."
        )
    article = "An" if (target.grade or "")[:1] in ("A", "O") else "A"
    grade = f" {article} **{target.grade}** in every course is enough." if target.grade else ""
    return f"You need an **SGPA of {said(target.needed)}** in semester {plan.number} for a CGPA of {wanted}.{grade}"


def _from_sgpa(plan: Semester, this_time: Decimal, so_far: Decimal | None, done: Decimal | None) -> Found | None:
    """ "8.1 cgpa so far and 9 sgpa this sem, what is my new cgpa"."""
    if so_far is None or not done:
        return None  # "My sgpa was 8, what does it mean".
    total = done + plan.credits
    value = gpa_service.rounded((so_far * done + this_time * plan.credits) / total)
    points = f"{said(so_far)}\u00d7{said(done)} + {said(this_time)}\u00d7{said(plan.credits)}"
    lines = [
        f"**Your CGPA would be {value}** after semester {plan.number}, with an SGPA of {said(this_time)}.",
        "",
        f"CGPA = ({points}) \u00f7 {said(total)} = **{value}** [1]",
        "",
        f"{said(done)} are the credits of the semesters before it, and {said(plan.credits)} those of semester"
        f" {plan.number}. Tell me if yours differ.",
    ]
    found = Found([_credits_of(plan)], direct="\n".join(lines), settled=True, computed=True, compared=True)
    found.noted = _noted(plan, {}, {}, so_far)
    return found


async def _how_to_ask(db: AsyncSession, user: CurrentUser, today: date) -> Found | None:
    """ "Calculate my gpa", before any grade is named."""
    plan = await gpa_service.semester(db, user, today)
    if plan is None:
        return None
    lines = [
        f"Tell me your grades or marks for semester {plan.number}, real or expected, and I work out the SGPA. [1]",
        "",
        f"The courses are: {', '.join(row.name for row in plan.rows if not row.optional)}.",
        "",
        "You can write it like this: **os A, daa B+, coa 88, my cgpa is 7.8**. Your CGPA so far is only needed for the"
        " new CGPA. The page **GPA calculator** in the menu does the same with a list to fill in.",
    ]
    choices = ["A in all subjects", "What SGPA do I need for a CGPA of 8.5?"]
    found = Found([_credits_of(plan)], direct="\n".join(lines), choices=choices, settled=True, computed=True)
    found.noted = _noted(plan, {}, {})
    return found
