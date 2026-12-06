#!/usr/bin/env python3
"""Create or reset a platform admin account. Owner: Darshan.

  python backend/scripts/create_admin.py --email you@example.org --name "Your Name"      # asks for the password (not shown)
  ADMIN_PASSWORD=... python backend/scripts/create_admin.py --email you@example.org --name "Your Name"

The password needs at least 12 characters. Running it again for the same email sets a new password.
There is no default admin in production: this is how the first one is made (see deploy/README.md).
"""
import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

import asyncpg
import bcrypt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

MIN_LEN = 12


async def create(conn, email: str, name: str, password: str) -> str:
    if len(password) < MIN_LEN:
        raise SystemExit(f"The password must have at least {MIN_LEN} characters.")
    h = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()
    row = await conn.fetchrow("""INSERT INTO admins (email, password_hash, name) VALUES ($1, $2, $3)
                                 ON CONFLICT (email) DO UPDATE SET password_hash = $2, name = $3, active = true
                                 RETURNING (xmax = 0) AS created""", email.strip().lower(), h, name)
    return "created" if row["created"] else "updated"


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", required=True)
    ap.add_argument("--name", required=True)
    a = ap.parse_args()
    pw = os.getenv("ADMIN_PASSWORD") or getpass.getpass("Password: ")
    conn = await asyncpg.connect(os.getenv("DATABASE_URL") or settings.database_url)
    try:
        print(f"admin {a.email}: {await create(conn, a.email, a.name, pw)}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
