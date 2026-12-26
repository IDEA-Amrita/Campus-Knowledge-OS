"""Splits a question paper into its questions, with marks, OR choices and the region of the page each one fills."""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from app.processing.pyq.lines import Box, Line, PaperPages

# Punched holes and dust in front of a number are read as dots.
_NUMBER = re.compile(
    r"^[\s\u2022\u00b7*~]*(?:Q(?:uestion)?\s*\.?\s*(?:No\s*\.?\s*)?)?(\d{1,2})\s*[.):]\s*,?\s*(.*)$", re.IGNORECASE
)
_MISREAD_ONE = re.compile(r"^\s*[Il]\s*\.\s+(?=[A-Z])")
_BARE_NUMBER = re.compile(r"^\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,2})\s+((?:\(?[a-h]\s*[).]\s*)?[A-Z(\"\u201c].*)$")
_LETTER = re.compile(r"^\s*(?:\(\s*([a-h])\s*\)|([a-h])\s*(?:[).](?=\s)|\)(?=[A-Z])))\s*(.*)$")
_ROMAN = re.compile(r"^\s*(?:\(\s*(i{1,3}|iv|vi{0,3}|ix|x)\s*\)|(i{1,3}|iv|vi{0,3}|ix|x)\s*[).](?=\s))\s*(.*)$")
_ROMANS = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
_OR = re.compile(r"^\W*OR\W*$")
# Lab papers come in sets, each with its own questions.
_SET = re.compile(r"^(?:.{0,40}[(\s])?set\s*[-\u2013\u2014:]?\s*(\d{1,2}|[a-f])\s*\)?\W*$", re.IGNORECASE)
_PART = re.compile(r"^\s*(?:part|section)\s*[-\u2013\u2014:]?\s*(?:[a-e]|i{1,3}|iv|v|\d)\b", re.IGNORECASE)
_NOISE = re.compile(
    r"^\s*(?:(?:R\s+)?page\s*\d+(?:\s*of\s*\d+)?|R|\d+\s*/\s*\d+|-?\s*\d{1,2}\s*-?|[*_\-\u2013\u2014=\s.]+|p\.?\s?t\.?\s?o\.?"
    r"|answer\s+(?:all|any)\b.*|\(?\s*(?:turn over|contd\.?.*)\s*\)?|\W*end of (?:question )?paper\W*|roll\s*no.*"
    r"|marks?|q\.?\s*no\.?.*marks.*)\s*$",
    re.IGNORECASE,
)
# Tables printed after the questions, such as the marks for each course outcome.
_CLOSING = re.compile(
    r"^\W*(?:course\s+outcomes?\s*/\s*bloom.*|co\s+marks\s+btl\s+marks|bloom.?s\s+taxonomy\s+levels?\b.*"
    r"|(?:evaluation\s+scheme|rubrics?)\W*)$",
    re.IGNORECASE,
)
_TIMES = re.compile(r"\b(\d{1,2})\s*[xX\u00d7*]\s*(\d{1,2})\s*=\s*(\d{1,3})\b")
_EACH = re.compile(r"\beach\s+(?:question\s+)?carr(?:y|ies)\s+(\d{1,2})\s*marks?", re.IGNORECASE)
# Course outcome and Bloom level labels, such as [CO1] [BTL3], stand beside the marks.
_KIND = r"(?:CO|BTL|BLT|BT|BL|PO|K|L)"
_LABEL = rf"[\[(]?\s*\b{_KIND}\s*[-:]?\s*\d{{1,2}}(?:\s*[,/&]\s*{_KIND}?\s*\d{{1,2}})*\s*[\])]?"
_LABELLED = re.compile(rf"(?:^|\s|(?<=[\])]))(?:{_LABEL}[\s,;|]*)+$")
_LABELLED_MARKS = re.compile(rf"(?:^|\s)(?:{_LABEL}[\s,;|]*)+\s(\d{{1,2}})$")
_MARKS = re.compile(
    r"(?:^|\s)(?:[\[(]\s*(\d{1,2}(?:\s*\+\s*\d{1,2})*)\s*(?i:m|marks?)?\.?\s*[\])]|(\d{1,2})\s*(?:M|[Mm]arks?))\s*$"
)
_RULE = re.compile(
    r"\b(?:answer|candidates?|permitted|calculators?|assume|write (?:your|the)|allowed|instructions?)\b", re.I
)
_FIGURE_WORDS = re.compile(
    r"\b(?:shown|given|depicted)\s+(?:in\s+(?:the\s+)?)?(?:below|above|fig(?:ure)?)\b|\bfig(?:ure)?\s*\.?\s*\d"
    r"|\b(?:following|above)\s+(?:figure|graph|circuit|tree|diagram|table|network|automaton)\b",
    re.IGNORECASE,
)


@dataclass
class _Node:
    """A question, a lettered part, or a part numbered i, ii, iii."""

    label: str
    choice: bool = False
    # Marks printed for every question of its part of the paper.
    usual_marks: int | None = None
    lines: list[Line] = field(default_factory=list)
    marks: int | None = None
    parts: list["_Node"] = field(default_factory=list)

    def walk(self) -> Iterator["_Node"]:
        yield self
        for part in self.parts:
            yield from part.walk()

    def every_line(self) -> list[Line]:
        return [line for node in self.walk() for line in node.lines]

    def deepest(self) -> "_Node":
        return self.parts[-1].deepest() if self.parts else self


def _marked(text: str) -> tuple[str, int | None]:
    """The text without the marks and labels at its end, and the marks."""
    if found := _LABELLED_MARKS.search(text):
        return text[: found.start()].rstrip(), int(found[1])
    labelled, marks = False, None
    for _ in range(3):
        if found := _LABELLED.search(text):
            text, labelled = text[: found.start()].rstrip(), True
        if marks is None and (found := _MARKS.search(text)):
            text, marks = text[: found.start()].rstrip(), sum(map(int, re.findall(r"\d+", found[1] or found[2])))
        elif marks is None and labelled and (found := re.search(r"\s(\d{1,2})$", text)):
            text, marks = text[: found.start()].rstrip(), int(found[1])
    return text, marks


def _pattern(text: str) -> str:
    return re.sub(r"\d+", "#", text)


def _running_heads(pages: PaperPages) -> set[str]:
    """Text repeated at the edge of several pages, such as the course code in a footer."""
    seen: dict[str, set[int]] = {}
    for line in pages.lines:
        height = pages.heights[line.page - 1] if pages.heights else 0
        if (
            height
            and not re.search(r"\(\d+ marks?\)", line.text, re.IGNORECASE)
            and (line.box[3] < 0.09 * height or line.box[1] > 0.91 * height)
        ):
            seen.setdefault(_pattern(line.text), set()).add(line.page)
    return {text for text, where in seen.items() if len(where) > 1}


def _next_letter(parts: list[_Node]) -> str:
    return chr(ord(parts[-1].label) + 1) if parts else "a"


class _Reader:
    """Goes through the lines once. A label counts only when it continues the sequence, so a numbered list inside a
    question does not split it."""

    def __init__(self) -> None:
        self.questions: list[_Node] = []
        self.header: list[str] = []
        self.usual_marks: int | None = None
        self.new_part = False
        self.after_or = False
        self.closed = False
        self.lettered_q = False  # Whether the questions are written "Q1", so a bare number is something else.

    def read(self, line: Line) -> None:
        text = line.text.strip()
        if _CLOSING.match(text):
            self.closed = True
            return
        if _SET.match(text):
            self.usual_marks, self.new_part, self.closed = None, True, False
            if not self.questions:
                self.header.append(text)
            return
        times = _TIMES.search(text)
        if _PART.match(text) or (times and len(text) < 60 and not _NUMBER.match(text)):
            right = times is not None and int(times[1]) * int(times[2]) == int(times[3])
            self.usual_marks, self.new_part = int(times[2]) if times and right else None, True
            self.closed = False
            return
        if self.closed:
            return
        if each := _EACH.search(text):
            self.usual_marks = int(each[1])
        if _OR.match(text):
            self.after_or = bool(self.questions)
            return
        if _NOISE.match(text):
            return
        text = self._question(text)
        if not self.questions:
            self.header.append(text)
            return
        text = self._letter(text)
        text = self._roman(text)
        node = self.questions[-1].deepest()
        text, marks = _marked(text)
        if marks is not None:  # A question can carry marks after each of its steps.
            node.marks = marks + (node.marks or 0)
        node.lines.append(Line(text, line.page, line.box, line.confidence))

    def _add(self, siblings: list[_Node], label: str) -> None:
        siblings.append(_Node(label, self.after_or, self.usual_marks))
        self.after_or = False

    def _question(self, text: str) -> str:
        if not self.questions:
            text = _MISREAD_ONE.sub("1. ", text)
        found = _NUMBER.match(text) or _BARE_NUMBER.match(text)
        if not found:
            return text
        with_q = text.lstrip()[:1] in "Qq"
        if self.lettered_q and not with_q:
            return text
        value, rest = int(found[1]), found[2]
        current = self.questions[-1] if self.questions else None
        number = int(current.label) if current else 0
        if self.after_or and value == number and current and current.parts and _LETTER.match(rest):
            return rest  # "11. a) ... OR 11. b) ..." is one question.
        only_rules = _only_rules(self.questions)
        restarts = value == 1 and number > 0 and (self.new_part or only_rules)
        skips = self.new_part and number < value <= number + 10
        # One number can be lost in a scan.
        missed = current is not None and value == number + 2 and _NUMBER.match(text) is not None
        if not (value == number + 1 or missed or (self.after_or and value == number) or restarts or skips):
            return text
        if restarts and only_rules:
            self.questions.clear()
        self.new_part = False
        self.lettered_q = with_q and (self.lettered_q or not self.questions or restarts)
        self._add(self.questions, str(value))
        return rest

    def _letter(self, text: str) -> str:
        parts, found = self.questions[-1].parts, _LETTER.match(text)
        if not found or (parts and parts[-1].label.startswith("(")):
            return text
        label = found[1] or found[2]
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
    marks: int | None

    @property
    def text(self) -> str:
        return _text([*self.before, *_joined(self.node)])


def _pieces(question: _Node) -> list[_Piece]:
    def marks_of(node: _Node) -> int | None:
        return next((inner.marks for inner in reversed(list(node.walk())) if inner.marks is not None), None)

    if not _separate(question.parts):
        given = [node.marks for node in question.walk() if node.marks is not None]
        marks = sum(given) if given else None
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


def _region(own: list[Line], figures: list[Box], below: float | None) -> tuple[Box, bool]:
    """The band of the page from the first line of a question to its last line or picture, and whether it has one."""
    boxes = [line.box for line in own if line.page == own[0].page]
    top, limit = min(box[1] for box in boxes), below if below is not None else float("inf")
    drawn = [box for box in figures if box[1] >= top - 4 and box[3] <= limit + 4]
    boxes += drawn
    left, right, bottom = min(b[0] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)
    region = (max(left - 10, 0), max(top - 6, 0), right + 10, bottom + 6)
    return (round(region[0], 1), round(region[1], 1), round(region[2], 1), round(region[3], 1)), bool(drawn)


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


def split_paper(pages: PaperPages) -> tuple[list[dict[str, Any]], list[str]]:
    """The questions in printed order, and the lines above the first one."""
    reader, heads = _Reader(), _running_heads(pages)
    lines = [line for line in pages.lines if line.text.strip() and _pattern(line.text) not in heads]
    if exercises := _sets(lines):
        pieces, reader.header = exercises
    else:
        for line in lines:
            reader.read(line)
        pieces = [piece for question in reader.questions for piece in _pieces(question) if piece.node.every_line()]
    pieces = [piece for piece in pieces if re.search(r"[A-Za-z]{2}", piece.text)]
    found: list[dict[str, Any]] = []
    for position, piece in enumerate(pieces):
        # The words above the parts belong to the picture of each part.
        own = [*piece.before, *piece.node.every_line()]
        page = own[0].page
        box, drawn = None, False
        if pages.heights:
            last = max(line.box[3] for line in own if line.page == page)
            later = [
                line.box[1]
                for other in pieces[position + 1 :]
                for line in other.node.every_line()[:1]
                if line.page == page and line.box[1] >= last - 2
            ]
            box, drawn = _region(own, pages.figures.get(page, []), min(later, default=None))
        sure = [line.confidence for line in own if line.confidence is not None]
        found.append(
            {
                "question_number": piece.number,
                "sub_question": piece.label,
                "question_text": piece.text,
                "marks": piece.marks,
                "is_or_alternative": piece.choice,
                "has_diagram": drawn or _FIGURE_WORDS.search(piece.text) is not None,
                "page_number": page,
                "bbox": dict(zip(("x0", "y0", "x1", "y1"), box, strict=True)) if box else None,
                "ocr_confidence": round(sum(sure) / len(sure), 1) if sure else None,
            }
        )
    return found, reader.header
