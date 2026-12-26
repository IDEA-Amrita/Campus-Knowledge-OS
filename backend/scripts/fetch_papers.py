"""Copy question papers from the campus archive. Works only on the campus network.

    python scripts/fetch_papers.py --list                                   # what the archive holds
    python scripts/fetch_papers.py --match "database|data struct|CSE30"     # save matching papers
    python scripts/ingest_cli.py --manifest ../data/import/papers/manifest.jsonl

The words to match are looked for in the name of the collection, the item and the file. One page is opened at a time
with a pause after it, the archive's robots.txt is followed, no login is used, and files already saved are skipped, so
it can be stopped and started again.
"""

import argparse
import hashlib
import json
import re
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

ARCHIVE = "http://dspace.amritanet.edu:8080/xmlui/handle/123456789/151"
AGENT = "campus-knowledge-os"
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
    robots: RobotFileParser = field(default_factory=RobotFileParser)
    refused: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        reply = self.client.get(urljoin(self.start, "/robots.txt"))
        # No rules file means that everything public may be read.
        self.robots.parse(reply.text.splitlines() if reply.status_code == 200 else [])

    def get(self, url: str) -> httpx.Response | None:
        """None when the archive doesn't allow the page, asks for a login or fails."""
        if urlsplit(url).netloc != urlsplit(self.start).netloc:
            return None
        if not self.robots.can_fetch(AGENT, url):
            self.refused.append(url)
            return None
        time.sleep(self.delay)
        try:
            reply = self.client.get(url)
            reply.raise_for_status()
        except httpx.HTTPError as problem:
            print(f"  Could not open {url}: {type(problem).__name__}")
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


def fetch(archive: Archive, out: Path, match: str | None, limit: int) -> int:
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "manifest.jsonl"
    lines = manifest.read_text(encoding="utf-8").splitlines() if manifest.exists() else []
    have = {json.loads(line)["metadata"]["file_url"] for line in lines if line.strip()}
    wanted = re.compile(match, re.IGNORECASE) if match else None
    visited: set[str] = set()
    saved = 0
    for collection in archive.collections():
        print(collection.heading)
        for address in archive.items(collection):
            if address in visited:
                continue
            visited.add(address)
            item = archive.page(address)
            if item is None or not any("ItemViewer" in name for name in item.ids):
                continue
            for link in item.to("/bitstream/"):
                name = unquote(urlsplit(link).path.rsplit("/", 1)[-1])
                if not name.lower().endswith(".pdf") or link in have:
                    continue
                if wanted and not wanted.search(f"{collection.heading} {item.heading} {name}"):
                    continue
                reply = archive.get(link)
                if reply is None or not reply.content.startswith(b"%PDF") or len(reply.content) > MAX_BYTES:
                    print(f"  Left out {name}")
                    continue
                file = f"{hashlib.sha256(reply.content).hexdigest()[:16]}.pdf"
                (out / file).write_bytes(reply.content)
                entry = {
                    "file": file,
                    "filename": name,
                    "doc_type": "pyq",
                    "source_url": address,
                    "metadata": {"collection": f"{collection.heading} {item.heading}", "file_url": link},
                }
                with manifest.open("a", encoding="utf-8") as lines_out:
                    lines_out.write(json.dumps(entry) + "\n")
                have.add(link)
                saved += 1
                print(f"  {saved}. {item.heading or name}")
                if saved >= limit:
                    return saved
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default=ARCHIVE)
    parser.add_argument("--match", help="Save only papers whose names match this pattern")
    parser.add_argument("--list", action="store_true", help="Only show the collections")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--delay", type=float, default=1.5, help="Seconds between requests, at least 1")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "data" / "import" / "papers")
    options = parser.parse_args()
    with httpx.Client(headers={"User-Agent": AGENT}, timeout=30, follow_redirects=True) as client:
        try:
            archive = Archive(options.start, max(options.delay, 1.0), client)
        except httpx.HTTPError:
            print("The archive can't be reached. It opens only on the campus network.")
            return 1
        if options.list:
            for page in archive.collections():
                print(f"{page.heading}  {page.url}")
        else:
            print(f"{fetch(archive, options.out, options.match, options.limit)} papers saved in {options.out}")
        if archive.refused:
            print(f"{len(archive.refused)} pages were left out because the archive asks programs not to open them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
