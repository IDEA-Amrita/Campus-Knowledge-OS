"""The printed lines of a question paper with their place on the page. Scans go through Tesseract."""

import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.processing.common.pdf_reader import ExtractionError, _whitened, image_as_pdf

MIN_LETTERS = 25
MAX_PAGES = 60
OCR_DPI = 300
OCR_SECONDS = 60
MIN_WORD_CONFIDENCE = 20
Box = tuple[float, float, float, float]


@dataclass
class Line:
    text: str
    page: int
    box: Box = (0, 0, 0, 0)
    confidence: float | None = None


@dataclass
class PaperPages:
    lines: list[Line] = field(default_factory=list)
    # Pictures and drawings of each page. A picture of the whole page is a scan and doesn't count.
    figures: dict[int, list[Box]] = field(default_factory=dict)
    heights: list[float] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)
    unreadable_pages: list[int] = field(default_factory=list)


Word = tuple[Box, str, float | None]


def rows(words: Iterable[Word], page: int) -> list[Line]:
    """Words at the same height form a line, so marks in the margin stay with their question."""
    grouped: list[list[Word]] = []
    for word in sorted(words, key=lambda item: (item[0][1] + item[0][3]) / 2):
        (_, top, _, bottom), middle = word[0], (word[0][1] + word[0][3]) / 2
        if grouped:
            last = [(item[0][1] + item[0][3]) / 2 for item in grouped[-1]]
            if middle - sum(last) / len(last) <= 0.45 * (bottom - top):
                grouped[-1].append(word)
                continue
        grouped.append([word])
    lines = []
    for group in grouped:
        group.sort(key=lambda item: item[0][0])
        boxes, sure = [item[0] for item in group], [item[2] for item in group if item[2] is not None]
        lines.append(
            Line(
                " ".join(item[1] for item in group).replace("\x00", ""),
                page,
                (
                    min(b[0] for b in boxes),
                    min(b[1] for b in boxes),
                    max(b[2] for b in boxes),
                    max(b[3] for b in boxes),
                ),
                sum(sure) / len(sure) if sure else None,
            )
        )
    return lines


def _recognised(page: pymupdf.Page) -> list[Word]:
    picture = page.get_pixmap(dpi=OCR_DPI, colorspace=pymupdf.csGRAY, alpha=False).tobytes("png")
    done = subprocess.run(  # noqa: S603 - a fixed command; the picture goes in as data
        [shutil.which("tesseract") or "tesseract", "stdin", "stdout", "--dpi", str(OCR_DPI), "-l", "eng", "tsv"],
        input=picture,
        capture_output=True,
        timeout=OCR_SECONDS,
        check=True,
    )
    scale, words = 72 / OCR_DPI, []
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) != 12 or not cells[11].strip() or float(cells[10]) < MIN_WORD_CONFIDENCE:
            continue
        x, y, width, height = (float(value) * scale for value in cells[6:10])
        words.append(((x, y, x + width, y + height), cells[11].strip(), float(cells[10])))
    return words


def _figures(page: pymupdf.Page) -> list[Box]:
    whole = page.rect.width * page.rect.height
    found = [pymupdf.Rect(image["bbox"]) for image in page.get_image_info()]
    found += page.cluster_drawings()
    # Rules under a heading are thin, and a frame or an answer grid covers most of the page.
    kept = [r for r in found if r.width >= 30 and r.height >= 25 and r.width * r.height < 0.5 * whole]
    return [(r.x0, r.y0, r.x1, r.y1) for r in kept]


def read_lines(path: Path, mime_type: str, ocr_max_pages: int) -> PaperPages:
    result = PaperPages()
    if mime_type.startswith("text/"):
        content = path.read_text(encoding="utf-8", errors="replace")
        result.lines = [Line(line, 1) for line in content.replace("\x00", "").splitlines() if line.strip()]
        return result
    try:
        pdf = image_as_pdf(path) if mime_type.startswith("image/") else pymupdf.open(path, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as problem:
        raise ExtractionError("The file is damaged and could not be opened") from problem
    with pdf:
        if pdf.needs_pass:
            raise ExtractionError("The PDF is password protected")
        if pdf.page_count > MAX_PAGES:
            raise ExtractionError(f"The PDF has {pdf.page_count} pages, which is too many for one question paper")
        for number, page in enumerate(pdf, 1):
            result.heights.append(page.rect.height)
            words: list[Word] = [((x0, y0, x1, y1), word, None) for x0, y0, x1, y1, word, *_ in page.get_text("words")]
            if sum(len(word[1]) for word in words) < MIN_LETTERS and page.get_images():
                words = []
                try:
                    if len(result.ocr_pages) < ocr_max_pages:
                        words = _recognised(page)
                        if sum(len(word[1]) for word in words) < MIN_LETTERS:
                            with _whitened(page) as white:
                                words = _recognised(white[0])
                except (OSError, subprocess.SubprocessError):
                    words = []
                (result.ocr_pages if words else result.unreadable_pages).append(number)
            else:
                result.figures[number] = _figures(page)
            result.lines += rows(words, number)
    if not result.lines:
        raise ExtractionError("No readable text was found")
    return result
