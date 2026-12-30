"""The course rows of a curriculum's tables, read cell by cell.

A text line mixes whatever stands side by side on the page. The cells say which number belongs to which column, which of
two semesters printed next to each other a course is in, and which codes are a choice between courses.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

CODE = r"\d{2}[A-Z]{2,4}\d{3}[A-Z]?"
Row = dict[str, Any]  # code, name, category, l, t, p and c, as printed. Hours or credits that are not printed are None.

_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
_MARKS = r"\s?[*@#$^.\u2217]*"
# "25PHY102 IDC" and "22AVP103 (VAC)" have the category in the same cell.
_ONE_CODE = re.compile(
    rf"({CODE}){_MARKS}(?:\s*\((?:[A-Z]{{2,5}}\d?|Open Elective)\)|\s+(?:[A-Z]{{2,5}}\d?|CORE (?:COURSE|LAB)))?"
)
_CHOICE = re.compile(rf"{CODE}{_MARKS}(?:\s*/\s*\.?\s*{CODE}{_MARKS})+")
_HEADING_REST = re.compile(rf"^C ?o? ?d ?e? (?={CODE})")  # "C d 22MAT501", with a piece of the heading above.
_INNER_CODE = re.compile(rf"\b{CODE}\b")
_SEMESTER = re.compile(r"(?:^|.*\s)semester\s*[-:\u2013\u2014]?\s*(\d{1,2}|[IVX]+)\s*:?", re.I)
_TWO_SEMESTERS = re.compile(  # Two headings in one cell.
    r"\s*semester\s*[-:\u2013]?\s*(\d{1,2}|[IVX]+)\s+semester\s*[-:\u2013]?\s*(\d{1,2}|[IVX]+)\s*", re.I
)
_TOTAL = re.compile(r"^\s*(?:grand\s+|sub\s*-?\s*)?total\b", re.I)
_LISTS = re.compile(
    r"^\s*(?:(?:list\s+of|professional|programme|program|open|free|core)\s+)*electives?(?:\s+[A-D])?\s*:?\s*$", re.I
)
_CODE_HEADING = re.compile(r"\bcode\b", re.I)
_NAME_HEADING = re.compile(r"\b(?:title|name|course|subject)\b", re.I)
_CREDIT_HEADING = re.compile(r"(?:c|c\s*r|credits?)\s*\.?", re.I)
_HOURS_HEADING = re.compile(r"L\W*T\W*P|L|weekly(?:\s+hours?)?|(?:contact\s+)?hours?", re.I)
# Columns between the title and the credits whose numbers are neither hours nor credits.
_ASIDE = re.compile(r"(?:semesters?|professional\s+electives?|type|track.*|evaluation.*)", re.I)
# What stands before the title: the number of the row and the category, such as "HUM." or "CSE/ ENGG".
_LEADING = re.compile(r"\d{1,2}\.?|-|[A-Z]{1,5}\.?(?:\s*/\s*[A-Z]{1,5}\.?)*")
_LOAD = re.compile(
    r"(?:(?P<l>\d{1,2})[\s\-\u2013\u2014]+(?P<t>\d{1,2})[\s\-\u2013\u2014]+(?P<p>\d{1,2})[\s\-\u2013\u2014]+)?"
    r"(?:\[?(?P<c>\d{1,2})\]?|(?P<f>P\s*/\s*F))(?![\d/])"
)
_GAP = r"[\s\-\u2013\u2014]*"
_FEWEST_CREDITS = 8  # Of a semester. Less is a piece of a broken number.
_MOST_CREDITS = 24  # Of one course. A dissertation has the most.
_HOURS = re.compile(r"(\d{1,2})[\s\-\u2013\u2014]+(\d{1,2})[\s\-\u2013\u2014]+(\d{1,2})\s*")
# "User Interface Design 2 Operating Systems 3" are two rows whose cells ran together.
_NUMBER_INSIDE = re.compile(r"(?<=[A-Za-z)*]) (\d{1,2})(?= [A-Z]|$)")

_BUNDLE = re.compile(r"^.{0,45}\bbundle\s*\d{1,2}[A-Z]\s*:\s*", re.I)
_LIVE_IN_LABS = re.compile(
    r"\[?\s*live[\s\-\u2013\u2014]*in[\s\-\u2013\u2014]*labs?\s*\]?[\s\-\u2013\u2014]*(I{1,2}|[12])?\s*\]?", re.I
)
# A hyphen before a space is the end of a line inside a word or a compound, or a dash after a complete word.
_BROKEN = re.compile(r"(?P<left>[A-Za-z]*[a-z])- (?=(?P<small>[a-z])|[A-Z][a-z])")
_COMPLETE = re.compile(r"(?:ing|ion|ions|ses|ces|cy|gy|ics|ment|ments|labs|media|project|part|phase)$", re.I)
_COMPOUND = re.compile(
    r"(?:real|non|multi|self|high|low|long|short|semi|on|off|two|three|well|e|in|to|state|end)$", re.I
)
_PREFIXES = re.compile(
    r"^(?:\((?:AEC|VAC|SEC|MDC|DSC|DSE|GE)\s*\d*\)\s*"
    r"|(?:SC|FC|FE|PC|PE|E\s?\(POC\))\s+(?=[A-Z])"
    r"|core\s+module\s+|elective\s+bundle\s+\d+\s*[-\u2013\u2014]?\s*(?:(?:broadcast|print|IMC)\s+)?"
    r"|open\s+elective\s+\d\s+(?=[A-Z][a-z]+\s+[A-Z]))",
    re.I,
)
_SUFFIXES = re.compile(r"\s+(?:credits?\s*:.*|cr|P\s*/\s*F\b.*|\d{1,2}\s+track\b.*|L\s?-?\s?T\s?-?\s?P\b.*|0)$", re.I)


def number(value: str) -> int | None:
    value = value.strip().upper()
    return int(value) if value.isdigit() else _ROMAN.get(value)


def _mended(broken: re.Match[str]) -> str:
    left = broken["left"]
    if _COMPLETE.search(left):
        return f"{left} - "
    return left if broken["small"] and not _COMPOUND.fullmatch(left) else f"{left}-"


def clean_name(name: str) -> str:
    """The name of a course without footnote marks, list labels and what ran into it from other columns."""
    name = " ".join(re.sub(r"[*\u2217]+", " ", name).split())
    name = re.sub(r"(?<=\s)&(?=\w)", "& ", name)
    name = re.sub(r"(?:(?<=\w{3})|(?<=\w{3}) )[@#$^]+(?=\s|/|$)", "", name)
    if whole := re.fullmatch(r"[-\u2013\s]*free\s+electives?\s*\((.+)\)", name, re.I):
        name = whole[1]
    name = _BUNDLE.sub("", name)
    name = re.sub(r"^(?!\.NET)[\s*.,/\-\u2013\u2014]+", "", name)
    name = _PREFIXES.sub("", name)
    name = re.sub(r"^\d\s*\.\s*(?=[A-Z])", "", name)
    # "h i l b Research Internship" has the lower half of the name above it. "e Commerce" is a name.
    name = re.sub(r"^(?:(?!e )[a-z] |(?:[a-z] ){2,})(?=[A-Z])", "", name)
    name = _SUFFIXES.sub("", name)
    if labs := _LIVE_IN_LABS.fullmatch(name):
        name = f"Live-in-Labs {labs[1]}" if labs[1] else "Live-in-Labs"
    name = _BROKEN.sub(_mended, name)
    name = re.sub(r"(?<=[A-Za-z]{3})\.$", "", name)
    # The dash of an empty column, or its number, such as "Robotics and Control - 4" beside "Professional elective: 4".
    name = re.sub(r"[\s/]*(?:\s[-\u2013\u2014]\s*)?$", "", name)
    half = len(name) // 2
    if len(name) > 20 and name[:half].strip() == name[half:].strip():
        name = name[:half].strip()
    return name[:255]


@dataclass
class Choice:
    """One row for several codes, of which the student takes one, such as physics or chemistry first."""

    codes: list[str]
    names: list[str]
    row: Row


@dataclass
class _Heading:
    """What the headings so far say about the columns of the rows that follow."""

    aside: set[int] = field(default_factory=set)
    # Columns without a heading behind the credits, with the column of the credits.
    behind: dict[int, int] = field(default_factory=dict)
    known: bool = False
    credits_first: bool = False
    semester_column: int | None = None


@dataclass
class TableRows:
    courses: dict[str, Row] = field(default_factory=dict)
    sides: dict[str, int] = field(default_factory=dict)
    # The semester that a heading inside the table gives.
    semesters: dict[str, int] = field(default_factory=dict)
    choices: list[tuple[Choice, int | None]] = field(default_factory=list)
    # Codes that only say what another course is made of: their name and that course.
    parts: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Names of rows whose hours and credits don't read cleanly.
    names: dict[str, str] = field(default_factory=dict)
    # Lists such as "Languages", where each row says the semester in which it can be taken.
    options: dict[str, int] = field(default_factory=dict)
    # Rows without a code, with the semester if two are printed side by side, and the totals of those.
    uncoded: list[tuple[int | None, str, Row]] = field(default_factory=list)
    totals: dict[int, int] = field(default_factory=dict)
    # What the total rows of the other tables print for the credits, one after the other.
    printed: list[tuple[str, int]] = field(default_factory=list)
    # What holds for the rows over the page: the headings, and two semesters side by side without a total yet.
    heading: _Heading = field(default_factory=_Heading)
    open_sides: list[tuple[int, int | None]] = field(default_factory=list)


def _heading(cells: list[str]) -> _Heading | None:
    codes = [column for column, cell in enumerate(cells) if _CODE_HEADING.search(cell)]
    names = [column for column, cell in enumerate(cells) if _NAME_HEADING.search(cell)]
    if not codes and len(names) > 1 and any(_CREDIT_HEADING.fullmatch(cell) for cell in cells):
        codes = names[:1]  # "Course | Title | Credits"
    if not codes or not names:
        return None
    if any(_INNER_CODE.search(cell) for cell in cells):
        return None
    found = _Heading()
    credits: int | None = None
    with_hours = False
    for column, cell in enumerate(cells):
        if cell:
            credits = column if _CREDIT_HEADING.fullmatch(cell) else None
            if _HOURS_HEADING.fullmatch(cell):
                found.credits_first = found.credits_first or (found.known and not with_hours)
                with_hours = True
            found.known = found.known or credits is not None
        elif credits is not None:
            found.behind[column] = credits
        if _ASIDE.fullmatch(cell):
            found.aside.add(column)
        if cell.lower() == "semester" and column < codes[0]:
            found.semester_column = column
    if len([cell for cell in cells if cell]) == 1:
        found.known = bool(re.search(r"\bcr(?:edits?)?\s*\.?$", " ".join(cells).strip(), re.I))  # All in one wide cell.
    named = [column for column, cell in enumerate(cells) if column > codes[0] and _NAME_HEADING.search(cell)]
    titled = [column for column in named if re.search(r"\b(?:title|name)\b", cells[column], re.I)] or named
    if titled:
        found.aside |= {column for column in range(codes[0] + 1, titled[0]) if cells[column]}
    return found


def _second_heading(cells: list[str]) -> set[int]:
    """The columns of "L | T | P | Total" below a wide "Credits"."""
    filled = {column: cell for column, cell in enumerate(cells) if cell}
    if {"L", "T", "P"} <= set(filled.values()) and all(re.fullmatch(r"[LTPC]|Total|Cr\.?", c) for c in filled.values()):
        return set(filled)
    return set()


def _load(cells: Sequence[str], heading: _Heading) -> Row:
    """The hours and credits at the start of the cells behind the name."""
    nothing: Row = {"l": None, "t": None, "p": None, "c": None}
    text = " ".join(cells)
    numbers = re.match(r"(?:[\d\s\-\u2013\u2014\[\]]|P\s*/\s*F)*", text)
    said = (numbers[0] if numbers else "").strip(" -\u2013\u2014")
    if cells and re.fullmatch(r"[\d\s/]+", text) and "/" in text and cells[-1].isdigit():
        return {**nothing, "c": cells[-1]}  # "0 0 3/3 0 0" for a choice of two kinds of course.
    if heading.credits_first and (first := re.fullmatch(rf"(\d{{1,2}}|P\s*/\s*F)\s+{_HOURS.pattern}", said)):
        return dict(zip("cltp", first.groups(), strict=True))
    if (joined := re.fullmatch(rf"(\d){_GAP}(\d){_GAP}(\d){_GAP} (\d{{1,2}})", said)) and _adds_up(*joined.groups()):
        return dict(zip("ltpc", joined.groups(), strict=True))
    if ungraded := re.fullmatch(r"\d{1,2}\s+(P\s*/\s*F)", said):
        return {**nothing, "c": ungraded[1]}
    found = _LOAD.match(said)
    hours = _HOURS.fullmatch(said)
    if hours or not found:
        return {**nothing, **dict(zip("ltp", hours.groups(), strict=True))} if hours and heading.known else nothing
    if found["l"] is None and (not heading.known or (found["c"] and int(found["c"]) > _MOST_CREDITS)):
        return nothing  # Without headings a lone number can be anything.
    return {**nothing, "l": found["l"], "t": found["t"], "p": found["p"], "c": found["c"] or found["f"]}


def _adds_up(lecture: str, tutorial: str, practical: str, credits: str) -> bool:
    """Two practical hours make one credit."""
    taught = int(lecture) + int(tutorial)
    return int(credits) in {taught + int(practical) // 2, taught + (int(practical) + 1) // 2}


def _is_aside(column: int, cells: list[str], heading: _Heading) -> bool:
    if column in heading.aside:
        return True
    credits = heading.behind.get(column)
    # The credits themselves stand there if their own column is empty.
    return credits is not None and credits < len(cells) and bool(cells[credits])


def _once(cells: list[str]) -> list[str]:
    """Without the second copy that some layouts have of a cell. "0", "0" are two columns."""
    return [cell for at, cell in enumerate(cells) if not (at and cell == cells[at - 1] and len(cell) > 2)]


def _named(cells: list[str]) -> tuple[str, list[str]]:
    """The name in the first cells, and the cells behind it."""
    words: list[str] = []
    while cells and re.search(r"[A-Za-z]{2}", cells[0]) and not re.match(r"P\s*/\s*F\b", cells[0]):
        if cells[0] not in words:
            words.append(cells[0])
        cells = cells[1:]
    return " ".join(words), cells


def _total(cells: list[str]) -> int | None:
    """The last number of a total row. A narrow column breaks 22 into two cells."""
    numbers = [cell for cell in cells if cell.isdigit()]
    if len(numbers) == 2 and all(len(one) == 1 for one in numbers):
        return int("".join(numbers))
    return int(numbers[-1]) if numbers and int(numbers[-1]) >= _FEWEST_CREDITS else None


def _courses(cells: list[str], heading: _Heading) -> list[tuple[int, list[str], Row]]:
    """The column of the code, the codes and the row, for each course of a table row."""
    starts = [column for column, cell in enumerate(cells) if _ONE_CODE.fullmatch(cell) or _CHOICE.fullmatch(cell)]
    found = []
    for start, end in zip(starts, [*starts, len(cells)][1:], strict=True):
        filled = [column for column in range(start + 1, end) if cells[column]]
        after = _once([cells[column] for column in filled if not _is_aside(column, cells, heading)])
        if not any(re.search(r"[A-Za-z]{2}", cell) for cell in after):
            after = _once([cells[column] for column in filled])  # The columns are not where the headings are.
        if len(after) > 1 and re.fullmatch(r"[A-Z]{1,3}", after[0]) and re.match(r"[A-Z][a-z]", after[1]):
            after = after[1:]  # A category behind the code.
        name, after = _named(after)
        if not name:
            continue
        inside = list(_NUMBER_INSIDE.finditer(name))
        if len(inside) > 1:
            name, after = name[: inside[0].start()], [inside[0][1]]
        before = cells[start - 1] if start else ""
        category = before if re.fullmatch(r"[A-Z]{1,5}", before) else None
        codes = list(dict.fromkeys(_INNER_CODE.findall(cells[start])))
        row = {"code": codes[0], "name": name, "category": category, **_load(after, heading)}
        found.append((start, codes, row))
    return found


def split_names(name: str, count: int) -> list[str]:
    """ "Engineering Physics - A/ Engineering Chemistry - B" for two codes."""
    parts = [clean_name(part) for part in re.split(r"\s*/\s*", name) if part.strip()]
    return parts if len(parts) == count else []


def _whole(rows: list[list[str]]) -> list[list[str]]:
    """Rows such as "19PHY102/" with "19CHY101" in the row below as one."""
    joined: list[list[str]] = []
    for cells in rows:
        filled = [column for column, cell in enumerate(cells) if cell]
        above = joined[-1] if joined else []
        if len(filled) == 1 and _ONE_CODE.fullmatch(cells[filled[0]]) and filled[0] < len(above):
            if re.fullmatch(rf"{CODE}\s*/\s*\.?", above[filled[0]]):
                above[filled[0]] += " " + cells[filled[0]]
                continue
        joined.append(cells)
    return joined


def _ends_here(cells: list[str], lists: bool) -> bool:
    """Whether a total or the heading of a list of electives stands in these cells, and no course."""
    if any(_INNER_CODE.search(cell) for cell in cells):
        return False
    return any(_TOTAL.match(cell) or (lists and _LISTS.match(cell)) for cell in cells)


def _printed(cells: list[str]) -> tuple[str, int]:
    """The credits of a total row such as "24" or "20+[3]", and how many numbers the row has."""
    numbers = [cell for cell in cells if re.search(r"\d", cell)]
    credits = r"\[?(\d{1,2})\]?(?:\s*\[?\s*\+\s*\[?\s*(\d{1,2})\s*\]?)?"
    found = re.fullmatch(credits, numbers[-1]) if numbers else None
    return "+".join(part for part in found.groups() if part) if found else "", len(numbers)


def _boundary(sides: list[tuple[int, int | None]], below: list[list[str]]) -> int:
    """Where the right one of two semesters starts: at its codes, else at its heading or between centred headings."""
    if len(sides) < 2:
        return 0
    seconds = []
    for cells in below:
        if any(_SEMESTER.fullmatch(cell) for cell in cells):
            break
        starts = [column for column, cell in enumerate(cells) if _ONE_CODE.fullmatch(cell) or _CHOICE.fullmatch(cell)]
        seconds += starts[1:2]
    left, right = sides[0][0], sides[1][0]
    return min(seconds) if seconds else right if left < 2 else (left + right + 1) // 2


def read_rows(rows: Sequence[Sequence[str | None]], before: TableRows | None = None) -> TableRows:
    """The courses of all tables of a page, whose rows come one after the other.

    `before` is the page before if it ended with a list of courses, whose headings are still valid.
    """
    found = TableRows()
    heading = replace(before.heading, known=True) if before else _Heading()
    sides = (
        list(before.open_sides) if before else []
    )  # The columns where semesters start, with their numbers until the total.
    down: int | None = None  # The semester of a table whose first column counts them.
    counted: list[tuple[str, int | None]] = []  # The rows of such a table, with the number that each one has itself.
    listed = False
    above: tuple[str, int] | None = None
    unfinished: Choice | None = None  # A row whose name goes on below, such as "Chemistry /".
    table = _whole([[_HEADING_REST.sub("", " ".join((cell or "").split())) for cell in raw] for raw in rows])
    boundary = _boundary(sides, table)  # The column where the second of two semesters starts.
    for at_row, cells in enumerate(table):
        if not any(cells):
            continue
        has_code = any(_INNER_CODE.search(cell) for cell in cells)
        named = [
            (column, value)
            for column, cell in enumerate(cells)
            if len(cell) < 45
            and not _TOTAL.match(cell)
            and (match := _SEMESTER.fullmatch(cell))
            and (value := number(match[1]))
        ]
        if both := next((pair for cell in cells if (pair := _TWO_SEMESTERS.fullmatch(cell))), None):
            named = [(at, value) for at in (0, 1) if (value := number(both[at + 1]))]
        if named and not has_code:
            sides, listed, above = named[:2], False, None
            boundary = _boundary(sides, table[at_row + 1 :])
            continue
        if (fresh := _heading(cells)) is not None:
            if listed:
                sides = []
            _put_apart(found, counted)
            heading, down, listed, above, counted = fresh, None, False, None, []
            continue
        if below := _second_heading(cells):
            heading.behind = {}
            heading.known = True
            continue
        texts = [cell for cell in cells if cell]
        if unfinished and not has_code and len(texts) == 1 and re.match(r"[A-Z][a-z]", texts[0]):
            unfinished.row["name"] += " " + texts[0]
            unfinished.names = split_names(unfinished.row["name"], len(unfinished.codes))
        unfinished = None
        middle = boundary if len(sides) == 2 else len(cells)
        halves = [cells[:middle], cells[middle:]]
        # "Elective" is also a category, in the first cell of a row with hours.
        lists = any(_LISTS.match(cell) for cell in cells) and not any(cell.isdigit() for cell in cells)
        ends = [column for column, cell in enumerate(cells) if _TOTAL.match(cell)]
        parts = [cells] if len(sides) < 2 else halves
        if len(sides) == 2 and len(ends) == 2 and not has_code:
            parts = [cells[: ends[1]], cells[ends[1] :]]
        if ended := [at for at, part in enumerate(parts) if _ends_here(part, lists)]:
            for at in ended:
                if at < len(sides):
                    column, semester = sides[at]
                    if len(sides) == 2 and semester and (total := _total(parts[at])):
                        found.totals.setdefault(semester, total)
                    sides[at] = (column, None)
            if len(sides) < 2 and ends:
                found.printed.append(_printed(cells))
            down = None
            if len(ended) == len(parts):
                continue
            # The other semester may still have a row beside the total.
            left, right = [""] * middle, [""] * (len(cells) - middle)
            cells = [*left, *cells[middle:]] if ended == [0] else [*cells[:middle], *right]
            halves = [cells[:middle], cells[middle:]]
        own = None
        if heading.semester_column is not None and heading.semester_column < len(cells):
            own = number(cells[heading.semester_column])
            down = own or down
        courses = _courses(cells, heading)
        for start, codes, row in courses:
            semester = down
            if len(sides) == 2:
                semester = sides[start >= middle][1]
            elif sides:
                semester = sides[0][1]
            listed = True
            if len(codes) > 1:
                choice = Choice(codes, split_names(row["name"], len(codes)), row)
                found.choices.append((choice, semester))
                unfinished = choice if row["name"].endswith("/") else None
                continue
            inner = list(_INNER_CODE.finditer(row["name"]))
            if inner:
                # "Foundations of Data Science* 23MAT223*** -Probability and Statistics 23CCE205*** - Data Processing"
                ends = [*(match.start() for match in inner[1:]), len(row["name"])]
                for match, end in zip(inner, ends, strict=True):
                    found.parts[match[0]] = (clean_name(row["name"][match.end() : end]), codes[0])
                row = {**row, "name": row["name"][: inner[0].start()]}
            if not clean_name(row["name"]):
                continue
            row["name"] = clean_name(row["name"])
            if row["c"] is None and above and start > above[1] and not any(cells[:start]):
                found.parts[codes[0]] = (row["name"], above[0])
                continue
            if semester:
                found.semesters.setdefault(codes[0], semester)
            if row["c"] is None:
                found.names.setdefault(codes[0], row["name"])
                continue
            above = (codes[0], start)
            found.courses.setdefault(codes[0], row)
            if down:
                counted.append((codes[0], own))
            if len(courses) == 2:
                found.sides[codes[0]] = int(start == courses[1][0])
        for at, half in enumerate(halves):
            if at and len(sides) < 2:
                break
            texts = [
                cell for column, cell in enumerate(half, at * middle) if cell and not _is_aside(column, cells, heading)
            ]
            if not texts or any(_INNER_CODE.search(cell) for cell in half):
                continue
            while len(texts) > 1 and _LEADING.fullmatch(texts[0]):
                texts = texts[1:]
            name, rest = _named(_once(texts))
            if name and (load := _load(rest, heading))["c"]:
                found.uncoded.append((sides[at][1] if len(sides) == 2 else None, clean_name(name), load))
    _put_apart(found, counted)
    found.heading = heading
    if len(sides) == 2 and all(semester for _, semester in sides):
        found.open_sides = sides
    return found


def _put_apart(found: TableRows, counted: list[tuple[str, int | None]]) -> None:
    """A table that repeats the semester in each row lists what can be taken then. It is not the semester's own list."""
    if len(counted) > 1 and all(own for _, own in counted):
        for code, own in counted:
            if own and found.semesters.pop(code, None):
                found.options.setdefault(code, own)
