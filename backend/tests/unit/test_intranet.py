"""Reading the intranet pages. The shapes were copied from the live site on 25 December 2026."""

from datetime import date

import httpx
import pytest

from app.connectors.base import PoliteClient, SourceUnavailable
from app.connectors.intranet import (
    HOST,
    IntranetConnector,
    _regulation_year,
    parse_circulars,
    parse_curricula,
    programme_code,
    programme_slug,
)

CIRCULARS = """<a href="/2026/calendar/Menu.pdf">Menu link</a><ul>
<li>20-11-2026 <span>NEW</span><a href="/2026/Circular/Elective.pdf">Elective Change (Sem 4)</a></li>
<li>13-11-2026 <a href="https://status.cloud.microsoft/">Service Health</a></li>
<li>15-08-2026 <a href="/2026/Circular/80th.pdf">80<sup>th</sup> Independence Day</a></li></ul>"""
CURRICULA = """<ul><li><a href="/a/BTech_Regulations_2019_Syllabus.pdf">B. Tech-2019 REGULATIONS</a></li>
<li><a href="/2025/Syllabus/CSE-2019.pdf">B.TECH. COMPUTER SCIENCE AND ENGINEERING - 2019</a></li>
<li><a href="/2025/Syllabus/Chem.pdf">B.TECH. CHEMICAL ENGINEERING</a></li></ul>
<p><a href="#2023Btech"><strong>2023 B.Tech Curriculum</strong></a></p>
<ul><li><a href="/2025/Syllabus/CSE-2023.pdf">B.TECH. COMPUTER SCIENCE AND ENGINEERING</a></li></ul>"""
BODY = '<article><div class="field--name-body">{}</div></article>'


def site(pages, opened=None, max_bytes=1_000_000):
    def reply(request):
        if opened is not None:
            opened.append(request.url)
        value = pages.get(request.url.path, 404)
        if isinstance(value, httpx.Response):
            return value
        return httpx.Response(value) if isinstance(value, int) else httpx.Response(200, content=value)

    return PoliteClient(HOST, max_bytes=max_bytes, transport=httpx.MockTransport(reply), interval=0)


def test_circulars_need_a_listed_date_and_a_file_on_the_site():
    found = parse_circulars(CIRCULARS, site({}))
    assert [(item.url, item.title, item.published_on) for item in found] == [
        (f"https://{HOST}/2026/Circular/Elective.pdf", "Elective Change (Sem 4)", date(2026, 11, 20)),
        (f"https://{HOST}/2026/Circular/80th.pdf", "80th Independence Day", date(2026, 8, 15)),
    ]


def test_programme_and_year_are_named_only_when_stated():
    found = parse_curricula(CURRICULA, site({}))
    assert [(i.department_code, i.regulation_year) for i in found] == [("CSE", "2019"), ("CHE", None), ("CSE", "2023")]
    assert programme_code("B.TECH. COMPUTER SCIENCE AND ENGINEERING(CYBER SECURITY)") == "CYS"
    assert programme_code("B.TECH ARTIFICIAL INTELLIGENCE AND DATA SCIENCE (SOMETHING NEW)") is None
    assert programme_slug("INTEGRATED MSC CHEMISTRY-2022") == "IMSC-CHEMISTRY"
    assert programme_slug("New Electives") is None
    url = f"https://{HOST}/2026/Syllabus/"
    names = ("MTech-VLSI-2024.pdf", "MTech-VLSI.pdf", "Defence_11.10.2021.pdf")
    assert [_regulation_year("M.TECH VLSI", url + name) for name in names] == ["2024", None, None]


async def test_the_whole_site_is_sorted_and_past_years_are_kept_apart():
    table = BODY.format(
        "<h3>2023 Admissions</h3><table><tr><th>Program</th><th>Midterm</th></tr><tr><td>B.Tech</td>"
        '<td><span>NEW</span><a href="/x/BTech.pdf">Download</a></td></tr></table>'
    )
    pages = {
        "/robots.txt": "User-agent: *\nDisallow: /admin/",
        "/": '<a href="/exam-cell">Exams</a><a href="/resources/transport">Bus</a><a href="/admin/x">No</a>'
        '<a href="/2026/Dress_Code.pdf">Dress code</a><a href="/c/Fee.pdf">Fee notice</a><a href="/hr">No</a>'
        '<a href="/circulars/2026">C</a><a href="https://other.example/a.pdf">Elsewhere</a>',
        "/exam-cell": BODY.format(
            '<a href="/exam-cell/schedule-2026-2027">Now</a><a href="/exam-cell/schedule-2024-2025">Then</a>'
            '<a href="/x/Seating-BTech-2023.pdf">B.Tech</a>'
        ),
        "/exam-cell/schedule-2026-2027": f"<title>Schedule 2026-2027 | Site</title>{table}",
        "/exam-cell/schedule-2024-2025": f"<title>Schedule 2024-2025 | Site</title>{table.replace('/x/', '/old/')}",
        "/circulars/2026": '<li>20-11-2026 <a href="/c/Fee.pdf">Fee payment</a></li>',
        "/resources/transport": "<title>Bus routes | Site</title>"
        + BODY.format("<p>" + "Buses leave the campus at five. " * 10 + "</p>"),
        "/TimeTable/": "<option value=\"2026_27\" selected='selected'>"
        '<select name="drop_1"><option value="BTech"></select>',
        "/TimeTable/funcTimeTable.php": '<option value="CIV">CIV</option>',
        "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVA2.pdf": b"x",
        # The real server answers a missing file this way.
        "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVB2.pdf": httpx.Response(200, html="<title>View Time Table</title>"),
    }
    opened = []
    async with site(pages, opened) as client:
        items = await IntranetConnector(client, date(2026, 12, 25)).discover()
    found = {item.url.removeprefix(f"https://{HOST}"): item for item in items}
    assert {path: item.category for path, item in found.items()} == {
        "/c/Fee.pdf": "circulars",
        "/2026/Dress_Code.pdf": "campus",
        "/x/BTech.pdf": "exams",
        "/old/BTech.pdf": "archive",
        "/resources/transport": "campus",
        "/x/Seating-BTech-2023.pdf": "personal",
        "/TimeTable/PDF/2026_27/BTech/CIV/BTechCIVA2.pdf": "timetables",
    }
    assert found["/x/BTech.pdf"].title == "Schedule 2026-2027 \u00b7 2023 Admissions \u00b7 B.Tech \u00b7 Midterm"
    assert not {"/admin/x", "/hr"} & {url.path for url in opened}


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("/admin/x", "robots"),
        ("/big", "larger"),
        ("/login", "another site"),
        ("/private", "sign-in"),
        ("https://169.254.169.254/latest", "outside"),
        ("https://intranet.cb.amrita.edu.evil.test/", "outside"),
    ],
)
async def test_the_reader_stays_on_the_site_and_follows_its_rules(path, reason):
    opened = []
    pages = {
        "/robots.txt": "User-agent: *\nDisallow: /admin/",
        "/admin/x": "secret",
        "/big": b"x" * 50,
        "/login": httpx.Response(302, headers={"location": "https://login.example.com/"}),
        "/private": 403,
    }
    async with site(pages, opened, max_bytes=40) as client:
        with pytest.raises(SourceUnavailable, match=reason):
            await client.fetch(path)
    assert "/admin/x" not in [url.path for url in opened] and {url.host for url in opened} <= {HOST}
