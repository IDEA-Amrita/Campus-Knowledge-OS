"""Ask a running instance known questions and score the answers.

The expected values were read by eye from the published pages, not produced by
the parser. Sync the intranet source and import CSE 2019 and CSE 2023 first.
The campus questions need an AI key, because their answers are written, and
use dates from the 2026-27 schedules.
Questions are asked as a visitor, so the visitor limit applies.
"""
import argparse
import sys
import time

import httpx

# question, text the answer must contain, expected source page
FACTS = [
    ("How many credits is 23CSE203?", "5 credits", 5),
    ("How many credits is 23CSE213?", "4 credits", 5),
    ("How many credits is 23CSE302?", "5 credits", 6),
    ("How many credits is 23CSE399?", "3 credits", 6),
    ("How many credits is 19MAT201?", "1 credit", 5),
    ("How many credits is 19CSE314?", "3 credits", 6),
    ("What is the L-T-P of 23CSE285?", "0-0-3", 5),
    ("Which semester is 19CSE312 in?", "semester 6", 6),
    ("cse 2023 4th sem subjects", "lists 6 courses", 5),
    ("What are the prerequisites of 19CSE213?", "19CSE101", 74),
    ("List the courses in semester 3 of CSE 2023", "lists 7 courses", 5),
    ("List the courses in semester 3 of CSE 2019", "lists 9 courses", 5),
]
# question, texts of which one must be in the answer, part of the expected source's name
CAMPUS = [
    ("When is the end semester exam for 23CSE303 Theory of Computation?", ("12/11/2026", "12 November 2026", "November 12, 2026"), "2024 Admissions"),
    ("When is the end semester exam of 23CIE301 Geotechnical Engineering?", ("27/10/2026", "27 October 2026", "October 27, 2026"), "2024 Admissions"),
    ("What is the mid term exam date of 23CSE335 Block Chain for ECE 2024 batch?", ("21/08/2026", "21 August 2026", "August 21, 2026"), "2024 Admissions"),
    ("When is the mid term of 23CSE101 Computational Problem Solving for the 2026 batch?", ("17.09.2026", "17/09/2026", "17 September 2026", "September 17, 2026"), "2026 Admissions"),
    ("mid term dates for 2nd year cse", ("22 August 2026",), "2025 Admissions"),
    ("when is dbms midterm for cse 2025 batch", ("18 August 2026",), "2025 Admissions"),
    ("for cseb sem 4 monday which all classes there in timetable?", ("14:05 to 14:55: Computer Organization",), "BTech CSE, semester 4, section B"),
    ("What should I bring to the hostel?", ("bucket",), "Hostel"),
    ("How do I book a transit room in the guest house?", ("four days", "4 days"), "Transit Room"),
    ("Which bus goes to Gandhipuram?", ("Ganapathy", "Nallampalayam"), "Bus Route"),
]
# Nothing in the sources answers these, so the system must not state an answer.
UNANSWERABLE = ["What is the capital of Japan?", "Who is the prime minister of France?", "How many credits is 23CSE999?",
                "What is the hostel fee for 2031?", "When is the end semester exam for 23CSE999?",
                "What is the bitcoin price today?"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8001")
    failures = 0
    with httpx.Client(base_url=parser.parse_args().api.rstrip("/") + "/api/v1", timeout=30) as client:
        def ask(question: str) -> dict:
            response = client.post("/ask", json={"query": question})
            if response.status_code == 429:
                time.sleep(int(response.headers.get("Retry-After", 60)))
                response = client.post("/ask", json={"query": question})
            response.raise_for_status()
            return response.json()

        for question, expected, page in FACTS:
            result = ask(question)
            correct = expected.casefold() in (result["answer"] or "").casefold()
            cited = page in [item["page"] for item in result["citations"]]
            failures += not (correct and cited)
            print(f"{'ok  ' if correct and cited else 'FAIL'} {question} answer={correct} page={cited}"
                  + ("" if correct and cited else f" | {result['answer'] or result['abstention_reason']}"))
        for question, expected, source in CAMPUS:
            result = ask(question)
            correct = any(text.casefold() in (result["answer"] or "").casefold() for text in expected)
            cited = any(source.casefold() in item["document_name"].casefold() for item in result["citations"])
            failures += not (correct and cited)
            print(f"{'ok  ' if correct and cited else 'FAIL'} {question} answer={correct} source={cited}"
                  + ("" if correct and cited else f" | {result['answer'] or result['abstention_reason']}"))
        for question in UNANSWERABLE:
            result = ask(question)
            failures += not result["abstained"]
            print(f"{'ok  ' if result['abstained'] else 'FAIL'} {question} abstained={result['abstained']} "
                  f"related sources shown={len(result['citations'])}")
    total = len(FACTS) + len(CAMPUS) + len(UNANSWERABLE)
    print(f"{total - failures} of {total} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
