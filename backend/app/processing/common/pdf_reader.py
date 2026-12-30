"""Text extraction for PDF, plain-text, and Markdown sources, with OCR for scans."""
from dataclasses import dataclass, field
import logging
from pathlib import Path
import re

import pymupdf

from app.processing.common.tables import page_with_tables, scan_with_table
from app.processing.common.text_dates import check_dates

logger = logging.getLogger("campus_os.extraction")
MIN_TEXT_CHARACTERS = 25
PHOTO_NOTE = "(This page is a photo and some of its lines could not be read. Check the original.)"
_LINE_TOLERANCE = 3.0
MIN_TABLE_CODES = 3
_COURSE_CODE = re.compile(r"\b\d{2}[A-Z]{2,4}\d{3}[A-Z]?\b")


class ExtractionError(ValueError):
    """The file cannot be processed and retrying will not help."""


@dataclass
class ExtractedDocument:
    pages: list[str] = field(default_factory=list)
    # One line per visual row, so table cells on the same row stay together.
    rows: list[str] = field(default_factory=list)
    tables: list[list[list[str | None]]] = field(default_factory=list)
    # Text with each table row labelled by its headings, when requested.
    layout: list[str] = field(default_factory=list)
    layout_tables: list[list[list[str | None]]] = field(default_factory=list)
    # The page of each of those tables.
    layout_table_pages: list[int] = field(default_factory=list)
    ocr_pages: list[int] = field(default_factory=list)
    unreadable_pages: list[int] = field(default_factory=list)


def _readable(content: str) -> str:
    """Drop NUL, which PostgreSQL rejects, and restore dashes the PDF font could not map."""
    return re.sub(r"(?<=\s)\ufffd(?=\s)", "\u2013", content.replace("\x00", ""))


def _visual_rows(page: pymupdf.Page, textpage=None) -> str:
    lines: list[tuple[float, list[tuple[float, str]]]] = []
    for x0, y0, _, y1, word, *_ in sorted(page.get_text("words", textpage=textpage), key=lambda w: (w[1] + w[3]) / 2):
        center = (y0 + y1) / 2
        if lines and abs(lines[-1][0] - center) <= _LINE_TOLERANCE:
            lines[-1][1].append((x0, word))
        else:
            lines.append((center, [(x0, word)]))
    return "\n".join(" ".join(word for _, word in sorted(words)) for _, words in lines)


def _layout(page: pymupdf.Page, scanned: bool, language: str, result: ExtractedDocument) -> str:
    try:
        if scanned:
            return check_dates(_course_codes(_readable(scan_with_table(page, language) or "")))
        content, tables = page_with_tables(page)
        result.layout_tables += tables
        result.layout_table_pages += [page.number + 1] * len(tables)
        return _readable(content)
    except Exception:
        # Plain text is still available, so an odd table must not fail the document.
        logger.warning("Table layout failed on page %s", page.number + 1, exc_info=True)
        return ""


def _whitened(page: pymupdf.Page) -> pymupdf.Document:
    """The page as an image on white paper. OCR finds nothing in a photo with grey, uneven light."""
    scan = page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY, alpha=False)
    source, target, tile = scan.samples, bytearray(scan.samples), 64
    columns, rows = range(0, scan.width, tile), range(0, scan.height, tile)
    # The brightest part of a tile is its paper. Neighbours cover tiles that are mostly ink.
    paper = [[max(max(source[line * scan.stride + x:line * scan.stride + min(x + tile, scan.width)])
                  for line in range(y, min(y + tile, scan.height), 4)) for x in columns] for y in rows]
    tables: dict[int, bytes] = {}
    for row, y in enumerate(rows):
        for column, x in enumerate(columns):
            white = max(value for near in paper[max(row - 1, 0):row + 2] for value in near[max(column - 1, 0):column + 2]) or 1
            table = tables.setdefault(white, bytes(min(255, value * 280 // white) for value in range(256)))
            for line in range(y, min(y + tile, scan.height)):
                start, end = line * scan.stride + x, line * scan.stride + min(x + tile, scan.width)
                target[start:end] = source[start:end].translate(table)
    white_page = pymupdf.open()
    white_page.new_page(width=page.rect.width, height=page.rect.height).insert_image(
        pymupdf.Rect(0, 0, page.rect.width, page.rect.height),
        pixmap=pymupdf.Pixmap(pymupdf.csGRAY, scan.width, scan.height, bytes(target), False))
    return white_page


def _course_codes(content: str) -> str:
    """Repair OCR slips that have one possible reading: a split code (23 CSE301), the O of an open
    elective read as zero (21OEL233), and a one read as I or l (23CCEI01, 22ADMI101) or as a bracket (Slot-])."""
    content = re.sub(r"\b(\d{2}[A-Z]{3})[Il](\d{3})\b", r"\1\2", content)
    content = re.sub(r"\b(\d{2}[A-Z]{3})([\dIl]{3})\b", lambda code: code[1] + re.sub("[Il]", "1", code[2]), content)
    content = re.sub(r"\b(\d{2}) ?([A-Z]) ?([A-Z]) ?([A-Z]) ?(\d{3})(?=\D|$)", r"\1\2\3\4\5", content)
    content = re.sub(r"\b(Slot ?- ?)[\]!Il](?!\w)", r"\g<1>1", content)
    return re.sub(r"\b(\d{2})0(EL\d{3})\b", r"\1O\2", content)


MAX_IMAGE_PIXELS = 60_000_000


WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def file_kind(mime_type: str) -> str:
    return "docx" if mime_type == WORD else "pdf"


def image_as_pdf(path: Path) -> pymupdf.Document:
    """A photo of a notice as a one-page PDF, so it is read like any scanned page."""
    with pymupdf.open(path) as picture:
        size = picture[0].rect
        if size.width * size.height > MAX_IMAGE_PIXELS:
            raise ExtractionError("The picture is too large to read")
        return pymupdf.open(stream=picture.convert_to_pdf(), filetype="pdf")


def extract_document(path: str | Path, content_type: str | None = None, *, with_tables: bool = False, with_layout: bool = False,
                     ocr: bool = True, ocr_language: str = "eng", ocr_max_pages: int = 60,
                     max_pages: int = 1500) -> ExtractedDocument:
    file_path = Path(path)
    if content_type in {"text/plain", "text/markdown"} or file_path.suffix.lower() in {".txt", ".md"}:
        content = file_path.read_text(encoding="utf-8", errors="replace").replace("\x00", "")
        return ExtractedDocument(pages=[content], rows=[content], tables=[[]], layout=[content])
    try:
        pdf = image_as_pdf(file_path) if (content_type or "").startswith("image/") else pymupdf.open(file_path, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise ExtractionError("The file is damaged and could not be opened") from exc
    result = ExtractedDocument()
    with pdf:
        if pdf.needs_pass:
            raise ExtractionError("The PDF is password protected")
        if pdf.page_count > max_pages:
            raise ExtractionError(f"The PDF has {pdf.page_count} pages; the limit is {max_pages}")
        for number, page in enumerate(pdf, 1):
            if page.rotation:
                # The words of a page that is only shown upright have places of their own, across or upside down.
                page.remove_rotation()
            textpage, photo, content = None, None, page.get_text("text")
            if len(content.strip()) < MIN_TEXT_CHARACTERS and page.get_images():
                if ocr and len(result.ocr_pages) < ocr_max_pages:
                    try:
                        textpage = page.get_textpage_ocr(language=ocr_language, dpi=300, full=True)
                        content = page.get_text("text", textpage=textpage)
                        if len(content.strip()) < MIN_TEXT_CHARACTERS:
                            photo = _whitened(page)
                            page = photo[0]
                            textpage = page.get_textpage_ocr(language=ocr_language, dpi=300, full=True)
                            content = page.get_text("text", textpage=textpage)
                        result.ocr_pages.append(number)
                    except Exception:
                        logger.warning("OCR failed on page %s", number, exc_info=True)
                        textpage = None
                if textpage is None or not content.strip():
                    result.unreadable_pages.append(number)
            result.pages.append(_readable(content))
            result.rows.append(_readable(_visual_rows(page, textpage)))
            # Table detection is slow, and only course lists need it to rejoin wrapped names.
            course_list = with_tables and textpage is None and len(set(_COURSE_CODE.findall(content))) >= MIN_TABLE_CODES
            rows = [[cell and _readable(cell) for cell in row] for table in page.find_tables().tables for row in table.extract()] if course_list else []
            result.tables.append(rows)
            if with_layout:
                # A photo is rarely straight enough to follow its ruling lines, and OCR skips some of them.
                layout = f"{PHOTO_NOTE}\n{result.rows[-1]}\n{PHOTO_NOTE}" if photo else _layout(page, textpage is not None, ocr_language, result)
                result.layout.append(layout or result.rows[-1])
    if not any(page.strip() for page in result.pages):
        raise ExtractionError("No readable text was found. The file may be a scan and OCR is not available")
    return result


def extract_pages(path: str | Path, content_type: str | None = None) -> list[str]:
    return extract_document(path, content_type).pages
