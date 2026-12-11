"""Phase 5: scheduled price runs (D5.1) and shelf-life urgency (D5.3). Real Postgres + Valkey."""
import asyncio
from datetime import datetime, timedelta

import asyncpg
import pytest

from app import cache, db
from app.config import settings
from app.services import pricing, scheduler, urgency
from test_reliability import STACK_UP

pytestmark = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")
IST = pricing.IST


def test_window_follows_urgency_and_never_drops_under_ten_minutes():
    object.__setattr__(settings, "auction_s", 86400)
    try:
        assert urgency.window_s("LOW") == 86400 and urgency.window_s("MEDIUM") == 86400
        assert urgency.window_s("HIGH") == 43200 and urgency.window_s("CRITICAL") == 21600
        assert urgency.window_s("CRITICAL", 1200) == 600                         # 25 % would be 300 s: floor of 10 minutes
        assert urgency.window_s("CRITICAL", 180) == 180                          # demo window is already under ten minutes
    finally:
        object.__setattr__(settings, "auction_s", 180)


def run(coro):
    async def go():
        await db.connect()
        await cache.connect()
        try:
            return await coro(db.pool)
        finally:
            await cache.close()
            await db.close()
    return asyncio.run(go())


def test_price_slots_run_once_retry_and_stop():
    async def body(pool):
        day = datetime(2031, 3, 3, tzinfo=IST).date()
        await pool.execute("DELETE FROM price_runs WHERE run_date = $1", day)
        calls = []

        async def fake(pool_, redis, live=True):
            calls.append(1)
            return 0 if len(calls) <= 1 else 5
        real = pricing.refresh
        pricing.refresh = fake
        try:
            at = lambda h, m: datetime(2031, 3, 3, h, m, tzinfo=IST)
            assert await scheduler.run_price_slot(pool, at(9, 0)) is None            # before 10:30 nothing is due
            assert await scheduler.run_price_slot(pool, at(10, 31)) == "10:30"       # fails (0 floors)
            assert await scheduler.run_price_slot(pool, at(10, 32)) is None          # retry waits 10 minutes
            await pool.execute("UPDATE price_runs SET next_try_at = now() - interval '1 second' WHERE run_date = $1", day)
            assert await scheduler.run_price_slot(pool, at(10, 45)) == "10:30"       # retry succeeds
            assert await scheduler.run_price_slot(pool, at(10, 50)) is None          # done: never again today
            assert await scheduler.run_price_slot(pool, at(14, 31)) == "14:30"       # the second daily run
            rows = await pool.fetch("SELECT slot, ok, attempts, floors FROM price_runs WHERE run_date = $1 ORDER BY slot", day)
            assert [(r["slot"], r["ok"], r["attempts"]) for r in rows] == [("10:30", True, 2), ("14:30", True, 1)]
        finally:
            pricing.refresh = real
            await pool.execute("DELETE FROM price_runs WHERE run_date = $1", day)
    run(body)


def test_a_slot_stops_after_three_failures():
    async def body(pool):
        day = datetime(2031, 3, 4, tzinfo=IST).date()
        await pool.execute("DELETE FROM price_runs WHERE run_date = $1", day)

        async def dead(pool_, redis, live=True):
            raise RuntimeError("feed down")
        real = pricing.refresh
        pricing.refresh = dead
        try:
            for _ in range(5):
                await scheduler.run_price_slot(pool, datetime(2031, 3, 4, 11, 0, tzinfo=IST))
                await pool.execute("UPDATE price_runs SET next_try_at = now() - interval '1 second' WHERE run_date = $1", day)
            r = await pool.fetchrow("SELECT ok, attempts, error FROM price_runs WHERE run_date = $1 AND slot = '10:30'", day)
            assert r["ok"] is False and r["attempts"] == 3 and "feed down" in r["error"]
        finally:
            pricing.refresh = real
            await pool.execute("DELETE FROM price_runs WHERE run_date = $1", day)
    run(body)


def test_urgency_moves_through_the_levels_and_the_window_follows():
    async def body(pool):
        async with pool.acquire() as c:
            await c.execute("DELETE FROM listings WHERE farmer_id IN (SELECT id FROM farmers WHERE phone = '+919700066001')")
            await c.execute("DELETE FROM farmers WHERE phone = '+919700066001'")
            fpo = await c.fetchval("SELECT id FROM fpos LIMIT 1")
            cp = await c.fetchrow("SELECT id, district_code FROM collection_points WHERE fpo_id = $1 LIMIT 1", fpo)
            fid = await c.fetchval("""INSERT INTO farmers (phone, name, fpo_id, village, district_code, geog, collection_point_id)
                VALUES ('+919700066001', 'Urg Test', $1, 'V', $2, ST_SetSRID(ST_MakePoint(76.9, 12.6), 4326)::geography, $3) RETURNING id""",
                                   fpo, cp["district_code"], cp["id"])
            cid = await c.fetchval("INSERT INTO clusters (collection_point_id, crop_code, status) VALUES ($1, 'maize', 'OPEN') RETURNING id", cp["id"]) \
                if not await c.fetchval("SELECT id FROM clusters WHERE collection_point_id = $1 AND crop_code = 'maize' AND status IN ('OPEN','READY')", cp["id"]) \
                else await c.fetchval("SELECT id FROM clusters WHERE collection_point_id = $1 AND crop_code = 'maize' AND status IN ('OPEN','READY')", cp["id"])
            lid = await c.fetchval("""INSERT INTO listings (farmer_id, cluster_id, crop_code, qty_qtl, ask_price, source)
                                      VALUES ($1, $2, 'maize', 5, 2000, 'IVR') RETURNING id""", fid, cid)
            shelf = await c.fetchval("SELECT shelf_life_days FROM crops WHERE code = 'maize'")
            try:
                seen = []
                for frac, lvl in ((0.1, "LOW"), (0.3, "MEDIUM"), (0.6, "HIGH"), (0.9, "CRITICAL")):
                    await c.execute("UPDATE listings SET created_at = now() - make_interval(secs => $2) WHERE id = $1",
                                    lid, frac * shelf * 86400)
                    await urgency.refresh(pool)
                    row = await c.fetchrow("SELECT urgency, urgency_level FROM clusters WHERE id = $1", cid)
                    assert row["urgency_level"] == lvl, (frac, row)
                    seen.append(await c.fetchval("SELECT urgency_level_of(urgency_calc($1))", cid))
                    object.__setattr__(settings, "auction_s", 86400)
                    w = (await urgency.window_for(c, cid)).total_seconds()
                    object.__setattr__(settings, "auction_s", 180)
                    assert w == {"LOW": 86400, "MEDIUM": 86400, "HIGH": 43200, "CRITICAL": 21600}[lvl]
                assert seen == ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
                ev = await c.fetch("SELECT payload FROM events WHERE type = 'task.created' AND payload->>'kind' = 'URGENT' AND payload->>'ref_id' = $1", str(cid))
                assert [e["payload"]["level"] for e in ev] == ["HIGH", "CRITICAL"]       # the agents are told when it turns HIGH and CRITICAL
            finally:
                await c.execute("DELETE FROM events WHERE type = 'task.created' AND payload->>'ref_id' = $1", str(cid))
                await c.execute("DELETE FROM listings WHERE id = $1", lid)
                await c.execute("DELETE FROM farmers WHERE id = $1", fid)
                await c.execute("DELETE FROM clusters WHERE id = $1 AND listing_count = 0", cid)
    run(body)
