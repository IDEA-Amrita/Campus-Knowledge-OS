"""Copy the published timetables of teachers from the campus intranet. They need no login and no campus network.

    python scripts/fetch_staff_timetables.py --year 2026_27 --semester E

Uses the same form as a visitor of https://intranet.cb.amrita.edu/TimeTable/Faculty/, one request a second. Teachers
already looked up are skipped when it is started again. The staff numbers in the addresses are not kept.
"""

import argparse
import html
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import httpx

PAGE = "https://intranet.cb.amrita.edu/TimeTable/Faculty/"
AGENT = "Mozilla/5.0 (compatible; document reader)"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--year", default="2026_27")
    parser.add_argument("--semester", choices=("O", "E"), required=True, help="Odd or even")
    parser.add_argument("--delay", type=float, default=1.0)
    default = Path(__file__).resolve().parents[2] / "data" / "import" / "staff"
    parser.add_argument("--out", type=Path, default=default)
    options = parser.parse_args()
    folder = options.out / f"{options.year}_{options.semester}"
    folder.mkdir(parents=True, exist_ok=True)
    notes = folder / "checked.json"
    checked: dict[str, str | None] = json.loads(notes.read_text(encoding="utf-8")) if notes.exists() else {}

    with httpx.Client(headers={"User-Agent": AGENT}, timeout=30) as client:

        def get(url: str, form: dict[str, str] | None = None) -> httpx.Response:
            time.sleep(max(options.delay, 1.0))
            reply = client.post(url, data=form) if form else client.get(url)
            return reply.raise_for_status()

        try:
            first = get(PAGE).text
            listed = first[first.find('id="drop_1"') : first.find('id="wait_1"')]
            for value in filter(str.strip, re.findall(r'<option value="([^"]*)"', listed)):
                names = get(f"{PAGE}funcStaffTimeTable.php?{httpx.QueryParams(func='drop_1', drop_var=value)}").text
                people = sorted({html.unescape(name).strip() for name in re.findall(r'value="\d+">([^<]+)', names)})
                for person in people:
                    key = f"{person} - {value.strip()}"
                    if key in checked:
                        continue
                    form = {"faculty": key, "Nyear": options.year, "Nsem": options.semester}
                    shown = get(f"{PAGE}index.php", {**form, "NAMEshwbutton": "Show Details"}).text
                    link = re.search(r"PDF/[^\"' >]+\.pdf", shown, re.IGNORECASE)
                    checked[key] = None
                    if link and (content := get(urljoin(PAGE, link[0])).content).startswith(b"%PDF"):
                        checked[key] = re.sub(r"[^\w-]+", "_", key).strip("_") + ".pdf"
                        (folder / str(checked[key])).write_bytes(content)
                    notes.write_text(json.dumps(checked, indent=1), encoding="utf-8")
                print(
                    f"{value.strip()}: {len(people)} teachers, {sum(map(bool, checked.values()))} found so far",
                    flush=True,
                )
        except httpx.HTTPError as problem:
            print(f"Stopped: {type(problem).__name__}. Start it again to go on.")
            return 1
    print(f"{sum(map(bool, checked.values()))} of {len(checked)} teachers have a timetable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
