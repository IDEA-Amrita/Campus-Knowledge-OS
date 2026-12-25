"""Deterministic course-row extraction from page text and tables.

A row is kept only when its code, name, L-T-P and credits all read cleanly.
Anything else is counted as skipped so an administrator can see the gap;
values are never guessed.
"""
from collections import Counter
from dataclasses import dataclass, field
import re

CODE = r"\d{2}[A-Z]{2,4}\d{3}[A-Z]?"
_CODE = re.compile(rf"\b{CODE}\b")
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
          "FIRST": 1, "SECOND": 2, "THIRD": 3, "FOURTH": 4, "FIFTH": 5, "SIXTH": 6, "SEVENTH": 7, "EIGHTH": 8}
_SEMESTER = re.compile(r"^\s*(?:table\s*\d+\s*[:.]\s*)?(?:semester\s*[-:\u2013\u2014]?\s*(\d{1,2}|[IVX]+)|(first|second|third|fourth|fifth|sixth|seventh|eighth|[IVX]+)\s+semester)\s*:?\s*$", re.I)
_YEAR_AND_SEMESTER = re.compile(r"^\s*year\s+([IVX]+|\d)\s*,?\s*(\d)(?:st|nd|rd|th)\s+semester\s*:?\s*$", re.I)
_ANY_SEMESTER = re.compile(r"^\s*(?:year|semester)\s*[-:\u2013]?\s*(?:\d|[IVX]+)\b.{0,50}$", re.I)
# Two semesters printed side by side.
_TWO_SEMESTERS = re.compile(r"^\s*semester\s*[-:\u2013]?\s*(\d|[IVX]+)\s+semester\s*[-:\u2013]?\s*(\d|[IVX]+)\s*$", re.I)
# The last row of a semester's table. Lists that follow it belong to no semester.
_TOTAL = re.compile(r"^\s*(?:(?:total\s+)?credits?\b[^\d(]{0,40}|total\b[\s:]*)(?:\d+\s+)*\[?(\d{1,3})\]?(?:\s*\[[^\]]*\])?\s*$", re.I)
_LARGEST_SEMESTER = 40  # Credits. A larger plain "Total" adds up marks.
_BARE_ELECTIVES = re.compile(r"^\s*(?:(?:list\s+of|program(?:me)?[- ]specific|stream[- ]specific|semester\s*[-\u2013]?\s*\d)\s+)?electives?(?:\s+(?:courses?|subjects?|streams?|\d|[IVX]+))?\s*:?\s*$", re.I)
_HEADINGS = re.compile(r"\bcode\b.*\b(?:title|name|course)\b", re.I)
_CREDITS_ONLY = re.compile(r"\bcr(?:edits?)?\.?\s*$", re.I)
_HOURS_HEADING = re.compile(r"\bL\W*T\W*P\b")
_DISSERTATION = re.compile(r"\b(?:dissertation|project|thesis|internship)\b", re.I)
_DASH = r"\s*[-\u2013\u2014]\s*"
_DASHED_LOAD = re.compile(rf"(?<!\d)(\d{{1,2}}){_DASH}(\d{{1,2}}){_DASH}(\d{{1,2}})(?:{_DASH}|\s+)(\d{{1,2}})\s*$")
# Another course's code or hours inside a name: two table columns ran together.
_FOREIGN = re.compile(rf"\b{CODE}\b|\b\d\s+\d\s+\d\b")
_CREDITS_FIRST = re.compile(rf"\s(\d{{1,2}})\s+(\d){_DASH}(\d){_DASH}(\d)\s*$")
_JOINED_LOAD = re.compile(r"\s(\d)(\d)(\d)\s+(\d{1,2})\s*$")
_ELECTIVES = re.compile(r"\b(professional|programme|program|open|free|non[- ]?professional)\s+electives?\b", re.I)
_LINE = re.compile(
    rf"^\s*(?:\d{{1,2}}\.?\s+)?(?:[A-Z]{{2,5}}\s+)?(?:(?P<category>[A-Z]{{1,5}})\s+)?(?P<code>{CODE})\s+(?:(?P<after>FC|SC|HU|P|E)\s+(?=[A-Z]))?(?P<name>\S.*?)\s+"
    r"(?:L\s*-?\s*T\s*-?\s*P\s*-?\s*C\s*:?\s*)?(?:(?P<l>\d{1,2})[\s-]+(?P<t>\d{1,2})[\s-]+(?P<p>\d{1,2})[\s-]+)?(?P<c>\d{1,2}|P\s*/\s*F)"
    r"(?:\s+\d{2}\s*:\s*\d{2})?\s*$")  # The last column is an evaluation pattern such as 70:30.
# A basket such as "Electives in Data Science" inside the professional electives.
_BASKET = re.compile(r"^\s*(electives\s+in\s+[A-Z].{2,60}|electives\s+general|general\s+electives)\s*$", re.I)
# Lists that are neither a semester nor an elective section, and the start of the syllabus part.
_OTHER_LIST = re.compile(r"^\s*(?:list\s+of\s+courses\b.*|syllabus\s+20\d{2}.*|(?P<bare>syllabus))\s*$", re.I)
OTHER_BRANCHES = "Electives for Other Branches"
_UNIT = re.compile(r"^\s*unit\s*[-:]?\s*(?:\d{1,2}|[IVX]+)\b", re.I)
# "Professional Elective II* 3 0 0 3" is one slot inside a semester, not a section heading.
_ELECTIVE_SLOT = re.compile(r"\belectives?\s*[-\u2013]?\s*(?:[IVX]+|\d)\b|\d\s*$", re.I)


@dataclass
class ParsedCurriculum:
    courses: dict[str, dict] = field(default_factory=dict)
    skipped_rows: int = 0
    # Per semester: the total as printed, and the rows that have no course code, such as elective slots.
    semesters: dict[int, dict] = field(default_factory=dict)


def _number(value: str) -> int | None:
    value = value.strip().upper()
    return int(value) if value.isdigit() else _ROMAN.get(value)


_PRINTED_TOTAL = re.compile(r"^\s*(?:total\b|credits?\s+total\b).*?(?<![\d.])(\d{1,2}(?:\s*\+\s*\[\d{1,2}\])?)\s*$", re.I)
_UNCODED = re.compile(
    r"^\s*(?:\d{1,2}\.\s+)?(?:(?:[A-Z]{2,5}(?:/[A-Z]{2,5})?|E)\.?\s+)?(?P<name>[A-Z].*?[A-Za-z*IVX\d)])\s+"
    r"(?:(?P<l>\d)[\s-]+(?P<t>\d)[\s-]+(?P<p>\d{1,2})[\s-]+)?(?P<c>\d{1,2})(?:\s+\d{2}\s*:\s*\d{2})?\s*$")
_SLOT_NAME = re.compile(r"\b(?:electives?|amrita\s+values?|soft\s*core|language|micro\s+credential|SC-\d)\b", re.I)


def _uncoded_row(line: str) -> dict | None:
    """A row for a choice the student makes, such as "Professional Elective I 3 0 0 3"."""
    found = _UNCODED.match(_tidy(line))
    if not found or _CODE.search(line) or not _SLOT_NAME.search(found["name"]) or int(found["c"]) > 6:
        return None
    hours = "-".join((found["l"], found["t"], found["p"])) if found["l"] else None
    return {"name": " ".join(found["name"].split()).strip(" *")[:120], "hours": hours, "credits": int(found["c"])}


def _course_type(line_category: str | None, elective_section: str | None) -> str | None:
    if elective_section == OTHER_BRANCHES:
        return None
    if elective_section:
        return "PE" if elective_section.lower().startswith("pro") else "NPE"
    return {"PE": "PE", "OE": "NPE", "FE": "NPE", "AC": "audit", "MC": "mandatory"}.get(line_category or "")


def _adds_up(lecture: int, tutorial: int, practical: int, credits: int) -> bool:
    """Two practical hours make one credit."""
    return credits in {lecture + tutorial + practical // 2, lecture + tutorial + (practical + 1) // 2}


def _side_by_side(line: str) -> list[str]:
    """Split a line that holds a course of each of two neighbouring tables."""
    codes = list(re.finditer(rf"(?:\b[A-Z]{{2,5}}\s+)?\b{CODE}\s+(?=[A-Z])", line))
    if len(codes) == 2 and re.search(r"(?:\d|F)\s*$", line[:codes[1].start()]) and _course_row(line[:codes[1].start()]):
        return [line[:codes[1].start()], line[codes[1].start():]]
    return [line]


def _tidy(line: str) -> str:
    """Write every style of L-T-P and credits (3 \u2013 0 \u2013 2 4, 3-0-2-4, 302 4) as separate numbers."""
    line = re.sub(rf"^(.{{0,12}}?\b{CODE})\s?[*@#$]+", r"\1", line)
    # "19CSE495/ Project - Phase 1 / Seminar", whose second code is on the next line.
    line = re.sub(rf"({CODE})\s?/\s*(?=Project\b)", r"\1 ", line)
    if (first := _CREDITS_FIRST.search(line)) and _adds_up(*map(int, (first[2], first[3], first[4], first[1]))):
        return _CREDITS_FIRST.sub(r" \2 \3 \4 \1", line)
    line = _DASHED_LOAD.sub(r" \1 \2 \3 \4", line)
    if joined := _JOINED_LOAD.search(line):
        # Without this check a number that ends the course name could pass as hours.
        if _adds_up(*map(int, joined.groups())):
            line = _JOINED_LOAD.sub(r" \1 \2 \3 \4", line)
    return line


def _course_row(line: str, credits_only: bool = False) -> re.Match | None:
    """A row needs L-T-P and credits. Pass/fail courses, dissertations and tables without L-T-P columns may leave L-T-P out."""
    match = _LINE.match(_tidy(line))
    if match and (_FOREIGN.search(match["name"]) or not re.search(r"[A-Za-z]{2}", match["name"])):
        return None
    if match and match["l"] is None and match["c"].isdigit() and not (
            int(match["c"]) <= 20 and (credits_only or _DISSERTATION.search(match["name"]))):
        return None
    return match


def _load(match: re.Match) -> dict:
    hours = {key: int(match[group]) if match[group] is not None else None
             for key, group in (("lecture_hours", "l"), ("tutorial_hours", "t"), ("practical_hours", "p"))}
    return {**hours, "credits": int(match["c"]) if match["c"].isdigit() else None}


def _complete(course: dict, match: re.Match, name: str) -> None:
    """Replace a name cut by a line wrap when a later row for the same load holds all of it."""
    name = " ".join(name.split()).rstrip(" *")[:255]
    load = _load(match)
    if course["lecture_hours"] is None and load["lecture_hours"] is not None and load["credits"] == course["credits"]:
        course.update(load)
    if len(name) > len(course["course_name"]) and course["course_name"].lower() in name.lower() and all(course[key] == value for key, value in load.items()):
        course["course_name"] = name


def _compare(course: dict, match: re.Match, page: int) -> None:
    """Notes hours and credits printed differently in a second place, which no reader should have to discover."""
    load, one, other = _load(match), course["course_name"].lower(), match["name"].lower()
    if None in load.values() or None in (course["lecture_hours"], course["credits"]) or load["credits"] > 20:
        return
    alike = set(re.findall(r"[a-z]{4,}", one)) & set(re.findall(r"[a-z]{4,}", other)) or one == other
    if alike and any(course[key] != value for key, value in load.items()) and not course["other_load"]:
        course["other_load"] = "-".join(str(value) for value in load.values())
        course["other_load_page"] = page


def _record(match: re.Match, name: str, page: int, semester: int | None, elective: str | None,
            basket: str | None = None) -> dict:
    return {"course_code": match["code"], "course_name": " ".join(name.split()).rstrip(" *")[:255],
            **_load(match),
            "semester": None if elective else semester, "course_type": _course_type(match["category"], elective),
            "elective_group_id": basket or elective, "source_page": page,
            "other_load": None, "other_load_page": None}


def _running_lines(pages: list[str]) -> set[str]:
    """Headers and footers: the same edge line on most pages, ignoring page numbers."""
    if len(pages) < 3:
        return set()
    seen: Counter[str] = Counter()
    for page in pages:
        lines = [line for line in page.splitlines() if line.strip()]
        seen.update({_shape(line) for line in lines[:2] + lines[-2:]
                     if not _CODE.search(line) and not _SEMESTER.match(line) and not _UNIT.match(line)})
    return {shape for shape, count in seen.items() if count * 3 >= len(pages) * 2}


def _shape(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split())).lower()


def _table_rows(rows: list[list[str | None]], credits_only: bool = False) -> tuple[dict[str, re.Match], dict[str, int]]:
    """Map a course code to its table row, with cells that wrap joined back together, and to its side in a double table."""
    found: dict[str, re.Match] = {}
    sides: dict[str, int] = {}
    for row in rows:
        parts = _side_by_side(" ".join(" ".join((cell or "").split()) for cell in row).strip())
        for side, part in enumerate(parts):
            if match := _course_row(part, credits_only):
                found[match["code"]] = match
                if len(parts) == 2:
                    sides[match["code"]] = side
    return found, sides


def parse_curriculum(pages: list[str], tables: list[list[list[str | None]]] | None = None) -> ParsedCurriculum:
    """Parse visual text rows, in reading order, plus optional table rows per page.

    Reading order decides the semester. Table rows complete names that wrap in
    a cell; a course found only in a table has no known semester.
    """
    result = ParsedCurriculum()
    semester: int | None = None
    elective: str | None = None
    basket: str | None = None
    current: dict | None = None
    credits_only = False
    pair: tuple[int | None, int | None] | None = None
    # Where a code first stands in a semester's list, for layouts whose names and hours are on other lines.
    placed: dict[str, int] = {}
    running = _running_lines(pages)
    for page_number, page in enumerate(pages, 1):
        headings = [line for line in page.splitlines() if _HEADINGS.search(line)]
        page_credits_only = bool(headings) and all(_CREDITS_ONLY.search(line) and not _HOURS_HEADING.search(line) for line in headings)
        table, sides = _table_rows(tables[page_number - 1], page_credits_only) if tables else ({}, {})
        pairs = [found for line in page.splitlines() if (found := _TWO_SEMESTERS.match(line))]
        if len(pairs) == 1:
            for code, side in sides.items():
                if number := _number(pairs[0][side + 1]):
                    placed.setdefault(code, number)
        page_codes: set[str] = set()
        for line, side in ((part, side) for whole in page.splitlines() for parts in [_side_by_side(whole)]
                           for part, side in zip(parts, (0, 1) if len(parts) == 2 else (None,))):
            if _shape(line) in running:
                continue
            if side is not None and pair and pair[side] and (code := _CODE.search(line)):
                placed.setdefault(code[0], pair[side])
            if found := _TWO_SEMESTERS.match(line):
                pair = _number(found[1]), _number(found[2])
                semester = elective = basket = current = None
                continue
            if found := _YEAR_AND_SEMESTER.match(line):
                # Semesters are counted within the year (1st, 2nd) or through the programme (3rd to 8th).
                number = int(found[2])
                semester = number if number > 2 else ((_number(found[1]) or 1) - 1) * 2 + number
                elective = basket = current = None
                continue
            heading = _SEMESTER.match(line)
            if heading:
                pair = None
                semester, elective, basket, current = _number(heading[1] or heading[2]), None, None, None
                continue
            if semester and _ANY_SEMESTER.match(line) and not _CODE.search(line):
                semester = elective = basket = current = None
                continue
            if _HEADINGS.search(line) and not _CODE.search(line):
                credits_only = bool(_CREDITS_ONLY.search(line)) and not _HOURS_HEADING.search(line)
            if semester and not elective:
                about = result.semesters.setdefault(semester, {"page": page_number, "total": None, "others": []})
                if about["total"] is None and (printed := _PRINTED_TOTAL.match(line)):
                    about["total"] = "".join(printed[1].split())
                elif about["total"] is None and (row := _uncoded_row(line)):
                    about["others"].append({**row, "page": page_number})
            if semester and (total := _TOTAL.match(line)) and ("credit" in line.lower() or int(total[1]) <= _LARGEST_SEMESTER):
                semester = current = None
                continue
            if _BARE_ELECTIVES.match(line):
                semester, elective, basket, current = None, "Professional Electives", None, None
                continue
            if (found := _ELECTIVES.search(line)) and len(line.strip()) <= 60 and not _CODE.search(line) \
                    and not _ELECTIVE_SLOT.search(line):
                elective = "Professional Electives" if found[1].lower().startswith("pro") else "Open Electives"
                if re.search(r"\bother\s+branches\b", line, re.I):
                    elective = OTHER_BRANCHES
                basket = current = None
                continue
            if elective == "Professional Electives" and (found := _BASKET.match(line)):
                basket, current = " ".join(found[1].split()), None
                continue
            # A bare "Syllabus" inside a course only introduces its units.
            if (found := _OTHER_LIST.match(line)) and not (found["bare"] and current):
                semester = elective = basket = current = None
                continue
            if row_start := re.match(rf"^\s*(?:\d{{1,2}}\.?\s+)?(?:[A-Z]{{1,5}}\s+){{0,2}}({CODE})\b", line):
                page_codes.add(row_start[1])
                if semester and not elective:
                    placed.setdefault(row_start[1], semester)
            if match := _course_row(line, credits_only):
                code = match["code"]
                name = table[code]["name"] if code in table else match["name"]
                current = result.courses.setdefault(code, _record(match, name, page_number, placed.get(code, semester), elective, basket))
                _complete(current, match, name)
                _compare(current, match, page_number)
                continue
            code_start = re.match(rf"^\s*({CODE})\s*$", line)
            if code_start and code_start[1] in result.courses:
                current = result.courses[code_start[1]]
                continue
        for code, match in table.items():
            page_codes.add(code)
            _complete(result.courses.setdefault(code, _record(match, match["name"], page_number, placed.get(code), elective, basket)),
                      match, match["name"])
        result.skipped_rows += len(page_codes - set(result.courses))
    return result
