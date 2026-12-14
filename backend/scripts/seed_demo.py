"""Create a local platform admin, a CSE student, and linked sample campus records."""
import argparse
import asyncio
import hashlib
import getpass
import json
import secrets
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

# Running this file directly sets sys.path[0] to scripts/, not backend/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from app.core.auth import hash_password
from app.core.database import SessionLocal


def stable(name: str):
    return uuid5(NAMESPACE_URL, "campus-os-demo:" + name)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--admin-email", default="admin@campusos.dev")
    parser.add_argument("--student-email", default="student@campusos.dev")
    args = parser.parse_args()
    admin_password = getpass.getpass("Set local platform-admin password (min 12 chars): ")
    if len(admin_password) < 12:
        raise SystemExit("Password must be at least 12 characters")
    student_password = secrets.token_urlsafe(16)
    args.admin_email=args.admin_email.strip().lower()
    args.student_email=args.student_email.strip().lower()
    admin_id, student_id = stable("user:" + args.admin_email), stable("user:" + args.student_email)
    today=date.today()
    exam_day=today+timedelta(days=3)
    term_start=today-timedelta(days=30)
    term_end=today+timedelta(days=180)

    async with SessionLocal() as session:
        await session.execute(text("""
          INSERT INTO users(id,email,hashed_password,role,department_code,regulation_year,is_active)
          VALUES(:id,:email,:password,'platform_admin','CSE','2021',true)
          ON CONFLICT(email) DO UPDATE SET hashed_password=EXCLUDED.hashed_password,role='platform_admin',is_active=true
        """), {"id":admin_id,"email":args.admin_email,"password":hash_password(admin_password)})
        await session.execute(text("""
          INSERT INTO users(id,email,hashed_password,role,department_code,regulation_year,is_active)
          VALUES(:id,:email,:password,'student','CSE','2021',true)
          ON CONFLICT(email) DO UPDATE SET hashed_password=EXCLUDED.hashed_password,role='student',department_code='CSE',regulation_year='2021',is_active=true
        """), {"id":student_id,"email":args.student_email,"password":hash_password(student_password)})
        admin_id=(await session.execute(text("SELECT id FROM users WHERE email=:email"),{"email":args.admin_email})).scalar_one()
        student_id=(await session.execute(text("SELECT id FROM users WHERE email=:email"),{"email":args.student_email})).scalar_one()

        async def document(slug, filename, doc_type):
            digest=hashlib.sha256(("campus-os-demo:"+slug).encode()).hexdigest()
            await session.execute(text("""
              INSERT INTO documents(id,filename,sha256_hash,doc_type,status,content_type,file_size_bytes,storage_key,metadata,permitted_roles,permitted_departments,uploaded_by)
              VALUES(:id,:name,:hash,:type,'indexed','application/pdf',0,:key,CAST(:metadata AS jsonb),CAST(:roles AS jsonb),CAST(:departments AS jsonb),:user)
              ON CONFLICT(sha256_hash) DO NOTHING
            """), {"id":stable("doc:"+slug),"name":filename,"hash":digest,"type":doc_type,"key":digest,
                   "metadata":json.dumps({"source":"demo seed"}),
                   "roles":json.dumps(["student","faculty","department_admin","platform_admin"]),
                   "departments":json.dumps(["CSE"]),"user":admin_id})
            doc_id=(await session.execute(text("SELECT id FROM documents WHERE sha256_hash=:hash"),{"hash":digest})).scalar_one()
            version_id=stable("version:"+slug)
            await session.execute(text("""
              INSERT INTO document_versions(id,document_id,version_number,sha256_hash,metadata)
              VALUES(:id,:doc,1,:hash,CAST(:metadata AS jsonb)) ON CONFLICT(document_id,version_number) DO NOTHING
            """),{"id":version_id,"doc":doc_id,"hash":digest,"metadata":json.dumps({"seed":"demo"})})
            version_id=(await session.execute(text("SELECT id FROM document_versions WHERE document_id=:doc AND version_number=1"),{"doc":doc_id})).scalar_one()
            await session.execute(text("INSERT INTO processing_jobs(id,document_id,version_id,stage,status,finished_at) VALUES(:id,:doc,:version,'complete','completed',now()) ON CONFLICT(id) DO NOTHING"),
              {"id":stable("job:"+slug),"doc":doc_id,"version":version_id})
            return doc_id,version_id

        curriculum_doc, curriculum_version=await document("curriculum-cse-2021","CSE-2021-Curriculum-demo.pdf","curriculum")
        course_id=stable("course:21CS601")
        await session.execute(text("""
          INSERT INTO curriculum_courses(id,document_id,course_code,course_name,lecture_hours,tutorial_hours,practical_hours,credits,course_type,semester,regulation_year,department_code,prerequisites_raw,source_page)
          VALUES(:id,:doc,'21CS601','Advanced Algorithms',3,0,0,3,'core',6,'2021','CSE','Data Structures (21CS401)',47)
          ON CONFLICT(course_code,regulation_year,department_code,document_id) DO NOTHING
        """),{"id":course_id,"doc":curriculum_doc})
        course_id=(await session.execute(text("SELECT id FROM curriculum_courses WHERE course_code='21CS601' AND document_id=:doc"),{"doc":curriculum_doc})).scalar_one()
        await session.execute(text("INSERT INTO course_prerequisites(id,course_id,prerequisite_code) VALUES(:id,:course,'21CS401') ON CONFLICT DO NOTHING"),{"id":stable("prereq:21CS601-21CS401"),"course":course_id})
        await session.execute(text("""
          INSERT INTO chunks(id,document_id,version_id,ordinal,chunk_type,content,page_number,section,metadata)
          VALUES(:id,:doc,:version,0,'course_summary',:content,47,'Semester VI Prerequisites',CAST(:metadata AS jsonb))
          ON CONFLICT(version_id,ordinal) DO NOTHING
        """),{"id":stable("chunk:curriculum-1"),"doc":curriculum_doc,"version":curriculum_version,
             "content":"21CS601 — Advanced Algorithms has 3 lecture hours, 0 tutorial hours, 0 practical hours and 3 credits. Prerequisite: Data Structures (21CS401).",
             "metadata":json.dumps({"department_code":"CSE","regulation_year":"2021","semester":6,"course_code":"21CS601"})})

        pyq_doc,_=await document("pyq-os-2023","CSE-OS-End-Sem-2023-demo.pdf","pyq")
        paper_id=stable("paper:os-2023")
        await session.execute(text("INSERT INTO pyq_papers(id,document_id,subject_code,subject_name,branch,regulation_year,academic_year,exam_type,semester) VALUES(:id,:doc,'21CS504','Operating Systems','CSE','2021',2023,'end_semester',5) ON CONFLICT(document_id) DO NOTHING"),{"id":paper_id,"doc":pyq_doc})
        paper_id=(await session.execute(text("SELECT id FROM pyq_papers WHERE document_id=:doc"),{"doc":pyq_doc})).scalar_one()
        await session.execute(text("""
          INSERT INTO pyq_questions(id,paper_id,question_number,question_text,marks,page_number,topic_tag,unit_number)
          VALUES(:id,:paper,'Q3','Explain paging and the working of the buddy system for memory allocation.',10,2,'Memory Management',3)
          ON CONFLICT(id) DO NOTHING
        """),{"id":stable("question:os-paging"),"paper":paper_id})

        notice_doc,_=await document("notice-exam-2026","End-Semester Examination Schedule-demo.pdf","notice")
        notice_id=stable("notice:exam-2026"); action_id=stable("notice-action:exam-2026")
        await session.execute(text("""
          INSERT INTO notices(id,document_id,title,issuing_authority,issue_date,effective_date,audience_scope,is_active,admin_verified,verified_by,verified_at)
          VALUES(:id,:doc,'End-Semester Examination Schedule','Controller of Examinations',:issue,:effective,CAST(:audience AS jsonb),true,true,:admin,now())
          ON CONFLICT(document_id) DO UPDATE SET issue_date=EXCLUDED.issue_date,effective_date=EXCLUDED.effective_date,
            audience_scope=EXCLUDED.audience_scope,is_active=true,admin_verified=true,verified_by=EXCLUDED.verified_by
        """),{"id":notice_id,"doc":notice_doc,"issue":today,"effective":today+timedelta(days=6),"audience":json.dumps({"roles":["student","faculty"],"departments":["CSE"]}),"admin":admin_id})
        notice_id=(await session.execute(text("SELECT id FROM notices WHERE document_id=:doc"),{"doc":notice_doc})).scalar_one()
        await session.execute(text("INSERT INTO notice_actions(id,notice_id,action_description,deadline,deadline_verified,verified_by,verified_at) VALUES(:id,:notice,'Submit examination registration confirmation',:deadline,true,:admin,now()) ON CONFLICT(id) DO UPDATE SET deadline=EXCLUDED.deadline,deadline_verified=true,verified_by=EXCLUDED.verified_by,verified_at=now()"),{"id":action_id,"notice":notice_id,"admin":admin_id,"deadline":exam_day})
        action_id=(await session.execute(text("SELECT id FROM notice_actions WHERE notice_id=:notice LIMIT 1"),{"notice":notice_id})).scalar_one()
        await session.execute(text("""
          INSERT INTO calendar_events(id,title,description,event_type,starts_at,timezone,audience_scope,document_id,notice_id,notice_action_id,verified)
          VALUES(:id,'End-Semester Examination Schedule','Submit examination registration confirmation','deadline',:starts,'Asia/Kolkata',CAST(:audience AS jsonb),:doc,:notice,:action,true)
          ON CONFLICT(notice_action_id) DO UPDATE SET starts_at=EXCLUDED.starts_at,verified=true
        """),{"id":stable("calendar:exam-2026"),"starts":datetime.combine(exam_day,time(9),tzinfo=ZoneInfo("Asia/Kolkata")),"audience":json.dumps({"roles":["student","faculty"],"departments":["CSE"]}),"doc":notice_doc,"notice":notice_id,"action":action_id})

        await session.execute(text("""
          INSERT INTO timetable_entries(id,title,course_code,department_code,cohort,semester,weekday,starts_at,ends_at,timezone,room,term_start,term_end,document_id,visibility)
          VALUES(:id,'Advanced Algorithms','21CS601','CSE','2021-CSE',6,1,TIME '10:00',TIME '11:00','Asia/Kolkata','AB2-301',:term_start,:term_end,:doc,CAST(:scope AS jsonb))
          ON CONFLICT(id) DO UPDATE SET term_start=EXCLUDED.term_start,term_end=EXCLUDED.term_end
        """),{"id":stable("timetable:21CS601"),"term_start":term_start,"term_end":term_end,"doc":curriculum_doc,"scope":json.dumps({"roles":["student","faculty"],"departments":["CSE"]})})
        await session.execute(text("""
          INSERT INTO campus_information(id,category,info_key,title,content,data,visibility)
          VALUES(:id,'facilities','library-hours','Library Hours','Main library hours for the current term.',CAST(:data AS jsonb),CAST(:scope AS jsonb))
          ON CONFLICT(category,info_key) DO UPDATE SET content=EXCLUDED.content,data=EXCLUDED.data,updated_at=now()
        """),{"id":stable("campus:library-hours"),"data":json.dumps({"weekday":"08:00-22:00","weekend":"09:00-18:00"}),"scope":json.dumps({"public":True})})
        await session.commit()

    print("Demo data ready.")
    print(f"Platform admin: {args.admin_email} (password entered interactively)")
    print(f"CSE student: {args.student_email}")
    print(f"Temporary student password: {student_password}")


if __name__ == "__main__":
    asyncio.run(main())
