"""The switch and daily cap for REAL phone calls (Phase 7). Owner: Darshan.

Real calls cost money. They are OFF unless an admin turns them on (or REAL_CALLS=on), and at most REAL_CALLS_PER_DAY are
placed in one day (India time). The simulator is never affected. Kept in the database so a restart or a cache flush does not
switch real calls back on.
"""
import time

from .. import cache, db
from ..config import settings


def _day() -> str:
    return time.strftime("%Y%m%d", time.gmtime(time.time() + 19800))       # India time


async def enabled() -> bool:
    v = await db.pool.fetchval("SELECT value FROM app_flags WHERE key = 'real_calls'")
    return (v or settings.real_calls_default) == "on"


async def set_enabled(on: bool, by: str) -> None:
    await db.pool.execute("""INSERT INTO app_flags (key, value, updated_by) VALUES ('real_calls', $1, $2)
                             ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = now()""",
                          "on" if on else "off", by)


async def used_today() -> int:
    return int(await cache.redis.get(f"realcalls:{_day()}") or 0)


async def take() -> str | None:
    """Before dialling a real number: None if allowed (and counted), else the reason it is not."""
    if not await enabled():
        return "REAL_CALLS_OFF"
    key = f"realcalls:{_day()}"
    n = await cache.redis.incr(key)
    if n == 1:
        await cache.redis.expire(key, 2 * 86400)
    if n > settings.real_calls_per_day:
        await cache.redis.decr(key)
        return "REAL_CALL_CAP"
    return None


async def give_back() -> None:
    """The call was not placed after all."""
    await cache.redis.decr(f"realcalls:{_day()}")


async def status() -> dict:
    return {"enabled": await enabled(), "used_today": await used_today(), "per_day": settings.real_calls_per_day,
            "provider": settings.provider}
