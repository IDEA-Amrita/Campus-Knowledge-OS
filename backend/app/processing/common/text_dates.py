"""Find calendar dates in English text. Numeric dates are read day first."""
from datetime import date
from difflib import get_close_matches
import re

_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
# Misspelt months are read, such as "januray", but "10 marks", "3 separate" and "sem 5 may i" are no dates.
MONTH = (
    r"(?:(jan(?=[uary]*\b)|feb(?=[ruay]*\b)|mar(?=[ch]*\b)|apr(?=[il]*\b)|may(?=\b(?! (?:be|i|we|you|not|have|also)\b))"
    r"|jun(?=e?\b)|jul(?=[yei]*\b)|aug(?=[ust]*\b)|sep(?=[tembr]*\b)|oct(?=[ober]*\b)|nov(?=[ember]*\b)"
    r"|dec(?=[ember]*\b))[a-z]*)"
)
_MONTH = rf"{MONTH}\.?"
_PATTERN = re.compile(
    r"\b(?P<iso_y>\d{4})-(?P<iso_m>\d{2})-(?P<iso_d>\d{2})\b"
    r"|\b(?P<num_d>\d{1,2})[/.-](?P<num_m>\d{1,2})[/.-](?P<num_y>\d{4})\b"
    rf"|\b(?P<dmy_d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<dmy_m>{_MONTH}),?\s+(?P<dmy_y>\d{{4}})\b"
    rf"|\b(?P<mdy_m>{_MONTH})\s+(?P<mdy_d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<mdy_y>\d{{4}})\b", re.I)


def find_dates(value: str) -> list[date]:
    found: list[date] = []
    for match in _PATTERN.finditer(value):
        for prefix in ("iso", "num", "dmy", "mdy"):
            if match.group(f"{prefix}_y"):
                month = match.group(f"{prefix}_m")
                try:
                    found.append(date(int(match.group(f"{prefix}_y")),
                                      int(month) if month.isdigit() else _MONTHS[month[:3].lower()],
                                      int(match.group(f"{prefix}_d"))))
                except ValueError:
                    pass
                break
    return found


_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_DATE_THEN_DAY = re.compile(r"\b(\d{2})([./-])(\d{2})\2(20\d{2})\b(?=[^|\d]{0,14}?\b([A-Za-z]{5,10})\b)")


def check_dates(content: str) -> str:
    """Compare each scanned date with the weekday printed beside it.

    An impossible date is repaired when changing one digit of the day gives exactly
    one date on that weekday. Any other mismatch is marked, never guessed.
    """
    def check(match: re.Match) -> str:
        name = get_close_matches(match[5].title(), _WEEKDAYS, 1, 0.55)
        if not name:
            return match[0]
        weekday, year, month, day = _WEEKDAYS.index(name[0]), int(match[4]), int(match[3]), match[1]

        def falls_on_it(text: str) -> bool:
            try:
                return date(year, month, int(text)).weekday() == weekday
            except ValueError:
                return False

        if falls_on_it(day):
            return match[0]
        try:
            date(year, month, int(day))
        except ValueError:
            fits = {text for digit in "0123456789" for text in (digit + day[1], day[0] + digit) if falls_on_it(text)}
            if len(fits) == 1:
                return fits.pop() + match[0][2:]
        return f"{match[0]} (date and weekday disagree in the scan, check the original)"

    # OCR often reads the dots of a date as commas.
    # and splits a doubled digit such as the 11 of November.
    content = re.sub(r"\b(\d{2}/\d) (\d/20\d{2})\b", r"\1\2", content)
    content = re.sub(r"\b(\d{2})[.,](\d{2})[.,](20\d{2})\b", r"\1.\2.\3", content)
    return _DATE_THEN_DAY.sub(check, content)
