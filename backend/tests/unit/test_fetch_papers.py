import json

import httpx

from app.connectors.papers import Archive, new_papers
from scripts.fetch_papers import fetch

HOST = "http://archive.test"
PAGES = {
    "/robots.txt": "User-agent: *\nDisallow: /handle/1/9\n",
    "/handle/1/2": '<div id="x_CommunityViewer_y"></div><a href="/handle/1/7">Another programme</a>',
    "/handle/1/1/browse": '<a href="/handle/1/2">Up</a><a href="/handle/1/4">Third semester</a>'
    '<a href="/handle/1/9">Closed</a><a href="http://other.test/handle/1/3">Elsewhere</a>'
    '<a class="next-page-link" href="/handle/1/1/older">Next</a>',
    "/handle/1/1/older": '<a href="/handle/1/5">First semester</a>',
    "/handle/1/4": '<div id="x_ItemViewer_y"></div><h1>Database Systems</h1><a href="/bitstream/1/4/CSE%20301.pdf?sequence=1">f</a>'
    '<a href="/bitstream/1/4/CSE%20301.pdf?sequence=1">again</a>',
    "/handle/1/5": '<div id="x_ItemViewer_y"></div><h1>Mathematics</h1><a href="/bitstream/1/5/MAT.pdf">f</a>',
    "/bitstream/1/4/CSE%20301.pdf": "%PDF-1.4 paper",
    "/bitstream/1/5/MAT.pdf": "%PDF-1.4 other",
}


def test_only_matching_papers_are_saved_and_the_rules_of_the_archive_are_followed(tmp_path):
    opened = []

    def reply(request):
        opened.append(str(request.url).split("?")[0])
        body = PAGES.get(request.url.raw_path.decode().split("?")[0])
        return httpx.Response(200, text=body) if body else httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        archive = Archive(f"{HOST}/handle/1/1", 0, client)
        assert fetch(archive, tmp_path, "database|CSE301", 10) == 1
        assert archive.refused == [f"{HOST}/handle/1/9"]
        assert fetch(archive, tmp_path, "database", 10) == 0
    assert not [url for url in opened if "other.test" in url or "/1/9" in url or "/1/7" in url or "MAT" in url]
    (entry,) = [json.loads(line) for line in (tmp_path / "manifest.jsonl").read_text().splitlines()]
    assert (tmp_path / entry["file"]).read_bytes() == b"%PDF-1.4 paper"
    assert (entry["filename"], entry["doc_type"], entry["source_url"]) == ("CSE 301.pdf", "pyq", f"{HOST}/handle/1/4")
    assert entry["metadata"]["collection"] == "Database Systems"


def test_items_seen_before_are_not_opened_again_and_time_runs_out():
    opened = []

    def reply(request):
        opened.append(request.url.path)
        body = PAGES.get(request.url.raw_path.decode().split("?")[0])
        return httpx.Response(200, text=body) if body else httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        visited: set[str] = set()
        found = list(new_papers(Archive(f"{HOST}/handle/1/1", 0, client), None, set(), visited))
        assert len(found) == 2 and visited == {f"{HOST}/handle/1/{number}" for number in (2, 4, 5)}
        opened.clear()
        assert not list(new_papers(Archive(f"{HOST}/handle/1/1", 0, client), None, set(), visited))
        assert "/handle/1/4" not in opened
        assert not list(new_papers(Archive(f"{HOST}/handle/1/1", 0, client, minutes=-1), None, set(), set()))


def test_a_paper_that_failed_is_tried_again():
    broken = {"/bitstream/1/5/MAT.pdf"}

    def reply(request):
        path = request.url.raw_path.decode().split("?")[0]
        body = None if path in broken else PAGES.get(path)
        return httpx.Response(200, text=body) if body else httpx.Response(503)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        visited: set[str] = set()
        have: set[str] = set()
        first = list(new_papers(Archive(f"{HOST}/handle/1/1", 0, client), None, have, visited))
        assert [paper.filename for paper in first] == ["CSE 301.pdf"] and f"{HOST}/handle/1/5" not in visited
        broken.clear()
        again = list(new_papers(Archive(f"{HOST}/handle/1/1", 0, client), None, have, visited))
        assert [paper.filename for paper in again] == ["MAT.pdf"]
