"""The expected SGPA and CGPA, and what a wanted CGPA takes.

The credits come from the stored curriculum and the grade points from the regulations of the reader's batch. The
calculation is here alone, so the page and the chat can't differ.
"""

import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models import Document
from app.schemas.auth import CurrentUser
from app.schemas.gpa import GpaCourse, GpaLine, GpaPlan, GpaProgramme, GpaRequest, GpaResult, GpaSource, GpaTarget
from app.services import compare_facts, rule_facts
from app.services.lookup_service import current_semester, programme_titles, semesters_of
from app.services.programmes import match_programme

BEST = Decimal(10)
FORMULA = r"Semester Grade Point Average ?\(SGPA\),? (?:which )?is computed.{0,300}"  # And not the list of contents.
_CHOSEN = re.compile(r"\blive[\s-]*in[\s-]*labs?\b|\bexit[\s-]option", re.IGNORECASE)
_HUNDREDTH = Decimal("0.01")


@dataclass(frozen=True)
class Row:
    """A course of a semester, or a place for an elective that the student fills."""

    key: str
    name: str
    credits: Decimal
    page: int
    code: str | None = None
    optional: bool = False  # Outside of the printed total, such as a live-in-lab.


@dataclass
class Semester:
    programme: str
    title: str
    regulation: str
    number: int
    document: Document
    rows: list[Row]
    ungraded: list[str]  # Courses that are only passed or failed.
    before: Decimal | None  # The credits of the semesters before it, when all of their totals are known.
    whole: Decimal | None  # The credits of the degree.
    semesters: list[int]
    printed: Decimal | None = None  # The total of the page, when the student takes only some of the listed courses.

    @property
    def credits(self) -> Decimal:
        return self.printed or sum((row.credits for row in self.rows if not row.optional), Decimal(0))


@dataclass
class Average:
    credits: Decimal
    points: Decimal  # The sum of credits x grade points.

    @property
    def value(self) -> Decimal:
        return rounded(self.points / self.credits)


@dataclass
class Target:
    """What a CGPA takes in this semester, and in all semesters that are left."""

    wanted: Decimal
    needed: Decimal  # The SGPA of this semester. It can be more than 10.
    best: Decimal  # The CGPA with 10 points in every course of this semester.
    grade: str | None  # The lowest letter grade that is enough in every course.
    later: Decimal | None = None  # The average over all semesters that are left, this one included.


@dataclass
class Result:
    semester: Average | None = None
    counted: list[tuple[Row, str, Decimal]] = field(default_factory=list)
    missing: list[Row] = field(default_factory=list)
    estimated: bool = False
    overall: Average | None = None
    target: Target | None = None


def rounded(value: Decimal) -> Decimal:
    """Two decimals, as the regulations say."""
    return value.quantize(_HUNDREDTH, ROUND_HALF_UP)


async def semester(
    db: AsyncSession,
    user: CurrentUser,
    today: date,
    programme: str | None = None,
    regulation: str | None = None,
    number: int | None = None,
) -> Semester | None:
    """The courses of a semester with their credits. Without a choice it is the reader's own semester."""
    titles = await programme_titles(db, user)
    code = match_programme(programme or user.department_code, dict.fromkeys(titles, ""))
    if code is None:
        return None
    printed = await compare_facts.curriculum(db, user, code, regulation, titles)
    if printed is None:
        return None
    about = semesters_of(printed.document)
    graded = {row.semester for row in printed.courses if row.semester and row.credits}
    known = sorted(graded | {int(one) for one, held in about.items() if held.get("others")})
    if not known:
        return None
    own = current_semester(user.batch_year, today) if user.batch_year and not programme else None
    number = number or (own if own in known else known[0])
    if number not in known:
        return None
    choices = {code for row in about.get(str(number), {}).get("others", []) for code in row.get("codes", [])}
    rows, ungraded = [], []
    for item in printed.courses:
        if item.semester != number or item.course_code in choices:
            continue
        if not item.credits:
            ungraded.append(item.course_name)
            continue
        rows.append(Row(item.course_code, item.course_name, item.credits, item.source_page or 1, item.course_code))
    for at, other in enumerate(about.get(str(number), {}).get("others", [])):
        page = int(other.get("page") or about[str(number)].get("page") or 1)
        rows.append(Row(f"slot-{at}", str(other["name"]), Decimal(str(other["credits"])), page))
    totals = {one: _total(about.get(str(one))) for one in range(1, max(known) + 1)}
    if (printed_total := totals.get(number)) and sum(row.credits for row in rows) > printed_total:
        fixed = [row for row in rows if not _CHOSEN.search(row.name)]
        if sum(row.credits for row in fixed) == printed_total:
            rows = [replace(row, optional=row not in fixed) for row in rows]
    earlier = [totals.get(one) for one in range(1, number)]
    before = sum((one for one in earlier if one), Decimal(0)) if all(earlier) else None
    whole = Decimal(printed.total) if printed.total else None
    listed = sum((row.credits for row in rows if not row.optional), Decimal(0))
    page_total = str((about.get(str(number)) or {}).get("printed") or "")
    few = Decimal(page_total) if page_total.isdigit() and int(page_total) < listed else None
    held = printed.document
    return Semester(code, printed.title, printed.regulation, number, held, rows, ungraded, before, whole, known, few)


def _total(about: dict[str, Any] | None) -> Decimal | None:
    """The credits of a semester, when the printed total fits its rows."""
    total = (about or {}).get("total")
    return Decimal(str(total)) if total else None


def calculate(
    plan: Semester,
    points: Mapping[str, float],
    grades: Mapping[str, str],
    so_far: Decimal | None = None,
    credits_so_far: Decimal | None = None,
    wanted: Decimal | None = None,
    estimated: bool = False,
) -> Result:
    """The averages for the grades that are named, by the key of each row."""
    result = Result(estimated=estimated)
    for row in plan.rows:
        grade = grades.get(row.key)
        if grade is None:
            result.missing += [] if row.optional or plan.printed else [row]
        elif grade in points:
            result.counted.append((row, grade, Decimal(str(points[grade]))))
    if result.counted:
        result.semester = Average(
            sum((row.credits for row, _, _ in result.counted), Decimal(0)),
            sum((row.credits * worth for row, _, worth in result.counted), Decimal(0)),
        )
    done = credits_so_far if credits_so_far is not None else plan.before
    if so_far is None and plan.number == 1:
        so_far, done = Decimal(0), Decimal(0)  # The first semester has nothing before it.
    if so_far is None or done is None:
        return result
    if result.semester:
        result.overall = Average(done + result.semester.credits, so_far * done + result.semester.points)
    if wanted is not None and plan.credits:
        result.target = _target(plan, points, so_far, done, wanted)
    return result


def _target(plan: Semester, points: Mapping[str, float], so_far: Decimal, done: Decimal, wanted: Decimal) -> Target:
    now = plan.credits

    def over(credits: Decimal) -> Decimal:
        # Rounded up: with the rounded value the wanted CGPA has to be reached.
        value = (wanted * (done + credits) - so_far * done) / credits
        return max(value.quantize(_HUNDREDTH, ROUND_CEILING), Decimal(0))

    needed = over(now)
    enough = sorted((Decimal(str(worth)), grade) for grade, worth in points.items() if worth and worth >= needed)
    left = plan.whole - done if plan.whole and plan.whole > done + now else None
    return Target(
        wanted,
        needed,
        rounded((so_far * done + BEST * now) / (done + now)),
        enough[0][1] if enough else None,
        over(left) if left else None,
    )


async def grade_points(db: AsyncSession, user: CurrentUser) -> tuple[rule_facts.Book, dict[str, float]] | None:
    """The points of each letter grade, with the book that prints them."""
    if (book := await rule_facts.grade_book(db, user)) is None:
        return None
    printed = rule_facts.points_of(book)
    best_first = sorted(printed.items(), key=lambda item: -item[1][0])
    return (book, {grade: worth for grade, (worth, _) in best_first}) if printed else None


def grades_for(marks: Mapping[str, float], book: rule_facts.Book) -> dict[str, str]:
    """The grades that marks would get on the scale for online courses. For other courses it is only an estimate."""
    scale = rule_facts.scale_of(book)
    found = {key: rule_facts.grade_for(value, scale) for key, value in marks.items()} if scale else {}
    return {key: grade for key, grade in found.items() if grade}


def said(value: Decimal | float) -> str:
    """24.00 as "24" and 9.50 as "9.5"."""
    return f"{Decimal(str(value)).normalize():f}"


def steps(plan: Semester, result: Result, so_far: Decimal | None, done: Decimal | None) -> list[str]:
    """The equations with their numbers."""
    lines = []
    if now := result.semester:
        products = " + ".join(f"{said(row.credits)}\u00d7{said(worth)}" for row, _, worth in result.counted)
        whole = f"{said(now.points)} \u00f7 {said(now.credits)} = {now.value}"
        lines.append(f"SGPA = ({products}) \u00f7 {said(now.credits)} = {whole}")
        if (overall := result.overall) and so_far is not None and done:
            points = f"{said(so_far)}\u00d7{said(done)} + {said(now.points)}"
            whole = f"{said(rounded(overall.points))} \u00f7 {said(overall.credits)} = {overall.value}"
            lines.append(f"CGPA = ({points}) \u00f7 ({said(done)} + {said(now.credits)}) = {whole}")
    if (target := result.target) and so_far is not None and done is not None:
        total = done + plan.credits
        lines.append(
            f"SGPA needed for a CGPA of {said(target.wanted)} = ({said(target.wanted)}\u00d7{said(total)} \u2212"
            f" {said(so_far)}\u00d7{said(done)}) \u00f7 {said(plan.credits)} = {target.needed}"
        )
    return lines


async def plan(
    db: AsyncSession,
    user: CurrentUser,
    today: date,
    programme: str | None,
    regulation: str | None,
    number: int | None,
    request_id: str,
) -> GpaPlan:
    titles = await programme_titles(db, user)
    offered = [
        GpaProgramme(code=code, title=max(years.items())[1], regulations=sorted(years, reverse=True))
        for code, years in sorted(titles.items(), key=lambda item: max(item[1].items())[1])
        if not code.startswith("MINOR-")  # They have no semesters.
    ]
    held = await semester(db, user, today, programme, regulation, number)
    if held is None and number and (programme or regulation):
        held = await semester(db, user, today, programme, regulation)  # Another programme may have fewer semesters.
    printed = await grade_points(db, user)
    if held is None or printed is None:
        return GpaPlan(request_id=request_id, programmes=offered)
    book, points = printed
    pages, graded = Counter(row.page for row in held.rows), min(book.quoted, default=1)
    formula = book.quote(FORMULA)
    return GpaPlan(
        request_id=request_id,
        programmes=offered,
        programme=held.programme,
        regulation=held.regulation,
        semester=held.number,
        semesters=held.semesters,
        courses=[
            GpaCourse(key=row.key, code=row.code, name=row.name, credits=float(row.credits), optional=row.optional)
            for row in held.rows
        ],
        ungraded=held.ungraded,
        credits=float(held.credits),
        choose=held.printed is not None,
        credits_before=None if held.before is None else float(held.before),
        credits_of_degree=None if held.whole is None else float(held.whole),
        grades=points,
        curriculum=_source(held.document, pages.most_common(1)[0][0] if pages else 1),
        rules=_source(book.document, graded),
        formula=_source(book.document, book.last) if formula else None,
    )


def _source(document: Document, page: int) -> GpaSource:
    name = document.title or document.filename
    return GpaSource(document_id=document.id, document_name=name, page=page, source_url=document.source_url)


async def answer(db: AsyncSession, user: CurrentUser, today: date, asked: GpaRequest, request_id: str) -> GpaResult:
    held = await semester(db, user, today, asked.programme, asked.regulation, asked.semester)
    printed = await grade_points(db, user)
    if held is None or printed is None:
        raise AppError(404, "NOT_FOUND", "No curriculum with these courses has been added")
    book, points = printed
    if unknown := sorted(set(asked.grades.values()) - set(points)):
        raise AppError(422, "INVALID_GRADE", f"The regulations have no grade {unknown[0]}")
    grades = {**grades_for(asked.marks, book), **asked.grades}
    estimated = any(row.key in asked.marks and row.key not in asked.grades for row in held.rows)
    result = calculate(held, points, grades, asked.cgpa, asked.credits_before, asked.target, estimated)
    done = asked.credits_before if asked.credits_before is not None else held.before
    target = result.target
    return GpaResult(
        request_id=request_id,
        lines=[
            GpaLine(
                key=row.key,
                name=row.name,
                credits=float(row.credits),
                grade=grade,
                points=float(worth),
                product=float(row.credits * worth),
            )
            for row, grade, worth in result.counted
        ],
        missing=[row.name for row in result.missing],
        estimated=estimated,
        sgpa=float(result.semester.value) if result.semester else None,
        cgpa=float(result.overall.value) if result.overall else None,
        target=target
        and GpaTarget(
            wanted=float(target.wanted),
            needed=float(target.needed),
            best=float(target.best),
            grade=target.grade,
            later=None if target.later is None else float(target.later),
        ),
        steps=steps(held, result, asked.cgpa, done),
    )
