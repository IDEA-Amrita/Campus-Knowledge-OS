"""Splits a question paper into its questions, with marks, OR choices and the region of the page each one fills."""

import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from app.processing.pyq.lines import Box, Line, PaperPages

# Punched holes and dust in front of a number are read as dots.
_NUMBER = re.compile(
    r"^[\s\u2022\u00b7*~]*(?:Q(?:uestion)?\s*\.?\s*(?:No\s*\.?\s*)?)?(?:\((?=\d{1,2}\)\s))?(\d{1,2})\s*(?:[):]|\.(?!\d))\s*,?\s*(.*)$",
    re.IGNORECASE,
)
_MISREAD_ONE = re.compile(r"^\s*[Il]\s*\.\s+(?=[A-Z])")
_BARE_NUMBER = re.compile(r"^\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,2})\s+((?:\(?[a-hi]\s*[).]+\s*)?[A-Z(\"\u201c].*)$")
# The number stands alone in its column, or with nothing but the marks beside it.
_ALONE = re.compile(r"^\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,2})\s*((?:[\[(].{1,20}[\])]\s*)*)$", re.IGNORECASE)
_LETTER = re.compile(r"^\s*(?:\(\s*([a-hA-H])\s*\)|([a-hA-H])\s*(?:[).](?=\s|$)|\)(?=[A-Z])))\s*(.*)$")
_START = re.compile(r"^\W*(?:part\W+\w\W+)?answer\s+(?:all|any)\b.{0,60}$", re.IGNORECASE)
_ROMAN = re.compile(r"^\s*(?:\(\s*(i{1,3}|iv|vi{0,3}|ix|x)\s*\)|(i{1,3}|iv|vi{0,3}|ix|x)\s*[).](?=\s))\s*(.*)$")
_ROMANS = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
_OR = re.compile(r"^\W*OR\W*$")
# Lab papers come in sets, each with its own questions.
_SET = re.compile(r"^(?:.{0,40}[(\s])?set\s*[-\u2013\u2014:]?\s*(\d{1,2}|[a-f])\s*\)?\W*$", re.IGNORECASE)
_PART = re.compile(r"^\s*(?:part|section)\s*[-\u2013\u2014:]?\s*(?:[a-e]|i{1,3}|iv|v|\d)\b", re.IGNORECASE)
_NOISE = re.compile(
    r"^\s*(?:(?:R\s+)?page\s*\d+(?:\s*of\s*\d+)?|R|\d+\s*/\s*\d+|-?\s*\d{1,2}\s*-?|[*_\-\u2013\u2014=\s.]+|p\.?\s?t\.?\s?o\.?"
    r"|answer\s+(?:all|any)\b.*|\(?\s*(?:turn over|contd\.?.*)\s*\)?|\W*end of (?:question )?paper\W*|roll\s*no.*"
    r"|commented\s+\[.*|marks?|q\.?\s*no\.?.*marks.*)\s*$",
    re.IGNORECASE,
)
# Tables printed after the questions, such as the marks for each course outcome.
_CLOSING = re.compile(
    r"^\W*(?:(?:table\s*\d+\s*:\s*)?course\s+outcomes?\s*/\s*bloom.*|co\s+(?:marks\s+)?(?:btl|bl)\s+marks|mark\s+distribution\s+table|"
    r"bloom.?s\s+taxonomy\s+levels?\b.*"
    r"|(?:evaluation\s+scheme|rubrics?)\W*)$",
    re.IGNORECASE,
)
_TIMES = re.compile(r"\b(\d{1,2})\s*[xX\u00d7*]\s*(\d{1,2}(?:\.5)?)\s*=\s*(\d{1,3})(?!\d)")
# The sign is lost in some papers: "Part A (10  7 = 70 Marks)".
_TIMES_LOST = re.compile(
    r"[\[(]\s*(\d{1,2})(?:\s*[^\w\s+/=.-]+\s*|\s+)(\d{1,2})\s*=\s*(\d{1,3})\s*(?:marks?)?\s*[\])]", re.I
)
_SECTION = re.compile(
    r"^\s*(?:I{1,3}|IV|V|part\b.{0,12}|section\b.{0,12})\s*[.):]?\s+.*(?:[\[(]|:)\s*(\d{1,3})\s*marks?\s*[\])]?\W*$",
    re.I,
)
_EACH = re.compile(r"\beach\s+(?:question\s+)?carr(?:y|ies)\s+(\d{1,2}|two|three|four|five|ten)\s*marks?", re.I)
_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}
# Course outcome and Bloom level labels, such as [CO1] [BTL3], stand beside the marks.
_KIND = r"(?:C[O0]|BTL|BLT|BT|BL|PO|K|L)"
_LEVEL = r"(?:0 \d|L?\d{1,3}|O\d)"  # "COO2" and "C002" are slips that many papers have.
_LABEL = (
    rf"[\[({{]?\s*(?<![A-Za-z]){_KIND}\s*(?i:level)?\s*[-:]?\s*(?:{_LEVEL}|(?=,?\s*\]))"
    rf"(?:\s*[,/&+]\s*(?:{_KIND}?\s*{_LEVEL}|(?=\])))*\s*[\])}}]?"
)
_LABELLED = re.compile(rf"(?:^|\s|(?<=[\])])|(?<=\d)(?=\[|CO))(?:{_LABEL}[\s,;|.]*)+$")
_LABELLED_MARKS = re.compile(rf"(?:^|\s)(?:{_LABEL}[\s,;|.]*)+\s(\d{{1,2}})$")
# "[7+4+3+6 = 20]" and "[5 x 2 = 10]" say the sum themselves.
_NUMBERS = r"\d{1,2}(?:\.[05])?(?:\s*(?:[Mm](?:arks?)?)?\s*\+\s*\d{1,2}(?:\.[05])?)*"
_MARKS = re.compile(
    r"(?:^|\s|(?<=[.?:;)\]]))(?:[\[(](?:[\d\s+*x\u00d7.()]*=)?"
    rf"\s*({_NUMBERS})\s*-?\s*(?i:m|marks?)?\.?\s*[\])]{{1,2}}|(\d{{1,2}})\s*(?:M|[Mm]arks?))[\s.]*$"
)
_GLUED = re.compile(r"[\[(]\s*(\d{1,2})\s*marks?\s*[\])][\s.]*$", re.IGNORECASE)  # "Show it in a sketch(2marks)"
_RULE = re.compile(
    r"\b(?:answer|candidates?|permitted|calculators?|assume|write (?:your|the)|allowed|instructions?)\b", re.I
)
_FIGURE_WORDS = re.compile(
    r"\b(?:shown|given|depicted)\s+(?:in\s+(?:the\s+)?)?(?:below|above|fig(?:ure)?)\b|\bfig(?:ure)?\s*\.?\s*\d"
    r"|\b(?:following|above)\s+(?:figure|graph|circuit|tree|diagram|table|network|automaton)\b",
    re.IGNORECASE,
)


# "1a." and "1b)" are the parts of question 1.
_WITH_LETTER = re.compile(
    r"^\s*(?:Q\s*\.?\s*)?(\d{1,2})\s*\.?\s*(?:([a-hA-H])\s*[).:]|\(\s*([a-hA-H])\s*\))(?=\s*\S)\s*(.*)$"
)
# Other ways to write "[2] [CO02] [BTL 2]".
_INSIDE = re.compile(r"([\[(])\s*(\d{1,2}(?:\.[05])?)\s*(?:[Mm](?:arks?)?)?\s*[:;,|\-]?\s*(?=(?:CO|BTL)\s*\d)")
_LISTED = re.compile(r"\[\s*(\d{1,2}\s*[Mm](?:arks?)?(?:\s*,\s*\d{1,2}\s*[Mm](?:arks?)?)+)\s*\]")
_PRODUCT = re.compile(
    r"[\[(]\s*(\d{1,2}(?:\s*\+\s*\d{1,2})*\s*\+\s*)?(\d{1,2})\s*[*x\u00d7]\s*(\d{1,2})\s*[\])](?=\W*(?:[\[(]?\s*(?:CO|BTL)|$))"
)
_LEVEL_ALONE = re.compile(
    r"((?:[\[(]\s*\d[\dMm.+\s]*(?:arks?)?\s*[\])]|(?<!BTL)\s\d{1,2})\s*[\[(]?\s*COO?\s*\d[\d\s,CO]*[\])]?)"
    r"\s*[\[(]\s*([1-6])\s*[\])]\s*$"
)
_ALL_ALONE = re.compile(r"(?:^|\s)(\d{1,2})\s*\[\s*([1-6])\s*\]\s*\[\s*([1-6])\s*\]\s*$")


# "[[BTL3]", "(CO1:BTL2)", "[BTL: 1;2 & 3]", "[CO 02 03]", "[BTL Level 3]" and "BTL[5]".
_LABEL_GROUP = re.compile(
    r"[\[({]{1,2}\s*((?:COO?|C0|BTL|BT|BL)(?=[\s:.\d-])(?:COO?|C0|BTL|BT|BL|[Ll]evels?|and|[\d\s:;,.&/-])*)[\])}]{1,2}"
    r"|(?<!\w)((?:CO|BTL)\s*)[\[(]\s*(\d(?:\s*[,&]\s*\d)*)\s*[\])]"
)
_ONE_KIND = re.compile(r"(CO|C0|BT|BL)(?:O|L)?((?:(?!CO|C0|BT|BL).)*)", re.DOTALL)


_HALF = re.compile(r"(\d*)\s*\u00bd")
# "(2.5 marks each, total 10 marks)", "(20 marks - 2 marks each)", "[BTL2]5 marks]" and "5x2 marks".
_IN_ALL = re.compile(r"[\[(][^\[\]()]*\beach\b[^\[\]()]*\btotal\s*:?\s*(\d{1,2})\s*marks?\s*[\])]", re.I)
_WITH_EACH = re.compile(r"[\[(]\s*(\d{1,2})\s*marks?\s*[-,:\u2013]\s*[\d.]+\s*(?:marks?)?\s*each\s*[\])]", re.I)
_UNOPENED = re.compile(r"(?<=\])\s*(\d{1,2})\s*marks?\s*\]", re.I)
_TIMES_MARKS = re.compile(r"(?:^|(?<=\s))(\d{1,2})\s*[xX\u00d7*]\s*(\d{1,2})\s*marks?(?=\W*(?:[\[(]|$))", re.I)
_LEVEL_BARE = re.compile(r"(?<=\s)(\d{1,2})\s+CO\s*0?(\d)\s+([1-6])\s*$")  # "5 CO01 1"
_ZERO = re.compile(r"(?<=\s)0([1-9])(?=\s*(?:[\[(]?\s*CO|$))")  # "05 CO01 BTL1"
_ROMAN_ALONE = re.compile(r"^(?:(\d{1,2})\s+)?(i{1,3}|iv|v)\s+(?=[A-Z][a-z])")  # "1 i Find ..." and "ii Compute ..."


def _plain_labels(found: re.Match[str]) -> str:
    kinds = []
    for kind, rest in _ONE_KIND.findall(found[1] or f"{found[2]}{found[3]}"):
        numbers = ",".join(str(int(number)) for number in re.findall(r"\d+", rest) if int(number))
        kinds.append(f"[{'CO' if kind in ('CO', 'C0') else 'BTL '}{numbers}]" if numbers else "")
    return f" {' '.join(filter(None, kinds))} " if any(kinds) else found[0]


def _tidy(text: str) -> str:
    """The marks and labels of a line in the way most papers write them."""
    text = _HALF.sub(lambda found: f"{found[1] or '0'}.5", text)
    for whole in (_IN_ALL, _WITH_EACH, _UNOPENED):
        text = whole.sub(r" [\1]", text)
    text = _TIMES_MARKS.sub(lambda found: f"[{int(found[1]) * int(found[2])}]", text)
    text = _INSIDE.sub(r"\1\2] \1", text)
    if _LABEL_GROUP.search(text):
        text = " ".join(_LABEL_GROUP.sub(_plain_labels, text).split())
    text = _LEVEL_BARE.sub(r"[\1] [CO\2] [BTL \3]", text)
    text = _ZERO.sub(r"\1", text)
    text = _ROMAN_ALONE.sub(lambda found: f"{found[1] + '. ' if found[1] else ''}({found[2]}) ", text)
    text = _LISTED.sub(lambda found: f"[{'+'.join(re.findall(r'[0-9]+', found[1]))}]", text)
    text = _PRODUCT.sub(lambda found: f"[{_sum(found[1] or '') + int(found[2]) * int(found[3]):g}]", text)
    text = _LEVEL_ALONE.sub(r"\1 [BTL \2]", text)
    return _ALL_ALONE.sub(r" [\1] [CO\2] [BTL \3]", text)


INDENT, LIST_INDENT = 28, 14
MARGIN = 90  # Points from the left edge in which the column of the question numbers begins.


@dataclass
class _Node:
    """A question, a lettered part, or a part numbered i, ii, iii."""

    label: str
    choice: bool = False
    # Marks printed for every question of its part of the paper.
    usual_marks: float | None = None
    part: int = 0
    lines: list[Line] = field(default_factory=list)
    marks: float | None = None
    printed: list[tuple[float, bool]] = field(
        default_factory=list
    )  # Each number, and if a course outcome is beside it.
    listed: bool = False  # Whether it holds a numbered list of its own.
    parts: list["_Node"] = field(default_factory=list)

    def walk(self) -> Iterator["_Node"]:
        yield self
        for part in self.parts:
            yield from part.walk()

    def every_line(self) -> list[Line]:
        return [line for node in self.walk() for line in node.lines]

    def deepest(self) -> "_Node":
        return self.parts[-1].deepest() if self.parts else self


def _sum(numbers: str) -> float:
    return sum(map(float, re.findall(r"\d+(?:\.\d)?", numbers)))


def _total(printed: list[tuple[float, bool]], way: str) -> float:
    """A question can carry marks after each of its steps, and their total besides. The total is the largest number,
    or the one beside the course outcome, or there is none."""
    if way == "sum":
        return sum(marks for marks, _ in printed)
    labelled = [] if way == "largest" else [marks for marks, beside_outcome in printed if beside_outcome]
    numbers = labelled or [marks for marks, _ in printed]
    return max(numbers) if len(numbers) > 2 and 2 * max(numbers) == sum(numbers) else sum(numbers)


def _marked(text: str, bare: bool = True) -> tuple[str, float | None]:
    """The text without the marks and labels at its end, and the marks. "Bare" marks stand there without brackets."""
    if bare and (found := _LABELLED_MARKS.search(text)):
        return text[: found.start()].rstrip(), int(found[1])
    labelled = False
    marks: float | None = None
    for _ in range(3):
        if found := _LABELLED.search(text):
            text, labelled = text[: found.start()].rstrip(), True
        if marks is None and (found := _MARKS.search(text)):
            text, marks = text[: found.start()].rstrip(), _sum(found[1] or found[2])
        elif marks is None and (found := _GLUED.search(text)):
            text, marks = text[: found.start()].rstrip(), int(found[1])
        elif (
            bare
            and marks is None
            and labelled
            and (found := re.search(r"(?:^|(?<![=+\-\u2212*/<>,])\s)([1-9]\d?)$", text))
        ):
            text, marks = text[: found.start()].rstrip(), int(found[1])
    return text, marks


def _pattern(text: str) -> str:
    return re.sub(r"\d+", "#", text)


def _is_worth(text: str) -> bool:
    """Marks that stand at the edge of a page repeat as well, but belong to the questions."""
    return re.search(r"\(\d+ marks?\)", text, re.IGNORECASE) is not None or bool(
        _LABELLED.search(text) and _marked(text)[1] is not None
    )


def _running_heads(pages: PaperPages) -> set[str]:
    """Text repeated at the edge of several pages, such as the course code in a footer."""
    seen: dict[str, set[int]] = {}
    for line in pages.lines:
        height = pages.heights[line.page - 1] if pages.heights else 0
        if height and not _is_worth(line.text) and (line.box[3] < 0.09 * height or line.box[1] > 0.91 * height):
            seen.setdefault(_pattern(line.text), set()).add(line.page)
    return {text for text, where in seen.items() if len(where) > 1}


def _next_letter(parts: list[_Node]) -> str:
    return chr(ord(parts[-1].label) + 1) if parts else "a"


class _Reader:
    """Goes through the lines once. A label counts only when it continues the sequence, so a numbered list inside a
    question does not split it."""

    def __init__(self, way: str) -> None:
        self.way = way
        self.questions: list[_Node] = []
        self.header: list[str] = []
        self.usual_marks: float | None = None
        self.part = 0
        self.left = 0.0  # Where the first question begins.
        self.sums: dict[int, tuple[int, float]] = {}  # "5 x 12 = 60" above a part, as it is printed.
        self.totals: dict[int, int] = {}  # "Multiple choice questions (25 marks)", for all of them together.
        self.new_part = False
        self.after_or = False
        self.closed = False
        self.alone = False  # Whether the numbers stand alone in their column.
        self.lettered_q = False  # Whether the questions are written "Q1", so a bare number is something else.

    def read(self, line: Line) -> None:
        text = _tidy(line.text.strip())
        if _CLOSING.match(text):
            self.closed = True
            return
        if _SET.match(text):
            self.usual_marks, self.new_part, self.closed = None, True, False
            if not self.questions:
                self.header.append(text)
            return
        # Bold digits in formulas are characters of their own.
        shown = unicodedata.normalize("NFKC", text)
        times = _TIMES.search(shown)
        if times is None and (lost := _TIMES_LOST.search(shown)) and int(lost[1]) * int(lost[2]) == int(lost[3]):
            times = lost
        if times is None and not _NUMBER.match(text) and (whole := _SECTION.match(shown)):
            self.usual_marks, self.new_part, self.closed = None, True, False
            self.part += 1
            self.totals[self.part] = int(whole[1])
            return
        if _PART.match(text) or (times and len(text) < 60 and not _NUMBER.match(text)):
            right = times is not None and int(times[1]) * float(times[2]) == int(times[3])
            self.usual_marks, self.new_part = float(times[2]) if times and right else None, True
            self.part += 1
            if times and right:
                self.sums[self.part] = (int(times[1]), float(times[2]))
            self.closed = False
            return
        if self.closed:
            return
        if each := _EACH.search(text):
            self.usual_marks = _WORDS.get(each[1].lower()) or int(each[1])
        if _OR.match(text):
            self.after_or = bool(self.questions)
            return
        if (
            _START.match(text)
            and len(self.questions) <= 8
            and not any(question.usual_marks for question in self.questions)
            and not any(node.marks is not None for question in self.questions for node in question.walk())
        ):
            self.header += [line.text for question in self.questions for line in question.every_line()]
            self.questions.clear()  # What was numbered so far were the rules of the exam.
            return
        if (found := _ALONE.match(text)) and self._starts_alone(int(found[1]), found[2], line):
            if not self.questions:
                self.left = line.box[0]
            self._add(self.questions, found[1])
            self.alone, self.new_part, text = True, False, found[2]
            if not text:
                return
        elif _NOISE.match(text):
            return
        else:
            text = self._question(self._without_number(text, line), line.box[0])
        if not self.questions:
            self.header.append(text)
            return
        text = self._letter(text)
        text = self._roman(text)
        question = self.questions[-1]
        node = question.deepest()
        # Where the marks are printed above the part, a loose number belongs to a formula.
        text, marks = _marked(text, bare=node.usual_marks is None)
        if marks is not None:
            # "b. Name the states. (3) [6]" ends with the marks of the part and then those of the question.
            shorter, own = _marked(text)
            before = [given for inner in question.walk() for given, _ in inner.printed]
            if own is not None and own + sum(before) == marks:
                text, marks = shorter, own
            elif len(before) > 1 and node.marks is not None and sum(before) == marks:
                marks = 0
            node.printed.append((marks, _LABELLED.search(_tidy(line.text.strip())) is not None))
            node.marks = _total(node.printed, self.way)
        node.lines.append(Line(text, line.page, line.box, line.confidence))

    def _without_number(self, text: str, line: Line) -> str:
        """ "1b. ..." as "b. ..." once question 1 has begun, and "1a. ..." as "1. a. ..."."""
        if not (found := _WITH_LETTER.match(text)):
            return text
        letter, number = (found[2] or found[3]).lower(), int(found[1])
        current = self.questions[-1] if self.questions else None
        if current and int(current.label) == number and letter == _next_letter(current.parts):
            return f"{letter}. {found[4]}"
        return f"{number}. {letter}. {found[4]}" if letter == "a" else text

    def _add(self, siblings: list[_Node], label: str) -> None:
        siblings.append(_Node(label, self.after_or, self.usual_marks, self.part))
        self.after_or = False

    def _starts_alone(self, value: int, rest: str, line: Line) -> bool:
        if self.questions and not self.alone:
            return False
        number = int(self.questions[-1].label) if self.questions else 0
        if value != number + 1 and not (self.after_or and value == number):
            return False
        # Numbers in a table stand further in. "2 [6][CO1]" can only be a question.
        labelled = bool(rest) and _marked(f" {rest}")[1] is not None
        return labelled or (0 < line.box[2] and line.box[0] < MARGIN)

    def finish(self) -> None:
        """Which number of "5 x 12" is the marks shows only when the questions of the part are counted."""
        for part, (first, second) in self.sums.items():
            mine = [question for question in self.questions if question.part == part]
            if first != second and len(mine) == second:
                for question in mine:
                    if question.usual_marks == second:
                        question.usual_marks = first
        for part, total in self.totals.items():
            mine = [question for question in self.questions if question.part == part]
            if mine and total % len(mine) == 0 and not any(node.printed for one in mine for node in one.walk()):
                for question in mine:
                    question.usual_marks = total // len(mine)

    def _question(self, text: str, left: float = 0) -> str:
        if not self.questions:
            text = _MISREAD_ONE.sub("1. ", text)
        found = _NUMBER.match(text) or _BARE_NUMBER.match(text)
        if not found:
            return text
        with_q = text.lstrip()[:1] in "Qq"
        if self.lettered_q and not with_q:
            return text
        value, rest = int(found[1]), found[2]
        in_column = self.usual_marks is not None and abs(left - self.left) < 2 and _NUMBER.match(text) is not None
        if self.questions and not in_column and re.match(r"[a-z]{2}", rest):
            return text  # "... from (0,\n3) to (2, 3)" goes on with a sentence.
        current = self.questions[-1] if self.questions else None
        number = int(current.label) if current else 0
        if self.after_or and value == number and current and current.parts and _LETTER.match(rest):
            return rest  # "11. a) ... OR 11. b) ..." is one question.
        only_rules = _only_rules(self.questions)
        restarts = value == 1 and number > 0 and (self.new_part or only_rules)
        skips = self.new_part and number < value <= number + 10
        # One number can be lost in a scan.
        missed = current is not None and value == number + 2 and _NUMBER.match(text) is not None
        if current and value == 1 and not restarts:
            current.listed = True
        if not (value == number + 1 or missed or (self.after_or and value == number) or restarts or skips):
            return text
        if restarts and only_rules:
            self.questions.clear()
        # A numbered list or a table inside a question stands further in than the questions do.
        if current and left > self.left + (LIST_INDENT if current.listed else INDENT):
            return text
        if not self.questions:
            self.left = left
        self.new_part = False
        self.lettered_q = with_q and (self.lettered_q or not self.questions or restarts)
        self._add(self.questions, str(value))
        return rest

    def _letter(self, text: str) -> str:
        parts, found = self.questions[-1].parts, _LETTER.match(text)
        if not found or (parts and parts[-1].label.startswith("(")):
            return text
        label = (found[1] or found[2]).lower()
        if label != _next_letter(parts):
            return text
        self._add(parts, label)
        return found[3]

    def _roman(self, text: str) -> str:
        found = _ROMAN.match(text)
        if not found:
            return text
        question = self.questions[-1]
        lettered = question.parts and not question.parts[-1].label.startswith("(")
        parts = question.parts[-1].parts if lettered else question.parts
        if f"({found[1] or found[2]})" != f"({_ROMANS[min(len(parts), len(_ROMANS) - 1)]})":
            return text
        self._add(parts, f"({found[1] or found[2]})")
        return found[3]


def _only_rules(questions: list[_Node]) -> bool:
    """Numbered instructions at the top of a paper look like questions until the real first one comes."""
    return 0 < len(questions) <= 8 and all(
        question.marks is None and _RULE.search(words := _text(question.every_line())) and len(words.split()) < 40
        for question in questions
    )


def _text(lines: Iterable[Line]) -> str:
    joined = " ".join(line.text for line in lines)
    return " ".join(re.sub(r"(?<=[a-z])-\s+(?=[a-z])", "", joined).split())


def _separate(parts: list[_Node]) -> bool:
    """Parts are questions of their own when they carry marks or are alternatives. Otherwise they are a list, or the
    options of a multiple choice question."""
    marked = sum(any(node.marks is not None for node in part.walk()) for part in parts)
    return any(part.choice for part in parts) or marked >= 2


def _joined(node: _Node) -> list[Line]:
    """Everything a question says, with the labels of the parts that stay inside it."""
    lines = []
    for inner in node.walk():
        shown = "" if inner is node else inner.label if inner.label.startswith("(") else f"({inner.label})"
        lines += [
            Line(f"{shown} {line.text}" if shown and index == 0 else line.text, line.page)
            for index, line in enumerate(inner.lines)
        ]
    return lines


@dataclass
class _Piece:
    """One question as a student would look for it."""

    number: str
    node: _Node
    label: str | None
    before: list[Line]  # Words printed above the parts, which each part needs to be understood.
    choice: bool
    marks: float | None

    @property
    def text(self) -> str:
        return _text([*self.before, *_joined(self.node)])


def _complete(node: _Node) -> None:
    """When the total is printed and the marks of one part are missing, they are what is left."""
    for part in node.parts:
        _complete(part)
    open_parts = [part for part in node.parts if all(inner.marks is None for inner in part.walk())]
    if node.marks is None or len(open_parts) != 1 or any(part.choice for part in node.parts):
        return
    rest = node.marks - sum(_worth(part) for part in node.parts)
    if rest > 0:
        open_parts[0].marks = rest


def _worth(node: _Node) -> float:
    return max(node.marks or 0, sum(_worth(part) for part in node.parts))


def _pieces(question: _Node, way: str) -> list[_Piece]:
    def marks_of(node: _Node) -> float | None:
        return next((inner.marks for inner in reversed(list(node.walk())) if inner.marks is not None), None)

    # Marks on numbered steps above the parts would be lost if only the parts were kept.
    marked_steps = len(question.printed) > 1 and all(beside_outcome for _, beside_outcome in question.printed)
    if marked_steps or not _separate(question.parts):
        if question.usual_marks is not None:
            # "Part A (10 x 6 = 60)" holds for all of them, whatever looks like marks in a formula.
            return [_Piece(question.label, question, None, [], question.choice, question.usual_marks)]
        given = [printed for node in question.walk() for printed in node.printed]
        marks = _total(given, way) if given else question.marks
        return [
            _Piece(
                question.label,
                question,
                None,
                [],
                question.choice,
                marks if marks is not None else question.usual_marks,
            )
        ]
    _complete(question)
    # Each side of an OR is worth the full marks.
    either = any(part.choice for part in question.parts)
    full = (question.marks if question.marks is not None else question.usual_marks) if either else None
    pieces = []
    for part in question.parts:
        choice = question.choice or part.choice
        if _separate(part.parts):
            above = [*question.lines, *part.lines]
            pieces += [
                _Piece(question.label, inner, part.label + inner.label, above, choice or inner.choice, marks_of(inner))
                for inner in part.parts
            ]
        else:
            marks = marks_of(part)
            pieces.append(
                _Piece(question.label, part, part.label, question.lines, choice, marks if marks is not None else full)
            )
    return pieces


def _region(own: list[Line], figures: list[Box], below: float | None, from_top: bool = False) -> tuple[Box, bool]:
    """The band of the page from the first line of a question to its last line or picture, and whether it has one."""
    boxes = [line.box for line in own if line.page == own[0].page]
    top, limit = min(box[1] for box in boxes), below if below is not None else float("inf")
    drawn = [box for box in figures if (from_top or box[1] >= top - 4) and box[3] <= limit + 4]
    boxes += drawn
    left, right, bottom = min(b[0] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
    region = (max(left - 10, 0), max(min(box[1] for box in boxes) - 6, 0), right + 10, bottom + 6)
    return (round(region[0], 1), round(region[1], 1), round(region[2], 1), round(region[3], 1)), bool(drawn)


SIDES = ("x0", "y0", "x1", "y1")


def _over_the_page(own: list[Line], after: list[_Piece], pages: PaperPages) -> tuple[list[dict[str, float]], bool]:
    """Where a question goes on after its first page, and whether there is a picture."""
    rest, drawn = [], False
    for page in sorted({line.page for line in own} - {own[0].page}):
        lines = [line for line in own if line.page == page]
        last = max(line.box[3] for line in lines)
        starts = [line.box[1] for piece in after for line in piece.node.every_line()[:1] if line.page == page]
        below = min((top for top in starts if top >= last - 2), default=None)
        box, more = _region(lines, pages.figures.get(page, []), below, from_top=True)
        rest.append({"page": page, **dict(zip(SIDES, box, strict=True))})
        drawn = drawn or more
    return rest, drawn


# What a set says before its first question, when it is one exercise with a story instead of separate questions.
STORY_WORDS = 12
_WORTH = re.compile(r"[\[(](?:[\d\s*x\u00d7]*=)?\s*(\d{1,2})\s*marks?\s*[\])]|\[(\d{1,2})\]", re.IGNORECASE)


def _sets(lines: list[Line]) -> tuple[list[_Piece], list[str]] | None:
    """A lab paper whose sets each tell one story and ask for work on it. Every set is one question."""
    found: list[tuple[str, list[Line]]] = []
    header: list[str] = []
    closed = False
    for line in lines:
        text = line.text.strip()
        if named := _SET.match(text):
            if not found:
                header.append(text)
            found.append((named[1].upper(), []))
            closed = False
        elif _CLOSING.match(text):
            closed = True
        elif not found:
            header.append(text)
        elif not closed and not _NOISE.match(text):
            found[-1][1].append(line)
    if not found:
        return None
    for _, own in found:
        first = next((index for index, line in enumerate(own) if _NUMBER.match(line.text.strip())), len(own))
        if len(_text(own[:first]).split()) < STORY_WORDS:
            return None
    pieces = []
    for name, own in found:
        worth = [int(one or other) for one, other in _WORTH.findall(_text(own))]
        pieces.append(_Piece(f"Set {name}", _Node(name, lines=own), None, [], False, sum(worth) or None))
    return pieces, header


_MAXIMUM = re.compile(r"\bmax(?:imum|\.)?\s*(?:marks)?\W{0,4}(\d{2,3})\b", re.IGNORECASE)


def printed_maximum(lines: list[Line]) -> int | None:
    return next((int(found[1]) for line in lines[:40] if (found := _MAXIMUM.search(line.text))), None)


def _read(lines: list[Line]) -> tuple[list[_Piece], list[str]]:
    """Papers print marks in several ways, and the right reading is the one that adds up to the maximum of the paper."""
    maximum = printed_maximum(lines)
    readings = []
    for way in ("largest", "outcome", "sum"):
        reader = _Reader(way)
        for line in lines:
            reader.read(line)
        reader.finish()
        pieces = [piece for question in reader.questions for piece in _pieces(question, way) if piece.node.every_line()]
        readings.append((pieces, reader.header))
        if maximum is None or sum(piece.marks or 0 for piece in pieces) == maximum:
            return readings[-1]
    return min(readings, key=lambda reading: abs(sum(piece.marks or 0 for piece in reading[0]) - (maximum or 0)))


_OPEN_LABEL = re.compile(r"[\[(]\s*(?:(?:CO|BTL)[^\])]*|\d{1,2}\s*)$")
_LABEL_REST = re.compile(r"^\s*(?:BTL|CO|Level|[Mm]arks?|M)?[\d\s,&-]{0,8}[\])](?:\s*[\[(]\s*(?:CO|BTL)[^\])]*[\])])*")


def _rejoined(lines: list[Line]) -> list[Line]:
    """Marks that were broken over two lines, "[8" and "Marks]", come together again."""
    found: list[Line] = []
    for line in lines:
        if found and re.match(r"\s*-?\s*marks?\s*[\])]", line.text, re.IGNORECASE):
            before = found[-1]
            if cut := re.search(r"\s*[\[(]\s*[\d\s+.]{1,12}-?\s*$", before.text):
                found[-1] = Line(before.text[: cut.start()], before.page, before.box, before.confidence)
                line = Line(f"{cut[0].strip()} {line.text.strip()}", line.page, line.box, line.confidence)
        elif found and _OPEN_LABEL.search(found[-1].text) and (rest := _LABEL_REST.match(line.text)):
            before = found[-1]
            found[-1] = Line(f"{before.text} {rest[0].strip()}", before.page, before.box, before.confidence)
            line = Line(line.text[rest.end() :], line.page, line.box, line.confidence)
            if not line.text.strip():
                continue
        found.append(line)
    return found


def split_paper(pages: PaperPages) -> tuple[list[dict[str, Any]], list[str]]:
    """The questions in printed order, and the lines above the first one."""
    heads = _running_heads(pages)
    lines = [line for line in pages.lines if line.text.strip() and _pattern(line.text) not in heads]
    lines = _rejoined(lines)
    closing = [line for line in lines if _CLOSING.match(line.text.strip())]
    pieces, header = _sets(lines) or _read(lines)
    pieces = [piece for piece in pieces if re.search(r"[A-Za-z]{2}|[\u0900-\u0dff]", piece.text)]
    found: list[dict[str, Any]] = []
    for position, piece in enumerate(pieces):
        # The words above the parts belong to the picture of each part.
        own = [*piece.before, *piece.node.every_line()]
        page = own[0].page
        box, drawn = None, False
        rest: list[dict[str, float]] = []
        if pages.heights:
            last = max(line.box[3] for line in own if line.page == page)
            later = [
                line.box[1]
                for other in pieces[position + 1 :]
                for line in other.node.every_line()[:1]
                if line.page == page and line.box[1] >= last - 2
            ]
            # The table of marks after the last question is no figure of it.
            later += [line.box[1] for line in closing if line.page == page and line.box[1] >= last - 2]
            box, drawn = _region(own, pages.figures.get(page, []), min(later, default=None))
            rest, more = _over_the_page(own, pieces[position + 1 :], pages)
            drawn = drawn or more
        sure = [line.confidence for line in own if line.confidence is not None]
        found.append(
            {
                "question_number": piece.number,
                "sub_question": piece.label,
                "question_text": piece.text,
                "marks": None if piece.marks is None else int(piece.marks + 0.5),
                "exact_marks": piece.marks,
                "is_or_alternative": piece.choice,
                "has_diagram": drawn or _FIGURE_WORDS.search(piece.text) is not None,
                "page_number": page,
                "bbox": {**dict(zip(SIDES, box, strict=True)), **({"rest": rest} if rest else {})} if box else None,
                "ocr_confidence": round(sum(sure) / len(sure), 1) if sure else None,
            }
        )
    return found, header
