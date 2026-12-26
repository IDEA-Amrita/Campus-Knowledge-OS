# Data source inventory

Order follows the product decision: institutional sites, then Outlook, then campus infrastructure, then manual contributions.

| Phase | Source | Status | What was observed | Needed next |
|---|---|---|---|---|
| 1 | Amrita intranet, Coimbatore (`intranet.cb.amrita.edu`) | **Working** | Public site; its `robots.txt` allows the pages used. 503 files and pages imported, listed below | University confirmation that republishing is acceptable |
| 1 | AUMS | **Blocked** | Every page needs a sign-in. No access was attempted | An approved access route: an API, an export or a service account |
| 1 | DSpace question papers (`dspace.amritanet.edu:8080`) | **Blocked** | Linked from the public exam pages, but the name does not resolve outside the campus network | Campus network access and permission for a small pilot. PR #1 has the starting code |
| 2 | Outlook institutional mail | Not started | | Tenant approval and a shared mailbox, not personal ones |
| 3 | Campus infrastructure | Not started | A manual campus guide exists | An official data owner |
| 4 | Authorised contributions | Not started | Administrator upload exists | Contributor role and review rules |

## Intranet connector rules

- Contacts one HTTPS host only, obeys `robots.txt`, waits a second between requests and caps file size.
- Circulars for the current year are imported and wait for review. Nobody sees them until an administrator approves them.
- Timetables, exam schedules, academic calendars and campus pages are imported and public.
- Curricula are imported only after an administrator confirms the programme and regulation.
- Other categories are listed for an administrator to choose from.
- Unchanged files are skipped; changed files become a new version. The original address is kept on every document.

## Intranet coverage (25 December 2026)

| Category | Imported | Listed only | Notes |
|---|---|---|---|
| Curricula | 152 | 9 | 10,924 course rows |
| Timetables | 123 | 0 | 2,940 classes from 118 files |
| Exam schedules | 100 | 0 | |
| Campus information | 89 | 0 | Hostel, transport, Wi-Fi, guest house, forms |
| Academic calendars | 21 | 0 | |
| Circulars, current year | 16 | 0 | Waiting for review |
| Circulars, earlier | 2 | 75 | |
| Doctoral | 0 | 422 | |
| Newsletters | 0 | 253 | |
| Events | 0 | 236 | |
| Archive | 0 | 137 | Superseded material |
| Accreditation | 0 | 67 | |
| Committees | 0 | 20 | One letter contains student roll numbers, so check each before importing |

The nine curricula files left out: four single-course sheets, one marked as a proposed draft (M.Tech Power Electronics 2021), one with no regulation year (M.Tech Automotive Electronics), and three lists that belong to no programme (common electives, AICTE mandated courses, new electives).
