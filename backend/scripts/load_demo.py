"""Load a synthetic demonstration through the real API, worker, and review steps.

Every document is generated here and marked as synthetic. Requires a running
API and worker, and a `.env` whose POSTGRES_URL reaches the same database.
Run from `backend/`: python scripts/load_demo.py
"""
import argparse
import asyncio
from datetime import date, timedelta
import json
from pathlib import Path
import secrets
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import pymupdf
from sqlalchemy import text

from app.core.auth import hash_password
from app.core.database import SessionLocal, engine

NOTE = "Synthetic demonstration document. Not issued by the university."
ACCOUNTS_FILE = Path(__file__).resolve().parents[1] / "data" / "demo-accounts.txt"


def build_pdf(pages: list[list], *, scanned: bool = False) -> bytes:
    """Lines are strings, or tuples of cells drawn as a table row."""
    # The label is a picture, so it is visible but never becomes extracted text.
    with pymupdf.open() as label:
        strip = label.new_page(width=400, height=16)
        strip.insert_text((0, 11), NOTE, fontsize=8, color=(0.4, 0.4, 0.4))
        banner = strip.get_pixmap(dpi=200)
    with pymupdf.open() as pdf:
        for lines in pages:
            page = pdf.new_page()
            page.insert_image(pymupdf.Rect(60, 18, 460, 34), pixmap=banner)
            y = 60
            for line in lines:
                if isinstance(line, tuple):
                    for x, cell in zip((60, 105, 170, 400, 425, 450, 480), line):
                        page.insert_text((x, y), str(cell), fontsize=10)
                    y += 18
                else:
                    heading = line.isupper()
                    remaining = page.insert_textbox((60, y - 11, 535, y + 200), line, fontsize=12 if heading else 10.5,
                                                    fontname="hebo" if heading else "helv")
                    y += 216 - remaining
        if not scanned:
            return pdf.tobytes(garbage=3, deflate=True)
        with pymupdf.open() as images:
            for page in pdf:
                picture = page.get_pixmap(dpi=200)
                images.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, pixmap=picture)
            return images.tobytes(garbage=3, deflate=True)


HEADER = ("Cat.", "Code", "Title", "L", "T", "P", "Cr")
CURRICULUM = [
    ["B.TECH COMPUTER SCIENCE AND ENGINEERING", "Curriculum, 2019 regulation", "SEMESTER III", HEADER,
     ("MAT", "19MAT201", "Numerical Methods", 3, 0, 2, 4), ("CSE", "19CSE201", "Advanced Programming", 2, 0, 3, 3),
     ("CSE", "19CSE202", "Database Management Systems", 3, 0, 2, 4), ("CSE", "19CSE204", "Object Oriented Paradigm", 2, 0, 3, 3),
     "SEMESTER IV", HEADER,
     ("CSE", "19CSE211", "Computer Organization and Architecture", 3, 1, 0, 4), ("CSE", "19CSE212", "Data Structures and Algorithms", 3, 0, 2, 4),
     ("CSE", "19CSE213", "Operating Systems", 3, 0, 2, 4), ("CSE", "19CSE214", "Theory of Computation", 3, 0, 0, 3),
     "SEMESTER V", HEADER,
     ("CSE", "19CSE301", "Computer Networks", 3, 0, 2, 4), ("CSE", "19CSE302", "Design and Analysis of Algorithms", 3, 0, 2, 4),
     "PROFESSIONAL ELECTIVES", HEADER,
     ("PE", "19CSE431", "Information Retrieval", 3, 0, 0, 3), ("PE", "19CSE434", "Cloud Computing", 3, 0, 0, 3)],
    [("CSE", "19CSE212", "Data Structures and Algorithms", 3, 0, 2, 4), "Pre-Requisite(s): 19CSE201 Advanced Programming",
     "Unit 1 Linear structures", "Arrays, linked lists, stacks and queues, with analysis of time and space.",
     "Unit 2 Trees and heaps", "Binary trees, binary search trees, AVL trees, heaps and priority queues.",
     "Unit 3 Graphs and hashing", "Graph traversal, shortest paths, minimum spanning trees and hash tables."],
    [("CSE", "19CSE213", "Operating Systems", 3, 0, 2, 4), "Pre-Requisite(s): 19CSE211, 19CSE212",
     "Unit 1 Processes", "Processes, threads, CPU scheduling and context switching.",
     "Unit 2 Synchronisation", "Critical sections, semaphores, monitors and deadlock handling.",
     "Unit 3 Memory and storage", "Paging, segmentation, virtual memory, page replacement and file systems."],
]


def paper(code: str, name: str, year: int, semester: str, questions: list[str]) -> list[list]:
    return [["B.TECH END SEMESTER EXAMINATION", f"December {year}", f"{semester} Semester", f"{code} {name}",
             "Answer all questions", *questions]]


DS_2023 = paper("19CSE212", "Data Structures and Algorithms", 2023, "Fourth", [
    "1. Define a priority queue and state one use. [2]",
    "2. Explain insertion in an AVL tree with rotations. Use the keys 10, 20, 30, 40 and 50. [10]",
    "OR", "2. Compare linear probing with separate chaining for hash tables. [10]",
    "3. For a weighted graph with six vertices:", "a) Find the shortest paths using Dijkstra's algorithm. [6]",
    "b) Find a minimum spanning tree using Prim's algorithm. [4]"])
DS_2022 = paper("19CSE212", "Data Structures and Algorithms", 2022, "Fourth", [
    "1. Differentiate a stack from a queue. [2]", "2. Build a binary search tree and delete a node with two children. [8]",
    "3. Describe heap sort and derive its time complexity. [10]"])
OS_2022 = paper("19CSE213", "Operating Systems", 2022, "Fourth", [
    "1. What is a context switch? [2]", "2. Explain deadlock prevention and avoidance with an example. [10]",
    "3. Compare FIFO and LRU page replacement for a reference string. [8]"])


def written(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


async def create_users() -> dict[str, tuple[str, str]]:
    users = {"Platform administrator": ("admin@campusos.dev", "platform_admin", None, None),
             "CSE department administrator": ("cse.admin@campusos.dev", "department_admin", "CSE", None),
             "CSE student": ("student@campusos.dev", "student", "CSE", "2019"),
             "ECE student (must not see CSE data)": ("ece.student@campusos.dev", "student", "ECE", "2019")}
    accounts = {}
    async with SessionLocal() as session:
        for label, (email, role, department, regulation) in users.items():
            password = secrets.token_urlsafe(12)
            await session.execute(text("""
                INSERT INTO users(id,email,hashed_password,role,department_code,regulation_year,is_active)
                VALUES(:id,:email,:password,:role,:department,:regulation,true)
                ON CONFLICT(email) DO UPDATE SET hashed_password=EXCLUDED.hashed_password,role=EXCLUDED.role,
                  department_code=EXCLUDED.department_code,regulation_year=EXCLUDED.regulation_year,is_active=true
            """), {"id": uuid4(), "email": email, "password": hash_password(password), "role": role,
                   "department": department, "regulation": regulation})
            accounts[label] = (email, password)
        await session.commit()
    await engine.dispose()
    return accounts


def load(base_url: str, accounts: dict[str, tuple[str, str]], with_curriculum: bool) -> None:
    today = date.today()
    with httpx.Client(base_url=base_url.rstrip("/") + "/api/v1", timeout=60) as client:
        email, password = accounts["CSE department administrator"]
        login = client.post("/auth/login", json={"email": email, "password": password})
        login.raise_for_status()
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"

        def upload(name: str, kind: str, body: bytes, **metadata) -> str:
            response = client.post("/admin/documents", files={"file": (name, body, "application/pdf")},
                                   data={"doc_type": kind, "metadata": json.dumps(metadata)})
            if response.status_code == 409:
                return response.json()["details"]["document_id"]
            response.raise_for_status()
            return response.json()["document_id"]

        documents = [
            upload("19CSE212 December 2023 (demo).pdf", "pyq", build_pdf(DS_2023), branch="CSE"),
            upload("19CSE212 December 2022 (demo).pdf", "pyq", build_pdf(DS_2022), branch="CSE"),
            upload("19CSE213 December 2022, scanned (demo).pdf", "pyq", build_pdf(OS_2022, scanned=True), branch="CSE"),
        ]
        if with_curriculum:
            # Conflicts with the published CSE 2019 curriculum, so the two are not loaded together.
            documents.append(upload("CSE 2019 curriculum (demo).pdf", "curriculum", build_pdf(CURRICULUM), regulation_year="2019"))
        due, revised = today + timedelta(days=12), today + timedelta(days=19)
        first = upload("Exam registration (demo).pdf", "notice", build_pdf([[
            "END SEMESTER EXAM REGISTRATION", "Office of the Controller of Examinations", f"Date: {written(today)}",
            f"Submit the exam registration form by {written(due)}.", "Pay the examination fee at the accounts office.",
            "Bring your identity card on the day of the exam."]]))
        documents.append(first)
        documents.append(upload("Exam registration, extended (demo).pdf", "notice", build_pdf([[
            "END SEMESTER EXAM REGISTRATION EXTENDED", "Office of the Controller of Examinations", f"Date: {written(today)}",
            f"Submit the exam registration form by {written(revised)}."]])))
        waiting, deadline = set(documents), time.monotonic() + 120
        while waiting:
            if time.monotonic() > deadline:
                raise SystemExit("Documents are still queued. Is the worker running? Check GET /ready")
            time.sleep(1)
            for document in list(waiting):
                state = client.get(f"/admin/documents/{document}").json()
                if state["status"] == "failed":
                    raise SystemExit(f"{state['filename']}: {state['error_message']}")
                if state["status"] in {"text_extracted", "indexed"}:
                    print(f"  {state['filename']}: {state['status']}")
                    waiting.discard(document)
        # Approve the first notice. The extension stays pending so the review step can be shown.
        for notice in client.get("/admin/notices").json()["items"]:
            if notice["document_id"] == first:
                client.post(f"/admin/notices/{notice['id']}/verify", json={
                    "action": "approve", "corrections": {"issuing_authority": "Controller of Examinations", "issue_date": str(today)},
                    "verified_action_ids": [item["id"] for item in notice["actions"] if item["deadline"]]}).raise_for_status()
        if not client.get("/timetable").json()["total"]:
            # Weekday 0 is Sunday.
            for weekday, start, end, title, code in ((1, "09:00", "09:50", "Data Structures and Algorithms", "19CSE212"),
                                                     (1, "10:00", "10:50", "Operating Systems", "19CSE213"),
                                                     (3, "11:00", "12:40", "Operating Systems Lab", "19CSE213"),
                                                     (5, "09:00", "09:50", "Theory of Computation", "19CSE214")):
                client.post("/admin/timetable", json={"title": title, "course_code": code, "weekday": weekday, "starts_at": start,
                                                      "ends_at": end, "semester": 4, "room": "Demo room 101"}).raise_for_status()
        client.put("/admin/campus/info/library-hours", json={
            "category": "facilities", "title": "Library hours (demo)", "content": "Synthetic example of a campus information entry.",
            "data": {"weekdays": "08:00 to 22:00", "weekend": "09:00 to 18:00"}}).raise_for_status()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8001")
    parser.add_argument("--with-curriculum", action="store_true",
                        help="also load a made-up CSE 2019 curriculum; use only when no real one is imported")
    arguments = parser.parse_args()
    base_url = arguments.api
    accounts = asyncio.run(create_users())
    lines = [f"{label}: {email}  {password}" for label, (email, password) in accounts.items()]
    ACCOUNTS_FILE.parent.mkdir(exist_ok=True)
    ACCOUNTS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Processing demo documents")
    load(base_url, accounts, arguments.with_curriculum)
    print("\nDemo accounts (also in backend/data/demo-accounts.txt, which Git ignores):")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
