"""Public pages, circulars, curricula, exam schedules, and timetables on the Coimbatore campus intranet.

Only pages the site serves without a sign-in are read.
"""

import re
from dataclasses import replace
from datetime import date
from html.parser import HTMLParser
from string import ascii_uppercase
from typing import TypeGuard
from urllib.parse import unquote, urlsplit

from app.connectors.base import PoliteClient, SourceItem, SourceUnavailable
from app.processing.common.html_page import HtmlPage, PageLink, read_page

HOST = "intranet.cb.amrita.edu"
CURRICULUM_PAGES = ("/academics/undergraduate", "/academics/postgraduate")
TIMETABLE_FORM = "/TimeTable/"
BODY = "field--name-body"
MAX_PAGES = 250
MIN_PAGE_TEXT = 200
# Page address prefixes, most specific first. Pages outside these are not read.
_ROUTES = (
    ("/circulars/", "circulars"),
    ("/exam-cell", "exams"),
    ("/coe", "exams"),
    ("/cms/", "exams"),
    ("/academics/calendar", "calendar"),
    ("/academics/doctoral", "doctoral"),
    ("/academics", "campus"),
    ("/resources", "campus"),
    ("/students-affairs-welfare", "campus"),
    ("/infrastructure", "campus"),
    ("/amritawifilogin", "campus"),
    ("/register_laptop", "campus"),
    ("/matlab-licensing", "campus"),
    ("/office365", "campus"),
    ("/aums", "campus"),
    ("/contacts", "campus"),
    ("/clubs", "campus"),
    ("/statutory-and-other-committees", "committees"),
    ("/arsm/anti", "committees"),
    ("/arsm", "campus"),
    ("/newsletter", "newsletters"),
    ("/inkscapes", "newsletters"),
    ("/events", "events"),
    ("/sports", "events"),
    ("/news-updates", "events"),
    ("/nba-naac", "accreditation"),
)
# Lists and reports that would crowd out answers. They stay available for import by choice.
_ASIDE = (
    # These list students by roll number, so they are never stored.
    (re.compile(r"seating", re.I), "personal"),
    (re.compile(r"new.?arrivals", re.I), "newsletters"),
    (re.compile(r"special.?camp|/nss/|election.*result|book.?review", re.I), "events"),
)
_FILE = re.compile(r"\.[a-z0-9]{2,5}$", re.I)
_IMAGE = re.compile(r"\.(?:jpe?g|png)$", re.I)
_USEFUL_IMAGE = re.compile(r"schedule|route|timing|menu|calendar", re.I)
_YEAR_PAGE = re.compile(r"^/circulars/(20\d{2}|\d{2})/?$", re.I)
_SEMESTERS = {"BTech": 8, "BA": 8, "BSC": 8, "BSW": 8, "IMA": 10, "IMSc": 10}
_BRANCH_CODES = {"CIV": "CIE"}
_LISTED_DATE = re.compile(r"\b(\d{1,2})-(\d{1,2})-(20\d{2})\b")
_SECTION_YEAR = re.compile(r"^(20\d{2})\s+(?:B\.?\s*Tech\.?\s+)?Curriculum$", re.I)
_TITLE_YEAR = re.compile(r"[-\s](20\d{2})\b")
# A year in the file name, but not one inside a date such as 11.10.2021.
_FILE_YEAR = re.compile(r"(?<![\d.])(20[12]\d)(?![\d.]\d)")
_CURRICULUM_PATH = re.compile(r"syllab|curricul", re.I)
# B.Tech programme names to the codes used in Amrita roll numbers.
_PROGRAMMES = {
    "COMPUTER SCIENCE AND ENGINEERING": "CSE",
    "COMPUTER SCIENCE AND ENGINEERING ARTIFICIAL INTELLIGENCE": "AIE",
    "COMPUTER SCIENCE AND ENGINEERING CYBER SECURITY": "CYS",
    "ARTIFICIAL INTELLIGENCE AND DATA SCIENCE": "AID",
    # Specialisations use the codes of the site's timetable form.
    "ARTIFICIAL INTELLIGENCE AND DATA SCIENCE MEDICAL ENGINEERING": "AIM",
    "ARTIFICIAL INTELLIGENCE AND DATA SCIENCE AUTONOMOUS AGENTS ROBOTIC SYSTEMS": "AARS",
    "ARTIFICIAL INTELLIGENCE AND DATA SCIENCE CYBER PHYSICAL SYSTEMS AND SECURITY": "CPSS",
    "ARTIFICIAL INTELLIGENCE AND DATA SCIENCE QUANTUM TECHNOLOGIES": "QT",
    "ELECTRONICS AND COMMUNICATION ENGINEERING": "ECE",
    "ELECTRICAL AND ELECTRONICS ENGINEERING": "EEE",
    "ELECTRICAL AND COMPUTER ENGINEERING": "ELC",
    "ELECTRONICS AND COMPUTER ENGINEERING": "EAC",
    "COMPUTER AND COMMUNICATION ENGINEERING": "CCE",
    "MECHANICAL ENGINEERING": "MEE",
    "CIVIL ENGINEERING": "CIE",
    "CHEMICAL ENGINEERING": "CHE",
    "AEROSPACE ENGINEERING": "AEE",
    "AEROSPACE AND ENGINEERING": "AEE",
    "AUTOMATION AND ROBOTICS": "ARE",
}


class _Links(HTMLParser):
    """Collect (text before the link, href, link text) in page order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str, str]] = []
        self._before: list[str] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "li":
            self._before = []
        elif tag == "a":
            self._href, self._text = dict(attrs).get("href"), []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href:
            self.links.append(
                (" ".join("".join(self._before).split()), self._href, " ".join("".join(self._text).split()))
            )
            self._href, self._before = None, []

    def handle_data(self, data: str) -> None:
        (self._before if self._href is None else self._text).append(data)


def _links(html: str) -> list[tuple[str, str, str]]:
    parser = _Links()
    parser.feed(html)
    return parser.links


def _is_pdf(url: str | None) -> TypeGuard[str]:
    return url is not None and urlsplit(url).path.lower().endswith(".pdf")


def programme_code(title: str) -> str | None:
    """Exact programme name to department code, or None when the title is anything else."""
    if not re.match(r"\s*B\.?\s*TECH", title, re.I):
        return None
    name = re.sub(r"^\s*B\.?\s*TECH\.?\s*-?", " ", title, flags=re.I)
    name = re.sub(r"\b20\d{2}\b.*$", " ", name)
    return _PROGRAMMES.get(" ".join(re.sub(r"[^A-Z]+", " ", name.upper()).split()))


_DEGREES = (
    ("INT", "IMSC"),
    ("M TECH", "MTECH"),
    ("MTECH", "MTECH"),
    ("M SC", "MSC"),
    ("MSC", "MSC"),
    ("B SC", "BSC"),
    ("BSC", "BSC"),
    ("BA", "BA"),
    ("MA", "MA"),
    ("BSW", "BSW"),
    ("MSW", "MSW"),
    ("MCA", "MCA"),
    ("BCA", "BCA"),
    ("MBA", "MBA"),
    ("POST GRADUATE DIPLOMA", "PGD"),
)
_FILLER = {
    "HON",
    "AND",
    "OF",
    "WITH",
    "IN",
    "THE",
    "FOR",
    "HONS",
    "HONORS",
    "HONOURS",
    "RESEARCH",
    "ADMISSION",
    "ONWARDS",
    "BY",
    "SC",
    "MSC",
    "INTEGRATED",
}


def programme_slug(title: str) -> str | None:
    """A readable code of at most 20 characters for programmes without a known department code."""
    name = " ".join(re.sub(r"[^A-Z]+", " ", re.sub(r"\b20\d{2}\b", " ", title.upper())).split())
    degree = next(
        ((prefix, code) for prefix, code in _DEGREES if re.match(rf"{prefix}\b" if prefix != "INT" else "INT", name)),
        None,
    )
    if degree is None:
        return None
    rest = re.sub(r"^INT\w*", "", name) if degree[0] == "INT" else name[len(degree[0]) :]
    words = [word for word in rest.split() if word not in _FILLER]
    if not words and degree[1] not in {"BSW", "MSW", "MCA", "BCA", "MBA"}:
        return None
    full = "-".join([degree[1], *words])
    if len(full) <= 20:
        return full
    short = degree[1]
    for word in words:
        if len(short) + 1 + len(word[:4]) > 20:
            break
        short += "-" + word[:4]
    return short


def parse_circulars(html: str, client: PoliteClient) -> list[SourceItem]:
    items: dict[str, SourceItem] = {}
    for before, href, title in _links(html):
        url, listed = client.resolve(href), _LISTED_DATE.search(before)
        # Menus link PDFs too; a circular always follows its date in the list.
        if not _is_pdf(url) or not listed or not title:
            continue
        try:
            published = date(int(listed[3]), int(listed[2]), int(listed[1]))
        except ValueError:
            published = None
        items.setdefault(url, SourceItem(url, title[:500], "notice", published))
    return list(items.values())


def _regulation_year(title: str, url: str, section: str | None = None) -> str | None:
    if year := _TITLE_YEAR.search(title):
        return year[1]
    years = set(_FILE_YEAR.findall(unquote(urlsplit(url).path).rsplit("/", 1)[-1]))
    return section or (years.pop() if len(years) == 1 else None)


def parse_curricula(html: str, client: PoliteClient) -> list[SourceItem]:
    items: dict[str, SourceItem] = {}
    section: str | None = None
    for _, href, title in _links(html):
        if heading := _SECTION_YEAR.match(title):
            section = heading[1]
            continue
        url = client.resolve(href)
        if (
            not _is_pdf(url)
            or not title
            or not _CURRICULUM_PATH.search(unquote(url))
            or re.search(r"regulation", f"{url} {title}", re.I)
        ):
            continue
        items.setdefault(
            url,
            SourceItem(
                url,
                title[:500],
                "curriculum",
                None,
                programme_code(title) or programme_slug(title),
                _regulation_year(title, url, section),
            ),
        )
    return list(items.values())


def _category(path: str) -> str | None:
    """The first matching route decides. None means the page is not read."""
    return next((category for prefix, category in _ROUTES if path.lower().startswith(prefix)), None)


def academic_year(today: date) -> int:
    """The calendar year in which the current academic year began."""
    return today.year if today.month >= 6 else today.year - 1


def _is_past(label: str, current: int) -> bool:
    years = [int(year) for year in re.findall(r"(?<!\d)(20\d{2})\s*[-_/]\s*(?:20)?\d{2}(?!\d)", label)]
    return bool(years) and max(years) < current


def _is_dated(url: str, category: str, current: int) -> bool:
    """Schedules are stored by year. One from an earlier year, or an undated lab timetable, is no longer current."""
    years = [int(year) for year in re.findall(r"(?<!\d)20\d{2}(?!\d)", unquote(urlsplit(url).path))]
    return (category == "calendar" and not years) or (
        category in {"calendar", "exams"} and bool(years) and max(years) < current
    )


def _combined(listings: list[tuple[str, ...]]) -> str:
    """One title for a file listed several times: what the listings share, then what differs."""
    shared = [part for part in listings[0] if all(part in listing for listing in listings)]
    differing = list(dict.fromkeys(part for listing in listings for part in listing if part not in shared))
    title = " \u00b7 ".join(shared)
    if differing:
        others = ", ".join(differing)
        title += (" \u00b7 " if title else "") + (
            others if len(others) <= 160 else others[:160].rsplit(", ", 1)[0] + " and others"
        )
    return title


class IntranetConnector:
    key = "amrita_intranet"
    name = "Amrita intranet, Coimbatore"
    host = HOST
    automatic = frozenset({"circulars", "exams", "timetables", "calendar", "campus"})

    def __init__(self, client: PoliteClient, today: date | None = None) -> None:
        self.client = client
        self.today = today or date.today()

    @staticmethod
    def page_text(html: str) -> str:
        # Pages without a content region also give the links at the foot of the site.
        return str(read_page(html, BODY).text).split("\nFollow us\non social media")[0]

    async def discover(self) -> list[SourceItem]:
        found = await self._pages()
        found += await self._timetables()
        if not found:
            raise SourceUnavailable("The intranet pages have changed and no documents were recognised")
        # The same file can be linked from several pages. A circular keeps its review step wherever
        # else it appears; otherwise the first listing wins.
        found.sort(key=lambda item: item.doc_type != "notice")
        return list({item.url: item for item in reversed(found)}.values())[::-1]

    async def _pages(self) -> list[SourceItem]:
        current = academic_year(self.today)
        queue, seen, items = ["/"], {"/"}, []
        while queue and len(seen) <= MAX_PAGES:
            path = queue.pop(0)
            try:
                html = await self.client.page(path)
            except SourceUnavailable:
                if path == "/":
                    raise
                continue  # One broken page must not stop the others.
            page, links = read_page(html, BODY), _links(html)
            for _, href, _ in links:
                url = self.client.resolve(href)
                target = urlsplit(url).path if url else ""
                known = target.rstrip("/").lower()
                if url and known not in seen and not _FILE.search(target) and _category(target):
                    seen.add(known)
                    queue.append(url)
            items += self._read(path, page, html, current)
        return items

    def _read(self, path: str, page: HtmlPage, html: str, current: int) -> list[SourceItem]:
        location = urlsplit(self.client.resolve(path) or path).path
        if year := _YEAR_PAGE.match(location):
            listed = int(year[1]) if len(year[1]) == 4 else 2000 + int(year[1])
            category = "circulars" if listed >= current else "earlier_circulars"
            return [replace(item, category=category) for item in parse_circulars(html, self.client)]
        category = "campus" if location == "/" else _category(location) or "campus"
        if "seating" in location.lower():
            category = "personal"
        if location.rstrip("/").lower() in CURRICULUM_PAGES:
            curricula = [replace(item, category="curricula") for item in parse_curricula(html, self.client)]
            taken, category = {item.url for item in curricula}, "campus"
        else:
            curricula, taken = [], set()
        heading = f"School of Agriculture: {page.title}" if location.lower().startswith("/arsm") else page.title
        listed_files: dict[str, list[tuple[str, ...]]] = {}
        # The home page has no content region of its own, only links to files.
        links = page.links if location != "/" else [PageLink(href, text) for _, href, text in _links(html)]
        for link in links:
            url = self.client.resolve(link.href)
            if (
                url is None
                or url in taken
                or not (_is_pdf(url) or (_IMAGE.search(urlsplit(url).path) and _USEFUL_IMAGE.search(link.title)))
            ):
                continue
            listed_files.setdefault(url, []).append(
                link.parts or (re.sub(r"\.\w+$|[-_]+", " ", unquote(urlsplit(url).path).rsplit("/", 1)[-1]).strip(),)
            )
        items: list[SourceItem] = []
        for url, listings in listed_files.items():
            name = " \u00b7 ".join(listings[0]) if len(listings) == 1 else _combined(listings)
            if location.rstrip("/").lower() in CURRICULUM_PAGES and _CURRICULUM_PATH.search(name):
                programme = listings[0][-1]
                items.append(
                    SourceItem(
                        url,
                        programme[:500],
                        "curriculum",
                        None,
                        programme_code(programme) or programme_slug(programme),
                        _regulation_year(programme, url),
                        category="curricula",
                    )
                )
                continue
            title = name if location == "/" else f"{heading} \u00b7 {name}"
            group = next((aside for pattern, aside in _ASIDE if pattern.search(f"{url} {title}")), category)
            if group in self.automatic and (_is_past(f"{location} {title}", current) or _is_dated(url, group, current)):
                group = "archive"
            items.append(SourceItem(url, title[:500], "campus", category=group))
        if (
            location != "/"
            and category in self.automatic
            and len(page.text) >= MIN_PAGE_TEXT
            and not _is_past(f"{location} {heading}", current)
        ):
            items.append(SourceItem(self.client.resolve(path) or path, heading[:500], "campus", category=category))
        return curricula + items

    async def _timetables(self) -> list[SourceItem]:
        """Class timetables follow the address scheme of the site's own selection form."""
        try:
            form = await self.client.page(TIMETABLE_FORM)
        except SourceUnavailable:
            return []
        year = re.search(r'value="(20\d{2}_\d{2})"\s+selected', form)
        courses = re.search(r'name="drop_1".*?</select>', form, re.S)
        if not year or not courses:
            return []
        shown = year[1].replace("_", "-")
        # Odd semesters run from June to November, even ones from December to May.
        first = 1 if 6 <= self.today.month <= 11 else 2
        items: list[SourceItem] = []
        for course in re.findall(r'value="([A-Za-z]+)"', courses[0]):
            try:
                answer = await self.client.page(f"{TIMETABLE_FORM}funcTimeTable.php?func=drop_1&drop_var={course}")
            except SourceUnavailable:
                continue
            for branch in re.findall(r'value="([A-Za-z0-9]+)"', answer):
                for semester in range(first, _SEMESTERS.get(course, 4) + 1, 2):
                    for section in ascii_uppercase:
                        url = f"https://{HOST}{TIMETABLE_FORM}PDF/{year[1]}/{course}/{branch}/{course}{branch}{section}{semester}.pdf"
                        if not await self.client.exists(url):
                            break  # Sections are lettered without gaps.
                        programme = course if course == branch else f"{course} {branch}"
                        items.append(
                            SourceItem(
                                url,
                                f"Class timetable {shown}: {programme}, semester {semester}, section {section}",
                                "campus",
                                department_code=_BRANCH_CODES.get(branch, branch),
                                category="timetables",
                                details={
                                    "cohort": f"{programme} {section}",
                                    "semester": semester,
                                    "academic_year": shown,
                                },
                            )
                        )
        return items
