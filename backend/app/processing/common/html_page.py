"""Main content of an institutional web page: readable text and links with their context."""
from dataclasses import dataclass, field
from html.parser import HTMLParser
import re

from app.processing.common.tables import Row, table_lines

_VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col", "area", "embed", "track", "param", "base"}
_BLOCK = {"p", "div", "li", "ul", "ol", "tr", "section", "article", "blockquote", "dt", "dd"}
_HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}
_SKIP = {"script", "style", "noscript", "iframe", "object", "form"}
# Link words that say nothing about the file.
_BUTTON = re.compile(r"\b(?:new\s+)?download\b\s*[\u00bb\u203a>]*", re.I)
_CLICK = re.compile(r"\s*-?\s*\(?\bclick\s+here\b\)?", re.I)
_VAGUE = re.compile(r"^(new|download|click\s*here|here|view|open|link|pdf|file|read\s*more|more|details?)*$", re.I)


@dataclass
class PageLink:
    href: str
    text: str
    # Nearest heading, then the row and column headings when the link sits in a table.
    context: tuple[str, ...] = ()

    @property
    def parts(self) -> tuple[str, ...]:
        parts: list[str] = []
        for part in (_CLICK.sub("", part).strip() for part in (*self.context, self.text)):
            if part not in parts and not _VAGUE.match(re.sub(r"[^A-Za-z0-9]", "", part)):
                parts.append(part)
        return tuple(parts)

    @property
    def title(self) -> str:
        return " \u00b7 ".join(self.parts)


@dataclass
class HtmlPage:
    title: str = ""
    lines: list[str] = field(default_factory=list)
    links: list[PageLink] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def _tidy(value: str) -> str:
    return " ".join(value.replace("\ufffd", " ").replace("\xa0", " ").split())


class _Reader(HTMLParser):
    """Reads only elements whose class contains `marker`, the site's content region."""

    def __init__(self, marker: str) -> None:
        super().__init__(convert_charrefs=True)
        self.page, self.marker = HtmlPage(), marker
        self._depth = 0
        self._skip = 0
        self._in_title = False
        self._buffer: list[str] = []
        self._heading: str | None = None
        self._section = ""
        self._href: str | None = None
        self._link: list[str] = []
        self._tables = 0
        self._rows: list[Row] = []
        self._cell: list[str] | None = None
        self._spans: tuple[int, int] = (1, 1)
        self._carry: dict[int, tuple[int, str]] = {}
        self._table_links: list[tuple[int, int, PageLink]] = []

    def _flush(self) -> str:
        line, self._buffer = _tidy("".join(self._buffer)), []
        if line and self._depth and self._cell is None:
            self.page.lines.append(line)
        return line

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "title":
            self._in_title = True
        if not self._depth:
            if self.marker in (values.get("class") or "").split() and tag not in _VOID:
                self._depth = 1
            return
        if tag not in _VOID:
            self._depth += 1
        if tag in _SKIP:
            self._skip += 1
        if self._skip:
            return
        if tag == "br" and self._cell is not None:
            self._cell.append(" ")
        if self._cell is None and (tag in _BLOCK or tag in _HEADING or tag in {"br", "table"}):
            self._flush()
        if tag in _HEADING:
            self._heading = tag
        elif tag == "a":
            self._href, self._link = values.get("href"), []
        elif tag == "table":
            self._tables += 1
            if self._tables == 1:
                self._rows, self._carry, self._table_links = [], {}, []
        elif self._tables == 1 and tag == "tr":
            self._rows.append([])
            self._take_carried()
        elif self._tables == 1 and tag in {"td", "th"} and self._rows:
            self._cell = []
            self._spans = tuple(int(value) if (value := str(values.get(name) or "1")).isdigit() else 1 for name in ("colspan", "rowspan"))

    def _take_carried(self) -> None:
        row = self._rows[-1]
        while (carried := self._carry.get(len(row))) and carried[0] > 0:
            self._carry[len(row)] = (carried[0] - 1, carried[1])
            row.append(carried[1])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if not self._depth or tag in _VOID:
            return
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif not self._skip:
            self._close(tag)
        self._depth -= 1
        if not self._depth:
            self._flush()

    def _close(self, tag: str) -> None:
        if tag in _HEADING and self._heading:
            text = self._flush() if self._cell is None else ""
            self._section, self._heading = text or self._section, None
        elif tag == "a" and self._href:
            link = PageLink(self._href, _tidy("".join(self._link)), (self._section,) if self._section else ())
            if self._cell is not None and self._rows:
                self._table_links.append((len(self._rows) - 1, len(self._rows[-1]), link))
            self.page.links.append(link)
            self._href = None
        elif tag in {"td", "th"} and self._cell is not None and self._tables == 1:
            text, row = _tidy("".join(self._cell)), self._rows[-1]
            wide, tall = min(self._spans[0], 50), min(self._spans[1], 200)
            for offset in range(wide):
                if tall > 1:
                    self._carry[len(row)] = (tall - 1, text)
                row.append(text if offset == 0 else None)
            self._cell = None
            self._take_carried()
        elif tag == "table" and self._tables:
            self._tables -= 1
            if not self._tables:
                self._finish_table()
        elif tag in _BLOCK and self._cell is None:
            self._flush()

    def _finish_table(self) -> None:
        width = max(map(len, self._rows), default=0)
        rows = [row + [""] * (width - len(row)) for row in self._rows]
        # A cell that is itself a link names its own file, not its neighbours.
        linked = {(row_index, column) for row_index, column, _ in self._table_links}
        for row_index, column, link in self._table_links:
            if row_index and column:
                around = ("" if (row_index, 0) in linked else _tidy(rows[row_index][0] or ""),
                          _tidy(rows[0][column] or "") if column < width and (0, column) not in linked else "")
                link.context += tuple(part for part in around if part and part != link.text)
        # A download button says only that the file exists.
        self.page.lines += table_lines([[_BUTTON.sub("published", cell) if cell else cell for cell in row] for row in rows])

    def handle_data(self, data):
        if self._in_title and not self.page.title:
            self.page.title = _tidy(data).split(" | ")[0].strip()
        if not self._depth or self._skip:
            return
        if self._href is not None:
            self._link.append(data)
        (self._buffer if self._cell is None else self._cell).append(data)


def read_page(html: str, marker: str) -> HtmlPage:
    reader = _Reader(marker)
    reader.feed(html)
    reader.close()
    return reader.page
