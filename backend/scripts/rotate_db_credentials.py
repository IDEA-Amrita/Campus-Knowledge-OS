"""Rotate local PostgreSQL role passwords and synchronize the project .env."""
import asyncio
import os
import secrets

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings


def _replace_env_value(content: str, key: str, value: str) -> str:
    lines = content.splitlines()
    replacement = f"{key}={value}"
    for index, line in enumerate(lines):
        if line.startswith(f"{key}="):
            lines[index] = replacement
            break
    else:
        lines.append(replacement)
    return "\n".join(lines) + "\n"


async def _rotate() -> None:
    settings = get_settings()
    env_path = settings.env_path
    old_content = env_path.read_text(encoding="utf-8")
    old_app_url = make_url(settings.postgres_url)
    old_owner_url = make_url(settings.migration_database_url or settings.postgres_url)
    app_password = secrets.token_urlsafe(36)
    owner_password = secrets.token_urlsafe(36)
    new_app_url = old_app_url.set(password=app_password).render_as_string(hide_password=False)
    new_owner_url = old_owner_url.set(username="campusos_owner", password=owner_password).render_as_string(
        hide_password=False
    )

    new_content = old_content
    new_content = _replace_env_value(new_content, "POSTGRES_URL", new_app_url)
    new_content = _replace_env_value(new_content, "MIGRATION_DATABASE_URL", new_owner_url)
    new_content = _replace_env_value(new_content, "POSTGRES_PASSWORD", owner_password)
    new_content = _replace_env_value(new_content, "POSTGRES_APP_PASSWORD", app_password)

    temp_path = env_path.with_suffix(".env.rotate.tmp")
    temp_path.write_text(new_content, encoding="utf-8", newline="\n")
    os.replace(temp_path, env_path)
    engine = create_async_engine(settings.migration_database_url or settings.postgres_url, pool_pre_ping=True)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"ALTER ROLE campusos_owner WITH PASSWORD '{owner_password}'"))
            await connection.execute(text(f"ALTER ROLE campusos_app WITH PASSWORD '{app_password}'"))
    except Exception:
        # Keep application configuration usable if PostgreSQL rejects the update.
        env_path.write_text(old_content, encoding="utf-8", newline="\n")
        raise
    finally:
        await engine.dispose()
    print("Rotated campusos_owner and campusos_app passwords and updated the root .env.")
    print("Restart the API and worker; existing JWTs were invalidated by the separate JWT rotation.")


if __name__ == "__main__":
    asyncio.run(_rotate())
