"""Question papers from the archive of the library. It opens only on the campus network.

One page is opened at a time with a pause after it, the archive's robots.txt is followed and no login is used.
"""

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import structlog

log = structlog.get_logger()
ARCHIVE = "http://dspace.amritanet.edu:8080/xmlui/handle/123456789/151"
AGENT = "Mozilla/5.0 (compatible; document reader)"
MAX_BYTES = 40 * 1024 * 1024
MAX_LIST_PAGES = 200


class Page(HTMLParser):
    """The heading, the links and the ids of a page."""

    def __init__(self, url: str, content: str) -> None:
        super().__init__()
        self.url, self.heading = url, ""
        self.links: list[tuple[str, str, str]] = []  # address, text, class
        self.ids: set[str] = set()
        self._in_heading = self._in_link = False
        self.feed(content)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        self.ids.add(values.get("id") or "")
        if tag == "a" and values.get("href"):
            self.links.append((urljoin(self.url, values["href"] or ""), "", values.get("class") or ""))
            self._in_link = True
        self._in_heading = self._in_heading or (tag == "h1" and not self.heading)

    def handle_endtag(self, tag: str) -> None:
        self._in_link = self._in_link and tag != "a"
        self._in_heading = self._in_heading and tag != "h1"

    def handle_data(self, data: str) -> None:
        if self._in_heading:
            self.heading = f"{self.heading} {data}".strip()
        if self._in_link:
            url, text, style = self.links[-1]
            self.links[-1] = (url, f"{text} {data}".strip(), style)

    def to(self, part: str) -> list[str]:
        """Links that contain this part, without their query, in the order of the page."""
        return list(dict.fromkeys(url.split("?")[0].split("#")[0] for url, *_ in self.links if part in url))


@dataclass
class Archive:
    start: str
    delay: float
    client: httpx.Client
    minutes: float | None = None  # Stop opening pages after this long.
    robots: RobotFileParser = field(default_factory=RobotFileParser)
    refused: list[str] = field(default_factory=list)
    _until: float = field(default=0, init=False)

    def __post_init__(self) -> None:
        self._until = time.monotonic() + (self.minutes or 24 * 60) * 60
        reply = self.client.get(urljoin(self.start, "/robots.txt"))
        # No rules file means that everything public may be read.
        self.robots.parse(reply.text.splitlines() if reply.status_code == 200 else [])

    def get(self, url: str) -> httpx.Response | None:
        """None when the archive doesn't allow the page, asks for a login or fails."""
        if urlsplit(url).netloc != urlsplit(self.start).netloc:
            return None
        if time.monotonic() > self._until:
            return None
        if not self.robots.can_fetch(AGENT, url):
            self.refused.append(url)
            return None
        time.sleep(self.delay)
        try:
            reply = self.client.get(url)
            reply.raise_for_status()
        except httpx.HTTPError as problem:
            log.warning("page_failed", url=url, error=type(problem).__name__)
            return None
        return None if "login" in reply.url.path.lower() else reply

    def page(self, url: str) -> Page | None:
        reply = self.get(url)
        return Page(str(reply.url), reply.text) if reply else None

    def collections(self) -> Iterator[Page]:
        """Communities hold other communities and collections."""
        waiting, seen = [self.start], set()
        while waiting:
            url = waiting.pop(0)
            if url in seen:
                continue
            seen.add(url)
            if (page := self.page(url)) is None:
                continue
            if any("CollectionViewer" in name for name in page.ids):
                yield page
            elif any("CommunityViewer" in name for name in page.ids):
                waiting += [link for link in page.to("/handle/") if re.search(r"/handle/\d+/\d+$", link)]

    def items(self, collection: Page) -> Iterator[str]:
        seen = {collection.url.split("?")[0], self.start}
        url: str | None = f"{collection.url.split('?')[0].rstrip('/')}/browse?type=dateissued"
        for _ in range(MAX_LIST_PAGES):
            page = self.page(url) if url else None
            if page is None:
                return
            # The trail and the menu link to the communities above, which the item page check leaves out.
            for link in page.to("/handle/"):
                if re.search(r"/handle/\d+/\d+$", link) and link not in seen:
                    seen.add(link)
                    yield link
            url = next((link for link, _, style in page.links if "next-page-link" in style), None)


@dataclass
class Paper:
    address: str
    file_url: str
    filename: str
    collection: str
    content: bytes


def new_papers(archive: Archive, match: str | None, have: set[str], visited: set[str]) -> Iterator[Paper]:
    """Papers whose collection, item or file name fits. Files in "have" and items in "visited" are not opened again."""
    wanted = re.compile(match, re.IGNORECASE) if match else None
    for collection in archive.collections():
        for address in archive.items(collection):
            if address in visited:
                continue
            item = archive.page(address)
            if item is None:
                continue
            for link in item.to("/bitstream/") if any("ItemViewer" in name for name in item.ids) else []:
                name = unquote(urlsplit(link).path.rsplit("/", 1)[-1])
                if not name.lower().endswith(".pdf") or link in have:
                    continue
                if wanted and not wanted.search(f"{collection.heading} {item.heading} {name}"):
                    continue
                reply = archive.get(link)
                if reply is None or not reply.content.startswith(b"%PDF") or len(reply.content) > MAX_BYTES:
                    log.warning("paper_left_out", name=name)
                    continue
                have.add(link)
                yield Paper(address, link, name, f"{collection.heading} {item.heading}", reply.content)
            visited.add(address)
