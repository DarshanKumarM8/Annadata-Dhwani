#!/usr/bin/env python3
"""Load and failure-injection run (D6.5; FINAL_IMPLEMENTATION_PLAN.md 13.3 and 13.4). Owner: Darshan.

Starts its own API on port 8765 against the TEST database, drives it like real phones, buyers and dashboards would,
checks the pass targets and writes docs/test_results/phase6_load.md. Exit status 1 if anything fails.

    cd backend && ../.venv/Scripts/python.exe scripts/load_test.py             # load only
    cd backend && ../.venv/Scripts/python.exe scripts/load_test.py --chaos     # also stops and restarts the dev
                                                                               # database and cache containers
It never calls a real phone: the server is forced to the simulator and every Exotel setting is blanked.
"""
import argparse
import asyncio
import json
import os
import platform
import random
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BACKEND), str(BACKEND / "scripts")]
PORT = 8765
DB_URL = os.getenv("LOAD_DATABASE_URL", "postgresql://postgres:postgres@localhost:5433/annadata_test")
REDIS = os.getenv("LOAD_REDIS_URL", "redis://localhost:6379/1")
ENV = {"DATABASE_URL": DB_URL, "REDIS_URL": REDIS, "TELEPHONY_PROVIDER": "sim", "DEMO_MODE": "1", "SIM_RING_MIN": "0",
       "SIM_RING_MAX": "0.05", "RL_CB_10M": "1000", "RL_CB_DAY": "1000", "DAILY_CALL_BUDGET": "100000", "TEAM_PHONES": "",
       "DATA_GOV_KEY": "", "EXOTEL_SID": "", "EXOTEL_API_KEY": "", "EXOTEL_API_TOKEN": "", "EXOPHONE": "", "EXOTEL_APP_ID": "",
       "JWT_SECRET": "load-test-secret-load-test-secret"}
os.environ.update(ENV)

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import redis.asyncio as aioredis  # noqa: E402
import websockets  # noqa: E402

import dev_min_seed as seed  # noqa: E402
from app.api.auth import make_token  # noqa: E402

PREFIX = "+915500"                      # made-up numbers used only here; everything with this prefix is removed afterwards
POINT = "00000000-0000-0000-0000-0000000000f1"
HTTP = f"http://127.0.0.1:{PORT}"
WS = f"ws://127.0.0.1:{PORT}"
RESULTS: list[tuple[str, bool, str]] = []
server: subprocess.Popen | None = None


def check(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + ": " + detail, flush=True)


def docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, capture_output=True)


async def start_server() -> None:
    global server
    log = open(BACKEND / "load_server.log", "a", encoding="utf-8")
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=BACKEND,
                              env={**os.environ, **ENV}, stdout=log, stderr=log)
    async with httpx.AsyncClient() as c:
        for _ in range(120):
            try:
                if (await c.get(HTTP + "/health", timeout=2)).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
    raise RuntimeError("the server did not start: see backend/load_server.log")


def stop_server() -> None:
    if server and server.poll() is None:
        server.kill()
        server.wait(timeout=20)


class Phone:
    """A simulator phone: one WebSocket, like the /demo page."""

    def __init__(self, number: str):
        self.number, self.cid, self.seq, self.ts, self.state = number, None, 0, 1000, None

    async def open(self):
        self.ws = await websockets.connect(f"{WS}/tel/sim/ws?phone={self.number.replace('+', '%2B')}", max_size=None)
        return self

    async def recv(self, *kinds, timeout=15) -> dict:
        while True:
            m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout))
            if m["t"] in kinds:
                return m

    async def call(self, redis) -> str | None:
        """Missed call, ring, answer. Returns the state of the first prompt (None if the line said busy or refused)."""
        await redis.delete(f"miss:{self.number}")
        await self.ws.send(json.dumps({"t": "missed_call"}))
        m = await self.recv("ring", "info")
        if m["t"] == "info":
            return None
        self.cid = m["call_id"]
        await self.ws.send(json.dumps({"t": "answer", "call_id": self.cid}))
        m = await self.recv("play", "info", "hangup")
        self.state = m.get("state")
        return self.state

    async def keys(self, digits: str) -> tuple[str, float]:
        """Press the keys; returns (state of the next prompt, seconds from the last key to the prompt)."""
        t0 = time.perf_counter()
        for d in digits:
            self.seq, self.ts = self.seq + 1, self.ts + 500
            t0 = time.perf_counter()
            await self.ws.send(json.dumps({"t": "digit", "call_id": self.cid, "d": d, "ts_ms": self.ts, "seq": self.seq}))
        m = await self.recv("play", "hangup")
        self.state = m.get("state")
        return self.state, time.perf_counter() - t0

    async def hang_up(self):
        await self.ws.send(json.dumps({"t": "hangup", "call_id": self.cid}))

    async def close(self):
        await self.ws.close()


# ---------------------------------------------------------------- data
async def wipe(db) -> None:
    ids = "SELECT id FROM farmers WHERE phone LIKE $1"
    like = PREFIX + "%"
    cl = "SELECT id FROM clusters WHERE collection_point_id = $1::uuid"
    await db.execute(f"DELETE FROM dtmf_events WHERE session_id IN (SELECT id FROM call_sessions WHERE phone LIKE $1)", like)
    await db.execute("DELETE FROM call_jobs WHERE phone LIKE $1", like)
    await db.execute(f"UPDATE clusters SET best_bid_id = NULL WHERE collection_point_id = $1::uuid", POINT)
    await db.execute(f"DELETE FROM bids WHERE cluster_id IN ({cl})", POINT)
    await db.execute(f"DELETE FROM listings WHERE farmer_id IN ({ids})", like)
    await db.execute(f"DELETE FROM clusters WHERE collection_point_id = $1::uuid", POINT)
    await db.execute("DELETE FROM call_sessions WHERE phone LIKE $1", like)
    await db.execute("DELETE FROM triage_tickets WHERE phone LIKE $1", like)
    await db.execute(f"DELETE FROM consent_log WHERE farmer_id IN ({ids})", like)
    await db.execute("DELETE FROM farmers WHERE phone LIKE $1", like)
    await db.execute("DELETE FROM buyers WHERE email LIKE '%@load.test'")
    await db.execute("DELETE FROM events WHERE type = 'load.tick'")
    await db.execute("DELETE FROM collection_points WHERE id = $1::uuid", POINT)


async def make_farmers(db, first: int, n: int) -> list[str]:
    phones = [f"{PREFIX}{first + i:06d}" for i in range(n)]
    await db.executemany("""INSERT INTO farmers (phone,name,fpo_id,village,district_code,geog,collection_point_id,lang,consent_version,consent_at)
        VALUES ($1,'Load Farmer',$2::uuid,'Loadgram','KA-MANDYA',ST_SetSRID(ST_MakePoint(76.91,12.53),4326)::geography,$3::uuid,'kn','v1',now())""",
                         [(p, seed.FPO_ID, POINT) for p in phones])
    return phones


# ---------------------------------------------------------------- load (13.3)
async def load_calls(db, redis) -> str | None:
    n = 50
    phones = await make_farmers(db, 0, n)
    lines = [await Phone(p).open() for p in phones]
    qtys = [1 + i % 20 for i in range(n)]
    times: list[float] = []
    commits: list[float] = []
    errors: list[str] = []
    ready, go = [0], asyncio.Event()

    async def one(line: Phone, qty: int):
        async def press(keys, expect):
            await asyncio.sleep(random.uniform(0.5, 1.5))             # think time, about 1 s; real callers are not in step
            state, took = await line.keys(keys)
            times.append(took)
            assert state == expect, f"{line.number}: after {keys} expected {expect}, got {state}"
        try:
            assert await line.call(redis) == "CROP"
            await press("8", "CROP")                                   # repeat
            await press("1", "QTY")
            await press(f"{qty}#", "QTY_CONFIRM")
            await press("2", "QTY")                                    # "no, let me type it again"
            await press(f"{qty}#", "QTY_CONFIRM")
            await press("8", "QTY_CONFIRM")
            await press("1", "PRICE")
            await press("3600#", "FINAL")
            await press("8", "FINAL")
            ready[0] += 1
            if ready[0] == n:
                go.set()
            await asyncio.wait_for(go.wait(), 60)                      # everyone commits together
            state, took = await line.keys("1")
            commits.append(took)
            assert state == "DONE", f"{line.number}: commit gave {state}"
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
            go.set()

    t0 = time.perf_counter()
    await asyncio.gather(*(one(line, q) for line, q in zip(lines, qtys)))
    wall = time.perf_counter() - t0
    for line in lines:
        await line.close()
    times.sort()
    commits.sort()
    p95 = times[int(len(times) * 0.95) - 1] * 1000 if times else 0
    listings = await db.fetchval("SELECT count(*) FROM listings l JOIN farmers f ON f.id = l.farmer_id WHERE f.phone LIKE $1", PREFIX + "%")
    check("50 concurrent calls, 1 s think time", not errors and listings == n and p95 < 150,
          f"{len(times)} prompts answered in {wall:.0f} s, p95 {p95:.0f} ms, max {times[-1] * 1000 if times else 0:.0f} ms (target p95 < 150), "
          f"{listings} listings, {len(errors)} errors (round trip seen by the phone; the simultaneous commit is the next line)" + (f": {errors[0]}" if errors else ""))
    cl = await db.fetch("SELECT id::text, total_qtl, listing_count FROM clusters WHERE collection_point_id = $1::uuid", POINT)
    check("50 commits to one (pickup point, crop) at once", len(cl) == 1 and float(cl[0]["total_qtl"]) == sum(qtys),
          f"{len(cl)} cluster(s), total_qtl {float(cl[0]['total_qtl']) if cl else 0:g} against a sum of {sum(qtys)}; slowest commit answered in {commits[-1] * 1000 if commits else 0:.0f} ms")
    return cl[0]["id"] if cl else None


async def load_bids(db, cluster_id: str) -> None:
    await db.execute("UPDATE clusters SET status = 'BIDDING', bidding_ends_at = now() + interval '1 hour', min_ask = 3600 WHERE id = $1::uuid", cluster_id)
    buyers = []
    for i in range(20):
        bid = str(uuid.uuid4())
        await db.execute("INSERT INTO buyers (id, org_name, email, password_hash, phone, status) VALUES ($1::uuid,$2,$3,'x','+910000000000','APPROVED')",
                         bid, f"Load Buyer {i}", f"b{i}-{bid[:8]}@load.test")
        buyers.append(make_token(bid, "buyer"))
    codes: list[int] = []
    async with httpx.AsyncClient(base_url=HTTP, timeout=30) as c:
        async def buyer(token):
            floor = 3600.0
            for _ in range(5):
                await asyncio.sleep(random.random())                   # 5 bids inside about 5 s
                r = await c.post(f"/api/clusters/{cluster_id}/bids", headers={"Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex},
                                 json={"price_per_qtl": floor + random.randint(0, 200), "min_qty_qtl": 1})
                codes.append(r.status_code)
                body = r.json()
                floor = float(body.get("min_next") or body.get("price_per_qtl") or floor)
        t0 = time.perf_counter()
        await asyncio.gather(*(buyer(t) for t in buyers))
        wall = time.perf_counter() - t0
    rows = await db.fetch("SELECT status, price_per_qtl FROM bids WHERE cluster_id = $1::uuid ORDER BY price_per_qtl", cluster_id)
    prices = [float(r["price_per_qtl"]) for r in rows]
    leading = [r for r in rows if r["status"] == "LEADING"]
    strictly = all(b > a for a, b in zip(prices, prices[1:]))
    ok = len(leading) == 1 and strictly and float(leading[0]["price_per_qtl"]) == prices[-1] and not [x for x in codes if x >= 500]
    check("20 buyers x 5 bids", ok, f"{len(codes)} requests in {wall:.1f} s: {codes.count(201)} accepted, {codes.count(409)} too low, "
          f"{sum(x >= 500 for x in codes)} server errors; {len(leading)} LEADING, prices strictly increasing: {strictly}")


async def load_dashboards(db, redis) -> None:
    n_clients, n_events = 30, 200
    since = await db.fetchval("SELECT COALESCE(MAX(seq), 0) FROM events")
    socks = [await websockets.connect(f"{WS}/ws?since={since}", max_size=None) for _ in range(n_clients)]
    got: list[list[int]] = [[] for _ in socks]

    async def read(i, s):
        while len(got[i]) < n_events:
            m = json.loads(await asyncio.wait_for(s.recv(), 30))
            if m.get("type") == "load.tick":
                got[i].append(m["seq"])

    readers = [asyncio.create_task(read(i, s)) for i, s in enumerate(socks)]
    sent = []
    for i in range(n_events):
        sent.append(await db.fetchval("INSERT INTO events (type, audience, payload) VALUES ('load.tick','all','{}') RETURNING seq"))
        await redis.publish("ad:events", str(sent[-1]))
        await asyncio.sleep(0.05)                                      # 20 events a second
    res = await asyncio.gather(*readers, return_exceptions=True)
    for s in socks:
        await s.close()
    bad = sum(g != sent for g in got) + sum(isinstance(r, Exception) for r in res)
    check("30 dashboards at 20 events/s", not bad, f"{n_clients} clients, {n_events} events: {n_clients - min(bad, n_clients)} received every seq in order")


async def load_jobs(db, redis) -> None:
    n = 200
    phones = await make_farmers(db, 1000, n)
    lines = [await Phone(p).open() for p in phones]

    async def answer(line: Phone):
        m = await line.recv("ring", timeout=300)
        line.cid = m["call_id"]
        await line.ws.send(json.dumps({"t": "answer", "call_id": line.cid}))
        await line.recv("play")
        await line.hang_up()

    tasks = [asyncio.create_task(answer(x)) for x in lines]
    await db.executemany("INSERT INTO call_jobs (phone, kind, payload, dedupe_key) VALUES ($1,'CALLBACK','{}'::jsonb,$2)",
                         [(p, f"load:{p}:{uuid.uuid4().hex[:6]}") for p in phones])
    peak, t0, done = 0, time.perf_counter(), 0
    while time.perf_counter() - t0 < 300:
        r = await db.fetchrow("""SELECT count(*) FILTER (WHERE status IN ('DIALING','IN_CALL')) AS active,
            count(*) FILTER (WHERE status = 'DONE') AS done FROM call_jobs WHERE phone LIKE $1""", PREFIX + "%")
        peak, done = max(peak, r["active"]), r["done"]
        if done == n:
            break
        await asyncio.sleep(0.05)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for line in lines:
        await line.close()
    check("200 call jobs, concurrency 5", done == n and peak <= 5, f"{done}/{n} DONE in {time.perf_counter() - t0:.0f} s, most calls at once: {peak}")


# ---------------------------------------------------------------- failure injection (13.4)
STEPS = [("CROP", None), ("QTY", "1"), ("QTY_CONFIRM", "7#"), ("PRICE", "1"), ("FINAL", "3600#")]


async def advance(line: Phone, state: str) -> None:
    for name, keys in STEPS[1:]:
        if line.state == state:
            return
        await line.keys(keys)
        assert line.state == name, f"expected {name}, got {line.state}"


async def chaos_drop_each_state(db, redis) -> None:
    phones = await make_farmers(db, 2000, len(STEPS))
    bad = []
    for phone, (state, _) in zip(phones, STEPS):
        line = await Phone(phone).open()
        try:
            await line.call(redis)
            await advance(line, state)
            await line.hang_up()
            await asyncio.sleep(0.5)
            resumed = await line.call(redis)
            if resumed != state:
                bad.append(f"{state} came back as {resumed}")
            await line.hang_up()
        finally:
            await line.close()
    check("call dropped at each state, then redialled", not bad, "; ".join(bad) or "resumed at " + ", ".join(s for s, _ in STEPS))


async def chaos_kill_backend(db, redis) -> None:
    phone = (await make_farmers(db, 2100, 1))[0]
    line = await Phone(phone).open()
    await line.call(redis)
    await advance(line, "PRICE")
    stop_server()
    await start_server()
    line = await Phone(phone).open()
    t0, resumed = time.perf_counter(), None
    while resumed != "PRICE" and time.perf_counter() - t0 < 200:       # the dead server's line lock has to expire
        resumed = await line.call(redis)
        if resumed != "PRICE":
            await line.close()
            await asyncio.sleep(5)
            line = await Phone(phone).open()
    await line.close()
    check("backend killed mid-call", resumed == "PRICE", f"resumed at {resumed}, {time.perf_counter() - t0:.0f} s after the restart")


async def chaos_cache_down(db, redis) -> None:
    phone = (await make_farmers(db, 2200, 1))[0]
    line = await Phone(phone).open()
    await line.call(redis)
    await advance(line, "FINAL")
    docker("stop", "annadata-cache-1")
    seen = {}
    try:
        async with httpx.AsyncClient(base_url=HTTP, timeout=20) as c:
            t0 = time.perf_counter()
            h = await c.get("/health")
            seen = {"health": h.json().get("redis"), "seconds": round(time.perf_counter() - t0, 1)}
        try:                                                           # a key during the outage may fail; it must not corrupt anything
            await line.keys("1")
            seen["key"] = line.state
        except Exception as e:
            seen["key"] = type(e).__name__
        await asyncio.sleep(8)
    finally:
        docker("start", "annadata-cache-1")
    await asyncio.sleep(3)
    await line.close()
    line = await Phone(phone).open()
    state, t0 = None, time.perf_counter()
    for _ in range(70):                                               # the line lock could not be released while the cache was down
        state = await line.call(redis)
        if state:
            break
        await asyncio.sleep(5)
        await line.close()
        line = await Phone(phone).open()
    waited = time.perf_counter() - t0
    if state == "FINAL":
        state, _ = await line.keys("1")
    await line.close()
    n = await db.fetchval("SELECT count(*) FROM listings l JOIN farmers f ON f.id = l.farmer_id WHERE f.phone = $1", phone)
    check("cache (Valkey) stopped for 10 s", n == 1 and seen.get("health") != "ok",
          f"during: /health redis={seen.get('health')!r} after {seen.get('seconds')} s, key press -> {seen.get('key')}; redial accepted {waited:.0f} s after it came back, then exactly {n} listing")


async def chaos_db_restart(db_url) -> None:
    async with httpx.AsyncClient(base_url=HTTP, timeout=20) as c:
        slow, codes = 0.0, []
        task = asyncio.create_task(asyncio.to_thread(docker, "restart", "annadata-db-1"))
        t0 = time.perf_counter()
        ok_again = None
        while time.perf_counter() - t0 < 90:
            s = time.perf_counter()
            try:
                codes.append((await c.post("/api/auth/buyer/login", json={"email": "nobody@load.test", "password": "x"})).status_code)
                h = (await c.get("/health")).json().get("db")
            except httpx.HTTPError:
                codes.append(0)
                h = None
            slow = max(slow, time.perf_counter() - s)
            if task.done() and h == "ok" and codes[-1] == 401:
                ok_again = time.perf_counter() - t0
                break
            await asyncio.sleep(0.3)
        await task
    check("Postgres restarted", ok_again is not None and slow < 15,
          f"recovered {ok_again and round(ok_again, 1)} s after the restart began, slowest request {slow:.1f} s, answers seen {sorted(set(codes))}")


async def chaos_dashboard_cut(db, redis) -> None:
    since = await db.fetchval("SELECT COALESCE(MAX(seq), 0) FROM events")
    sent = []
    for _ in range(50):                                                # happens while the dashboard is offline
        sent.append(await db.fetchval("INSERT INTO events (type, audience, payload) VALUES ('load.tick','all','{}') RETURNING seq"))
    got = []
    async with websockets.connect(f"{WS}/ws?since={since}") as s:
        while len(got) < len(sent):
            m = json.loads(await asyncio.wait_for(s.recv(), 15))
            if m.get("type") == "load.tick":
                got.append(m["seq"])
    check("dashboard offline, then reconnects with since", got == sent, f"{len(got)}/{len(sent)} missed events replayed once, in order")


def report(chaos: bool) -> None:
    out = BACKEND.parent / "docs" / "test_results" / "phase6_load.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(f"| {n} | {'pass' if ok else '**FAIL**'} | {d.replace('|', '/')} |" for n, ok, d in RESULTS)
    out.write_text(f"""# Load and failure-injection run

Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC on {platform.system()} {platform.machine()}, one API worker, local Postgres and Valkey containers.
Command: `python scripts/load_test.py{' --chaos' if chaos else ''}` (from `backend/`). Figures from a laptop say nothing exact about the server.

| Check | Result | Measured |
|---|---|---|
{rows}

Covered by the automated tests instead (`pytest`): Valkey flushed mid-call, duplicate webhooks, key bounce (`test_reliability.py`),
call window and clock (`test_callwindow.py`), missing audio (`test_static_audio.py`), price ingestion (`test_price_ingestion.py`).
""", encoding="utf-8")
    print("wrote", out)


async def main(chaos: bool) -> int:
    if not DB_URL.rsplit("/", 1)[-1].endswith("_test"):
        raise SystemExit("refusing to run: the database name must end with _test")
    await seed.main(None, False)
    db = await asyncpg.create_pool(DB_URL, min_size=1, max_size=4)
    redis = aioredis.from_url(REDIS, decode_responses=True)
    await redis.flushdb()
    await wipe(db)
    await db.execute("DELETE FROM call_jobs WHERE status IN ('QUEUED','DIALING','IN_CALL')")       # leftovers in the test database
    await db.execute("""INSERT INTO collection_points (id, fpo_id, name, district_code, geog) VALUES ($1::uuid, $2::uuid, 'Load point', 'KA-MANDYA',
        ST_SetSRID(ST_MakePoint(76.91,12.53),4326)::geography)""", POINT, seed.FPO_ID)

    async def safe(name, coro):
        try:
            return await coro
        except Exception as e:
            check(name, False, f"{type(e).__name__}: {e}")

    try:
        await start_server()
        cluster = await safe("50 concurrent calls", load_calls(db, redis))
        if cluster:
            await safe("20 buyers x 5 bids", load_bids(db, cluster))
        await safe("30 dashboards", load_dashboards(db, redis))
        await safe("200 call jobs", load_jobs(db, redis))
        if chaos:
            await safe("call dropped at each state", chaos_drop_each_state(db, redis))
            await safe("backend killed mid-call", chaos_kill_backend(db, redis))
            await safe("cache stopped", chaos_cache_down(db, redis))
            await safe("Postgres restarted", chaos_db_restart(DB_URL))
            await safe("dashboard cut", chaos_dashboard_cut(db, redis))
    finally:
        stop_server()
        try:
            await wipe(db)
        finally:
            await db.close()
            await redis.aclose()
    report(chaos)
    return 0 if RESULTS and all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chaos", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().chaos)))
