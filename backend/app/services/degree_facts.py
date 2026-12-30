"""The reader's own degree: the credits done and left, and how the courses of a semester are marked."""

import re
from collections.abc import Sequence
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models import CurriculumChunk, CurriculumCourse
from app.processing.campus.calendar import say_date
from app.processing.curriculum.evaluation import Marking, read_marking
from app.schemas.auth import CurrentUser
from app.services import calendar_reader, calendar_service, class_service, lookup_service, rule_facts
from app.services.calendar_days import GROUPS, group_of
from app.services.compare_facts import Printed, curriculum, semesters_in
from app.services.lookup_service import Found, evidence_from, listed
from app.services.programmes import match_programme
from app.services.quick_plan import CODES, NAMES
from app.services.search_service import Evidence
from app.services.timetable_service import table


def _left(text: str, known: set[str]) -> list[str]:
    return [word for word in re.findall(r"[a-z0-9+#][a-z0-9+#'.]*", text) if word.strip(".") not in known]


async def _own(db: AsyncSession, user: CurrentUser, text: str) -> tuple[Printed, str] | None:
    """The curriculum of the reader, or of the programme that the message names, and the message without its name."""
    codes = list(dict.fromkeys(NAMES[one] for one in re.findall(rf"\b({CODES})\b(?!['.])", text)))
    if len(codes) > 1 or not (codes or user.department_code):
        return None
    titles = await lookup_service.programme_titles(db, user)
    programme = match_programme(codes[0] if codes else user.department_code, dict.fromkeys(titles, ""))
    plan = await curriculum(db, user, programme, None, titles) if programme else None
    return (plan, re.sub(rf"\b(?:{CODES})\b", " ", text)) if plan else None


# ---------------------------------------------------------------------------------------------------------------------
# Credits done and left


_STILL = re.compile(r"\b(?:left|remain\w*|pending|balance|more|still|to go)\b")
_DONE = re.compile(
    r"\b(?:completed?|done|finish(?:ed)?|earn(?:ed)?|clear(?:ed)?|got|so far|(?:till|until|up to|by) now|covered)\b"
)
_CREDIT_WORDS = set(
    """how many much more number of credit credits do does did i we my our have has had are is there the a to still need
    needs needed left remaining remain remains pending balance complete completed done finish finished earn earned
    clear cleared got so far till until up now by this semester after before at end for in on degree btech b.tech
    graduate graduation total course courses whole what whats what's tell me show please and total will be would get
    then already yet out go covered count year studies program programme required take sem sems semesters""".split()
)


async def _credits_left(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "How many credits are left" and "credits done till now": what the curriculum prints for each semester."""
    if not re.search(r"\bcredits?\b", text) or not (_STILL.search(text) or _DONE.search(text)):
        return None
    if not (user.batch_year and (own := await _own(db, user, text))):
        return None
    plan, rest = own
    now = lookup_service.current_semester(user.batch_year, today)
    held = plan.semesters()
    named, rest = semesters_in(rest, now)
    if _left(rest, _CREDIT_WORDS) or len(named) > 1 or not plan.total or now not in held:
        return None
    before = re.search(r"\bbefore\b", text) is not None
    until = named[0] - before if named else now - 1  # The last semester that is counted as done.
    if not 0 <= until <= max(held):
        return None
    done = sum(credits for number, credits in held.items() if number <= until)
    left = plan.total - done
    evidence: list[Evidence] = []
    mark = plan.cite(evidence)
    shown = f"semester{'s 1 to' if until > 1 else ''} {until}"
    if not until:
        opening = f"You are in the first semester, so all **{plan.total} credits** of {plan.name} are ahead. {mark}"
    elif _STILL.search(text) and not re.search(r"\b(?:done|completed?|finished|earned|so far)\b", text):
        after = f" after semester {until}" if named else ""
        opening = f"**{left} credits** are left{after} of the {plan.total} of {plan.name}. {mark}"
        opening += f" {shown[0].upper()}{shown[1:]} {'have' if until > 1 else 'has'} the other {done}."
    else:
        opening = f"{shown[0].upper()}{shown[1:]} {'have' if until > 1 else 'has'} **{done} credits** of the"
        opening += f" {plan.total} of {plan.name}, so {left} are left. {mark}"
    if not named and until:
        opening += f" This semester has {held[now]}, and after it {left - held[now]} remain."
    rows, sofar = [], 0
    for number, credits in held.items():
        sofar += credits
        state = "now" if number == now else "done" if number < now else ""
        rows.append([str(number), f"{credits} {plan.cite(evidence, number)}", str(sofar), state])
    note = "This is what the curriculum prints. I can't see your results, so a course that you still have to clear"
    lines = [opening, "", *table(["Semester", "Credits", "In all", ""], rows), "", f"{note} counts as left."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True, compared=True)


# ---------------------------------------------------------------------------------------------------------------------
# How the courses of a semester are marked


_MID = r"mid[\s-]?(?:sem(?:ester)?|terms?)?s?"
_END = r"end[\s-]?sem(?:ester)?s?|finals?"
_ASKS = re.compile(
    r"\b(?:evaluat\w+|assess(?:ed|ment)\w*|weight(?:age|ages|s)?|worth|split(?: ?up)?|distribution|scheme|pattern"
    r"|marked|out of|break ?(?:up|down)|components?|how (?:many|much) marks?|(?:for|of) how (?:many|much)(?: marks?)?"
    r"|marks? (?:is|are|for|does|do)|differen\w+)\b"
)
_ABOUT = re.compile(
    rf"\b(?:subjects?|courses?|papers|exams?|sem|semester|{_MID}|{_END}|internals?|externals?"
    r"|continuous assessments?)\b"
)
_MARK_WORDS = set(
    """what how much many is are the a an of for in on my our i we do does did has have get gets each every all
    subject subjects course courses paper papers this current sem semester semesters mid end midsem endsem midterm
    midterms mids term terms exam exams examination examinations internal internals external externals and or to with
    between vs versus mark marks marked marking weightage weight weights worth split splitup up distribution scheme
    pattern evaluation evaluated evaluate assessment assessments assessed criteria out total percent percentage show
    tell me
    give list please it be will would whats what's they them their difference different differ component components
    breakup breakdown break down continuous ca cat cal theory lab labs carry carries count counts contribute contributes
    towards toward final finals come comes by at compare compared comparison than more most which one hundred wise
    subjectwise s""".split()
)


async def _marking(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "How are my subjects evaluated" and "weightage of mid sem and end sem": all courses of a semester at once."""
    if not (_ASKS.search(text) and _ABOUT.search(text)) or not (own := await _own(db, user, text)):
        return None
    plan, rest = own
    now = lookup_service.current_semester(user.batch_year, today) if user.batch_year else None
    named, rest = semesters_in(re.sub(rf"\b(?:{_MID}|{_END})(?![\w'])", " ", rest), now)
    if _left(rest, _MARK_WORDS) or len(named) > 1 or not (named or now):
        return None
    semester = named[0] if named else now or 1
    courses = [one for one in plan.courses if one.semester == semester and one.course_type == "core"]
    if not courses:
        return None
    printed = await _patterns(db, courses)
    evidence: list[Evidence] = []
    rows, mids, ends, without = [], dict[str, int](), dict[str, int](), []
    for course in courses:
        page, marking = printed.get(course.id, (0, None))
        name = course.course_name
        if not page:
            without.append(name)
            continue
        said = _in_words(name, marking) if marking else f"{name}: the evaluation pattern is on this page"
        evidence.append(evidence_from(plan.document, page, f"{course.course_code} {name}", said))
        mark = f"[{len(evidence)}]"
        if marking is None:
            rows.append([f"{name} {mark}", "\u2013", "\u2013", f"see page {page}"])
            continue
        middle = sum(inside for part, inside, _ in marking.parts if re.match("mid|periodical", part, re.IGNORECASE))
        ends[name] = marking.outside
        if middle:
            mids[name] = middle
        rows.append([f"{name} {mark}", str(middle or "\u2013"), _rest_of(marking, middle), _end_of(marking)])
    about_mid, about_end = re.search(rf"\b(?:{_MID})(?!\w)", text), re.search(rf"\b(?:{_END})(?!\w)", text)
    whose = f"semester {semester} of {plan.name}"
    if not ends:
        return await _not_printed(db, user, whose, plan, evidence)
    lines = []
    if about_mid and mids:
        lines.append(f"Of 100 marks, the **mid-semester exam** counts {_by_value(mids)}.")
    if about_end:
        lines.append(f"The **end-semester exam** counts {_by_value(ends)}.")
    if about_mid and about_end and re.search(r"\bdiffer\w*|\bvs\b|\bversus\b|\bcompar\w*", text):
        lines += await _dates_of_both(db, user, evidence, today)
    lines = [" ".join(lines), "", f"The courses of {whose}, out of 100:"] if lines else [
        f"This is how the courses of {whose} are marked, out of 100:"
    ]  # fmt: skip
    heads = ["Course", "Mid-semester exam", "Rest of the semester", "End-semester exam"]
    lines += ["", *table(heads, rows)]
    if without:
        lines += ["", f"The curriculum prints no pattern for {listed(without)}."]
    lines += ["", "Electives have patterns of their own. Name one, and I show it."]
    choices = [f"Evaluation pattern of {name}" for name in list(ends)[:3]]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True, compared=True, choices=choices)


async def _patterns(db: AsyncSession, courses: Sequence[CurriculumCourse]) -> dict[UUID, tuple[int, Marking | None]]:
    """The page of the evaluation pattern of each course, and its marks when they can be told apart."""
    chunk = CurriculumChunk
    rows = await db.scalars(
        select(chunk)
        .where(chunk.course_id.in_([one.id for one in courses]))
        .where(chunk.metadata_json["part"].as_string() == "evaluation")
        .order_by(chunk.metadata_json["order"].as_integer())
        .options(defer(chunk.embedding))
    )
    texts: dict[UUID, tuple[int, list[str]]] = {}
    for row in rows:
        if row.course_id and (body := "".join(row.content.split("\n", 2)[2:])) and re.search(r"\d", body):
            texts.setdefault(row.course_id, (row.page_number, []))[1].append(body)
    return {key: (page, read_marking("\n".join(bodies))) for key, (page, bodies) in texts.items()}


def _in_words(name: str, marking: Marking) -> str:
    return f"{name}: " + ", ".join(f"{part} {inside + outside}" for part, inside, outside in marking.parts)


def _rest_of(marking: Marking, middle: int) -> str:
    """ "50 (theory 10, lab 40)"."""
    others = [
        (part, inside) for part, inside, _ in marking.parts
        if inside and not re.match("mid|periodical", part, re.IGNORECASE)
    ]  # fmt: skip
    amount = 100 - marking.outside - middle
    if len(others) < 2:
        return str(amount or "\u2013")
    parts = [f"{re.sub('^Continuous assessment, ', '', part).lower()} {inside}" for part, inside in others]
    return f"{amount} ({', '.join(parts)})"


def _end_of(marking: Marking) -> str:
    """ "30 (a paper of 50 marks in 2 hours)"."""
    paper = next((found[1] for part, _, _ in marking.parts if (found := re.search(r"\((\d.*)\)$", part))), None)
    return f"{marking.outside}{f' (a paper of {paper})' if paper else ''}"


def _by_value(counts: dict[str, int]) -> str:
    """ "20 in Operating Systems and 30 in Digital Electronics", the most common one first."""
    values: dict[int, list[str]] = {}
    for name, value in counts.items():
        values.setdefault(value, []).append(name)
    order = sorted(values, key=lambda value: -len(values[value]))
    if len(order) == 1:
        return f"**{order[0]}** in " + ("each course that has one" if len(counts) > 1 else next(iter(counts)))
    first = f"**{order[0]}** in " + ("most courses" if len(values[order[0]]) > 2 else listed(values[order[0]]))
    return listed([first, *(f"**{value}** in {listed(values[value])}" for value in order[1:])])


async def _dates_of_both(db: AsyncSession, user: CurrentUser, evidence: list[Evidence], today: date) -> list[str]:
    calendar = await calendar_service.current(db, user)
    group = group_of(user.batch_year, today)
    if calendar is None:
        return []
    said = []
    for phrase, name in (("mid sem", "The mid-semester exams"), ("end sem", "The end-semester exams")):
        if found := calendar_reader.dated(calendar, phrase, today, group):
            evidence.append(calendar.evidence([found[1]])[0])
            whose = f" of {GROUPS[group]}" if group else ""
            said.append(f"{name}{whose} begin on {say_date(found[1])}. [{len(evidence)}]")
    return said


async def _not_printed(
    db: AsyncSession, user: CurrentUser, whose: str, plan: Printed, evidence: list[Evidence]
) -> Found:
    """The curricula of some programmes leave the marks to the teachers."""
    said = f"The curriculum prints no evaluation pattern for the courses of {whose}."
    evidence.append(evidence_from(plan.document, 1, "Curriculum", said))
    lines = [f"{said} [{len(evidence)}]"]
    book = await rule_facts.book_for(db, user)
    if book and book.quote(
        r"(?:final grading will be based on the Mid Term \(Internal\), continuous assessment \(Internal\) and end"
        r" semester examination|assessed on the basis of Internal Assessments? \(including Continuous Assessment\)"
        r" and an End-semester Examination)"
    ):
        source = book.evidence()[0]
        evidence.append(source)
        lines.append(
            "The regulations only say that the marks come from the internal assessment, with the mid-semester exam in"
            f" it, and the end-semester exam. [{len(evidence)}]"
        )
    lines.append("The teacher of each course announces the split, usually with the course plan.")
    return Found(evidence, direct=" ".join(lines), settled=True, computed=True, compared=True)


# ---------------------------------------------------------------------------------------------------------------------
# The courses that have an exam, before its schedule is out


_SUBJECT_WORDS = set(
    """what which are is the a an of for in on my our i we do does have has having got get all every there will be come
    comes coming subject subjects course courses paper papers exam exams examination examinations list show tell me
    give please this current sem semester how many held conducted write whats what's names name and""".split()
)


async def _exam_subjects(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "What are the subjects of the mid sem": the courses whose evaluation pattern has that exam."""
    kinds = [kind for kind, words in (("mid", _MID), ("end", _END)) if re.search(rf"\b(?:{words})(?!\w)", text)]
    if len(kinds) != 1 or not re.search(r"\b(?:subjects?|courses?|papers?)\b", text) or not user.batch_year:
        return None
    if _left(re.sub(rf"\b(?:{_MID}|{_END})(?![\w'])", " ", text), _SUBJECT_WORDS):
        return None
    if await class_service.official_exams(db, user, today, today + timedelta(120)):
        return None  # The schedule names them, with their dates.
    own = await _own(db, user, "")
    now = lookup_service.current_semester(user.batch_year, today)
    courses = [one for one in own[0].courses if one.semester == now and one.course_type == "core"] if own else []
    if own is None or not courses:
        return None
    exam = "mid-semester exam" if kinds[0] == "mid" else "end-semester exam"
    printed = await _patterns(db, courses)
    evidence: list[Evidence] = []
    rows, without, unknown = [], [], []
    for course in courses:
        page, marking = printed.get(course.id, (0, None))
        name = course.course_name
        if marking is None:
            unknown.append(name)
            continue
        evidence.append(evidence_from(own[0].document, page, f"{course.course_code} {name}", _in_words(name, marking)))
        middle = sum(inside for part, inside, _ in marking.parts if re.match("mid|periodical", part, re.IGNORECASE))
        counts = middle if kinds[0] == "mid" else marking.outside
        if counts:
            rows.append([f"{name} [{len(evidence)}]", str(counts)])
        else:
            without.append(name)
    opening = f"The schedule of the {exam}s isn't out yet."
    if not rows:
        mark = own[0].cite(evidence, now)
        listed_names = "\n".join(f"- {course.course_name}" for course in courses)
        said = f"{opening} These are the courses of semester {now} in {own[0].name}: {mark}\n\n{listed_names}"
        said += f"\n\nThe curriculum doesn't say which of them have a {exam}."
        return Found(evidence, direct=said, settled=True, computed=True, compared=True)
    lines = [f"{opening} By their evaluation patterns, these courses of semester {now} have one:", ""]
    lines += table(["Course", "Marks of 100"], rows)
    if without:
        have = "pattern of {} has" if len(without) == 1 else "patterns of {} have"
        lines += ["", f"The {have.format(listed(without))} no {exam}."]
    if unknown:
        lines += ["", f"The curriculum prints no pattern for {listed(unknown)}, so ask the teacher."]
    return Found(evidence, direct="\n".join(lines), settled=True, computed=True, compared=True)


# ---------------------------------------------------------------------------------------------------------------------
# Projects and internships


_PRACTICE = re.compile(r"\b(?:projects?|capstone|internships?|intern|industrial training|in-?plant training)\b")
_IS_PROJECT = re.compile(
    r"\b(?:project|capstone|thesis|dissertation)\b(?!.*\b(?:management|planning|finance))", re.IGNORECASE
)
_IS_INTERNSHIP = re.compile(r"\b(?:internship|block placement|industrial training|in-?plant training)\b", re.IGNORECASE)
_PROJECT_WORDS = set(
    """project projects internship internships intern capstone industrial training inplant in-plant phase phases final
    year years when what which how many much is are was the a an in on of for to at from by my our your curriculum
    syllabus course courses subject subjects credit credits semester semesters sem sems do does did we i you have has
    there any compulsory mandatory optional need needs needed must should can will be start starts begin begins come
    comes list show give tell me please about details work mini main major all where done happen happens part parts
    degree btech b.tech programme program included include includes with or not it carry carries worth get""".split()
)


async def _practice(db: AsyncSession, user: CurrentUser, text: str, today: date) -> Found | None:
    """ "When is the final year project", "projects in ece" and "is internship compulsory"."""
    one_of_them = re.search(r"\bphases?\b.*\b(?:syllabus|outcomes?|evaluation|marks?)\b", text)
    if not _PRACTICE.search(text) or one_of_them or not (own := await _own(db, user, text)):
        return None
    plan, rest = own
    now = lookup_service.current_semester(user.batch_year, today) if user.batch_year else None
    named, rest = semesters_in(re.sub(r"\bphases? ?(?:[1-3]|i{1,3})\b", " ", rest), now)
    if _left(rest, _PROJECT_WORDS):
        return None
    evidence: list[Evidence] = []

    def rows_of(kind: re.Pattern[str]) -> list[list[str]]:
        held = [one for one in plan.courses if one.semester and kind.search(one.course_name)]
        return [
            [
                f"Semester {one.semester} {plan.cite(evidence, one.semester)}",
                one.course_code,
                one.course_name,
                f"{one.credits.normalize():f}" if one.credits is not None else "\u2013",
            ]
            for one in held
            if one.semester and (not named or one.semester in named)
        ]

    heads = ["Semester", "Code", "Course", "Credits"]
    where = f" in semester {listed(named)}" if named else ""
    internship = re.search(r"\bintern|training\b", text) is not None
    if internship and (rows := rows_of(_IS_INTERNSHIP)):
        lines = [f"The {plan.name} curriculum has {'this' if len(rows) == 1 else 'these'}{where}:", ""]
        return Found(
            evidence, direct="\n".join([*lines, *table(heads, rows)]), settled=True, computed=True, compared=True
        )
    projects = rows_of(_IS_PROJECT)
    mark = "" if projects else plan.cite(evidence, named[0] if named else None)
    none = f"The {plan.name} curriculum lists no {'internship' if internship else 'project'} as a course{where}. {mark}"
    if not projects:
        return Found(evidence, direct=none.strip(), settled=True, computed=True, compared=True) if evidence else None
    opening = f"The projects of {plan.name}{where}:"
    lines = [none.strip(), "", opening, ""] if internship else [opening, ""]
    return Found(
        evidence, direct="\n".join([*lines, *table(heads, projects)]), settled=True, computed=True, compared=True
    )


async def asked_about(db: AsyncSession, user: CurrentUser, message: str, today: date) -> Found | None:
    text = " ".join(re.sub(r"[?!,;:()\"/]+", " ", message.lower().replace("\u2019", "'")).split()).strip(" .")
    if not text or len(text.split()) > 22:
        return None
    return (
        await _practice(db, user, text, today)
        or await _credits_left(db, user, text, today)
        or await _marking(db, user, text, today)
        or await _exam_subjects(db, user, text, today)
    )
