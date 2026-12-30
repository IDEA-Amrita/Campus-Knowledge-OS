"""Splits the syllabus part of a curriculum into the sections of each course.

A section belongs to a course only when a heading with the course's code or full name stands above it.
When a new course seems to start without a readable heading, its text is left unassigned, never given
to the course before it.
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from app.processing.curriculum.parser import CODE, _number, _running_lines, _shape

_CODE = re.compile(rf"\b{CODE}\b")
_HEADED = re.compile(
    rf"^\W*(?:\d{{1,2}}\.?\s+)?(?:(?:course|subject|paper)\s*(?:code|title|name)?(?:\s*(?:and|&|/)\s*(?:title|name))?\s*[:\-\u2013]*\s*)?"
    rf"(?:(?-i:[A-Z]{{2,5}})\s+)?(?P<code>{CODE})\b\W*(?P<rest>.*)$",
    re.IGNORECASE,
)
_NAME_FIRST = re.compile(
    rf"^(?P<name>[A-Z][^.;]{{3,90}}?)\s*[-\u2013:(]*\s*(?P<code>{CODE})\)?\s*(?P<load>[\d\sLTPC:\-\u2013]*)$"
)
_LOAD = re.compile(
    r"[\s(\[:\-\u2013]*(?:\bL\s*-?\s*T\s*-?\s*P\b.*|\bcredits?\s*[:\-\u2013]?\s*\d.*|\bno\.?\s*of\s+credits?.*"
    r"|\d{1,2}\s*[-\u2013\s]\s*\d{1,2}\s*[-\u2013\s]\s*\d{1,2}\b.*|\bP\s*/\s*F\b.*)$",
    re.IGNORECASE,
)
_OF = r"\s*(?:\(\s*s\s*\)|s)?"
_BOOKS = rf"text\s*-?\s*(?:book)?{_OF}"
_REFS = rf"(?:suggested\s+|additional\s+|recommended\s+)?(?:reference|reading){_OF}(?:\s*book{_OF})?(?:\s*\(s\))?"
_END = r"\s*(?:[:.\-\u2013]+\s*|$|(?=\d+\s*[.)]|\[\d))"
# In this order: the first that fits names the section.
_PARTS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rf"^\W*(?:\d\.\s*)?{pattern}", re.IGNORECASE))
    for name, pattern in (
        (
            "books",
            rf"(?:{_BOOKS}\s*(?:/|and|&|,)\s*{_REFS}|{_REFS}\s*(?:/|and|&)\s*(?:{_BOOKS}|suggested\s+books?)){_END}",
        ),
        ("textbooks", rf"(?:prescribed\s+)?text\s*-?\s*book{_OF}{_END}"),
        ("references", rf"{_REFS}{_END}"),
        ("prerequisites", rf"pre\s*-?\s*requisites?(?:\s*\(s\))?(?:\s+courses?)?{_END}"),
        (
            "mapping",
            r"(?:CO\s*[-\u2013/]\s*PO|PO\s*/\s*PSO|(?:course\s+)?articulation\s+matrix|mapping\s+of\s+course)\b.*",
        ),
        ("outcomes", rf"(?:course|learning)\s+outcomes?(?:\s*\((?:COs?|LOs?)\))?{_END}"),
        ("outcomes", r"course\s+outcomes?\s*[:\-]?\s*(?=(?:at|by|after|on|upon)\b)"),
        (
            "objectives",
            rf"(?:(?:course|learning)\s+)?(?:objectives?|preamble|description|overview)(?:\s+of\s+the\s+course)?(?:\s*\(\w+\))?{_END}",
        ),
        ("skills", rf"skills?(?:\s+acquired)?{_END}"),
        ("evaluation", r"(?:evaluation|assessment)(?:\s+(?:pattern|components?|scheme|method))\b\s*[:\-\u2013]*\s*"),
        ("syllabus", rf"(?:syllabus|course\s+content|contents?){_END}"),
    )
)
# "Overview - hardware protection, system calls" is what a unit teaches and heads no part of the course.
_IN_A_UNIT = re.compile(r"^\W*(?:overview|description|preamble|contents?|skills?(?!\s+acquired))\b\W*\w", re.IGNORECASE)
_UNIT = re.compile(r"^\W*(?:unit|module)\s*[-.:\u2013]?\s*(\d{1,2}|[IVX]+)\b\s*[-:.\u2013]*\s*(.*)$", re.IGNORECASE)
# A list of courses or a semester heading. Neither stands inside a course description.
_ENDS_COURSE = re.compile(
    r"\bcode\b.*\b(?:title|name|course)\b.*\b(?:L|cr\w*)\b"
    r"|^\s*(?:professional|open|free|program\w*)\s+electives?\b.{0,30}$"
    r"|^\s*(?:semester\s*[-:\u2013]*\s*(?:\d|[IVX]+)|[IVX]+\s+semester|total(?:\s+credits?)?\s*:?\s*\d+)\s*$",
    re.IGNORECASE,
)
_AFTER = ("textbooks", "references", "books", "evaluation")
LOOK_AHEAD = 80
_NEAR = 14
_PROSE_CHARACTERS = 55
_SAME_NAME = 0.6
_TITLED = re.compile(r"^\W*(?:course|subject)\s+(?:title|name)\b\s*[:\-\u2013]*\s*(\D{4,})$", re.IGNORECASE)
_JOINING = set("and of the for in to with on a an i ii iii iv lab introduction engineering".split())
_NOT_HEADING = re.compile(r"\W*(?:pre|co)\s*-?\s*requisite", re.IGNORECASE)
NONE_STATED = "Nil"
NO_PREREQUISITES: dict[str, Any] = {"prerequisites_raw": None, "prerequisites_page": None, "prerequisites": []}
_BULLET = re.compile(r"^\s*(?:[^\w\s(\"'\u201c]|\d{1,2}[.)])\s*")
NONE_NEEDED = re.compile(r"^\W*(?:nil|none|no|na|n\s*/\s*a|not applicable|-+)\W*$", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"^\s*(?:page\s+)?\d+(?:\s*(?:of|/)\s*\d+)?\s*$|^\s*P\s*a\s*g\s*e\b.*$", re.IGNORECASE)


@dataclass
class Section:
    part: str
    unit: int | None = None
    title: str | None = None
    # (page, line), so that every passage can name its own page.
    lines: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class CourseText:
    code: str
    name: str
    page: int
    sections: list[Section] = field(default_factory=list)

    def named(self, *parts: str) -> list[Section]:
        return [section for section in self.sections if section.part in parts and section.lines]


@dataclass
class Syllabus:
    courses: dict[str, CourseText] = field(default_factory=dict)
    # Lines that belong to no course, page by page.
    rest: list[str] = field(default_factory=list)


def _part(line: str) -> tuple[str, str] | None:
    """The section a line opens, and what follows the heading on the same line."""
    for name, pattern in _PARTS:
        if found := pattern.match(line):
            return name, line[found.end() :].strip()
    return None


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _opens_course(lines: list[tuple[int, str]], index: int) -> bool:
    """Whether a course description follows, and not more rows of a list."""
    prose = sum(len(text) >= _PROSE_CHARACTERS for _, text in lines[index + 1 : index + 6])
    for ahead, (_, line) in enumerate(lines[index + 1 : index + LOOK_AHEAD]):
        if _part(line) or _UNIT.match(line):
            return True
        if _HEADED.match(line) or _ENDS_COURSE.search(line):
            return ahead >= 3 and prose >= 2  # A short description without any section headings.
        if ahead >= _NEAR and prose < 3:
            return False
    return prose >= 3


def _alike(one: str, other: str) -> float:
    return SequenceMatcher(None, _plain(one), _plain(other)).ratio()


def _heading(
    lines: list[tuple[int, str]], index: int, names: dict[str, str], known: dict[str, str]
) -> tuple[str, str] | None:
    line = lines[index][1]
    if not line or len(line) > 200 or _NOT_HEADING.match(line) or len(_CODE.findall(line)) > 1:
        return None
    if found := _HEADED.match(line):
        code, name = found["code"].upper(), _LOAD.sub("", found["rest"]).strip(" -\u2013:*()")
    elif found := _NAME_FIRST.match(line):
        code, name = found["code"], found["name"].strip()
    else:
        # A sentence can contain a course's name, so a heading without a code needs hours or a section after it.
        titled = _TITLED.match(line)
        name = _LOAD.sub("", titled[1] if titled else line).strip()
        if titled and _opens_course(lines, index):
            return names.get(_plain(name), ""), name
        code = names.get(_plain(name), "")
        after = lines[index + 1][1] if index + 1 < len(lines) else ""
        if (
            not code
            or not name
            or name[0].islower()
            or line.endswith((".", ",", ";"))
            or not (name != line.strip() or _part(after) or _UNIT.match(after))
        ):
            return None
    if not _opens_course(lines, index):
        return None
    if name and code in known and _alike(name, known[code]) < _SAME_NAME:
        # Some headings carry the code of another course. The name says which course is described.
        shared = set(_plain(name).split()) & set(_plain(known[code]).split()) - _JOINING
        code = names.get(_plain(name)) or (code if shared else "")
    return code, name


def _still_prerequisites(lines: list[tuple[int, str]], line: str) -> bool:
    """Prerequisites are one sentence or a short list. What follows them is the syllabus."""
    if not lines:
        return True
    last = lines[-1][1]
    if NONE_NEEDED.match(last):
        return False
    listed = _BULLET.match(line) and _BULLET.match(lines[0][1])
    return (
        bool(listed)
        or len(last) > _PROSE_CHARACTERS
        or last.endswith((",", "and", "&"))
        or last.count("(") > last.count(")")
    )


def _of_each_unit(lines: list[tuple[int, str]], index: int, course: CourseText, unit: int | None) -> bool:
    """Some courses print objectives inside every unit, with what the unit teaches right below them."""
    before = any(_part(line) for part in course.sections if part.part == "unit" for _, line in part.lines)
    for _, line in lines[index + 1 : index + LOOK_AHEAD * 4]:
        if _HEADED.match(line) or _ENDS_COURSE.search(line):
            break
        if (found := _UNIT.match(line)) and (_number(found[1]) or 0) > (unit or 0):
            return True
    return before


def _numbered(pages: list[str]) -> tuple[list[tuple[int, str]], dict[int, list[tuple[int, str]]]]:
    """The lines with their pages, and the numbers that stand alone inside a page by the line that follows them.

    A table can print the marks of an exam on a line of their own, where they look like a page number.
    """
    running = _running_lines(pages)
    lines: list[tuple[int, str]] = []
    alone: dict[int, list[tuple[int, str]]] = {}
    for number, page in enumerate(pages, 1):
        printed = [line.strip() for line in page.splitlines() if line.strip()]
        for place, line in enumerate(printed):
            if line.isdigit():
                if 2 <= place < len(printed) - 2:
                    alone.setdefault(len(lines), []).append((number, line))
            elif _shape(line) not in running and not _PAGE_NUMBER.match(line):
                lines.append((number, line))
    return lines, alone


def read_syllabus(pages: list[str], known: dict[str, str]) -> Syllabus:
    """`known` maps the course codes of the lists to their names."""
    result = Syllabus()
    lines, alone = _numbered(pages)
    by_name: dict[str, set[str]] = {}
    for code, name in known.items():
        by_name.setdefault(_plain(name), set()).add(code)
    # A name two courses share cannot say which of them is meant.
    names = {name: next(iter(codes)) for name, codes in by_name.items() if len(codes) == 1 and len(name) >= 8}
    # A code can head several descriptions, such as the last row of a list and the syllabus itself.
    described: dict[str, list[CourseText]] = {}
    course: CourseText | None = None
    section = Section("intro")
    closing = False
    rest: list[list[str]] = [[] for _ in pages]
    for index, (page, line) in enumerate(lines):
        if section.part == "evaluation":
            section.lines += alone.get(index, [])
        listing = course and section.part == "prerequisites" and not _CODE.match(line)
        listing = listing and _still_prerequisites(section.lines, line)
        if not listing and (heading := _heading(lines, index, names, known)):
            code, name = heading
            if course is not None and course.code == code:
                continue
            course, section, closing = None, Section("intro"), False
            if code:
                course = CourseText(code, known.get(code) or name, page, [section])
                described.setdefault(code, []).append(course)
            else:
                rest[page - 1].append(line)
            continue
        if _ENDS_COURSE.search(line):
            course = None
        if course is None:
            rest[page - 1].append(line)
            continue
        opened, unit = _part(line), _UNIT.match(line)
        if opened and section.part == "unit" and (
            _IN_A_UNIT.match(line) or (opened[0] == "objectives" and _of_each_unit(lines, index, course, section.unit))
        ):
            opened = None
        number = _number(unit[1]) if unit else None
        if closing and (
            (opened and opened[0] in ("objectives", "outcomes", "prerequisites") and course.named(opened[0]))
            or (number == 1 and any(item.unit == 1 for item in course.sections))
        ):
            course = None  # Another course, without a heading that could be read.
            rest[page - 1].append(line)
        elif number is not None and unit is not None:
            section = Section("unit", number, unit[2].strip() or None)
            course.sections.append(section)
        elif opened:
            section = Section(opened[0])
            course.sections.append(section)
            closing = closing or opened[0] in _AFTER
            if opened[1]:
                section.lines.append((page, opened[1]))
        else:
            if section.part == "prerequisites" and not _still_prerequisites(section.lines, line):
                section = Section("syllabus")
                course.sections.append(section)
            section.lines.append((page, line))
    for code, items in described.items():
        # The fullest description counts. The others stay unassigned.
        chosen = max(items, key=lambda item: len({(part.part, part.unit) for part in item.sections if part.lines}))
        if any(part.lines for part in chosen.sections):
            result.courses[code] = chosen
        for item in items:
            if item is not chosen:
                for part in item.sections:
                    for page, line in part.lines:
                        rest[page - 1].append(line)
    result.rest = ["\n".join(part) for part in rest]
    return result


def prerequisites(course: CourseText) -> dict[str, Any]:
    """What the course says it needs, in its own words, with the codes and the page. "Nil" is kept as an answer."""
    stated = next(iter(course.named("prerequisites")), None)
    if stated is None:
        return dict(NO_PREREQUISITES)
    joined = " ".join(_BULLET.sub("", line).strip() for _, line in stated.lines)
    if joined.count(")") > joined.count("("):
        joined = joined.rstrip(" .").removesuffix(")")
    raw = NONE_STATED if NONE_NEEDED.match(joined) else joined[:2000]
    return {
        "prerequisites_raw": raw or None,
        "prerequisites_page": stated.lines[0][0],
        "prerequisites": list(dict.fromkeys(_CODE.findall(raw))),
    }
