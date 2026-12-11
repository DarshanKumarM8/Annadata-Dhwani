"""Scheduled jobs (D5.1, D5.3). Owner: Darshan.

* Mandi prices at 10:30 and 14:30 IST: every district and crop is ingested (every market row is kept), floors are recomputed.
  A failed run is retried 10 minutes later, up to 3 times; the outcome of each slot is a row in price_runs.
* Shelf-life urgency every 15 minutes (services/urgency.py).
Several server processes can run this loop: a slot is claimed with one UPDATE, so it runs once.
"""
import asyncio
import logging
import time
from datetime import datetime, timedelta

from .. import cache, db
from . import pricing, urgency

log = logging.getLogger("scheduler")
SLOTS = ("10:30", "14:30")
RETRY_MIN = 10
MAX_ATTEMPTS = 3
URGENCY_EVERY_S = 900
STALE_DAYS = 2                                   # /health raises PRICES_STALE when the newest price is older than this


async def run_price_slot(pool, now_ist: datetime | None = None, live: bool = True) -> str | None:
    """Run every slot that is due and not yet done. Returns the slot that ran, if any."""
    now = now_ist or datetime.now(pricing.IST)
    ran = None
    for slot in SLOTS:
        hh, mm = map(int, slot.split(":"))
        if (now.hour, now.minute) < (hh, mm):
            continue
        await pool.execute("INSERT INTO price_runs (run_date, slot) VALUES ($1, $2) ON CONFLICT DO NOTHING", now.date(), slot)
        row = await pool.fetchrow("""UPDATE price_runs SET attempts = attempts + 1, started_at = now(),
                next_try_at = now() + make_interval(mins => $3)
            WHERE run_date = $1 AND slot = $2 AND NOT ok AND attempts < $4 AND next_try_at <= now() RETURNING id, attempts""",
                                  now.date(), slot, RETRY_MIN, MAX_ATTEMPTS)
        if not row:
            continue
        err, n = None, 0
        try:
            n = await pricing.refresh(pool, cache.redis, live=live)
            if not n:
                err = "NO_FLOORS_WRITTEN"
        except Exception as e:                    # pricing.refresh logs its own errors, but never let the loop die
            err = repr(e)[:300]
        await pool.execute("""UPDATE price_runs SET ok = $2, floors = $3, error = $4, finished_at = now() WHERE id = $1""",
                           row["id"], err is None, n, err)
        if err:
            log.warning("price run %s attempt %s failed: %s", slot, row["attempts"], err)
        ran = slot
    return ran


async def run() -> None:
    last_urgency = 0.0
    while True:
        try:
            await run_price_slot(db.pool)
            if time.monotonic() - last_urgency >= URGENCY_EVERY_S - 1:
                last_urgency = time.monotonic()
                changed = await urgency.refresh(db.pool)
                if changed:
                    log.info("urgency level changed on %d clusters", changed)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("scheduler pass failed")
        await asyncio.sleep(30)
