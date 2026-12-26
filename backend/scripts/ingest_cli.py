"""Add files from this computer. The worker reads them in the background.

    python scripts/ingest_cli.py --manifest ../data/import/manifest.jsonl
    python scripts/ingest_cli.py handbook.pdf --doc-type curriculum --title "CSE" --department CSE --regulation 2023

Each manifest line is a JSON object with "file" (relative to the manifest), "doc_type", and optionally "title",
"source_url", "metadata", "permitted_roles" and "permitted_departments". Files already added are skipped.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import get_engine, get_sessionmaker
from app.services.document_service import add_document, close_pool, enqueue, problem_with


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--doc-type", choices=("curriculum", "campus", "notice", "pyq"))
    parser.add_argument("--title")
    parser.add_argument("--department")
    parser.add_argument("--regulation")
    parser.add_argument("--only", help="Add only the entries whose title contains this text")
    options = parser.parse_args()
    if options.manifest:
        lines = options.manifest.read_text(encoding="utf-8").splitlines()
        entries = [json.loads(line) for line in lines if line.strip()]
        for entry in entries:
            entry["file"] = options.manifest.parent / entry["file"]
    elif options.file and options.doc_type:
        details = {"department_code": options.department, "regulation_year": options.regulation}
        metadata = {key: value for key, value in details.items() if value}
        title = options.title or options.file.stem
        entries = [{"file": options.file, "doc_type": options.doc_type, "title": title, "metadata": metadata}]
    else:
        parser.error("give a manifest, or a file and its --doc-type")
    if options.only:
        entries = [entry for entry in entries if options.only.lower() in (entry.get("title") or "").lower()]
    added = skipped = refused = 0
    async with get_sessionmaker()() as db:
        for entry in entries:
            path: Path = entry.pop("file")
            filename = entry.pop("filename", path.name)
            content = await asyncio.to_thread(path.read_bytes)
            if problem := problem_with(content, Path(filename).suffix.lower(), entry["doc_type"]):
                print(f"Refused {filename}: {problem}")
                refused += 1
                continue
            document_id, created = await add_document(
                db, content=content, filename=filename, origin="cli_seed", **entry
            )
            if created:
                await enqueue(document_id)
            added, skipped = added + created, skipped + (not created)
    await close_pool()
    await get_engine().dispose()
    print(f"{added} added, {skipped} already there, {refused} refused")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
