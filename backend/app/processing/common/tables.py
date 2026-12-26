"""Read ruled tables from PDF pages and scans, keeping every cell with its headings."""
from collections import Counter
from dataclasses import dataclass
import re

import pymupdf

GRID_DPI = 100
OCR_DPI = 300
_LEVEL_TOLERANCE = 9  # Rules this close, in grid pixels, are the same rule on a tilted scan.
_INSET = 4
_BREAK = 30
_STACK_POINTS = 2400
_MIN_PRINT_HEIGHT = 19  # At OCR_DPI.
_RULE = bytes(1 if value < 190 else 0 for value in range(256))  # Thin rules are often pale.
_DARK = bytes(1 if value < 150 else 0 for value in range(256))
_THICKEST = 14  # A rule on a tilted scan covers several pixel lines; anything thicker is a block.
_GAP = 3  # Pixels of skew or break allowed inside one ruling line.

_COURSE_CODE = re.compile(r"\b\d{2} ?[A-Z]{3} ?\d{3}\b")
_DATE = re.compile(r"\d{1,2} ?[/.-] ?\d{1,2} ?[/.-] ?\d{2,4}")

_MONTHS = {name[:3].lower(): name for name in ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                                               "October", "November", "December")}
_MONTH_ROW = re.compile(rf"(?:(?P<before>\d{{2}}|20\d{{2}})[- ]+)?(?P<name>(?:{'|'.join(_MONTHS)})[a-z]*)(?:[-,' ]+(?P<after>\d{{2}}|20\d{{2}}))?", re.I)
_DATE_HEADING = re.compile(r"\W*(?:date|day)\b", re.I)

Row = list[str | None]


def _is_heading(cells: list[str]) -> bool:
    """A second table on the page repeats the date heading with its own columns."""
    return len(cells) > 1 and bool(_DATE_HEADING.match(cells[0])) and not re.search(r"\d{2}", cells[0]) and not _is_data(cells)


def _is_data(cells: list[str]) -> bool:
    """A continued table starts with an exam row, which must not become its headings."""
    return any(_COURSE_CODE.search(cell) for cell in cells) or bool(cells and _DATE.match(cells[0]))


def _runs(line: bytes, minimum: int) -> list[tuple[int, int]]:
    return [(match.start(), match.end()) for match in re.finditer(rb"\x01{%d,}" % minimum, line)]


def _segments(lines: list[bytes], minimum: int) -> list[tuple[float, int, int]]:
    """Join runs on neighbouring scan lines into (position, start, end), so a slightly skewed rule stays whole."""
    open_segments: list[list[int]] = []  # first, last, start, end
    done: list[list[int]] = []
    for position, line in enumerate(lines):
        for start, end in _runs(line, minimum):
            for segment in open_segments:
                first, last, low, high = segment
                if position - last <= _GAP and start <= high + _GAP * 4 and end >= low - _GAP * 4:
                    # Shading beside a rule is much shorter than the rule. Joining them would discard both as a block.
                    if low - _GAP <= start and end <= high + _GAP and end - start < (high - low) * 0.5:
                        break
                    if start <= low and high <= end and high - low < (end - start) * 0.5 and last - first > _GAP:
                        continue
                    if last - first > _THICKEST and (start < low - _GAP or end > high + _GAP):
                        continue
                    segment[1], segment[2], segment[3] = position, min(segment[2], start), max(segment[3], end)
                    break
            else:
                open_segments.append([position, position, start, end])
        still = [segment for segment in open_segments if position - segment[1] <= _GAP]
        done += [segment for segment in open_segments if position - segment[1] > _GAP]
        open_segments = still
    # A tall block is shading or a picture, not a rule, and neither are the strips its dots leave inside it.
    done += open_segments
    blocks = [segment for segment in done if segment[1] - segment[0] > _THICKEST]
    return [((first + last) / 2, start, end) for first, last, start, end in done if last - first <= _THICKEST
            and not any(block[0] - _GAP <= first and last <= block[1] + _GAP
                        and min(end, block[3]) - max(start, block[2]) >= (end - start) * 0.75 for block in blocks)]


@dataclass
class _Cell:
    x0: float
    x1: float
    y0: float
    y1: float
    text: str = ""


def _either(first: bytes, second: bytes) -> bytes:
    return (int.from_bytes(first, "big") | int.from_bytes(second, "big")).to_bytes(len(first), "big")


def _rule_pixels(page: pymupdf.Page) -> list[bytes]:
    """The page at GRID_DPI, one byte per pixel. A pixel is dark when any part of it is, so hairline rules survive."""
    scan = page.get_pixmap(dpi=GRID_DPI * 2, colorspace=pymupdf.csGRAY, alpha=False)
    samples, width = scan.samples.translate(_RULE), scan.width // 2 * 2
    lines = []
    for y in range(0, scan.height - 1, 2):
        line = _either(*(samples[at * scan.stride:at * scan.stride + width] for at in (y, y + 1)))
        lines.append(_either(line[::2], line[1::2]))
    return lines


def _print_crosses(lines: list[bytes], x: int) -> bool:
    """Whether a line of print runs over this position, so no column edge can be there."""
    return sum(1 in line[x - 9:x - 3] and 1 in line[x + 4:x + 10] for line in lines) >= 4


def _scan_grid(page: pymupdf.Page) -> list[list[_Cell]]:
    """Cells between ruling lines, row by row. A cell spanning rows appears in each of them."""
    lines = _rule_pixels(page)
    height, width, samples = len(lines), len(lines[0]), b"".join(lines)
    across = _segments(lines, max(width // 30, 25))
    down = _segments([samples[x::width] for x in range(width)], max(height // 45, 18))
    levels: list[list[tuple[float, int, int]]] = []
    for line in sorted(across):
        if levels and line[0] - levels[-1][-1][0] <= _LEVEL_TOLERANCE:
            levels[-1].append(line)
        else:
            levels.append([line])
    # Underlines and stray marks are short; a table rule crosses much of the table.
    widest = max((sum(end - start for _, start, end in level) for level in levels), default=0)
    levels = [level for level in levels if sum(end - start for _, start, end in level) >= widest * 0.15]
    heights = [sum(line[0] for line in level) / len(level) for level in levels]
    known: list[float] = []
    for x in sorted(x for x, _, _ in down):
        if not known or x - known[-1] > _LEVEL_TOLERANCE:
            known.append(x)
    grid: list[list[_Cell]] = []
    for index in range(len(levels) - 1):
        top, bottom = heights[index], heights[index + 1]
        middle = (top + bottom) / 2
        edges: list[float] = []
        # A rule that stops exactly at a known column edge shows the edge is there, even where the scan lost it.
        stops = [x for _, start, end in levels[index] + levels[index + 1] for x in (start, end)]
        restored = [x for x in known if any(abs(x - stop) <= _INSET for stop in stops)
                    and not _print_crosses(lines[int(top) + _LEVEL_TOLERANCE:int(bottom) - _LEVEL_TOLERANCE], int(x))]
        # The outer border has no gaps of its own, so a short break in it is a scan fault.
        for x in known[:1] + known[-1:]:
            beside = [(start, end) for at, start, end in down if abs(at - x) <= _INSET]
            if any(0 < middle - end <= _BREAK for _, end in beside) and any(0 < start - middle <= _BREAK for start, _ in beside):
                restored.append(x)
        for x in sorted([x for x, start, end in down if start <= middle <= end] + restored):
            if not edges or x - edges[-1] > _LEVEL_TOLERANCE:
                edges.append(x)
        row: list[_Cell] = []
        for x0, x1 in zip(edges, edges[1:]):
            ruled = sum(max(0, min(end, x1) - max(start, x0)) for _, start, end in levels[index]) >= (x1 - x0) * 0.15
            above = next((cell for cell in grid[-1] if abs(cell.x0 - x0) <= _LEVEL_TOLERANCE and abs(cell.x1 - x1) <= _LEVEL_TOLERANCE),
                         None) if grid and not ruled else None
            if above is not None:
                above.y1 = bottom
                row.append(above)
            else:
                row.append(_Cell(x0, x1, top, bottom))
        if row:
            grid.append(row)
    return grid


def _snap(scan: pymupdf.Pixmap, ink: bytes, cell: _Cell, scale: float) -> pymupdf.IRect:
    """The area inside the cell's own ruling lines, which drift from their average position on a tilted scan."""
    x0, x1, y0, y1 = (int(value * scale) for value in (cell.x0, cell.x1, cell.y0, cell.y1))
    reach, inner = int(_LEVEL_TOLERANCE * scale), max((x1 - x0) // 8, 4)
    inner_y = max((y1 - y0) // 8, 4)

    def edge(position: int, limit: int, dark, length: int, inward: int) -> int:
        found = [at for at in range(max(position - reach, 0), min(position + reach, limit)) if dark(at) >= length * 0.6]
        # Dark all the way inwards means a shaded cell, where the rule itself cannot be told apart.
        return position + inward * _INSET if not found or len(found) > 20 else (max(found) if inward > 0 else min(found)) + inward * 3

    def across(y: int) -> int:
        return ink.count(1, y * scan.width + x0 + inner, y * scan.width + x1 - inner)

    def down(x: int) -> int:
        return ink[(y0 + inner_y) * scan.width + x:(y1 - inner_y) * scan.width + x:scan.width].count(1)

    wide, tall = x1 - x0 - 2 * inner, y1 - y0 - 2 * inner_y
    return pymupdf.IRect(edge(x0, scan.width, down, tall, 1), edge(y0, scan.height, across, wide, 1),
                         edge(x1, scan.width, down, tall, -1), edge(y1, scan.height, across, wide, -1)) & scan.irect


def _unshade(grey: pymupdf.Pixmap, ink: bytearray, box: pymupdf.IRect) -> bytes | None:
    """For a cell with a grey background, the table that turns it white. Its ink is found again to match."""
    if box.is_empty:
        return None
    lines = [(y * grey.width + box.x0, y * grey.width + box.x1) for y in range(box.y0, box.y1)]
    samples = grey.samples_mv
    shades = Counter(value >> 3 for start, end in lines for value in samples[start:end:3])
    paper = shades.most_common(1)[0][0] * 8 + 4
    if not 90 <= paper < 180:
        return None
    # Shading is printed as dots, so the lighter part of its spread has to turn white as well.
    table = bytes(min(255, value * 255 // int(paper * 0.8)) for value in range(256))
    dark = table.translate(_DARK)
    for start, end in lines:
        ink[start:end] = bytes(samples[start:end]).translate(dark)
    return table


def _tallest_mark(ink: bytes, width: int, box: pymupdf.IRect) -> int:
    """Height of the tallest line of print. Rows of asterisks and dashes, used as fillers, are short."""
    tallest = current = 0
    for y in range(box.y0, box.y1):
        current = current + 1 if 1 in ink[y * width + box.x0:y * width + box.x1] else 0
        tallest = max(tallest, current)
    return tallest


def _print_area(ink: bytes, width: int, box: pymupdf.IRect) -> pymupdf.IRect:
    """The part of the cell that holds print, with a margin. Single dark specks are ignored."""
    # On a tilted scan a sliver of the cell's own border can remain along its sides.
    side = 16 if box.width > 80 else 0
    rows = [y for y in range(box.y0, box.y1) if ink.count(1, y * width + box.x0 + side, y * width + box.x1 - side) > 2]
    if not rows:
        return pymupdf.IRect()
    columns = [x for x in range(box.x0, box.x1) if ink[rows[0] * width + x:rows[-1] * width + x + 1:width].count(1) > 2]
    if not columns:
        return pymupdf.IRect()
    return pymupdf.IRect(columns[0] - 12, rows[0] - 12, columns[-1] + 13, rows[-1] + 13) & box


def _read_cells(cells: list[_Cell], scan: pymupdf.Pixmap, scale: float, language: str) -> None:
    """OCR cells stacked in one column, so text never runs across a ruling line."""
    grey = pymupdf.Pixmap(pymupdf.csGRAY, scan)
    if grey.stride != grey.width:
        raise ValueError("Unexpected image layout")
    ink, faint = bytearray(grey.samples.translate(_DARK)), grey.samples.translate(_RULE)
    with pymupdf.open() as stack:
        placed: list[tuple[pymupdf.Page, float, float, _Cell]] = []
        page, y = None, 0.0
        for cell in cells:
            box = _snap(grey, faint, cell, scale)
            shaded = _unshade(grey, ink, box)
            if box.is_empty or box.width < 20 or box.height < 20 or _tallest_mark(ink, grey.width, box) < _MIN_PRINT_HEIGHT:
                continue
            box = _print_area(ink, grey.width, box)
            if box.is_empty:
                continue
            piece = pymupdf.Pixmap((grey if shaded else scan).colorspace, box, False)
            piece.copy(grey if shaded else scan, box)
            if shaded:
                piece = pymupdf.Pixmap(pymupdf.csGRAY, piece.width, piece.height, piece.samples.translate(shaded), False)
            points = 72 / OCR_DPI
            # Tall narrow print is a sideways label that reads from bottom to top.
            sideways = piece.height > piece.width * 2.5
            wide, tall = (piece.height, piece.width) if sideways else (piece.width, piece.height)
            if page is None or y + tall * points > _STACK_POINTS:
                page, y = stack.new_page(width=max(max(cell.x1 - cell.x0, cell.y1 - cell.y0) for cell in cells) * scale * points + 40,
                                         height=_STACK_POINTS + 40), 20.0
            page.insert_image(pymupdf.Rect(20, y, 20 + wide * points, y + tall * points), pixmap=piece, rotate=270 if sideways else 0)
            placed.append((page.number, y, y + tall * points, cell))
            y += tall * points + 14
        for number in range(stack.page_count):
            image = stack[number].get_pixmap(dpi=OCR_DPI, alpha=False)
            with pymupdf.open("pdf", image.pdfocr_tobytes(language=language)) as read:
                words = read[0].get_text("words", sort=False)
            for at, y0, y1, cell in placed:
                if at == number:
                    cell.text = " ".join(word[4] for word in words if y0 - 4 <= (word[1] + word[3]) / 2 <= y1 + 4).replace("|", " ").strip(" \"'")


def _is_noise(value: str) -> bool:
    """A filler row of asterisks that OCR turned into scattered letters."""
    words, letters = value.split(), re.sub(r"\W", "", value).lower()
    kept = r"[^\W\d_]{4}|\b(?:am|pm|fn|an)\b" + (r"|\d{3}" if len(words) < 12 else "")
    if len(words) >= 4 and sum(map(len, words)) / len(words) < 2.6 and not re.search(kept, value, re.I):
        return True
    if re.search(r"\d{2}", value) or len(letters) < 2:
        return False
    return (len(value) > 25 and len(letters) / len(words) < 2.6) or sum(letter in "kreo28" for letter in letters) >= len(letters) * 0.85


def _join(cells: list[tuple[list[str], str]]) -> str:
    return " | ".join(f"{'/'.join(labels)}: {value}" if labels else value
                      for labels, value in cells if re.search(r"\w", value) and not _is_noise(value))


def scan_with_table(page: pymupdf.Page, language: str) -> str | None:
    """Text of a scanned page with a ruled table, one labelled line per row. None when it has no table."""
    grid = _scan_grid(page)
    if len(grid) < 2 or max(map(len, grid)) < (2 if len(grid) > 2 else 3):
        return None
    scan = page.get_pixmap(dpi=OCR_DPI, alpha=False)
    scale = OCR_DPI / GRID_DPI
    cells = list({id(cell): cell for row in grid for cell in row}.values())
    edge = [_Cell(0, scan.width / scale, 0, grid[0][0].y0), _Cell(0, scan.width / scale, grid[-1][0].y1, scan.height / scale)]
    _read_cells(cells + edge, scan, scale, language)
    header = next((row for row in grid if len(row) >= 2), grid[0])
    if _is_data([cell.text for cell in header]):
        header = []
    lines = [edge[0].text]
    for row in grid:
        if row is header:
            continue
        if _is_heading([cell.text for cell in row]):
            header = row
            continue
        labelled = [([head.text.lstrip(".,'` ") for head in header if head.text and cell.x0 - _INSET <= (head.x0 + head.x1) / 2 <= cell.x1 + _INSET], cell.text)
                    for cell in row]
        lines.append(_join(labelled))
    lines.append(edge[1].text)
    return "\n".join(filter(None, lines))


def _clean(cell: str | None) -> str:
    return " ".join((cell or "").split())


def _month(cells: list[str]) -> str | None:
    """The month named by a row of its own in a calendar: Sep-26, 26-Sep or September 2026."""
    named = [cell for cell in cells if cell]
    found = _MONTH_ROW.fullmatch(named[0]) if len(named) == 1 else None
    if found is None or not (year := found["after"] or found["before"]):
        return None
    return f"{_MONTHS[found['name'][:3].lower()]} {year if len(year) == 4 else '20' + year}"


def table_lines(rows: list[Row]) -> list[str]:
    """One line per row, each value labelled with its column heading.

    `None` marks a cell merged into its neighbour: the value belongs to every
    column it spans, and an empty first column repeats the row above.
    """
    rows = [row for row in rows if any(_clean(cell) for cell in row)]
    if not rows:
        return []
    header_at = next((index for index, row in enumerate(rows[:4]) if sum(bool(_clean(cell)) for cell in row) >= max(2, len(row) / 2)), None)
    if header_at is not None and _is_data([_clean(cell) for cell in rows[header_at]]):
        header_at, rows = 0, [[""] * len(rows[0]), *rows]
    if header_at is None or header_at == len(rows) - 1:
        return [" | ".join(filter(None, map(_clean, row))) for row in rows]
    header = [_clean(cell) for cell in rows[header_at]]
    lines = [" | ".join(filter(None, map(_clean, row))) for row in rows[:header_at]]
    first, month = "", None
    for row in rows[header_at + 1:]:
        if _DATE_HEADING.match(header[0]) and (named := _month(list(map(_clean, row)))):
            month = named
        if _is_heading([_clean(cell) for cell in row]):
            header, first = [_clean(cell) for cell in row], ""
            continue
        first = _clean(row[0]) if row[0] is not None else first
        cells: list[tuple[list[str], str]] = []
        for index, cell in enumerate(row):
            value = first if index == 0 else _clean(cell)
            label = header[index]
            if index and cell is None and cells:
                if label:
                    cells[-1][0].append(label)
            else:
                cells.append(([label] if label else [], value))
        if month and re.fullmatch(r"\d{1,2}", first):
            # A calendar names its month once, and a day must still make sense without that line.
            cells[0] = (cells[0][0], f"{first} {month}")
            cells = [(labels[-1:] if len(labels) >= 5 else labels, value) for labels, value in cells]
        if line := _join(cells):
            lines.append(line)
    return lines


def page_with_tables(page: pymupdf.Page) -> tuple[str, list[list[Row]]]:
    """Text outside tables in reading order, then each table row as a labelled line."""
    tables = [table for table in page.find_tables().tables if table.row_count >= 2 and table.col_count >= 2]
    if not tables:
        return "", []
    boxes = [pymupdf.Rect(table.bbox) for table in tables]
    blocks = [block for block in page.get_text("blocks", sort=True)
              if block[6] == 0 and not any(box.contains(pymupdf.Point((block[0] + block[2]) / 2, (block[1] + block[3]) / 2)) for box in boxes)]
    extracted = [table.extract() for table in tables]
    outside = [" ".join(line.split()) for block in blocks for line in block[4].splitlines() if line.strip()]
    return "\n".join(outside + [line for rows in extracted for line in table_lines(rows)]), extracted
