"""Scores the latest complete run of every question set against the project's targets, as a Markdown table.

    uv run --project backend python evaluation/report.py

Run evaluation/runner.py for each question set first.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent


def latest(dataset: Path) -> list[dict] | None:
    """The newest run that asked every question of the set as it is now."""
    asked = [item["id"] for item in json.loads(dataset.read_text(encoding="utf-8"))]
    for path in sorted((ROOT / "results").glob(f"{dataset.stem}-*.json"), reverse=True):
        results = json.loads(path.read_text(encoding="utf-8"))
        if [result["id"] for result in results] == asked:
            print(f"{dataset.stem}: {path.name}", file=sys.stderr)
            return results
    print(f"{dataset.stem}: not run yet", file=sys.stderr)
    return None


def share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "none asked"


def main() -> None:
    rows: list[dict] = []
    print("| Question set | Passed | Half answered within | 95% within |\n|---|---|---|---|")
    for dataset in sorted((ROOT / "datasets").glob("*_benchmark.json")):
        if "query" not in json.loads(dataset.read_text(encoding="utf-8"))[0]:
            continue  # The notice cases are checked by the tests, not by asking.
        if results := latest(dataset):
            times = sorted(result["seconds"] for result in results)
            passed = sum(not result["problems"] for result in results)
            middle, slow = times[len(times) // 2], times[int(len(times) * 0.95)]
            print(f"| {dataset.stem} | {share(passed, len(results))} | {middle} s | {slow} s |")
            rows += results
    replied = [row for row in rows if "answer" in row["reply"]]
    answerable = [row for row in replied if not row["should_abstain"]]
    unanswerable = [row for row in replied if row["should_abstain"]]
    answered = [row for row in answerable if not row["reply"]["abstained"]]
    abstained = [row for row in replied if row["reply"]["abstained"]]

    def without(items: list[dict], *starts: str) -> int:
        return sum(not any(problem.startswith(starts) for problem in item["problems"]) for item in items)

    cited, correct = without(answered, "doesn't cite"), without(answered, "says", "lacks")
    print("\n| Measure | Target | Result |\n|---|---|---|")
    kept = without(unanswerable, "answered", "says")
    right = sum(row["should_abstain"] for row in abstained)
    for measure, target, result in (
        ("Answers that cite the right document and page", "at least 90%", share(cited, len(answered))),
        ("Answers with a wrong or missing fact", "0%", share(len(answered) - correct, len(answered))),
        ("Unanswerable questions not answered", "at least 85%", share(kept, len(unanswerable))),
        ('"I don\'t know" replies that were right', "at least 90%", share(right, len(abstained))),
        ("Questions without a reply, because the free AI was busy", "", share(len(rows) - len(replied), len(rows))),
    ):
        print(f"| {measure} | {target} | {result} |")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
