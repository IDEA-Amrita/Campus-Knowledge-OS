"""Copy question papers from the campus archive. Works only on the campus network.

    python scripts/fetch_papers.py --list                                   # what the archive holds
    python scripts/fetch_papers.py --match "database|data struct|CSE30"     # save matching papers
    python scripts/ingest_cli.py --manifest ../data/import/papers/manifest.jsonl

The words to match are looked for in the name of the exam and the file. One page is opened at a time
with a pause after it, the archive's robots.txt is followed, no login is used, and files already saved are skipped, so
it can be stopped and started again.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.connectors.papers import AGENT, ARCHIVE, Archive, new_papers


def fetch(archive: Archive, out: Path, match: str | None, limit: int) -> int:
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "manifest.jsonl"
    lines = manifest.read_text(encoding="utf-8").splitlines() if manifest.exists() else []
    have = {json.loads(line)["metadata"]["file_url"] for line in lines if line.strip()}
    saved = 0
    for paper in new_papers(archive, match, have, set()):
        file = f"{hashlib.sha256(paper.content).hexdigest()[:16]}.pdf"
        (out / file).write_bytes(paper.content)
        entry = {
            "file": file,
            "filename": paper.filename,
            "doc_type": "pyq",
            "source_url": paper.address,
            "metadata": {"collection": paper.collection, "file_url": paper.file_url},
        }
        with manifest.open("a", encoding="utf-8") as lines_out:
            lines_out.write(json.dumps(entry) + "\n")
        saved += 1
        print(f"  {saved}. {paper.collection or paper.filename}")
        if saved >= limit:
            break
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", default=ARCHIVE)
    parser.add_argument("--match", help="Save only papers whose names match this pattern")
    parser.add_argument("--list", action="store_true", help="Only show the exams")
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
            for address in archive.items():
                if (page := archive.page(address)) and any("ItemViewer" in name for name in page.ids):
                    print(f"{page.heading}  {page.url}")
        else:
            print(f"{fetch(archive, options.out, options.match, options.limit)} papers saved in {options.out}")
        if archive.refused:
            print(f"{len(archive.refused)} pages were left out because the archive asks programs not to open them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
