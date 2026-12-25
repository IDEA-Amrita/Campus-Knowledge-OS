"""Run each test module in its own process and its own copy of a migrated database.

Set CI_ADMIN_DATABASE_URL to a superuser connection on a disposable PostgreSQL
server, and TEST_REDIS_URL to a disposable Redis. Never point this at real data.
The application connects with its restricted role, as it does in production, so a
missing permission fails a test.
"""
import asyncio
import os
import secrets
from pathlib import Path
import subprocess
import sys
import time

import asyncpg

BACKEND = Path(__file__).resolve().parents[1]
PREFIX = "campusos_test_"
CONCURRENCY = 4
APP_LOGIN, APP_PASSWORD = f"{PREFIX}app", secrets.token_hex(16)


def environment(admin_url: str, database: str) -> dict[str, str]:
    url = admin_url.rsplit("/", 1)[0].replace("postgresql://", "postgresql+asyncpg://") + f"/{database}"
    app_url = f"postgresql+asyncpg://{APP_LOGIN}:{APP_PASSWORD}@{url.rsplit('@', 1)[1]}"
    return {**os.environ, "POSTGRES_URL": app_url, "MIGRATION_DATABASE_URL": url, "TEST_DATABASE_URL": url,
            "PYTHONPATH": os.pathsep.join((str(BACKEND), str(BACKEND.parent)))}


async def main() -> int:
    admin_url = os.environ["CI_ADMIN_DATABASE_URL"]
    modules = sorted(path.stem for path in (BACKEND / "tests").glob("test_*.py"))
    template = f"{PREFIX}template"
    admin = await asyncpg.connect(admin_url)
    try:
        async def recreate(name: str, source: str = "template1") -> None:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            await admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{source}"')

        if not await admin.fetchval("SELECT 1 FROM pg_roles WHERE rolname='campusos_app'"):
            await admin.execute("CREATE ROLE campusos_app NOLOGIN")
        await admin.execute(f"DROP ROLE IF EXISTS {APP_LOGIN}")
        await admin.execute(f"CREATE ROLE {APP_LOGIN} LOGIN PASSWORD '{APP_PASSWORD}' IN ROLE campusos_app")
        await recreate(template)
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True,
                       env=environment(admin_url, template), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for module in modules:
            await recreate(PREFIX + module, template)
        limit = asyncio.Semaphore(CONCURRENCY)

        async def run(module: str) -> bool:
            async with limit:
                started = time.monotonic()
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "unittest", module, cwd=BACKEND / "tests",
                    env=environment(admin_url, PREFIX + module), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
                output = (await process.communicate())[0].decode(errors="replace")
            print(f"{'ok  ' if process.returncode == 0 else 'FAIL'} {module} ({time.monotonic() - started:.1f}s) "
                  + next((line for line in output.splitlines() if line.startswith("Ran ")), ""), flush=True)
            if process.returncode:
                print(output)
            return process.returncode == 0

        passed = all(await asyncio.gather(*(run(module) for module in modules)))
        for name in (*(PREFIX + module for module in modules), template):
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.execute(f"DROP ROLE IF EXISTS {APP_LOGIN}")
        return 0 if passed else 1
    finally:
        await admin.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
