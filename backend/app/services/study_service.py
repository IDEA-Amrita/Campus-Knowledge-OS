"""Study plans: what to study on which day, from the posted topics, the syllabus and the stored question papers.

Everything follows fixed rules. No language model takes part, so a plan can't invent a topic, a date or a question."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClassUpdate, CurriculumChunk, CurriculumCourse, Document, ExamEntry, StudyTopic
from app.schemas.auth import CurrentUser
from app.services import pyq_service
from app.services.lookup_service import Found, evidence_from, listed
from app.services.programmes import initials
from app.services.rbac import reader_scope
from app.services.search_service import Evidence

MOST_PLANNED_DAYS = 14
MOST_COVERED = 6  # Printed topics named for one part of a plan.
TOPICS_IN_A_PART = 5  # Of a whole unit, which is too much for one day.
QUESTION_LENGTH = 220
Exam = tuple[ExamEntry, Document]


def day_name(value: date) -> str:
    return f"{value:%A}, {value.day} {value:%B %Y}"


# --- The syllabus -----------------------------------------------------------------------------------


@dataclass
class Unit:
    number: int
    # Topics with the heading they stand under, such as ("Dynamic Programming", "Longest Common Subsequence").
    printed: list[tuple[str | None, str]]
    source: Evidence


@dataclass
class Part:
    """One topic to study."""

    name: str
    unit: int | None = None
    covers: list[str] = field(default_factory=list)
    source: Evidence | None = None
    done_on: date | None = None
    planned_for: date | None = None

    @property
    def key(self) -> str:
        return " ".join(self.name.lower().split())[:300]

    @property
    def names(self) -> list[str]:
        """What to look for in the question papers."""
        if self.name.startswith("Unit "):
            return [", ".join(self.covers), *self.covers]
        return list(dict.fromkeys([self.name.lower(), *_phrases(self.name)]))


# Short forms and everyday names, and what a syllabus prints for them.
_SHORT = {
    r"k[\s-]?maps?": ["karnaugh map"],
    r"mux(?:es)?": ["multiplexers"],
    r"demux(?:es)?": ["demultiplexers"],
    r"e[\s-]?r(?: diagrams?| models?)?": ["er diagrams", "er models"],
    r"normali[sz]ation|normal forms?": ["1nf", "2nf", "3nf", "bcnf", "4nf", "functional dependencies"],
    r"fds?": ["functional dependencies"],
    r"kkt": ["kuhn tucker conditions"],
    r"golden section(?: search)?": ["golden search"],
    r"cla|carry look[\s-]?ahead(?: adders?)?": ["fast adders"],
    r"sop|pos": ["minimization of product of sums"],
    r"tabulation|tabular|quine mccluskey": ["tabular method for minimization"],
    r"mst": ["minimum spanning tree"],
    r"dp": ["dynamic programming"],
    r"bfs": ["breadth first search"],
    r"dfs": ["depth first search"],
    r"lcs": ["longest common subsequence"],
    r"joins?|sub ?queries": ["intermediate sql"],
    r"views?|triggers?|jdbc|pl/?sql|(?:stored )?procedures?|cursors?": ["advanced sql"],
    r"2pl|two[\s-]phase locking|locks?": ["locking protocols"],
}
_SHORT_WORDS = [(re.compile(rf"\b(?:{short})\b"), full) for short, full in _SHORT.items()]
_EMPTY = set(
    "and the for with from into of in on to a an method methods technique techniques concept concepts basic basics "
    "introduction overview using its their problem problems topic topics part chapter all full".split()
)


def _phrases(topic: str) -> list[str]:
    """Other names of a topic, or the topic as it was typed."""
    plain = topic.lower()
    return [phrase for short, full in _SHORT_WORDS if short.search(plain) for phrase in full] or [plain]


# What a lesson does with a topic, not the topic: "K-map simplification" is asked as "using K-Map".
_ABOUT_IT = re.compile(
    r"\b(?:simplif\w*|minimi[sz]ation|explanation|examples?|questions?|solving|basics?|concepts?|introduction|overview"
    r"|methods?|techniques?|problems?|in (?:dbms|os|databases?))\b"
)


def names_in_papers(topic: str) -> list[str]:
    """The topic, its plain core and its other names, in the order to look for them in question papers."""
    plain = " ".join(re.sub(r"\bkarnaugh\b", "k", topic.lower()).split())
    core = " ".join(_ABOUT_IT.sub(" ", plain).split())
    return list(dict.fromkeys(filter(None, [topic.lower(), core, *(_phrases(core or plain))])))


def _words(text: str) -> set[str]:
    text = re.sub(r"\be-r\b", "er", text.lower()).replace("'s", "").replace("\u2019s", "")
    return {word[:-1] if word.endswith("s") else word for word in re.findall(r"[a-z0-9]{2,}", text)} - _EMPTY


def _alike(word: str, words: set[str]) -> bool:
    """Whether the word is there, also with a letter missing or wrong: "backtrackin"."""
    if word in words:
        return True
    return len(word) >= 6 and any(
        len(other) >= 6 and SequenceMatcher(None, word, other).ratio() >= 0.85 for other in words
    )


def printed_topics(text: str) -> list[tuple[str | None, str]]:
    """The topics of one unit in printed order, each with the heading in front of its colon."""
    text = " ".join(re.sub(r"(?<=\w)-\n(?=[a-z])", "-", text).split())
    found: list[tuple[str | None, str]] = []
    for sentence in re.split(r"(?<=\w)[.;]\s+(?=[A-Z])", text):
        heading, colon, body = sentence.partition(":")
        # A long text in front of a colon is no heading but the topics before it.
        if not colon or len(heading.split()) > 7:
            heading, body = "", sentence.replace(":", " - ")
        for piece in re.split(r"\s*[\u2013\u2014,]\s*|\s+-\s*|(?<=\w\w)-\s+", body):
            topic = re.sub(r"\s+(?:etc\.?\s*)?as (?:some )?examples?$|\s+etc\.?$", "", piece.strip(" .()"))
            if len(topic) >= 2:
                found.append((heading.strip(" -\u2013") or None, topic))
    return found


async def syllabus(
    db: AsyncSession, user: CurrentUser, code: str | None, name: str | None, department: str, batch: int | None
) -> list[Unit]:
    """The units of a course from the curriculum of the student's batch, or the newest one that describes it."""
    if not code and not name:
        return []
    course, chunk = CurriculumCourse, CurriculumChunk
    same = or_(course.course_code == (code or ""), course.course_name == (name or ""))
    rows = (
        await db.execute(
            select(chunk.content, chunk.metadata_json, chunk.page_number, course, Document)
            .join(course, course.id == chunk.course_id)
            .join(Document, Document.id == chunk.document_id)
            .where(reader_scope(user), same, chunk.chunk_type == "syllabus_unit")
            .where(chunk.metadata_json["unit_number"].is_not(None))
        )
    ).all()
    if not rows:
        return []

    def fits(course: CurriculumCourse) -> tuple[bool, bool, str, str]:
        in_time = batch is None or int(course.regulation_year) <= batch
        return course.department_code == department, in_time, course.regulation_year, str(course.id)

    best = max((row[3] for row in rows), key=fits)
    units: dict[int, Unit] = {}
    own = [row for row in rows if row[3].id == best.id]
    for content, about, page, _, document in sorted(own, key=lambda row: row[1].get("order", 0)):
        number = int(about["unit_number"])
        _, heading, *body = content.split("\n")
        text = "\n".join([heading.partition(": ")[2], *body]).strip()
        if number in units:
            units[number].printed += printed_topics(text)
            units[number].source.content += f"\n{text}"
        else:
            source = evidence_from(document, page, f"{best.course_name}, unit {number}", content)
            units[number] = Unit(number, printed_topics(text), source)
    return [units[number] for number in sorted(units)]


NEAR = 0.35  # Of the words of a topic, how much a printed one has to share.


def place(topic: str, units: Sequence[Unit]) -> Part:
    """Finds a posted topic in the syllabus, with the printed topics that belong to it."""
    # Each printed text, the topics it stands for, and its unit. A heading stands for all topics under it.
    texts: list[tuple[str, list[str], Unit]] = []
    for unit in units:
        headings: dict[str, list[str]] = {}
        for heading, printed in unit.printed:
            texts.append((printed, [printed], unit))
            if heading:
                headings.setdefault(heading, []).append(printed)
        texts += [(heading, below, unit) for heading, below in headings.items()]
    words = [_words(text) for text, _, _ in texts]
    hits: dict[int, list[tuple[float, str]]] = {}
    for phrase in _phrases(topic):
        wanted = {word: sum(_alike(word, other) for other in words) for word in _words(phrase)}
        # "search" stands in many topics of a course, so it says less than "fibonacci".
        weight = {word: 1 / count if count else 0.5 for word, count in wanted.items()}
        total = sum(weight.values())
        scores = [
            1.0
            if len(phrase) > 1 and phrase in initials(text)  # "dp" for Dynamic Programming.
            else sum(weight[word] for word in wanted if _alike(word, own)) / total
            if total
            else 0.0
            for (text, _, _), own in zip(texts, words, strict=True)
        ]
        top = max(scores, default=0)
        for score, (_, below, unit) in zip(scores, texts, strict=True):
            if top >= NEAR and score >= top - 0.01:
                hits.setdefault(unit.number, []).extend((score, printed) for printed in below)
    if not hits:
        return Part(topic)
    number = max(hits, key=lambda key: (max(score for score, _ in hits[key]), len(hits[key]), -key))
    found = next(unit for unit in units if unit.number == number)
    covers = [printed for printed in dict.fromkeys(printed for _, printed in hits[number])]
    covers = [printed for printed in covers if printed.lower() not in (topic.lower(), "introduction")]
    return Part(topic, number, covers[:MOST_COVERED], found.source)


def whole(unit: Unit) -> list[Part]:
    """A unit in parts that fit into a day."""
    topics = list(dict.fromkeys(printed for _, printed in unit.printed if printed.lower() != "introduction"))
    groups = [topics[start : start + TOPICS_IN_A_PART] for start in range(0, len(topics), TOPICS_IN_A_PART)]
    if len(groups) > 1 and len(groups[-1]) == 1:
        last = groups.pop()
        groups[-1] += last
    name = f"Unit {unit.number}"
    return [
        Part(f"{name}, part {index}" if len(groups) > 1 else name, unit.number, group, unit.source)
        for index, group in enumerate(groups, 1)
    ]


_PIECES = re.compile(r"\s*(?:[,;+&/\n]|\band\b)\s*", re.IGNORECASE)
_UNITS = re.compile(r"\bunits?\s*[-:]?\s*(\d(?:\s*(?:,|and|&|\+|to|-)\s*(?:unit\s*)?\d)*)\b", re.IGNORECASE)


def topics_of(text: str | None) -> list[str]:
    def one_by_one(found: re.Match[str]) -> str:
        numbers = [int(value) for value in re.findall(r"\d", found[1])]
        if re.search(r"\bto\b|-", found[1]) and len(numbers) == 2:
            numbers = list(range(numbers[0], numbers[1] + 1))
        return ", ".join(f"unit {number}" for number in numbers)

    pieces = [piece.strip(" .") for piece in _PIECES.split(_UNITS.sub(one_by_one, text or ""))]
    return list(dict.fromkeys(piece for piece in pieces if piece))


def parts_from(topics: Sequence[str], units: Sequence[Unit]) -> list[Part]:
    """What there is to study. Without posted topics it is the whole syllabus."""
    if not topics:
        return [part for unit in units for part in whole(unit)]
    parts: list[Part] = []
    for topic in topics:
        number = re.fullmatch(r"unit (\d)", topic, re.IGNORECASE)
        unit = next((unit for unit in units if number and unit.number == int(number[1])), None)
        parts += whole(unit) if unit else [place(topic, units)]
    return parts


# --- What is due ------------------------------------------------------------------------------------


@dataclass
class Task:
    key: str
    due: date
    subject: str
    title: str
    kind: str
    parts: list[Part]
    source: Evidence
    course: str | None = None
    at: str = ""
    # The topics were not posted, so the plan covers the syllabus.
    unsaid: bool = False

    @property
    def open(self) -> list[Part]:
        return [part for part in self.parts if part.done_on is None]


async def task_from(db: AsyncSession, user: CurrentUser, update: ClassUpdate, source: Evidence) -> Task:
    topics = topics_of(update.topics)
    units: list[Unit] = []
    if update.kind == "evaluation" or topics:
        units = await syllabus(
            db, user, update.course_code, update.course_name, update.department_code, update.batch_year
        )
    if update.kind == "assignment":
        parts = [place(topic, units) for topic in topics] or [Part(update.title)]
    else:
        parts = parts_from(topics, units) or [Part(update.title)]
    return Task(
        str(update.id), update.due_date, update.course_name or "Your class", update.title, update.kind, parts, source,
        update.course_name, f", {update.due_time:%H:%M}" if update.due_time else "",
        update.kind == "evaluation" and not topics,
    )  # fmt: skip


async def exam_task(db: AsyncSession, user: CurrentUser, exam: ExamEntry, source: Evidence) -> Task:
    code = re.search(r"\b\d{2}[A-Z]{2,4}\d{3}[A-Z]?\b", exam.course)
    name = exam.course.replace(code[0], "").strip(" -:") if code else exam.course
    units = await syllabus(db, user, code[0] if code else None, name, user.department_code or "", user.batch_year)
    key = f"exam:{exam.course}:{exam.exam_date}"[:300]
    return Task(
        key, exam.exam_date, exam.course, "exam", "exam", parts_from([], units) or [Part("the exam")], source, name
    )


async def remember(db: AsyncSession, user: CurrentUser, tasks: Sequence[Task]) -> None:
    """Fills in what the student already finished and what was planned before."""
    rows = await db.scalars(
        select(StudyTopic).where(StudyTopic.user_id == user.id, StudyTopic.task.in_([task.key for task in tasks]))
    )
    known = {(row.task, row.topic): row for row in rows}
    for task in tasks:
        for part in task.parts:
            if row := known.get((task.key, part.key)):
                part.done_on, part.planned_for = row.done_on, row.planned_for


async def _save(db: AsyncSession, user: CurrentUser, rows: list[tuple[Task, Part]]) -> None:
    unique = {(task.key, part.key): part for task, part in rows}
    if not unique:
        return
    values = [
        {"user_id": user.id, "task": task, "topic": topic, "planned_for": part.planned_for, "done_on": part.done_on}
        for (task, topic), part in unique.items()
    ]
    query = pg_insert(StudyTopic).values(values)
    await db.execute(
        query.on_conflict_do_update(
            index_elements=["user_id", "task", "topic"],
            set_={"planned_for": query.excluded.planned_for, "done_on": query.excluded.done_on},
        )
    )


async def mark(db: AsyncSession, user: CurrentUser, task: Task, topic: str, done: bool, today: date) -> bool:
    """Ticks one topic, from the page of class updates. False when the update has no such topic."""
    await remember(db, user, [task])
    part = next((part for part in task.parts if part.key == " ".join(topic.lower().split())), None)
    if part is None:
        return False
    part.done_on = (part.done_on or today) if done else None
    await _save(db, user, [(task, part)])
    return True


# --- What the student says --------------------------------------------------------------------------

_DONE = re.compile(r"\b(?:finish(?:ed)?|complet(?:ed?|ing)|cover(?:ed)?|done|studied|learn(?:t|ed)|revised|prepared)\b")
_LEFT = re.compile(
    r"\b(?:not|never|nothing|none|(?:did|have|has|had|could|was|were|ca|is|are)n['\u2019]?t|cannot|yet to|still|left"
    r"|remaining|pending|skipped|missed|except|incomplete|undone|unfinished)\b"
)
_QUESTION = re.compile(
    r"^(?:what|which|when|how|can|could|do|does|is|are|am|will|who|where|why|did|has|have (?:you|we|they)|should|if"
    r"|list|show|give|tell|any|teach|explain|help)\b"
)
# "I know nothing, help" and "I missed today's class, what was taught" want help. They tell of no studying.
_WANTS_HELP = re.compile(
    r"\bhelp\b|\bteach\b|\bexplain\b|\?\s*$"
    r"|\b(?:what|which|how|who|where|when) (?:was|is|are|were|do|does|did|to|should|can)\b"
    r"|\b(?:missed|skipped)\b.*\b(?:class|classes|lecture|exam|bus|lab)\b"
)
_ALL = re.compile(r"\b(?:every ?thing|all|whole|entire|both|today|todays|yesterday|yesterdays|plan)\b|today['\u2019]s")


def reports(text: str) -> bool:
    """Whether the message tells what was studied, rather than asking something."""
    told = _DONE.search(text) or re.search(r"\b(?:skipped|missed|nothing)\b|n['\u2019]?t study\b|\bnot study\b", text)
    return bool(told) and not _QUESTION.search(text) and not _WANTS_HELP.search(text)


def _mentioned(piece: str, words: set[str], part: Part) -> float:
    if any(short.search(piece) and short.search(part.key) for short, _ in _SHORT_WORDS):
        return 1  # "kmap" for k-map.
    if found := re.fullmatch(r"unit (\d)(?:, part (\d))?", part.key):
        said = " ".join(sorted(words))
        numbers = re.findall(r"\bunit(\d)(?:part(\d))?\b", said)
        return max((1.0 for unit, piece in numbers if unit == found[1] and piece in ("", found[2] or "")), default=0)
    own = _words(part.name)
    short = initials(part.name) & words
    return 1 if short else sum(_alike(word, words) for word in own) / (len(own) or 1)


def understand(text: str, tasks: Sequence[Task], today: date) -> tuple[list[Part], list[Part]] | None:
    """The topics a message calls finished, and the ones it calls not finished. None when it names nothing known."""
    text = re.sub(r"\bunits?\s*(\d)", r" unit\1 ", text.lower())
    text = re.sub(r"unit(\d)\s*,?\s*parts?\s*(\d)", r"unit\1part\2", text)
    done: list[Part] = []
    left: list[Part] = []
    finished: bool | None = None  # Not said yet: "I have a DBMS exam" finishes nothing.
    named = False
    subject: list[Task] = []
    waiting: list[Part] = []  # "Joins and deadlocks are done": what is said about them comes later.
    for piece in re.split(r"[,;.!\n]|\b(?:and|but|except|though|however)\b", _keep_except(text)):
        if not piece.strip():
            continue
        if _LEFT.search(piece):
            finished = False
        elif _DONE.search(piece):
            finished = True
        words = _words(piece)
        plain = {word for word in re.findall(r"[a-z]+", piece)}
        if of := [task for task in tasks if _names(task, piece, plain)]:
            subject = of
        among = subject or list(tasks)
        scores = {id(part): _mentioned(piece, words, part) for task in among for part in task.parts}
        top = max(scores.values(), default=0)
        hit = [part for task in among for part in task.parts if top >= 0.5 and scores[id(part)] >= top - 0.01]
        if not hit and (of or _ALL.search(piece)):
            hit = [part for task in among for part in task.parts]
            if re.search(r"\byesterday", piece):
                hit = [part for part in hit if part.planned_for and part.planned_for < today]
            elif re.search(r"\btoday", piece) or not of:
                hit = [part for part in hit if part.planned_for and part.planned_for <= today]
        if hit and finished is None:
            waiting.extend(hit)
        elif hit:
            named = True
            (done if finished else left).extend([*waiting, *hit])
            waiting = []
        elif re.search(r"\b(?:nothing|anything|study|studied)\b", piece) and finished is False:
            named = True
    if not named:
        return None
    return [part for part in done if all(part is not other for other in left)], left


def _keep_except(text: str) -> str:
    """ "all except joins" has to stay readable after it was cut at "except"."""
    return re.sub(r"\bexcept(?: for)?\b", "except not finished", text)


def _names(task: Task, piece: str, plain: set[str]) -> bool:
    if not task.course:
        return False
    return task.course.lower() in piece or bool({name for name in initials(task.course) if len(name) > 1} & plain)


# --- The plan ---------------------------------------------------------------------------------------


def spread(tasks: Sequence[tuple[date, Sequence[str], str | None]], today: date) -> dict[date, list[tuple[int, str]]]:
    """Puts the parts of each task on the days before it is due: in order, on the least busy day, the last one free
    for revision. Returns (number of the task, what to do) for each day."""
    plan: dict[date, list[tuple[int, str]]] = {}
    for number, (due, parts, last) in sorted(enumerate(tasks), key=lambda item: item[1][0]):
        days = [today + timedelta(offset) for offset in range(max((due - today).days, 1))][-MOST_PLANNED_DAYS:]
        working = days[:-1] if last and len(days) > 1 else days
        first = 0
        for position, part in enumerate(parts):
            # Enough days have to stay for the parts after this one.
            latest = max(first, len(working) - (len(parts) - position))
            options = range(first, min(latest, len(working) - 1) + 1)
            chosen = min(options, key=lambda index: (len(plan.get(working[index], [])), index))
            plan.setdefault(working[chosen], []).append((number, part))
            first = min(chosen + 1, len(working) - 1)
        if last:
            plan.setdefault(days[-1], []).append((number, last))
    return dict(sorted(plan.items()))


def _short(text: str, limit: int = QUESTION_LENGTH) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " ..."


class _Sources:
    """Numbers the sources of an answer. A page that is used twice keeps its number."""

    def __init__(self) -> None:
        self.items: list[Evidence] = []
        self.numbers: dict[tuple[object, ...], int] = {}
        self.formulas = False
        self.questions: list[str] = []  # In the order they are listed.

    def mark(self, item: Evidence) -> str:
        key = (item.document_id, item.page, item.section)
        if key not in self.numbers:
            self.items.append(item)
            self.numbers[key] = len(self.items)
        elif item.content not in (kept := self.items[self.numbers[key] - 1]).content:
            kept.content += f"\n{item.content}"
        return f"[{self.numbers[key]}]"


async def _questions(
    db: AsyncSession, user: CurrentUser, task: Task, part: Part, limit: int, seen: set[UUID]
) -> list[pyq_service.Row]:
    if not task.course or task.kind == "assignment":
        return []
    lab = "lab" in task.title.lower()
    rows = await pyq_service.on_topic(db, user, task.course, part.names, limit + 4)
    rows = [row for row in rows if row[0].id not in seen]
    if lab:  # Questions of earlier lab evaluations first.
        rows.sort(key=lambda row: row[1].exam_type != "lab_evaluation")
    seen |= {row[0].id for row in rows[:limit]}
    return rows[:limit]


def _said(row: pyq_service.Row, sources: _Sources, with_course: bool = True) -> str:
    question, paper, document = row
    name = pyq_service.name_of(paper)
    when = name if with_course else f"{pyq_service.EXAM_NAMES[paper.exam_type].lower()} {paper.academic_year}"
    sources.questions.append(str(question.id))
    sources.formulas = sources.formulas or pyq_service.has_formulas(question.question_text)
    marks = f", {question.marks} marks" if question.marks else ""
    source = evidence_from(document, question.page_number, "Question paper", f"{name}\n{question.question_text}")
    return f"{_short(question.question_text)} ({when}{marks}) {sources.mark(source)}"


def _progress(tasks: Sequence[Task]) -> str:
    parts = [part for task in tasks for part in task.parts]
    done = [part for part in parts if part.done_on]
    if not done:
        return ""
    if len(done) == len(parts):
        return f"You have finished all {len(parts)} topics, so only revision is left."
    return f"You have finished {len(done)} of {len(parts)} topics."


def _verb(task: Task) -> str:
    return "Work on" if task.kind == "assignment" else "Study"


def arrange(
    tasks: Sequence[Task], today: date
) -> tuple[dict[date, list[tuple[Task, Part | None]]], list[tuple[Task, Part]]]:
    """What to do on each day until everything is due, and what was planned earlier but isn't finished. None instead of
    a part means the last day: revision and a whole paper."""
    late = [
        (task, part)
        for task in tasks
        for part in task.open
        if part.planned_for is not None and part.planned_for < today
    ]
    asked = [
        (task.due, [str(index) for index, part in enumerate(task.parts) if part.done_on is None], "last")
        for task in tasks
    ]
    days: dict[date, list[tuple[Task, Part | None]]] = {}
    for day, doing in spread(asked, today).items():
        for number, what in doing:
            part = None if what == "last" else tasks[number].parts[int(what)]
            if part is not None:
                part.planned_for = day
            days.setdefault(day, []).append((tasks[number], part))
    return days, late


async def save_plan(db: AsyncSession, user: CurrentUser, days: dict[date, list[tuple[Task, Part | None]]]) -> None:
    await _save(db, user, [(task, part) for doing in days.values() for task, part in doing if part is not None])


async def practice(db: AsyncSession, user: CurrentUser, task: Task, part: Part, limit: int) -> list[pyq_service.Row]:
    rows = await _questions(db, user, task, part, limit, set())
    if part.name.startswith("Unit ") and task.course and part.unit and len(rows) < limit:
        # What the papers ask from the unit without naming one of its printed topics.
        known = {row[0].id for row in rows}
        rows += [
            row
            for row in await pyq_service.of_unit(db, user, task.course, part.unit, 3 * limit)
            if row[0].id not in known
        ]
    return rows[:limit]


async def plan(
    db: AsyncSession, user: CurrentUser, tasks: list[Task], today: date, only: date | None = None, first: str = ""
) -> Found:
    """The days until each date, without the topics that are finished. Asked again, it starts from what is left."""
    await remember(db, user, tasks)
    days, missed = arrange(tasks, today)
    sources, seen = _Sources(), set[UUID]()
    due = [
        f"- **{day_name(task.due)}**{task.at}: {task.subject}, {task.title} {sources.mark(task.source)}"
        for task in tasks
    ]
    lines: list[str] = []
    suggested: list[str] = []
    for day, doing in days.items():
        said: list[str] = []
        for task, part in doing:
            if part is None:
                said.append(await _last_day(db, user, task, sources, shown=only in (None, day)))
                continue
            if day == today:
                suggested.append(part.name)
            if only not in (None, day):
                continue
            line = f"  - **{task.subject}**: {_verb(task).lower()} {part.name}"
            if part.source and part.name.startswith("Unit "):
                line += f" ({', '.join(part.covers)}) {sources.mark(part.source)}"
            elif part.source:
                covers = f": {', '.join(part.covers)}" if part.covers else ""
                line += f" (syllabus unit {part.unit}{covers}) {sources.mark(part.source)}"
            for row in await _questions(db, user, task, part, 1, seen):
                line += f"\n    - Practise: {_said(row, sources, with_course=False)}"
            said.append(line)
        if only in (None, day):
            name = f"Today, {day_name(day)}" if day == today else day_name(day)
            # A single day needs no heading of its own.
            lines.append(
                "\n".join(item[2:].replace("\n  ", "\n") for item in said)
                if only
                else f"- **{name}**\n" + "\n".join(said)
            )
    if user.role == "student":
        await save_plan(db, user, days)
    head = [first, _progress(tasks)]
    if missed and not first:
        moved = listed([part.name for _, part in missed][:5])
        head.append(
            f"Planned for an earlier day and not marked as finished: {moved}. The plan now starts from there. "
            f'If you did finish something, tell me, for example "I finished {missed[0][1].name}".'
        )
    text = "\n\n".join(filter(None, head))
    if only:
        when = "today" if only == today else f"on {day_name(only)}"
        body = f"**What to study {when}**\n\n" + "\n".join(lines) if lines else f"Nothing is left to study {when}."
        text = "\n\n".join(filter(None, [text, body, "**What it is for**\n\n" + "\n".join(due)]))
    else:
        text = "\n\n".join(
            filter(None, [text, "**What is due**\n\n" + "\n".join(due), "**Your plan**\n\n" + "\n".join(lines)])
        )
    unsaid = [f"{task.subject}, {task.title}" for task in tasks if task.unsaid]
    if unsaid:
        text += (
            f"\n\nNo topics were posted for {'; '.join(unsaid)}, so the plan covers the whole syllabus. "
            "Ask your teacher which part counts."
        )
    if sources.formulas:
        text += f"\n\n{pyq_service.CHECK_FORMULAS}"
    if user.role == "student" and not first:
        text += "\n\nTell me when you finish a topic and I'll plan the rest again."
    choices = []
    if suggested and user.role == "student":
        choices = [f"I finished {suggested[0]}", "I finished everything for today"][: len(suggested)]
    if seen:
        choices.append("Show past questions on these topics")
    return Found(sources.items, direct=text, choices=choices, computed=True, questions=sources.questions)


async def _last_day(db: AsyncSession, user: CurrentUser, task: Task, sources: _Sources, shown: bool) -> str:
    if task.kind == "assignment":
        return f"  - **{task.subject}**: finish and check {task.title}"
    line = f"  - **{task.subject}**: revise everything for {task.title}"
    lab = "lab" in task.title.lower()
    if shown and task.course and (newest := await pyq_service.newest(db, user, task.course, lab)):
        paper, document = newest
        name = pyq_service.name_of(paper)
        source = sources.mark(evidence_from(document, 1, "Question paper", name))
        line += f", then solve this paper in one go: {name} {source}"
    return line


_ASKING = re.compile(
    r"\b(?:pyqs?|past|previous|years?|questions?|papers?|show|give|get|find|list|want|need|any|some|more|all|me|my|i|us"
    r"|the|a|an|for|from|on|of|in|about|with|to|and|or|these|those|this|that|them|it|its|topics?|units?|week|tests?"
    r"|evals?|evaluations?|exams?|quiz(?:zes)?|labs?|class|can|could|you|please|also|now|there|is|are|what|which|only"
    r"|today|tomorrow|next|coming|have|do|solve|practi[cs]e)\b"
)


def narrowed(text: str, tasks: Sequence[Task]) -> list[Task] | None:
    """The topics a message names out of the posted ones. None when it names something that was not posted."""
    text = re.sub(r"\bunits?\s*(\d)", r" unit\1 ", text.lower())
    text = re.sub(r"unit(\d)\s*,?\s*parts?\s*(\d)", r"unit\1part\2", text)
    courses = {task.course.lower() for task in tasks if task.course and _names(task, text, set(text.split()))}
    if len({task.course for task in tasks}) == 1:  # Already cut to the course that was named.
        courses = {(tasks[0].course or "").lower()}
    subject = " ".join(courses)
    rest = " ".join(word for word in _ASKING.sub(" ", text).split() if not _alike(word.strip("?.,!"), _words(subject)))
    pieces = [piece for piece in re.split(r"[,;?!]", rest) if _words(piece)]
    if not pieces:
        return list(tasks)
    best = [(part, _mentioned(rest, _words(rest), part)) for task in tasks for part in task.parts]
    top = max((score for _, score in best), default=0)
    if top < 0.5:
        return list(tasks) if subject else None
    keep = {id(part) for part, score in best if score >= 0.5}
    cut = [replace(task, parts=[part for part in task.parts if id(part) in keep]) for task in tasks]
    return [task for task in cut if task.parts]


async def past_questions(
    db: AsyncSession, user: CurrentUser, tasks: list[Task], each: int = 3, named: bool = False
) -> Found:
    """Questions of earlier papers on the topics that were posted. The test itself is named when it was asked for."""
    sources, seen = _Sources(), set[UUID]()
    blocks, without = [], []
    for task in tasks:
        if named:
            unsaid = " No topics are posted for it, so these are from the whole syllabus." if task.unsaid else ""
            when = f"{day_name(task.due)}{task.at}"
            blocks.append(f"**{task.subject}, {task.title}** is on {when}. {sources.mark(task.source)}{unsaid}")
        for part in task.parts[:8]:
            rows = await _questions(db, user, task, part, each, seen)
            if rows:
                first = len(sources.questions) + 1
                asked = "\n".join(f"{number}. {_said(row, sources)}" for number, row in enumerate(rows, first))
                blocks.append(f"**{task.subject}: {part.name}**\n\n{asked}")
            elif task.kind != "assignment":
                without.append(part.name)
    if not sources.questions:
        if named:
            nothing = f"No past question on {listed(without[:6])} is" if without else "No past questions on it are"
            blocks.append(f"{nothing} in the papers that have been added.")
            return Found(sources.items, direct="\n\n".join(blocks), computed=True)
        return Found(missing="No past questions on these topics are in the papers that have been added", final=True)
    text = "\n\n".join(blocks)
    if without:
        text += f"\n\nI found no past question on {listed(without[:6])}."
    if named:
        text += "\n\nNobody can say what will come. These are what earlier exams asked on the same topics."
    if sources.formulas:
        text += f"\n\n{pyq_service.CHECK_FORMULAS}"
    choices = ["Answer question 1"]
    return Found(sources.items, direct=text, choices=choices, computed=True, questions=sources.questions)


async def progress(db: AsyncSession, user: CurrentUser, tasks: list[Task]) -> Found:
    """What is finished and what is left, for each date."""
    await remember(db, user, tasks)
    sources, lines = _Sources(), []
    for task in tasks:
        done, left = [part.name for part in task.parts if part.done_on], [part.name for part in task.open]
        line = f"- **{task.subject}, {task.title}** ({day_name(task.due)}) {sources.mark(task.source)}"
        line += f"\n  - Finished: {', '.join(done) or 'nothing yet'}"
        line += f"\n  - Left: {', '.join(left) or 'nothing'}"
        lines.append(line)
    text = f"{_progress(tasks) or 'You have not marked a topic as finished yet.'}\n\n" + "\n".join(lines)
    return Found(sources.items, direct=text, choices=["Plan the rest again"], computed=True)


async def told(db: AsyncSession, user: CurrentUser, text: str, tasks: list[Task], today: date) -> str | None:
    """Writes down what the student finished. Returns what was understood, or None when no known topic was named."""
    await remember(db, user, tasks)
    understood = understand(text, tasks, today)
    if understood is None:
        return None
    done, left = understood
    changed = []
    for task in tasks:
        for part in task.parts:
            if any(part is other for other in done):
                part.done_on = part.done_on or today
                changed.append((task, part))
            elif any(part is other for other in left):
                part.done_on = None
                changed.append((task, part))
    await _save(db, user, changed)
    said = []
    if done:
        said.append(f"Noted as finished: {listed(list(dict.fromkeys(part.name for part in done)))}.")
    if left:
        said.append(f"Still to do: {listed(list(dict.fromkeys(part.name for part in left)))}.")
    return " ".join(said) or "No problem, I moved everything that is left to the days from today."
