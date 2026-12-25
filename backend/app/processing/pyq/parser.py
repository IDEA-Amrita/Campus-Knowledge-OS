"""Question segmentation and header metadata for previous-year papers."""
import re

_NUMBER = re.compile(r"^\s*(?:Q(?:uestion)?\s*\.?\s*)?(\d{1,2})\s*[.):]\s*(.*)$", re.I)
_SUB = re.compile(r"^\s*\(?([a-h])\s*[).]\s+(.*)$")
_OR = re.compile(r"^\s*\(?\s*OR\s*\)?\s*$")
_MARKS = re.compile(r"[\[(]\s*(\d{1,3})\s*(?:M|marks?)?\s*[\])]\s*$", re.I)
_NOISE = re.compile(r"^\s*(?:page\s+\d+(?:\s+of\s+\d+)?|\d+\s*/\s*\d+|\*+|p\.?t\.?o\.?|part\s*[-:]?\s*[a-d]\b.*"
                    r"|section\s*[-:]?\s*[a-d]\b.*|answer\s+(?:all|any)\b.*|end of (?:question )?paper)\s*$", re.I)
_CODE = re.compile(r"\b(\d{2}[A-Z]{2,4}\d{3}[A-Z]?)\b")


def parse_questions(pages: list[str]) -> list[dict]:
    """Split a paper into questions; text may continue onto the next page.

    A number starts a question only when it continues the sequence, so numbered
    lists inside a question do not split it.
    """
    questions: list[dict] = []
    number = 0
    pending_or = False
    stem: str | None = None

    def start(sub: str | None, content: str, page: int) -> None:
        nonlocal pending_or
        questions.append({"question_number": str(number), "sub_question": sub, "lines": [content], "marks": None,
                          "page_number": page, "is_or_alternative": pending_or, "topic_tag": None,
                          "unit_number": None})
        pending_or = False

    for page_number, page in enumerate(pages, 1):
        for line in page.splitlines():
            if not line.strip() or _NOISE.match(line):
                continue
            if _OR.match(line):
                pending_or = bool(questions)
                continue
            match = _NUMBER.match(line)
            if match and (int(match[1]) == number + 1 or (pending_or and int(match[1]) == number)
                          or (not questions and int(match[1]) == 1)):
                number, stem = int(match[1]), None
                nested = _SUB.match(match[2])
                start(nested[1] if nested else None, nested[2] if nested else match[2], page_number)
                continue
            if not questions:
                continue
            nested = _SUB.match(line)
            last = questions[-1]
            expected = "a" if last["sub_question"] is None else chr(ord(last["sub_question"]) + 1)
            if nested and (nested[1] == expected or pending_or):
                if last["sub_question"] is None and not pending_or:
                    stem = " ".join(" ".join(last["lines"]).split())
                    questions.pop()
                    pending_or = last["is_or_alternative"]
                start(nested[1], f"{stem} {nested[2]}" if stem else nested[2], page_number)
            else:
                last["lines"].append(line)
    result = []
    for question in questions:
        text = " ".join(" ".join(question.pop("lines")).split())
        if marks := _MARKS.search(text):
            question["marks"] = int(marks[1])
            text = text[:marks.start()].strip()
        if text:
            result.append({**question, "question_text": text})
    return result


def parse_paper_metadata(pages: list[str]) -> dict:
    """Read only what the first page states; missing values stay None."""
    header = "\n".join((pages[0] if pages else "").splitlines()[:25])
    code = _CODE.search(header)
    years = re.findall(r"\b(20[0-4]\d|19[89]\d)\b", header)
    exam = None
    for pattern, value in ((r"supplementary|arrear|makeup", "supplementary"), (r"model\s+(?:question|exam)", "model"),
                           (r"mid[- ]?(?:sem|term)|periodical", "mid_semester"), (r"end[- ]?sem", "end_semester")):
        if re.search(pattern, header, re.I):
            exam = value
            break
    semester = re.search(r"\b(?:(\d)(?:st|nd|rd|th)\s+semester|semester\s*[-:]?\s*(\d|VIII|VII|VI|IV|V|III|II|I)\b)",
                         header, re.I)
    roman = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8}
    value = (semester[1] or semester[2]).upper() if semester else None
    name = None
    if code:
        rest = header[code.end():].splitlines()[0].strip(" :-–—\t")
        name = rest[:255] if re.search(r"[A-Za-z]{3}", rest) else None
    return {"subject_code": code[1] if code else None, "subject_name": name,
            "academic_year": int(years[0]) if years and len(set(years)) == 1 else None, "exam_type": exam,
            "semester": (int(value) if value.isdigit() else roman[value]) if value else None}
