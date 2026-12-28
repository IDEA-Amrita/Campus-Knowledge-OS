# Demo, about 8 minutes

Start with `docker compose up -d --wait` and open http://localhost:3000. The sign-in page lists the development accounts.

**Before you begin**

- Ask one question to load the search model.
- Free AI services can be busy. Steps 1, 2, 5 and 7 don't need them, so they always work.

## 1. Exact answers (CSE student)

Ask in one chat:

1. `daa credits`. The answer comes from the curriculum. Open the source to see the page.
2. `what are its prerequisites`. It remembers the course.
3. `os textbook for cse 2023`

## 2. Timetable and teachers

1. `for cse b sem 4 which day they have lab classes?`
2. `is ramraj t available at friday slot 4?`. It only knows about classes, and says so.
3. Open **Timetables** and show a class and a teacher.

## 3. Campus life

`Which bus goes to Gandhipuram?`

## 4. It says when it doesn't know

1. `How many credits is 23CSE999?`. There is no such course.
2. `What is the hostel fee for 2031?`. No document says it.

## 5. A notice, from upload to student

1. Sign in as the CSE administrator. Open **Documents** and add a circular that you made for the demo.
2. Open **Check notices**. Compare what was read with the original, correct a date and approve it.
3. Sign in as the CSE student. The notice is under **Notices**. Set a reminder.
4. Upload a second version with a new date. The page shows what changed and asks whether it replaces the first.

Approve only circulars made for the demo. Approving a real one makes it visible to its audience.

## 6. Question papers

Open **Question papers** and search `deadlock in dbms`. Each result opens the question as it was printed, with its marks. Then ask the chat `which topics are asked most in dbms?`. Papers have to be loaded first, from the campus network.

## 7. Who may see what

1. Sign in as the ECE student. A notice for CSE isn't there, and the chat doesn't find it either.
2. Sign in as the platform administrator and open **Audit log**. The uploads, approvals and sign-ins are listed. Rows can't be changed or deleted, even in the database.
