"""Asks a running instance questions with known answers and scores what it says.

    uv run --project backend python evaluation/runner.py
    uv run --project backend python evaluation/runner.py --category timetable

The expected facts were read by eye from the published pages, not produced by the system.
Off-topic questions pass when nothing is cited and no fact is stated.
"""

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).parent
QUICK_PAUSE = 5.1


def judge(item: dict, reply: dict) -> list[str]:
    """What is wrong with the reply. Empty when it passes."""
    said = (reply["answer"] or "").casefold()
    problems = [f"says {text}" for text in item["must_not_contain"] if text.casefold() in said]
    if item["should_abstain"]:
        # Related facts, marked as such, are not an answer.
        if not reply["abstained"] and not reply.get("partial") and reply["citations"]:
            problems.append("answered instead of saying it can't")
        return problems
    if reply.get("partial"):
        problems.append("gave only related facts")
    if reply["abstained"]:
        return [f"abstained: {reply['abstention_reason']}"]
    missing = [choices for choices in item["expected_any"] if not any(text.casefold() in said for text in choices)]
    problems += [f"lacks {' or '.join(choices)}" for choices in missing]
    cited = reply["citations"]
    if item["expected_page"] and item["expected_page"] not in [source["page"] for source in cited]:
        problems.append(f"doesn't cite page {item['expected_page']}")
    name = (item["expected_document"] or "").casefold()
    # A lesson is written by a model and says so. It has a source only when papers or the syllabus hold the topic.
    needs_source = item.get("needs_source", True)
    if needs_source and not any(name in source["document_name"].casefold() for source in cited):
        problems.append(f"doesn't cite {item['expected_document'] or 'a source'}")
    return problems


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Answers hold characters that a Windows console may not know.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--dataset", type=Path, default=ROOT / "datasets" / "m1_benchmark.json")
    parser.add_argument("--password", default="CampusOS@123")
    parser.add_argument("--category")
    parser.add_argument("--pause", type=float, default=5, help="Seconds between questions, for free AI limits")
    options = parser.parse_args()
    items = json.loads(options.dataset.read_text(encoding="utf-8"))
    items = [item for item in items if options.category in (None, item["category"])]
    results: list[dict] = []
    tokens: dict[str, str] = {}
    conversation = None
    with httpx.Client(base_url=options.api.rstrip("/") + "/api/v1", timeout=90) as client:
        for item in items:
            if item["user"] not in tokens:
                login = client.post("/auth/login", json={"email": item["user"], "password": options.password})
                login.raise_for_status()
                tokens[item["user"]] = login.json()["access_token"]
            body = {
                "message": item["query"],
                "conversation_id": conversation if item["follows_previous"] else None,
            }
            headers = {"Authorization": f"Bearer {tokens[item['user']]}"}
            for attempt in range(3):
                started = time.monotonic()
                response = client.post("/chat", json=body, headers=headers)
                if response.status_code not in (429, 503) or attempt == 2:
                    break
                time.sleep(20)
            seconds = round(time.monotonic() - started, 1)
            reply = response.json()
            if response.is_success:
                conversation = reply["conversation_id"]
                problems = judge(item, reply)
            else:
                problems = [f"HTTP {response.status_code}: {reply.get('message')}"]
            results.append({**item, "seconds": seconds, "retries": attempt, "problems": problems, "reply": reply})
            print(f"{'FAIL' if problems else 'ok  '} {seconds:5}s {item['query']}", *problems, sep="  ", flush=True)
            # Answers from the records use no language model, but the limit on questions a minute still holds.
            time.sleep(options.pause if seconds > 1 else QUICK_PAUSE)
    passed = sum(not result["problems"] for result in results)
    times = sorted(result["seconds"] for result in results)
    print(f"\n{passed} of {len(results)} passed; half of the answers took {times[len(times) // 2]} s or less")
    report = ROOT / "results" / f"{options.dataset.stem}-{datetime.now():%Y%m%d-%H%M%S}.json"
    report.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
