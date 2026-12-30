"""What the regulations say on attendance, grades, credits and arrears, read from the book of the reader's own batch."""

import re
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CampusChunk, CurriculumCourse, Document
from app.schemas.auth import CurrentUser
from app.services import stored_page
from app.services.lookup_service import Found, evidence_from
from app.services.rbac import degree_code, reader_scope
from app.services.search_service import Evidence

COMPUTING = {"CSE", "CYS", "AIE", "AID", "AIM", "AARS", "CPSS", "QT"}
# The titles of the stored books, and how an answer names them.
_BOOKS = {
    "computing": ("UG Programs%SCHOOL OF COMPUTING", "the B.Tech regulations of the School of Computing (2023)"),
    "engineering": (
        "UG Programs%Regulations%ENGINEERING",
        "the B.Tech regulations of the School of Engineering (2023)",
    ),
    "2019": ("UG Programs%2019 REGULATIONS", "the B.Tech regulations of 2019"),
    "mtech": ("PG Programs%M.Tech Policies%", "the M.Tech policies and procedures"),
}
_CERTIFICATE = "%CGPA conversion certificate%"
_GRADES_EXPLAINED = "%Grade explanation certificate%"


class Book:
    """The pages of one book, and what an answer has quoted from them."""

    def __init__(self, document: Document, name: str, parts: list[tuple[int, str]]) -> None:
        self.document, self.name, self.parts = document, name, parts
        self.quoted: dict[int, list[str]] = {}
        self.last = 0

    def add(self, page: int, words: str) -> None:
        said = self.quoted.setdefault(page, [])
        if words not in said:
            said.append(words)
        self.last = page

    def quote(self, pattern: str) -> re.Match[str] | None:
        """The first place that says so. What was found becomes a part of the source."""
        for page, text in self.parts:
            if found := re.search(pattern, text, re.IGNORECASE):
                self.add(page, found[0])
                return found
        return None

    @property
    def mark(self) -> str:
        """The source of the last quote."""
        return f"[{list(self.quoted).index(self.last) + 1}]"

    def evidence(self) -> list[Evidence]:
        return [
            evidence_from(self.document, page, "Regulations", "\n".join(said)) for page, said in self.quoted.items()
        ]


async def _open(db: AsyncSession, user: CurrentUser, pattern: str, name: str) -> Book | None:
    document = await db.scalar(
        select(Document)
        .where(reader_scope(user), Document.title.like(pattern), Document.status == "indexed")
        .order_by(Document.title.desc(), Document.created_at.desc())
        .limit(1)
    )
    if document is None:
        return None
    rows = await db.execute(
        select(CampusChunk.page_number, CampusChunk.content)
        .where(CampusChunk.document_id == document.id)
        .order_by(CampusChunk.page_number, CampusChunk.id)
    )
    return Book(document, name, [(page or 1, " ".join(text.replace("\u2010", "-").split())) for page, text in rows])


def _kind_of(user: CurrentUser, text: str) -> str | None:
    """Which regulations hold for the reader, or for those that the message names."""
    degree = degree_code(user) or ""
    if re.search(r"\bm\.?\s?tech\b|\bpg\b", text) or (degree == "MTECH" and "btech" not in text):
        return "mtech"
    if degree and degree != "BTECH":
        return None  # The regulations of the other degrees have not been added.
    batch = int(found[0]) if (found := re.search(r"\b20[12]\d\b", text)) else user.batch_year
    if batch and batch < 2019:
        return None
    if batch and batch < 2023:
        return "2019"
    return "computing" if user.department_code in COMPUTING else "engineering"


async def book_for(db: AsyncSession, user: CurrentUser, text: str = "") -> Book | None:
    """The regulations of the reader's own batch."""
    kind = _kind_of(user, text)
    return await _open(db, user, *_BOOKS[kind]) if kind else None


async def grade_book(db: AsyncSession, user: CurrentUser) -> Book | None:
    """What prints the grade points: the regulations of the reader's batch, or the certificate for all programmes."""
    book = await book_for(db, user)
    return book or await _open(db, user, _GRADES_EXPLAINED, "the grade explanation certificate of the exam cell")


# ---------------------------------------------------------------------------------------------------------------------
# Grades and their points


_GRADE_ROWS = re.compile(
    r"(?:Letter Grade: )?(?<![A-Za-z+])(O|0|A\+|A|B\+|B|C|P|F)(?: FA)?(?: \| Grade Points:)?"
    r" (\d{1,2}(?:\.\d+)?)(?: 0)?(?: \| (?:Ratings|Grade Description):)?"
    r" (Outstanding|Excellent|Very Good|Good|Above Average|Average|Pass|Fail)\b"
)
_SCALE_ROWS = re.compile(
    r"(?:Grade: )?(?<![A-Za-z+])(O|A\+|A|B\+|B|C|P|F)(?: \| Grade Points:)? (\d{1,2}(?:\.\d+)?)"
    r"(?: \| Mark Range:)? (\d{1,3})(?: \|)? (\d{1,3})\b"
)
_LETTER = re.compile(r"\b(o|a|b|c|p|f)\s?(\+|plus\b)?\s?(?=grades?\b)|\bgrades? (o|a|b|c|p|f)\b\s?(\+|plus\b)?")


def points_of(book: Book) -> dict[str, tuple[float, str]]:
    """The points and the rating of each letter grade, as {"A+": (9.5, "Excellent")}."""
    found: dict[str, tuple[float, str]] = {}
    for page, part in book.parts:
        for row in _GRADE_ROWS.finditer(part):
            # Some books print the letter O as a zero.
            grade, points = "O" if row[1] == "0" else row[1], float(row[2])
            if grade not in found and (grade != "O" or points == 10):
                found[grade] = (points, row[3])
                book.add(page, row[0])
    return found


def scale_of(book: Book) -> list[tuple[int, int, str, float]]:
    """The marks for each grade, as (85, 92, "A+", 9.5). The books print them for online courses only."""
    for page, part in book.parts:
        rows = list(_SCALE_ROWS.finditer(part))
        if len(rows) >= 7:
            for row in rows:
                book.add(page, row[0])
            return [(int(row[3]), int(row[4]), row[1], float(row[2])) for row in rows]
    return []


def grade_for(marks: float, scale: list[tuple[int, int, str, float]]) -> str | None:
    """The grade of the printed scale. 84.6 counts as 85, as the marks between two rows have no row of their own."""
    whole = int(marks + 0.5)
    return next((grade for low, high, grade, _ in scale if low <= whole <= high), None)


def _with_article(grade: str) -> str:
    return f"{'an' if grade[0] in 'AOF' else 'a'} **{grade}**"


def _marks_in(text: str) -> float | None:
    """The marks or the percentage in a question. The numbers of semesters, credits and days are none."""
    text = re.sub(r"\b(?:sem(?:ester)?|batch|year|unit|out of)\s?\d+", " ", text)
    text = re.sub(
        r"\b\d+\s?(?:credits?|courses?|days?|semesters?|sems?|weeks?|class(?:es)?|years?|hours?)\b", " ", text
    )
    found = re.search(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)(?![\d.]*\w)", text)
    return float(found[1]) if found and float(found[1]) <= 100 else None


# ---------------------------------------------------------------------------------------------------------------------
# The topics. Each writes its sentences from what the book says, and says nothing when the book has another wording.


def _attendance(book: Book, text: str) -> list[str]:
    least = book.quote(r"minimum of (\d+) ?% attendance in (?:every|a|each) (?:subject|course)")
    if not least:
        return []
    place, share = book.mark, _marks_in(text)
    first = f"You need at least **{least[1]}% attendance in every course**. {place}"
    if share is not None and share != float(least[1]):
        fits = f"is enough: every course needs at least **{least[1]}%**"
        short = f"is too little: every course needs at least **{least[1]}%**"
        first = f"{share:g}% attendance {fits if share > float(least[1]) else short}. {place}"
    said = [first]
    if book.quote(r"will not be eligible to appear for the end.semester examination in that course"):
        said.append(f"With less you can't write the end semester exam of that course. {book.mark}")
    if book.quote(r"awarded .{0,3}FA.{0,3} grade.{0,90}insufficient attendance.{0,150}re-?register for the course"):
        said.append(f"The course then gets an **FA** grade, and you register for it again. {book.mark}")
    if re.search(r"\bmarks?\b", text) and (marks := book.quote(r"96-100% attendance 5 marks.{0,120}?0 marks")):
        rows = ", ".join(f"{one[0]}: {one[1]}" for one in re.findall(r"([\d<%-]+) attendance (\d) marks", marks[0]))
        said.append(f"Attendance also gives internal marks: {rows}. {book.mark}")
    if re.search(r"\b(?:leaves?|medical|sick|ill|hospital|ods?|on.?duty|condon\w*|exempt\w*)\b", text):
        if book.quote(r"Leave granted is not considered for exemption ?/ ?condonation"):
            said.append(f"A leave that was granted doesn't lower this limit. {book.mark}")
        if book.quote(r"more than three consecutive days on medical grounds,? must be supported by a proper medical"):
            said.append(f"More than three days in a row on medical grounds need a medical certificate. {book.mark}")
        if book.quote(r"Condonation will be considered only in the case of those students who have proved.{0,190}"):
            said.append(
                "Condonation is considered for those who attended at least 75% of the classes outside the long leave."
                f" {book.mark}"
            )
        if most := book.quote(r"All kinds of leave.{0,70}shall not exceed (\d+)% of the total hours in the course"):
            said.append(f"All leave together may not be more than {most[1]}% of the hours of a course. {book.mark}")
    if re.search(r"\b(?:ods?|on.?duty)\b", text) and book.quote(
        r"leave due to official work \(OD\)(?:.{0,400}?sanctioned before proceeding to such events)?"
    ):
        said.append(
            "Leave for official work (**OD**) is possible for academic competitions, for sports and cultural events of"
            " the university, and for papers at conferences. Get it sanctioned before you go, and hand in the proof of"
            f" taking part afterwards. {book.mark}"
        )
    return said


def _leave(book: Book, text: str) -> list[str]:
    """ "Who approves leave" and "I had fever and missed class"."""
    if not book.quote(r"students shall apply in the prescribed form before proceeding on leave"):
        return []
    said = [f"Apply for leave on the prescribed form **before you go**. {book.mark}"]
    who = book.quote(
        r"Leave letter recommended by the (Faculty Advisor) shall be submitted to the (Chairperson|Programme"
        r" Coordinator) of the department for consideration and approval"
    )
    if who:
        said[0] = (
            f"Your **{who[1].lower()}** recommends the leave letter, and the **{who[2][0].lower()}{who[2][1:]} of the"
            f" department** approves it. {book.mark}"
        )
        said.append(f"Apply on the prescribed form before you go on leave. {book.mark}")
    if book.quote(r"more than three consecutive days on medical grounds,? must be supported by a proper medical"):
        said.append(f"More than three days in a row on medical grounds need a medical certificate. {book.mark}")
    signs = r"non.medical cases,? requests for leave for more than three consecutive days must be countersigned by the"
    if book.quote(rf"{signs} parent ?/ ?guardian or the Warden"):
        said.append(
            "For other reasons, more than three days in a row must be countersigned by your parent, guardian or"
            f" warden. {book.mark}"
        )
    if most := book.quote(r"All kinds of leave.{0,70}shall not exceed (\d+)% of the total hours in the course"):
        said.append(f"All leave together may not be more than {most[1]}% of the hours of a course. {book.mark}")
    if book.quote(r"Leave granted is not considered for exemption ?/ ?condonation"):
        least = book.quote(r"minimum of (\d+) ?% attendance in (?:every|a|each) (?:subject|course)")
        limit = f"the {least[1]}% attendance that every course needs" if least else "the attendance that you need"
        said.append(f"Leave doesn't lower {limit}. {book.mark}")
    if book.quote(r"Unauthorized absence will be treated as breach of discipline"):
        said.append(f"Staying away without leave is a breach of discipline. {book.mark}")
    if re.search(r"\b(?:how (?:many|long|much)|max\w*|limit|allowed)\b", text):
        said.sort(key=lambda line: not re.match(r"All leave|Leave doesn't|More than three", line))
    return said


def _short_attendance(book: Book, text: str) -> list[str]:
    found = book.quote(r"minimum of (\d+) ?% attendance in (?:every|a|each) (?:subject|course)")
    if not found:
        return []
    said = [f"**FA** means that you failed a course because your attendance was below {found[1]}%. {book.mark}"]
    if book.quote(r"awarded .{0,3}FA.{0,3} grade.{0,90}insufficient attendance.{0,150}re-?register for the course"):
        said.append(f"You can't write its end semester exam, and you register for the course again. {book.mark}")
    if book.quote(r"FA.{0,3} grade once awarded stays in the record of the student.{0,110}"):
        said.append(f"It stays on record until you complete the course, and the new grade replaces it. {book.mark}")
    return said


def _grades(book: Book, text: str) -> list[str]:
    said = []
    marks, letter, points = _marks_in(text), _LETTER.search(text), points_of(book)
    place = book.mark if points else ""
    if letter and marks is None:
        grade = (letter[1] or letter[3]).upper() + ("+" if letter[2] or letter[4] else "")
        if grade in points:
            said.append(f"**{grade}** gives {points[grade][0]:g} grade points: {points[grade][1]}. {place}")
    if book.quote(r"Relative grading system is adopted to award the letter grade"):
        said.append(f"Grading is **relative**: no marks are fixed for a grade. {book.mark}")
        if book.quote(r"letter grades are awarded by the Class Committee"):
            said[-1] = (
                f"Grading is **relative**: the class committee of each course sets the marks for a grade. {book.mark}"
            )
    if marks is not None and (scale := scale_of(book)) and (grade := grade_for(marks, scale)):
        said.append(
            f"The regulations fix marks only for online courses (NPTEL/SWAYAM). There {marks:g} is"
            f" {_with_article(grade)}. {book.mark} In a regular course it can be another grade."
        )
    if len(points) >= 6 and not letter:
        head = [f"The grades and their points: {place}", "", "| Grade | Points | Rating |", "|---|---|---|"]
        rows = [f"| {one} | {value:g} | {name} |" for one, (value, name) in points.items()]
        said.append("\n".join([*head, *rows]))
    return said


def _online(book: Book, text: str) -> list[str]:
    said = []
    marks = _marks_in(text)
    if marks is not None and (scale := scale_of(book)) and (grade := grade_for(marks, scale)):
        order = [one[2] for one in scale]
        better = order[max(order.index(grade) - 1, 0)] if grade != "F" else grade
        said.append(f"{marks:g} marks are {_with_article(grade)}. {book.mark}")
        if book.quote(r"the grade awarded to the student will be one grade higher") and better != grade:
            said[-1] += f" You get one grade higher, so **{better}**. {book.mark}"
    if weeks := book.quote(
        r"4 weeks of online course to be mapped to (\d) credit; 8 weeks is .{0,20}?(\d) credits.{0,20}?12 weeks"
        r" .{0,20}?(\d) credits"
    ):
        said.append(
            f"An online course (NPTEL/SWAYAM) of 4 weeks gives {weeks[1]} credit, 8 weeks give {weeks[2]} and 12 weeks"
            f" {weeks[3]}. {book.mark}"
        )
    if marks is None and book.quote(r"the grade awarded to the student will be one grade higher"):
        said.append(f"You get one grade higher than your score gives. {book.mark}")
    if book.quote(r"Course completion certificate is mandatory"):
        said.append(f"The completion certificate is needed. {book.mark}")
    return said


def _passing(book: Book, text: str) -> list[str]:
    said = []
    if book.quote(r"Secured a pass grade .{1,3}P.{1,3} or better in the course"):
        said.append(f"You pass a course with a **P** grade (5 points) or better. {book.mark}")
    if book.quote(r"Relative grading system is adopted to award the letter grade"):
        said.append(f"Grading is relative, so the regulations print no pass mark. {book.mark}")
    if book.quote(r"mandatory for a student to appear for the end.semester (?:assessment|examination)"):
        said.append(f"You must also write the end semester exam. {book.mark}")
    elif book.quote(r"Appeared for the end.semester examinations?"):
        said.append(f"You must also have written the end semester exam. {book.mark}")
    return said


_SUM = "sum of (credits \u00d7 grade points) of {} \u00f7 sum of their credits"


def _average(book: Book, text: str) -> list[str]:
    said = []
    if book.quote(r"Cumulative Grade Point Average \(CGPA\) up to that point of time") and book.quote(
        r"Cumulative Grade Point Average = .{0,30}|\bC?GPA ?= ?.{0,24}|is the credit for .{0,3}\s?i"
    ):
        said.append(f"**CGPA** = {_SUM.format('all courses so far')}. {book.mark}")
    if book.quote(r"Semester Grade Point Average \(SGPA\) which is computed"):
        if "sgpa" in text and "cgpa" not in text:
            said = [
                f"**SGPA** = {_SUM.format('the courses of one semester')}. {book.mark}",
                *(line.split(" = ")[0] + f" is the same over all courses so far. {line[-3:]}" for line in said),
            ]
        else:
            said.append(f"**SGPA** is the same over the courses of one semester. {book.mark}")
    if said and book.quote(r"including the failed courses"):
        said.append(f"Failed courses count as well, with 0 points. {book.mark}")
    if said and book.quote(r"CGPA is also rounded off to two decimals"):
        said.append(f"Both are rounded to two decimals. {book.mark}")
    if said:
        said.append(
            "An example: 4 credits with A (9) and 3 credits with B+ (8) give (4\u00d79 + 3\u00d78) \u00f7 7 = **8.57**."
        )
    return said


def _classes(book: Book, text: str) -> list[str]:
    said = _class_of(book, text)
    if top := book.quote(r"CGPA of (\d\.\d+) and above [-\u2013\u2010] .FIRST CLASS WITH DISTINCTION"):
        said.append(f"**First class with distinction**: a CGPA of {top[1]} or more within eight semesters. {book.mark}")
        if book.quote(
            r"considered for an award of Distinction.{0,80}(?:submitted|published).{0,30}(?:ONE|a|one) paper"
        ):
            said[-1] += f" It also takes one research paper. {book.mark}"
    if first := book.quote(r"CGPA between (\d\.\d+) and (\d\.\d+)"):
        said.append(f"**First class**: a CGPA between {first[1]} and {first[2]}. {book.mark}")
    return said


_POINTS = re.compile(r"(?<![\d.])(10(?:\.0+)?|\d(?:\.\d{1,2})?)(?![\d.])(?! ?(?:sem\w*|years?|papers?|credits?)\b)")


def _class_of(book: Book, text: str) -> list[str]:
    """ "Is 7.4 first class"."""
    points = _POINTS.search(text)
    top = book.quote(r"CGPA of (\d\.\d+) and above [-\u2013\u2010] .FIRST CLASS WITH DISTINCTION")
    place = book.mark if top else ""
    first = book.quote(r"CGPA between (\d\.\d+) and (\d\.\d+)")
    if not (points and top and first):
        return []
    earned = float(points[1])
    if earned >= float(top[1]):
        return [f"A CGPA of {points[1]} is enough for **first class with distinction**. {place}"]
    if earned >= float(first[1]):
        return [f"**Yes**, a CGPA of {points[1]} is **first class**. {book.mark}"]
    return [f"**No**, a CGPA of {points[1]} is below first class, which starts at {first[1]}. {book.mark}"]


def _credits(book: Book, text: str) -> list[str]:
    found = book.quote(r"maximum number of credits a student can register in a semester is limited to (\d+)")
    return [f"You can register for at most **{found[1]} credits in a semester**. {book.mark}"] if found else []


def _duration(book: Book, text: str) -> list[str]:
    found = book.quote(
        r"complete the B\.? ?Tech\.? programme in (\w+) semesters.{0,130}within (?:a maximum of )?(\w+) semesters"
    )
    if not found:
        return []
    return [
        f"The B.Tech programme is meant for **{found[1]} semesters**. With permission you may take up to"
        f" **{found[2]} semesters**. {book.mark}"
    ]


def _revaluation(book: Book, text: str) -> list[str]:
    found = book.quote(r"request should be made within (\d+) days of publication of results")
    if not found:
        return []
    said = [
        f"You can ask for a revaluation of an end semester answer script **within {found[1]} days** of the results,"
        f" through the chairperson of your department, and you pay the prescribed fee. {book.mark}"
    ]
    if book.quote(r"Revaluation is permitted only for End.semester Lecture based courses"):
        said.append(f"It is possible only for lecture courses. {book.mark}")
    if book.quote(r"revaluation fee will be refunded in full"):
        said.append(f"If your grade gets better, the fee is returned in full. {book.mark}")
    return said


def _failed(book: Book, text: str) -> list[str]:
    said = []
    if book.quote(r"failed ?/ ?secured an .F. grade in a course can apply to write supplementary examination.{0,75}"):
        said.append(
            "After an **F** you can write the supplementary exam of that course in the next semester, for the"
            f" prescribed fee. {book.mark}"
        )
    if book.quote(r"with internal marks secured during the regular semester or can register for 100 marks"):
        said.append(f"You choose: keep your internal marks, or write an exam of 100 marks without them. {book.mark}")
    if book.quote(r"Second Chance Examination.{0,220}(?:Sixth Semester|students of Sixth semester)"):
        said.append(
            "A **second chance exam** about a month after the results is there for students of semester 6 or 8 who"
            f" failed one course of that semester and have no other backlog. {book.mark}"
        )
    return said


def _dropping(book: Book, text: str) -> list[str]:
    found = book.quote(r"drop courses within (\w+) working days of the commencement of the semester")
    if not found:
        return []
    said = [
        f"You can drop a course within the first **{found[1]} working days of the semester**, with the written approval"
        f" of your faculty advisor and the chairperson. {book.mark}"
    ]
    if book.quote(r"Withdrawal from one or more registered courses after the specified date"):
        said.append(f"After that it is graded **FA**. {book.mark}")
    if book.quote(r"substitute an elective course registered earlier"):
        said.append(f"In the same days you can change an elective for another one. {book.mark}")
    return said


def _honours(book: Book, text: str) -> list[str]:
    """The books know a minor and no honours, which many ask for."""
    if any(re.search(r"\bhonou?rs\b", part, re.IGNORECASE) for _, part in book.parts):
        return []
    if not (said := _minor(book, "what is a minor")):
        return []
    return ["The regulations don't mention an honours degree. What they offer beside the major is a **minor**.", *said]


def _minor(book: Book, text: str) -> list[str]:
    what = []
    if not re.search(r"\b(?:eligib\w*|criteria|cgpa|can|how|need|required)\b", text) and book.quote(
        r"A minor is a secondary program; a student can choose to complement the major program of study"
    ):
        what = [f"A minor is a second programme that you can choose to complement your major. {book.mark}"]
    found = book.quote(
        r"completed all the credits required in the first two semesters.{0,40}CGPA of (\d\.\d+) or above"
    )
    if not found:
        return []
    said = [
        "A minor starts in the third semester. You need **all credits of the first two semesters and a CGPA of"
        f" {found[1]} or more**. {book.mark}"
    ]
    if credits := book.quote(r"additional courses to be completed with a minimum of (\d+) credits"):
        said.append(f"It takes at least {credits[1]} credits of extra courses. {book.mark}")
    if book.quote(r"Students completing a minor discipline will have the minor mentioned in the degree"):
        said.append(f"The minor is named in your degree certificate. {book.mark}")
    return what + said


Topic = Callable[[Book, str], list[str]]
_AVERAGE = r"(?:c\.?g\.?p\.?a|s\.?g\.?p\.?a|gpa)"
_TOPICS: tuple[tuple[re.Pattern[str], Topic], ...] = (
    (re.compile(r"\bhonou?rs\b"), _honours),
    (
        re.compile(
            r"^(?=.*\bminors?\b).*\b(?:eligib\w*|criteria|cgpa|can|how|need|rules?|register|required|what|explain"
            r"|mean\w*)\b"
        ),
        _minor,
    ),
    (re.compile(r"\b(?:nptel|swayam|online courses?)\b.*\b(?:grades?|marks|weeks?|score|certificate)\b"), _online),
    (re.compile(r"\b(?:grades?|marks|weeks?|score|certificate)\b.*\b(?:nptel|swayam|online courses?)\b"), _online),
    (re.compile(r"\bfa\b"), _short_attendance),
    (
        re.compile(
            r"^(?!.*\b(?:attendance|condon\w*|ods?|on.?duty|duty|percent\w*|exams?|mid|end)\b)"
            r"(?=.*\b(?:leaves?|fever|sick|ill|unwell|absent)\b)"
            r".*\b(?:appl\w+|approv\w+|sanction\w*|grant\w*|who|whom|how|letter|form|permission|medical|sick|fever|ill"
            r"|unwell|absent|allowed|max\w*|rules?|procedure|certificate|miss\w*|take|get|days|sign\w*)\b"
        ),
        _leave,
    ),
    (
        re.compile(r"\battendance\b|\bods?\b|\bon.?duty\b|\b(?:medical|sick) leave\b|\bcondonation\b|\bbunk\w*\b"),
        _attendance,
    ),
    (re.compile(r"\bfirst class\b|\bdistinction\b|\bclassification\b"), _classes),
    (re.compile(rf"\b{_AVERAGE}\b"), _average),
    (re.compile(r"\bre-? ?(?:valuation|evaluation|totall?ing|check(?:ing)?)\b|\breval\b"), _revaluation),
    (re.compile(r"\bpass(?:ing)?\b|\bminimum marks?\b"), _passing),
    (re.compile(r"\bgrad(?:e|es|ing)\b"), _grades),
    (
        re.compile(
            r"\b(?:drop|dropping|withdraw|withdrawing|substitute|chang(?:e|ing)|switch|swap)\b.*\b(?:courses?"
            r"|subjects?|electives?)\b"
        ),
        _dropping,
    ),
    (re.compile(r"\b(?:supply|supplementary|arrears?|backlogs?|second chance|fail|fails|failed)\b"), _failed),
    (re.compile(r"\bcredits?\b"), _credits),
    (re.compile(r"\b(?:duration|years?|semesters?)\b"), _duration),
)
_FILLER = set(
    """absent application approval approve approved approves emergency family fever form function going granting grants
    guardian home ill inform informed letter marriage miss missed missing parent parents permission proof reason days
    sanction sanctioned sanctions sign signature signed signs submit two three went where whom written wrote unwell day
    a about above absolute after again all allowed am amrita an and any apply are arrear arrears as at attend
    attendance average b back backlog backlogs be below better btech bunk bunking by c calculate calculated
    calculating calculation can can't cannot cant card certificate cgpa chance change changing check checking class
    classes classification clear college complete completed compulsory compute computed condonation condone
    consider considered convert could count counted counts course courses credit credits criteria between
    cumulative cutoff degree did difference distinction do does done drop dropping due duration during duty each
    elective electives eligibility eligible end enough every exam exams exemption explain f fa fail failed fails
    finish finished first for formula from full get gets getting give given go good got gpa grade grades grading
    granted had happen happens has have having honors honours hons how i if in internal internals is it its keep
    last least leave leaves less letter limit long low lower many mark marks max maximum me mean meaning medical
    mid min minimum minor minors more most mtech much must my necessary need needed needs no not nptel o od ods of
    official on one online only or our out p pass passing pay people per percent percentage percentages period pg
    plus point points policy possible procedure process program programme re re-evaluation reach recheck rechecking
    reevaluation register registered registration regulation regulations relative required requirement requirements
    result results retotaling retotalling reval revaluation rule rules s scale score scored second sem semester
    semesters sgpa short shortage should show sick so still student students subject subjects substitute
    supplementary supply swap swayam switch system take taken tell than that the their them there these they this
    to total ug under until up us value versus vs w want was we week weeks what what's whats when whether which who
    will with withdraw withdrawing within without work working would write year years you your""".split()
)
_ASKS = {
    _credits: r"\b(?:max\w*|limit|most|allowed|how many .*(?:take|register|can)|can i|register)\b",
    _duration: r"\b(?:max\w*|complete|finish|extend|limit|duration)\b.*\b(?:degree|b\.?tech|years?|semesters?)\b"
    r"|\b(?:years?|semesters?)\b.*\b(?:max\w*|complete|finish|extend|limit|duration)\b",
    _failed: r"\b(?:rules?|happens?|if i|clear|second chance|how|can i|write|procedure|marks)\b",
    _passing: r"\b(?:marks?|percent\w*|minimum|how much|criteria|need|required|rules?|grade)\b",
}
# "What is my attendance" asks for a record that only AUMS has. "How is my cgpa calculated" doesn't.
_OWN = re.compile(
    rf"^(?!.*\b(?:if|when|how|can|should|calculat\w*|enough|rules?|below|less|low)\b)(?!.*\d).*\bmy\b"
    rf"|\bhow (?:much|many|is|are) (?:is )?my (?:attendance|grades?|marks|{_AVERAGE})$"
)
_RECORDS = {
    _attendance: "attendance. AUMS shows it",
    _average: "grades. AUMS shows them",
    _grades: "grades. AUMS shows them",
    _passing: "marks. AUMS shows them",
}


async def _conversion(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "8.2 cgpa in percentage", with the certificate of the controller of examinations."""
    book = await _open(db, user, _CERTIFICATE, "the certificate of the controller of examinations")
    rule = r"multiplying the CGPA,? earned by the candidate by 10,? may arrive at percentage of marks"
    if book is None or not book.quote(rule):
        return None
    said = f"Multiply your CGPA by 10 to get the percentage. {book.mark}"
    if number := re.search(r"(?<![\d.])(10(?:\.0+)?|\d(?:\.\d{1,2})?)(?![\d.]*\w)(?! ?%)", text):
        said = f"A CGPA of {number[1]} is **{float(number[1]) * 10:g}%**: the CGPA is multiplied by 10. {book.mark}"
    said += "\n\nThe exam cell's conversion certificate says this, and you can download it from the intranet."
    return Found(book.evidence(), direct=said, settled=True, computed=True)


_FIELD = (
    r"(?:ai(?: ?(?:and|&)? ?ml)?|ml|data science|iot|internet of things|robotics(?: and automation)?|machine learning"
    r"|artificial intelligence(?: and machine learning)?)"
)
_IN_A_SEMESTER = re.compile(
    r" (?:in|from|during|after) (?:my |the )?"
    r"(?:\d(?:st|nd|rd|th)? ?sem(?:ester)?s?|sem(?:ester)? ?\d|\w+ (?:sem(?:ester)?|year))$"
)
_MINOR = re.compile(
    r"^(?:what|which|list|show|are|is|can|do|does|how many|tell me|credits|cgpa|eligibility|total|minimum|min|when|how"
    r"|requirements?)\b.*\bminors?\b"
    r"(?: (?:programmes?|programs?|courses?|degrees?))?(?: (?:are|is) (?:there|available|offered|possible))?"
    r"(?: (?:in|on) (?P<field>.+))?$"
)


async def _minors(db: AsyncSession, user: CurrentUser, text: str) -> Found | None:
    """ "Which minors are there" and "can I do a minor in data science", from the stored curricula of the minors."""
    text = re.sub(rf"\b({_FIELD}) minor\b", r"minor in \1", text)
    in_semester = _IN_A_SEMESTER.search(text) is not None
    text = _IN_A_SEMESTER.sub("", text)
    text = re.sub(r"^(minor in .+) (credits|cgpa|eligibility|requirements?)$", r"\2 for \1", text)
    if not (asked := _MINOR.match(text)):
        return None
    listed = re.search(r"\b(?:minors|which|list|how many|available|offered)\b", text)
    if not (listed or asked["field"]):
        return None
    titles = (
        select(Document)
        .where(reader_scope(user), Document.title.ilike("minor in %"), Document.status == "indexed")
        .order_by(Document.title)
    )
    minors = list(await db.scalars(titles))
    if not minors:
        return None
    names = [re.sub(r"(?i)^minor in ", "", one.title or "").title().replace(" And ", " and ") for one in minors]
    names = [re.sub(r"\bOf\b", "of", name) for name in names]
    evidence = [evidence_from(one, 1, "Minor", one.title or "") for one in minors]
    said = [f"- **{name}** [{number}]" for number, name in enumerate(names, 1)]
    field = {word for word in re.findall(r"[a-z]+", asked["field"] or "") if word not in ("and", "of", "the")}
    short = {"ai": {"artificial", "intelligence"}, "ml": {"machine", "learning"}, "iot": {"internet", "things"}}
    field = set().union(*(short.get(word, {word}) for word in field)) if field else field
    opening = "The college has the curricula of these minors:"
    match: int | None = None
    if field:
        match = next((n for n, name in enumerate(names) if field <= set(name.lower().split())), None)
        if match is None:
            opening = "None of the minors with a curriculum has that name. There are these:"
        else:
            opening = f"**Yes.** There is a minor in **{names[match]}** [{match + 1}]. All of them:"
    book = await book_for(db, user, text)
    chosen = minors[match] if field and match is not None else None
    about = r"\b(?:cgpa|eligib\w*|criteria|requirements?|apply|when|start\w*|join|need(?:ed)?)\b"
    if chosen and book and (in_semester or re.search(about, text)):
        said = [f"{line}" for line in _minor(book, "minor eligibility")]
        return Found(book.evidence(), direct=_written(said, book.name), settled=True, computed=True)
    if chosen and re.search(r"\b(?:credits?|courses?|subjects?|papers?)\b", text):
        return await _of_a_minor(db, chosen, names[match or 0])
    rule = _minor(book, "minor eligibility")[:1] if book else []
    if book and rule:
        by = len(evidence)
        rule = [re.sub(r"\[(\d+)\]", lambda mark: f"[{int(mark[1]) + by}]", rule[0])]
        evidence += book.evidence()
    direct = "\n\n".join([opening, "\n".join(said), *rule])
    return Found(evidence, direct=direct, settled=True, computed=True, choices=["What is a minor?"])


async def _of_a_minor(db: AsyncSession, minor: Document, name: str) -> Found | None:
    """The courses and credits of one minor."""
    rows = await db.scalars(
        select(CurriculumCourse).where(CurriculumCourse.document_id == minor.id).order_by(CurriculumCourse.course_code)
    )
    listed = {row.course_code: row for row in rows}
    if not listed:
        return None
    lines = [
        f"| {code} | {row.course_name} | {f'{float(row.credits):g}' if row.credits else ''} |"
        for code, row in listed.items()
    ]
    pages = sorted({row.source_page or 1 for row in listed.values()})
    printed = "\n".join(f"{code} | {row.course_name} | credits {row.credits}" for code, row in listed.items())
    total = sum(float(row.credits or 0) for row in listed.values())
    said = f"The curriculum of the minor in **{name}** has {len(listed)} courses with **{total:g} credits** in all: [1]"
    table = "\n".join(["| Code | Course | Credits |", "|---|---|---|", *lines])
    source = evidence_from(minor, pages[0], "Courses", printed)
    return Found([source], direct=f"{said}\n\n{table}", settled=True, computed=True, choices=["What is a minor?"])


async def asked_about(db: AsyncSession, user: CurrentUser, message: str) -> Found | None:
    """ "Minimum attendance", "how is cgpa calculated" and "how many credits can I take"."""
    text = " ".join(re.sub(r"[?!,;:()'\u2019]", " ", message.lower()).split()).strip(" .")
    text = re.sub(r"\bb\.? ?tech\b", "btech", re.sub(r"\bm\.? ?tech\b", "mtech", text))
    if len(text.split()) > 18:
        return None
    words = set(re.findall(r"[a-z][a-z-]*", text))
    if "minor" in text and (found := await _minors(db, user, text)):
        return found
    said_points = (
        re.search(r"(?<![\d.])\d\.\d{1,2}(?![\d.])", text) is not None
    )  # "I have 8.2, what is the percentage".
    average = said_points or re.search(rf"\b{_AVERAGE}\b", text)
    if average and re.search(r"\bpercent\w*|%", text) and words <= _FILLER | {"into"}:
        return await _conversion(db, user, text)
    topic = next((write for pattern, write in _TOPICS if pattern.search(text)), None)
    if topic is None or not words <= _FILLER:
        return None
    if topic in _ASKS and not re.search(_ASKS[topic], text):
        return None
    if (book := await book_for(db, user, text)) is None or not (said := topic(book, text)):
        return None
    if topic in _RECORDS and _OWN.search(text):
        unseen = f"I can't see your {_RECORDS[topic]}"
        if topic in (_grades, _passing):
            return Found(missing=unseen, final=True)
        said = [f"{unseen}.", said[0]]
    evidence = book.evidence()
    if topic is _leave and re.search(r"\bforms?\b", text):
        said = [*await _where_the_forms_are(db, user, evidence), *said]
    return Found(evidence, direct=_written(said, book.name), settled=True, computed=True)


async def _where_the_forms_are(db: AsyncSession, user: CurrentUser, evidence: list[Evidence]) -> list[str]:
    """The desk that the contact page lists for leave forms."""
    if (stored := await stored_page.read(db, user, "Leave Forms", "Tasks Handled")) is None:
        return []
    document, lines = stored
    page, line = next((page, line) for page, line in lines if "Leave Forms" in line)
    desk = re.search(r"Ext Number: ([\d-]+).*?Location: (\w+)", line)
    if desk is None:
        return []
    evidence.append(evidence_from(document, page, "Contacts", line))
    return [f"The contact page lists leave forms at the desk in **AB-1, {desk[2]}**, {desk[1]}. [{len(evidence)}]"]


def _written(said: list[str], name: str) -> str:
    """The first sentence answers the question. More than one after it become a list."""
    first, more = said[0], [line for line in said[1:] if "\n" not in line]
    tables = [line for line in said[1:] if "\n" in line]
    if len(more) > 1:
        more = ["\n".join(f"- {line}" for line in more)]
    return "\n\n".join([first, *more, *tables, f"This is from {name}."])
