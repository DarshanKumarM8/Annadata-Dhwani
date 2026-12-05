"""D0.3: migrations apply in order, once each, and an old database (schema loaded before migrations existed) is not re-created."""
import uuid
from pathlib import Path

import asyncpg
import pytest

from app import migrate
from app.config import settings
from test_reliability import STACK_UP


def write(folder: Path, name: str, sql: str) -> None:
    (folder / name).write_text(sql, encoding="utf-8")


def test_files_run_in_number_order_and_skip_applied(tmp_path):
    write(tmp_path, "002_b.sql", "")
    write(tmp_path, "001_a.sql", "")
    write(tmp_path, "notes.sql", "")                    # not a migration name: ignored
    assert [p.stem for p in migrate.pending_files(set(), tmp_path)] == ["001_a", "002_b"]
    assert [p.stem for p in migrate.pending_files({"001_a"}, tmp_path)] == ["002_b"]


def test_two_files_with_one_number_are_refused(tmp_path):
    write(tmp_path, "003_a.sql", "")
    write(tmp_path, "003_b.sql", "")
    with pytest.raises(RuntimeError):
        migrate.pending_files(set(), tmp_path)


def test_the_real_migrations_are_well_named():
    names = [p.name for p in sorted(migrate.MIGRATIONS.glob("*.sql"))]
    assert names[0] == "001_schema.sql"
    assert all(migrate.NAME.match(n) for n in names), names


@pytest.fixture
async def scratch_db():
    """A throwaway database on the dev server, dropped afterwards."""
    name = "mig_" + uuid.uuid4().hex[:10]
    admin = await asyncpg.connect(settings.database_url)
    await admin.execute(f"CREATE DATABASE {name}")
    url = settings.database_url.rsplit("/", 1)[0] + "/" + name
    conn = await asyncpg.connect(url)
    yield conn
    await conn.close()
    await admin.execute(f"DROP DATABASE {name}")
    await admin.close()


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
async def test_empty_database_gets_every_migration_once(scratch_db, tmp_path):
    write(tmp_path, "001_schema.sql", "CREATE TABLE farmers (id int);")
    write(tmp_path, "002_more.sql", "ALTER TABLE farmers ADD COLUMN note text;")
    assert await migrate.apply(scratch_db, tmp_path) == ["001_schema", "002_more"]
    assert await migrate.apply(scratch_db, tmp_path) == []
    assert await scratch_db.fetchval("SELECT count(*) FROM schema_migrations") == 2


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
async def test_old_database_keeps_its_tables(scratch_db, tmp_path):
    await scratch_db.execute("CREATE TABLE farmers (id int); INSERT INTO farmers VALUES (1)")
    write(tmp_path, "001_schema.sql", "CREATE TABLE farmers (id int);")    # would fail if re-run
    write(tmp_path, "002_more.sql", "ALTER TABLE farmers ADD COLUMN note text;")
    assert await migrate.apply(scratch_db, tmp_path) == ["002_more"]
    assert await scratch_db.fetchval("SELECT count(*) FROM farmers") == 1


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
async def test_a_failing_migration_changes_nothing(scratch_db, tmp_path):
    write(tmp_path, "001_schema.sql", "CREATE TABLE farmers (id int);")
    write(tmp_path, "002_bad.sql", "CREATE TABLE half (id int); SELECT no_such_function();")
    with pytest.raises(asyncpg.PostgresError):
        await migrate.apply(scratch_db, tmp_path)
    assert await scratch_db.fetchval("SELECT to_regclass('public.half')") is None
    assert await scratch_db.fetchval("SELECT array_agg(name) FROM schema_migrations") == ["001_schema"]
