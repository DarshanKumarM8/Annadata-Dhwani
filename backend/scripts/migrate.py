"""Apply pending database migrations (db/migrations/*.sql) to DATABASE_URL. Owner: Darshan.

    cd backend && ../.venv/Scripts/python.exe scripts/migrate.py            # Windows
    cd backend && python scripts/migrate.py                                  # server / CI

The backend also runs this at start-up, so running it by hand is only needed for a database the server never touches
(for example the test database).
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.migrate import apply_url  # noqa: E402


def main() -> int:
    done = asyncio.run(apply_url(settings.database_url))
    print("applied: " + ", ".join(done) if done else "database is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
