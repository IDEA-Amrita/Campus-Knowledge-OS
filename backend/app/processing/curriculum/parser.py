"""Deterministic course-row extraction from page text and tables.

A row is kept only when its code, name, L-T-P and credits all read cleanly.
Anything else is counted as skipped so an administrator can see the gap;
values are never guessed.
"""
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re

from app.processing.curriculum.tables import CODE, Choice, Row, TableRows, clean_name, number, read_rows, split_names

_CODE = re.compile(rf"\b{CODE}\b")
_WORDS = {"FIRST": 1, "SECOND": 2, "THIRD": 3, "FOURTH": 4, "FIFTH": 5, "SIXTH": 6, "SEVENTH": 7, "EIGHTH": 8}
_SEMESTER = re.compile(r"^\s*(?:table\s*\d+\s*[:.]\s*)?(?:semester\s*[-:\u2013\u2014]?\s*(\d{1,2}|[IVX]+)|(first|second|third|fourth|fifth|sixth|seventh|eighth|[IVX]+)\s+semester)\s*(?:\(.*|:)?\s*$", re.I)
_YEAR_AND_SEMESTER = re.compile(r"^\s*year\s+([IVX]+|\d)\s*,?\s*(\d)(?:st|nd|rd|th)\s+semester\s*:?\s*$", re.I)
_ANY_SEMESTER = re.compile(r"^\s*(?:year|semester)\s*[-:\u2013]?\s*(?:\d|[IVX]+)\b.{0,50}$", re.I)
# Two semesters printed side by side.
_TWO_SEMESTERS = re.compile(r"^\s*semester\s*[-:\u2013]?\s*(\d{1,2}|[IVX]+)\s+semester\s*[-:\u2013]?\s*(\d{1,2}|[IVX]+)\s*$", re.I)
# The last row of a semester's table. Lists that follow it belong to no semester.
_TOTAL = re.compile(r"^\s*(?:(?:total\s+)?credits?\b[^\d(]{0,40}|total\b[\s:]*)(?:\d+\s+)*\[?(\d{1,3})\]?(?:\s*\[[^\]]*\])?\s*$", re.I)
_LARGEST_SEMESTER = 40  # Credits. A larger plain "Total" adds up marks.
_BARE_ELECTIVES = re.compile(r"^\s*(?:(?:list\s+of|program(?:me)?[- ]specific|stream[- ]specific|core|semester\s*[-\u2013]?\s*\d)\s+)?electives?(?:\s+(?:courses?|subjects?|streams?|\d|[A-D]|[IVX]+))?(?:\s*\(any\b[^)]*\))?(?:\s+electives?)?\s*:?\s*$", re.I)
# "ALGEBRA STREAM ANALYSIS STREAM" are the headings of two lists of electives.
_STREAMS = re.compile(r"^\s*(?:[A-Z][A-Z&,. ]+? STREAM\b\s*)+$")
_LANGUAGES = re.compile(r"^\s*(?:LANGUAGES?(?:\s*[-\u2013]\s*PAPER\s+\w+)?|Languages|(?:MODERN\s+)?INDIAN\s+LANGUAGES?(?:\s*\(\w+\))?)\s*:?\s*$")
# "#Open Elective 1 offered BY sister Departments (IV Semester)" explains a slot by a list of its own.
_OFFERED = re.compile(r"^\W*open\s+electives?\b.{0,8}(?:\(choice\b.*)?\boffered\b", re.I)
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
    r"(?:L\s*-?\s*T\s*-?\s*P\s*-?\s*C\s*:?\s*)?(?:(?P<l>\d{1,2})[\s-]+(?P<t>\d{1,2})[\s-]+(?P<p>\d{1,2})[\s-]+)?\[?(?P<c>\d{1,2}|P\s*/\s*F)\]?"
    r"(?:\s+\d{2}\s*:\s*\d{2})?\s*$")  # The last column is an evaluation pattern such as 70:30.
# A basket such as "Electives in Data Science" inside the professional electives.
_BASKET = re.compile(r"^\s*(electives\s+in\s+[A-Z].{2,60}|electives\s+general|general\s+electives)\s*$", re.I)
# Lists that are neither a semester nor an elective section, and the start of the syllabus part.
_OTHER_LIST = re.compile(r"^\s*(?:list\s+of\s+courses\b.*|speciali[sz]ation\s+core|syllabus\s+20\d{2}.*|(?P<bare>syllabus))\s*$", re.I)
OTHER_BRANCHES = "Electives for Other Branches"
LANGUAGES = "Languages"
# Their lists follow the professional electives, often without a heading that says so.
_INDIAN_LANGUAGE = re.compile(r"\d{2}(?:HIN|KAN|MAL|SAN|TAM)\d{3}[A-Z]?")
_AMRITA_VALUES = re.compile(r"\d{2}(?:ADM|AVP|CUL)\d{3}[A-Z]?")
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
    return _WORDS.get(value.strip().upper()) or number(value)


_PRINTED_TOTAL = re.compile(
    r"^\s*(?:total\b|credits?\s+total\b).*?(?<![\d.+])\[?(\d{1,2}(?:[+/]\d{1,2})?)\]?(?:\s*\[\d+\s*(?:hrs|hours)\.?\])?\s*$", re.I)
_OPTIONAL_CREDITS = re.compile(r"(?<=\d)\s*\[?\s*\+\s*\[?\s*(\d{1,2})\s*\]?\s*$")
_UNCODED = re.compile(
    r"^\s*(?:\d{1,2}\.?\s+)?(?:(?:[A-Z]{2,5}(?:/[A-Z]{2,5})?|E)\.?\s+)?[-*#\s]*(?P<name>[A-Z].*?[A-Za-z*#IVX\d)])\s+"
    r"(?:(?P<l>\d)[\s-]+(?P<t>\d)[\s-]+(?P<p>\d{1,2})[\s-]+)?(?P<c>\d{1,2})(?:\s+\d{2}\s*:\s*\d{2})?\s*$")
_SLOT_NAME = re.compile(r"\b(?:electives?|amrita\s+values?|soft\s*core|language|micro[\s-]+credential"
                        r"|negotiated\s+studies|SC-\d)\b", re.I)
_OWN_WORK = re.compile(r"\b(?:dissertation|thesis|project|internship)\b", re.I)
_SLOT_CREDITS_FIRST = re.compile(  # "Micro-credential Courses - set 4 4 3-0-2"
    r"^\s*(?:\d{1,2}\.?\s+)?(?P<name>[A-Z].*?[A-Za-z\d)])\s+(?P<c>\d{1,2})\s+(?P<l>\d)-(?P<t>\d)-(?P<p>\d{1,2})\s*$")


_NO_CODE_YET = re.compile(r"\b\d{2}[A-Z]{2,4}X{2,3}\b\s*")


def _uncoded_row(line: str, cells: TableRows) -> dict | None:
    """A row for a choice the student makes, such as "Professional Elective I 3 0 0 3"."""
    if _CODE.search(line):
        return None
    if row := _cell_of(line, cells):
        return row
    without = _NO_CODE_YET.sub("", line)
    found = _SLOT_CREDITS_FIRST.match(without) or _UNCODED.match(_tidy(without))
    if not found or int(found["c"]) > 6 or (without == line and not _SLOT_NAME.search(found["name"])):
        return None
    hours = "-".join((found["l"], found["t"], found["p"])) if found["l"] else None
    name = re.sub(r"^(\w+) (?=\1\b)", "", " ".join(found["name"].split()).strip(" *#"))
    return {"name": name[:120], "hours": hours, "credits": int(found["c"])}


def _cell_of(line: str, cells: TableRows) -> dict | None:
    """The table row of a line without a code. Its cells keep the name apart from the other columns."""
    said = _words(line)
    for row in cells.uncoded:
        _, name, load = row
        if not load["c"].isdigit() or not _is_slot(name, int(load["c"])):
            continue
        named = _words(name)
        whole = [*named, *(load[key] for key in "ltpc" if load[key])]
        # In a row of two lines the numbers may be on the other one.
        alone = said[-len(named):] == named and len(said) <= len(named) + 1
        if alone or any(said[at:at + len(whole)] == whole for at in range(len(said) - len(whole) + 1)):
            cells.uncoded.remove(row)
            hours = "-".join((load["l"], load["t"], load["p"])) if load["l"] else None
            return {"name": name[:120], "hours": hours, "credits": int(load["c"])}
    return None


_UNFINISHED = re.compile(r"(?:\b(?:and|of|for|in|to|with|the)|[&,/])$", re.I)
_SMALL_WORDS = {"and", "of", "for", "in", "to", "with", "the", "a", "an", "on"}
_NEXT_ROW = re.compile(rf"\b{CODE}\b|^\s*(?:total|semester|unit|course|syllabus|objectives?|pre-?requisites?)\b", re.I)
_HOURS_BEHIND = re.compile(r"(?:\s+\d[\d\s\u2013-]*)$")


def _is_slot(name: str, credits: int) -> bool:
    """Whether a table row without a code is a place that the student fills."""
    return bool(_SLOT_NAME.search(name)) and credits <= 6 or bool(_OWN_WORK.search(name)) and credits <= 20


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z]+|\d+", name.lower())


def _same_words(one: str, other: str) -> bool:
    """Whether a run of words of the second name makes up nearly all of the first."""
    first, second = _words(one), _words(other)
    run = SequenceMatcher(None, first, second, autojunk=False).find_longest_match()
    return run.size >= max(3, 0.75 * len(first))


_TWO_CODES = re.compile(
    rf"^\s*(?:[A-Z]{{2,5}}\s+)?(?P<codes>{CODE}\W{{0,3}}/\W{{0,2}}{CODE})\W*\s(?P<name>[A-Z].*?)\s+"
    r"(?:(?P<l>\d)[\s-]+(?P<t>\d)[\s-]+(?P<p>\d{1,2})[\s-]+)?(?P<c>\d)\s*$")


def _with_whole_choices(text: str) -> str:
    """Rows of two codes that are printed over two or three lines, as one line each."""
    text = re.sub(rf"(?m)^\s*({CODE})\s*/ *([A-Z].*)\n\s*[A-Z]{{2,5}} (\d)\s*\n\s*({CODE})\b *(.*)$", r"\1/\4 \2 \5 \3", text)
    return re.sub(rf"(?m)^(\s*(?:[A-Z]{{2,5}} )?{CODE})\s*/ ?\.? +([A-Z].* \d)\s*\n\s*({CODE})\W*$", r"\1/\3 \2", text)


def _course_type(line_category: str | None, elective_section: str | None) -> str | None:
    if elective_section in (OTHER_BRANCHES, LANGUAGES):
        return None
    if elective_section:
        return "PE" if elective_section.lower().startswith("pro") else "NPE"
    return {"PE": "PE", "OE": "NPE", "FE": "NPE", "AC": "audit", "MC": "mandatory"}.get(line_category or "")


def _adds_up(lecture: int, tutorial: int, practical: int, credits: int) -> bool:
    """Two practical hours make one credit."""
    return credits in {lecture + tutorial + practical // 2, lecture + tutorial + (practical + 1) // 2}


def _side_by_side(line: str) -> list[str]:
    """Split a line that holds a course of each of two neighbouring tables."""
    if ungraded := re.match(rf"(.*\b{CODE}\b\W+[A-Z].*?\bP\s*/\s*F)\s+(?=[A-Z])", line):
        return [ungraded[1], line[ungraded.end():]]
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


def _course_row(line: str, credits_only: bool = False) -> Row | None:
    """A row needs L-T-P and credits. Pass/fail courses, dissertations and tables without L-T-P columns may leave L-T-P out."""
    match = _LINE.match(_tidy(line))
    if match and (_FOREIGN.search(match["name"]) or not re.search(r"[A-Za-z]{2}", match["name"])):
        return None
    if match and match["l"] is None and match["c"].isdigit() and not (
            int(match["c"]) <= 20 and (credits_only or _DISSERTATION.search(match["name"]))):
        return None
    if not match or not (name := clean_name(match["name"])):
        return None
    return {**match.groupdict(), "name": name}


def _letters(name: str) -> str:
    return re.sub(r"[\W_]", "", name).lower()


def _nicer(one: str, other: str) -> str:
    """Of two ways to print the same name: not all in capitals, with the spaces between its words."""
    if one.isupper() != other.isupper():
        return other if one.isupper() else one
    return other if len(other.split()) > len(one.split()) else one


def _better(line: Row, cells: Row | None, name: str | None) -> Row:
    """One row out of the text line and the table row of the same course. `name` is of a cell without clean numbers."""
    if cells is None:
        return {**line, "name": name} if name and _letters(line["name"]) in _letters(name) else line
    if _fits(line) and _other_name(line["name"], cells["name"]) and any(line[key] != cells[key] for key in "ltp"):
        return line  # A second course with the same code.
    if cells["name"].count(")") > cells["name"].count("("):
        cells = {**cells, "name": line["name"]}
    if sorted(_letters(line["name"])) == sorted(_letters(cells["name"])) and _letters(line["name"]) != _letters(cells["name"]):
        cells = {**cells, "name": line["name"]}  # Letters printed over each other come out of the cell in a wrong order.
    if all(line[key] == cells[key] for key in "ltpc"):
        # What follows in the line without a letter belongs to other columns.
        return {**line, "name": cells["name"]}
    behind = line["name"][len(cells["name"]):] if line["name"].startswith(cells["name"]) else None
    if behind is not None and (not re.search(r"[A-Za-z]", behind) or re.match(r"\s\d", behind)):
        return {**cells, "category": line["category"] or cells["category"]}
    if cells["l"] is not None and (line["l"] is None or _fits(cells) > _fits(line)):
        return {**cells, "category": line["category"] or cells["category"]}
    return {**line, "name": cells["name"]}


def _other_name(one: str, other: str) -> bool:
    return SequenceMatcher(None, _letters(one), _letters(other)).ratio() < 0.4


def _fits(row: Row) -> bool:
    values = [row[key] or "" for key in "ltpc"]
    return all(value.isdigit() for value in values) and _adds_up(*map(int, values))


def _load(match: Row) -> dict:
    hours = {key: int(match[group]) if match[group] is not None else None
             for key, group in (("lecture_hours", "l"), ("tutorial_hours", "t"), ("practical_hours", "p"))}
    return {**hours, "credits": int(match["c"]) if (match["c"] or "").isdigit() else None}


_GARBLED = re.compile(r"(?:[A-Za-z]{1,4} ){4,}")  # "Diff ti l E ti Wavelet Analysis", printed over another name.


def _complete(course: dict, match: Row, name: str) -> None:
    """Replace a name cut by a line wrap when a later row for the same load holds all of it."""
    name = clean_name(name)
    load = _load(match)
    if course["lecture_hours"] is None and load["lecture_hours"] is not None and course["credits"] in (None, load["credits"]):
        course.update(load)
    _without_strays(course, name)
    if _letters(name) == _letters(course["course_name"]):
        course["course_name"] = _nicer(course["course_name"], name)
    elif _GARBLED.match(course["course_name"]) and _letters(course["course_name"]).endswith(_letters(name)):
        course["course_name"] = name
    elif len(name) > len(course["course_name"]) and _letters(course["course_name"]) in _letters(name) and all(course[key] == value for key, value in load.items()):
        course["course_name"] = name


def _without_strays(course: dict, name: str) -> None:
    """ "S Mathematical Physics II" has a letter out of the cell above, which the other places don't print."""
    front = course["course_name"][: -len(name)] if course["course_name"].lower().endswith(f" {name.lower()}") else ""
    if re.fullmatch(r"(?:[A-Za-z] )+", front) and front not in ("A ", "C ", "R "):
        course["course_name"] = name


def _compare(course: dict, match: Row, page: int) -> None:
    """Notes hours and credits printed differently in a second place, which no reader should have to discover."""
    load, one, other = _load(match), course["course_name"].lower(), match["name"].lower()
    if None in load.values() or None in (course["lecture_hours"], course["credits"]) or load["credits"] > 20:
        return
    alike = set(re.findall(r"[a-z]{4,}", one)) & set(re.findall(r"[a-z]{4,}", other)) or one == other
    if alike and any(course[key] != value for key, value in load.items()) and not course["other_load"]:
        course["other_load"] = "-".join(str(value) for value in load.values())
        course["other_load_page"] = page


def _record(match: Row, name: str, page: int, semester: int | None, elective: str | None,
            basket: str | None = None) -> dict:
    name = clean_name(name)
    if elective in ("Professional Electives", LANGUAGES):
        if _INDIAN_LANGUAGE.fullmatch(match["code"]):
            elective, basket = LANGUAGES, None
        elif _AMRITA_VALUES.fullmatch(match["code"]):
            elective = basket = None
    if name.startswith("Live-in-Labs") and (half := re.fullmatch(r"\d{2}LIV([34])90", match["code"])):
        name = "Live-in-Labs I" if half[1] == "3" else "Live-in-Labs II"
    return {"course_code": match["code"], "course_name": name,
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


def _about(result: ParsedCurriculum, semester: int, page: int) -> dict:
    return result.semesters.setdefault(semester, {"page": page, "total": None, "others": []})


def _choose(result: ParsedCurriculum, choice: Choice, semester: int | None, page: int) -> None:
    """Notes a row such as "Physics or chemistry", and each of its courses."""
    load = _load(choice.row)
    for code, name in zip(choice.codes, choice.names or [choice.row["name"]] * len(choice.codes)):
        result.courses.setdefault(code, _record({**choice.row, "code": code}, name, page, None, None))
    if semester and load["credits"] is not None:
        hours = "-".join(str(load[key]) for key in ("lecture_hours", "tutorial_hours", "practical_hours"))
        if again := next((row for row in _about(result, semester, page)["others"] if row.get("codes") == choice.codes), None):
            if load["lecture_hours"] is not None and not again["hours"]:
                again["hours"] = hours
            return
        name = " / ".join(choice.names) or clean_name(choice.row["name"])
        _about(result, semester, page)["others"].append(
            {"name": name[:200], "hours": hours if load["lecture_hours"] is not None else None,
             "credits": load["credits"], "page": page, "codes": choice.codes})


@dataclass
class _Seen:
    """What the lists of all pages said, for the questions that only the whole document answers."""

    tabled: set[str] = field(default_factory=set)
    options: dict[str, int] = field(default_factory=dict)
    parts: dict[str, str] = field(default_factory=dict)


def _settle(result: ParsedCurriculum, seen: _Seen) -> None:
    """The semester of choices, options and parts, and no second entry for a code that is only a slip of the pen."""
    courses = result.courses
    chosen: dict[str, set[int]] = {}
    for semester, about in result.semesters.items():
        for row in about["others"]:
            for code in row.get("codes", []):
                if not row.get("again"):
                    chosen.setdefault(code, set()).add(semester)
    for code, semesters in chosen.items():
        courses[code]["semester"] = min(semesters)  # The row of a later semester stays in its "others".
    with_lists = {course["semester"] for code, course in courses.items() if code not in seen.options} | set(result.semesters)
    for code, semester in seen.options.items():
        if code in courses and semester not in with_lists:
            courses[code]["semester"] = semester
    for code, parent in seen.parts.items():
        if code in courses and parent in courses:
            courses[code]["semester"] = None
            if semester := courses[parent]["semester"]:
                _about(result, semester, courses[parent]["source_page"]).setdefault("parts", {}).setdefault(parent, []).append(code)
    listed: dict[str, list[dict]] = {}
    for code, course in courses.items():
        if code in seen.tabled or course["semester"]:
            listed.setdefault(_letters(course["course_name"]), []).append(course)
    for code, course in list(courses.items()):
        if code in seen.tabled or code in chosen or code in seen.parts:
            continue
        for twin in listed.get(_letters(course["course_name"]), []):
            if twin["source_page"] < course["source_page"] and _slip(code, twin["course_code"]) and course["credits"] == twin["credits"]:
                del courses[code]
                break
    for semester, about in result.semesters.items():
        _without_strangers(courses, semester, about, seen, set(chosen))


def _slip(code: str, other: str) -> bool:
    return len(code) == len(other) and sum(a != b for a, b in zip(code, other)) == 1


def _without_strangers(courses: dict[str, dict], semester: int, about: dict, seen: _Seen, chosen: set[str]) -> None:
    """A course that only the syllabus pages have doesn't belong to a semester whose list adds up without it."""
    if not about["total"]:
        return
    rows = [course for code, course in courses.items() if course["semester"] == semester and code not in chosen]
    strangers = [course for course in rows if course["course_code"] not in seen.tabled and course["source_page"] > about["page"] + 2]
    credits = sum(course["credits"] or 0 for course in rows) + sum(row["credits"] for row in about["others"])
    if strangers and credits - sum(course["credits"] or 0 for course in strangers) == int(re.split(r"[+/]", about["total"])[0]):
        for course in strangers:
            course["semester"] = None


def parse_curriculum(pages: list[str], tables: list[list[list[str | None]]] | None = None) -> ParsedCurriculum:
    """Parse visual text rows, in reading order, plus optional table rows per page.

    Reading order decides the semester. Table rows complete names that wrap in
    a cell; a course found only in a table has no known semester.
    """
    result = ParsedCurriculum()
    seen = _Seen()
    pages = [_with_whole_choices(_repaired(page)) for page in pages]
    if tables:
        tables = [[[cell and _repaired(cell) for cell in row] for row in rows] for rows in tables]
    semester: int | None = None
    elective: str | None = None
    basket: str | None = None
    current: dict | None = None
    credits_only = False
    pair: tuple[int | None, int | None] | None = None
    # Where a code first stands in a semester's list, for layouts whose names and hours are on other lines.
    placed: dict[str, int] = {}
    in_table: dict[str, int] = {}
    running = _running_lines(pages)
    cells = TableRows()
    lately = 0  # The last page with a row of the list that is being read.
    for page_number, page in enumerate(pages, 1):
        if page_number > lately + 1:
            # A list has rows on every page. What comes after a page without any belongs to no semester.
            semester = pair = None
        headings = [line for line in page.splitlines() if _HEADINGS.search(line)]
        page_credits_only = bool(headings) and all(_CREDITS_ONLY.search(line) and not _HOURS_HEADING.search(line) for line in headings)
        cells = read_rows(tables[page_number - 1], cells if lately == page_number - 1 > 0 else None) if tables else TableRows()
        table, sides = cells.courses, cells.sides
        seen.tabled |= set(table) | set(cells.names)
        for code, numbered in cells.options.items():
            seen.options.setdefault(code, numbered)
        for code, numbered in cells.semesters.items():
            # The first table counts more than a mention in the text before it.
            placed[code] = in_table.setdefault(code, numbered)
        waiting = [one for one in cells.choices if one[0].row["c"] is not None]
        totals = [line for line in page.splitlines() if re.match(r"\s*(?:sub\s*-?\s*)?total\b", line, re.I)]
        printed_totals = dict(zip(totals, cells.printed)) if len(totals) == len(cells.printed) else {}
        chosen = {code for choice, _ in waiting for code in choice.codes}
        for numbered, name, row in cells.uncoded:
            if numbered and (credits := _load(row)["credits"]) and _is_slot(name, credits):
                hours = "-".join((row["l"], row["t"], row["p"])) if row["l"] else None
                _about(result, numbered, page_number)["others"].append(
                    {"name": name[:120], "hours": hours, "credits": credits, "page": page_number})
        for numbered, total in cells.totals.items():
            if total <= _LARGEST_SEMESTER:
                _about(result, numbered, page_number)["total"] = str(total)
        pairs = [found for line in page.splitlines() if (found := _TWO_SEMESTERS.match(line))]
        if len(pairs) == 1 and not cells.semesters:
            for code, side in sides.items():
                if number := _number(pairs[0][side + 1]):
                    placed.setdefault(code, number)
        page_codes: set[str] = set()
        section: dict[str, tuple[str | None, str | None]] = {}  # The electives under whose heading a code stands.
        for line, side in ((part, side) for whole in page.splitlines() for parts in [_side_by_side(whole)]
                           for part, side in zip(parts, (0, 1) if len(parts) == 2 else (None,))):
            if _shape(line) in running:
                continue
            if side is not None and pair and pair[side] and (code := _CODE.search(line)):
                placed.setdefault(code[0], pair[side])
            if pair and re.match(r"\s*total\b.*\btotal\b", line, re.I):
                pair = None
            if found := _TWO_SEMESTERS.match(line):
                pair, lately = (_number(found[1]), _number(found[2])), page_number
                semester = elective = basket = current = None
                continue
            if found := _YEAR_AND_SEMESTER.match(line):
                # Semesters are counted within the year (1st, 2nd) or through the programme (3rd to 8th).
                count = int(found[2])
                semester = count if count > 2 else ((_number(found[1]) or 1) - 1) * 2 + count
                elective = basket = current = None
                lately = page_number
                continue
            heading = _SEMESTER.match(line)
            if heading:
                pair, lately = None, page_number
                semester, elective, basket, current = _number(heading[1] or heading[2]), None, None, None
                continue
            if semester and _ANY_SEMESTER.match(line) and not _CODE.search(line):
                semester = elective = basket = current = None
                continue
            if _HEADINGS.search(line) and not _CODE.search(line):
                credits_only = bool(_CREDITS_ONLY.search(line)) and not _HOURS_HEADING.search(line)
            if semester and not elective:
                about = _about(result, semester, page_number)
                if about["total"] is None and (printed := _PRINTED_TOTAL.match(_OPTIONAL_CREDITS.sub(r"+\1", line))) \
                        and int(re.split(r"\D", printed[1])[-1]) <= _LARGEST_SEMESTER:
                    # Beside the hours, only the cells tell which number is the credits.
                    credits, numbers = printed_totals.get(line, ("", 0))
                    wider = numbers > len(re.findall(r"\d+", _OPTIONAL_CREDITS.sub("", line)))
                    about["total"] = credits if credits and wider else printed[1]
                elif about["total"] is None and (row := _uncoded_row(line, cells)) \
                        and not any(_same_words(row["name"], one["name"]) for one in table.values()) \
                        and not any(_words(row["name"]) == _words(one["name"]) and one["page"] < page_number
                                    for one in about["others"]):
                    about["others"].append({**row, "page": page_number})
            if semester and (total := _TOTAL.match(line)) and ("credit" in line.lower() or int(total[1]) <= _LARGEST_SEMESTER):
                semester = current = None
                continue
            if (found := _LANGUAGES.match(line)) or _OFFERED.match(line):
                semester, elective, basket, current = None, LANGUAGES if found else "Open Electives", None, None
                continue
            if _BARE_ELECTIVES.match(line) or (not semester and not pair and _STREAMS.match(line) and "ELECTIVE" not in line):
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
            if row_start := re.match(
                    rf"^\s*(?:\d{{1,2}}\.?\s+)?(?:[A-Z]{{1,5}}\s*/\s*[A-Z]{{1,5}}\s+|(?:[A-Z]{{1,5}}\s+){{0,2}})({CODE})\b", line):
                page_codes.add(row_start[1])
                section.setdefault(row_start[1], (elective, basket))
                lately = page_number
                if semester and not elective:
                    placed.setdefault(row_start[1], semester)
                first = next((one for one in waiting if one[0].codes[0] == row_start[1]), None)
                if first and (semester or first[1]):
                    waiting.remove(first)
                    _choose(result, first[0], first[1] or semester, page_number)
                    continue
                if semester and not elective and (both := _TWO_CODES.match(line)):
                    codes = _CODE.findall(both["codes"])
                    row = {**both.groupdict(), "code": codes[0], "category": None}
                    _choose(result, Choice(codes, split_names(both["name"], len(codes)), row), semester, page_number)
                    chosen |= set(codes)
                    continue
            for code in _CODE.findall(line):
                if code in table:
                    section.setdefault(code, (elective, basket))
                    if semester and not elective:
                        placed.setdefault(code, semester)
            if match := _course_row(line, credits_only):
                code = match["code"]
                if code in chosen or code in cells.parts:
                    continue
                match = _better(match, table.get(code), cells.names.get(code))
                name = match["name"]
                if code in cells.semesters:
                    current = result.courses.setdefault(code, _record(match, name, page_number, cells.semesters[code], None))
                current = result.courses.setdefault(code, _record(match, name, page_number, placed.get(code, semester), elective, basket))
                _complete(current, match, name)
                _compare(current, match, page_number)
                other = current["source_page"] == page_number and _other_name(name, current["course_name"])
                if semester and not elective and code in table and (other or current["semester"] not in (None, semester)):
                    _repeat(result, match, semester, page_number)
                continue
            code_start = re.match(rf"^\s*({CODE})\s*$", line)
            if code_start and code_start[1] in result.courses:
                current = result.courses[code_start[1]]
                continue
        for code, name in cells.names.items():
            if code in result.courses:
                _without_strays(result.courses[code], name)
        for code, match in table.items():
            page_codes.add(code)
            lately = page_number
            group = (None, None) if code in placed else section.get(code, (elective, basket))
            _complete(result.courses.setdefault(code, _record(match, match["name"], page_number, placed.get(code), *group)),
                      match, match["name"])
        for choice, numbered in waiting:
            _choose(result, choice, numbered, page_number)
        for code, (name, parent) in cells.parts.items():
            if name:
                seen.parts.setdefault(code, parent)
                row = {"code": code, "category": None, **dict.fromkeys("ltpc")}
                result.courses.setdefault(code, _record(row, name, page_number, None, None))
        result.skipped_rows += len(page_codes - set(result.courses))
    _settle(result, seen)
    _whole_names(result.courses, pages)
    return result


def _whole_names(courses: dict[str, dict], pages: list[str]) -> None:
    """A name that the end of a line cut after "and" is whole where the code stands on another page."""
    for code, course in courses.items():
        name = course["course_name"]
        if name.count("(") == name.count(")") + 1 and not _UNFINISHED.search(name):
            course["course_name"] = name + ")"
            continue
        if not _UNFINISHED.search(name):
            continue
        start = _letters(name.replace("&", " and "))
        for found in (found for page in pages for found in re.finditer(rf"\b{code}\b[^\w\n]*(.+)(?:\n(.*))?", page)):
            first, second = _HOURS_BEHIND.sub("", found[1]), found[2] or ""
            second = "" if _NEXT_ROW.search(second) else _HOURS_BEHIND.sub("", second)
            whole = next((text for text in map(clean_name, (first, f"{first} {second}"))
                          if _letters(text.replace("&", " and ")).startswith(start) and not _UNFINISHED.search(text)
                          and len(text) > len(name) + 2), None)
            if whole:
                rest = whole.split()[len(name.split()):]
                course["course_name"] = " ".join([name, *(word.lower() if word.lower() in _SMALL_WORDS
                                                           else word.capitalize() if word.isupper() else word for word in rest)])
                break


def _repeat(result: ParsedCurriculum, match: Row, semester: int, page: int) -> None:
    """A course that goes on in a second semester, such as a dissertation, with the credits of that part."""
    about, load = _about(result, semester, page), _load(match)
    if load["credits"] and not any(match["code"] in row.get("codes", []) for row in about["others"]):
        about["others"].append({"name": match["name"], "hours": None, "credits": load["credits"], "page": page,
                                "codes": [match["code"]], "again": True})


def _repaired(text: str) -> str:
    """Course codes as they are meant: "24 ENG101", "2OCYS495" with a letter O, "23IoT231M" and "232AEE497"."""
    text = re.sub(r"(?<![\w-])(\d{2}) ?([A-Z]{2,4}) ?(\d{3}[A-Z]?)(?![\w-])", r"\1\2\3", text)
    text = re.sub(r"\b(\d)O([A-Z]{3}\d{3})\b", r"\g<1>0\2", text)
    text = re.sub(r"\b(\d{2})IoT(\d{3}[A-Z]?)\b", r"\1IOT\2", text)
    return re.sub(r"\b(\d{2})\d([A-Z]{3}\d{3})\b", r"\1\2", text)
