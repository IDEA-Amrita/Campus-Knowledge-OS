"""Railway entry point for the API or the RQ ingestion worker."""
import os
import sys

from app.core.config import get_settings


def main() -> None:
    role = os.getenv("SERVICE_ROLE", "api").strip().lower()
    if role == "api":
        port = os.getenv("PORT", "8000")
        os.execv(sys.executable, [sys.executable, "-m", "uvicorn", "app.main:app",
                                  "--host", "0.0.0.0", "--port", port])
    if role == "worker":
        settings = get_settings()
        os.execvp("rq", ["rq", "worker", "--url", settings.redis_url,
                          "campus-os-ingestion", "campus-os-sources"])
    raise SystemExit("SERVICE_ROLE must be 'api' or 'worker'")


if __name__ == "__main__":
    main()
