"""Background sweeper. Owner: Darshan.

Every 5 minutes: abandoned call sessions become EXPIRED. Every 10 minutes: listings past their 7 days expire (so the farmer
can list the crop again) and unconfirmed proxy listings older than 48 hours expire.
"""
import asyncio
import logging
import time

from .. import db
from ..engine import session as store
from . import clustering

log = logging.getLogger("sweeper")
LISTING_EVERY_S = 600


async def run(interval_s: int = 300) -> None:
    last_listings = 0.0
    while True:
        try:
            n = await store.expire_stale()
            if n:
                log.info("expired %d stale call sessions", n)
            if time.monotonic() - last_listings >= LISTING_EVERY_S - 1:
                last_listings = time.monotonic()
                out = await clustering.expire_listings(db.pool)
                if out["expired"] or out["expired_unconfirmed"]:
                    log.info("expired listings: %s", out)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("sweeper pass failed")
        await asyncio.sleep(interval_s)
