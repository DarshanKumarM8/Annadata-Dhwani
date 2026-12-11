"""Shelf-life urgency (D5.3). Owner: Darshan.

The database computes urgency (oldest active lot's age / crop shelf life) and its level. This module turns the level into the
length of a bidding window and tells the agents and buyers when a level changes.
"""
from datetime import timedelta

from ..config import settings
from . import events, views

FACTOR = {"LOW": 1.0, "MEDIUM": 1.0, "HIGH": 0.5, "CRITICAL": 0.25}
MIN_WINDOW_S = 600                       # never shorter than 10 minutes (or the normal window, if that is already shorter: demo mode)


def window_s(level: str, base_s: int | None = None) -> int:
    base = settings.auction_s if base_s is None else base_s
    return int(max(min(base, MIN_WINDOW_S), base * FACTOR.get(level, 1.0)))


async def window_for(conn, cluster_id) -> timedelta:
    """Bidding window for this cluster right now, from its freshly computed urgency."""
    v = await conn.fetchval("SELECT COALESCE(urgency_calc($1::uuid), 0)", str(cluster_id))
    lvl = await conn.fetchval("SELECT urgency_level_of($1::numeric)", v)
    return timedelta(seconds=window_s(lvl))


async def refresh(pool) -> int:
    """Scheduler pass: recompute all clusters; announce level changes. HIGH and above also gives the agents a task."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        changed = await conn.fetch("SELECT * FROM refresh_urgency()")
        for r in changed:
            seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, r["cluster_id"])))
            if r["new_level"] in ("HIGH", "CRITICAL") and r["old_level"] in ("LOW", "MEDIUM", "HIGH"):
                seqs.append(await events.emit(conn, "task.created", {"kind": "URGENT", "ref_id": str(r["cluster_id"]),
                                                                    "level": r["new_level"]}, "agent"))
    await events.publish(seqs)
    return len(changed)
