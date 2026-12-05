"""Database migrations: apply db/migrations/NNN_name.sql in order, each once, each in its own transaction. Owner: Darshan.

Every schema change is a new numbered file; files already applied are never edited. The backend runs this at start-up
(and deploy.sh runs it before a restart), so an existing database and an empty one end up with the same schema.
"""
import logging
import re
from pathlib import Path

import asyncpg

from .config import ROOT

MIGRATIONS = ROOT / "db" / "migrations"
LOCK_ID = 7_240_100            # pg advisory lock: two workers starting together apply each file once
NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
log = logging.getLogger("migrate")


def pending_files(applied: set[str], folder: Path = MIGRATIONS) -> list[Path]:
    files = sorted(p for p in folder.glob("*.sql") if NAME.match(p.name))
    numbers = [p.name[:3] for p in files]
    if len(numbers) != len(set(numbers)):
        raise RuntimeError(f"two migration files share a number in {folder}")
    return [p for p in files if p.stem not in applied]


async def apply(conn: asyncpg.Connection, folder: Path = MIGRATIONS) -> list[str]:
    """Apply pending migrations; returns the names applied. Safe to call on every start."""
    await conn.execute("SELECT pg_advisory_lock($1)", LOCK_ID)
    try:
        if await conn.fetchval("SELECT to_regclass('public.schema_migrations')") is None:
            # a database created before migrations existed already holds 001_schema (docker initdb or psql): record it, don't re-run it
            had_schema = await conn.fetchval("SELECT to_regclass('public.farmers')") is not None
            await conn.execute("""CREATE TABLE schema_migrations (
                name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
            if had_schema:
                await conn.execute("INSERT INTO schema_migrations (name) VALUES ('001_schema')")
                log.info("existing database: recorded 001_schema as already applied")
        applied = {r["name"] for r in await conn.fetch("SELECT name FROM schema_migrations")}
        done = []
        for f in pending_files(applied, folder):
            async with conn.transaction():
                await conn.execute(f.read_text(encoding="utf-8"))
                await conn.execute("INSERT INTO schema_migrations (name) VALUES ($1)", f.stem)
            log.info("applied migration %s", f.name)
            done.append(f.stem)
        return done
    finally:
        await conn.execute("SELECT pg_advisory_unlock($1)", LOCK_ID)


async def apply_url(database_url: str, folder: Path = MIGRATIONS) -> list[str]:
    conn = await asyncpg.connect(database_url)
    try:
        return await apply(conn, folder)
    finally:
        await conn.close()
