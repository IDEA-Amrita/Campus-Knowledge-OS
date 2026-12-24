import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import inspect, pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.core.migration_bootstrap import BASELINE_REVISION, is_legacy_baseline, sqlalchemy_config_url
from app.models import *  # noqa: F401,F403 - register all mapped tables on Base.metadata
from app.models.document import Base

config=context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
settings=get_settings()
migration_url = (
    os.environ.get("MIGRATION_DATABASE_URL")
    or os.environ.get("POSTGRES_URL")
    or settings.migration_database_url
    or settings.postgres_url
)
config.set_main_option("sqlalchemy.url",sqlalchemy_config_url(migration_url))
target_metadata=Base.metadata


def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"),target_metadata=target_metadata,
                      literal_binds=True,dialect_opts={"paramstyle":"named"},compare_type=True)
    with context.begin_transaction(): context.run_migrations()


def do_run_migrations(connection):
    database_name = connection.exec_driver_sql("SELECT current_database()").scalar_one()
    print(f"Applying Alembic migrations to database: {database_name}")
    # Some existing databases were bootstrapped directly from
    # migrations/001_initial.sql before Alembic was introduced. Mark only a
    # complete baseline as revision 0001, so later data-preserving migrations
    # can run instead of attempting to recreate existing tables.
    tables = set(inspect(connection).get_table_names())
    if is_legacy_baseline(tables):
        connection.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num varchar(32) NOT NULL PRIMARY KEY)"
        )
        connection.exec_driver_sql(f"INSERT INTO alembic_version(version_num) VALUES ('{BASELINE_REVISION}')")
    # The schema inspection above implicitly begins a SQLAlchemy transaction.
    # Close it before Alembic configures its migration transaction, otherwise
    # Alembic sees an existing transaction and the migration DDL is rolled
    # back when the connection closes.
    connection.commit()
    context.configure(connection=connection,target_metadata=target_metadata,compare_type=True)
    with context.begin_transaction(): context.run_migrations()


async def run_migrations_online():
    connectable=async_engine_from_config(config.get_section(config.config_ini_section,{}),
        prefix="sqlalchemy.",poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
