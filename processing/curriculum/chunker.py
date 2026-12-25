"""Page and heading aware chunking, preserving source page references."""
import re

# A heading starts a new passage only when the current one can stand on its own.
MIN_PASSAGE_CHARACTERS = 400
_STRUCTURE = re.compile(r"^(unit|chapter|semester|module|course\s+outcomes?)\b", re.I)


def chunk_pages(pages: list[str], max_characters: int = 6000) -> list[dict]:
    chunks: list[dict] = []
    for page_number, page in enumerate(pages, 1):
        section = ""
        current: list[str] = []
        char_count = 0

        def flush() -> None:
            nonlocal current, char_count
            content = "\n".join(current).strip()
            if content:
                kind = "syllabus_unit" if re.search(r"\b(unit|chapter|module)\s+[ivx\d]+", section, re.I) else "general"
                chunks.append({"content": content, "page_number": page_number,
                               "section": section or None, "chunk_type": kind})
            current, char_count = [], 0

        for raw_line in page.splitlines():
            line = raw_line.strip()
            if not line:
                if current and char_count < max_characters - 500:
                    current.append("")
                continue
            heading = len(line) <= 120 and (
                _STRUCTURE.match(line) or (line.isupper() and sum(char.isalpha() for char in line) >= 5)
            )
            if heading and (char_count >= MIN_PASSAGE_CHARACTERS or _STRUCTURE.match(line) or not section):
                flush()
                section, current, char_count = line, [line], len(line)
                continue
            if char_count + len(line) > max_characters:
                flush()
            while len(line) > max_characters:
                split_at = line.rfind(" ", 0, max_characters)
                if split_at < max_characters // 6:
                    split_at = max_characters
                current.append(line[:split_at])
                char_count += split_at
                flush()
                line = line[split_at:].lstrip()
            current.append(line)
            char_count += len(line)
        flush()
    return [{**chunk, "ordinal": ordinal} for ordinal, chunk in enumerate(chunks)]
