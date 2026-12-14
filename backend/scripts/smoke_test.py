"""Run basic API smoke checks against the seeded local database."""
import os
import sys
from datetime import date, timedelta

import httpx


def main():
    base=os.getenv("CAMPUS_API_URL","http://127.0.0.1:8001").rstrip("/")
    email=os.getenv("CAMPUS_STUDENT_EMAIL","student@campusos.dev")
    password=os.getenv("CAMPUS_STUDENT_PASSWORD")
    if not password:
        raise SystemExit("Set CAMPUS_STUDENT_PASSWORD to the temporary password printed by seed_demo.py")
    checks=[]
    with httpx.Client(base_url=base,timeout=20) as client:
        response=client.get("/health");response.raise_for_status();checks.append("health")
        unauth=client.get("/api/v1/curriculum/courses")
        assert unauth.status_code==401, f"expected 401, got {unauth.status_code}"
        login=client.post("/api/v1/auth/login",json={"email":email,"password":password});login.raise_for_status()
        token=login.json()["access_token"]
        client.headers["Authorization"]="Bearer "+token
        admin_denied=client.get("/api/v1/admin/documents")
        assert admin_denied.status_code==403,f"expected 403 for student admin access, got {admin_denied.status_code}"
        checks.append("RBAC")
        for path,contains in [
            ("/api/v1/auth/me","student"),
            ("/api/v1/curriculum/courses?course_code=21CS601","courses"),
            ("/api/v1/pyq/search","questions"),
            ("/api/v1/notices","notices"),
            ("/api/v1/timetable","entries"),
            (f"/api/v1/calendar/events?from_date={date.today().isoformat()}&to_date={(date.today()+timedelta(days=30)).isoformat()}","events"),
            ("/api/v1/campus/info","items"),
        ]:
            if path.endswith("/pyq/search"):
                response=client.post(path,json={"query":"paging memory buddy system","subject_code":"21CS504"})
            else:
                response=client.get(path)
            response.raise_for_status()
            payload=response.json()
            if path=="/api/v1/auth/me":
                assert payload.get("user",{}).get("role")==contains, f"{path} response role was not {contains}"
            else:
                assert contains in payload, f"{path} response missing {contains}"
            checks.append(path)
        retrieval=client.post("/api/v1/search",json={"query":"Advanced Algorithms prerequisite credits","module":"curriculum"})
        retrieval.raise_for_status()
        assert retrieval.json()["results"],"expected the seeded curriculum chunk to be retrievable"
        checks.append("scoped search")
        out=client.post("/api/v1/auth/logout");out.raise_for_status();checks.append("logout")
        denied=client.get("/api/v1/auth/me")
        assert denied.status_code==401,f"revoked token should return 401, got {denied.status_code}"
    print("PASS: "+", ".join(checks))


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAIL: {exc}",file=sys.stderr)
        raise
