"""Phase 4: helper queue. Engine tests with fake dependencies, then the ticket and proxy-listing API against real Postgres + Valkey."""
import asyncio
import re
from pathlib import Path

import pytest
import yaml

from app import cache, db
from app.engine import flows
from app.engine.actions import Event
from app.engine.engine import handle_event
from test_engine import FakeDeps
from test_reliability import STACK_UP

JOB = {"id": "j1", "kind": "PROXY_CONFIRM", "payload": {"listing_id": "L1"}}
PROXY = {"listing_id": "L1", "crop": "ragi", "qty": 17, "price": 3600, "farmer_id": "f1", "lang": "kn", "district_code": "KA-MANDYA"}


class ProxyDeps(FakeDeps):
    def __init__(self, proxy=PROXY, result=None, **kw):
        super().__init__(**kw)
        self.proxy, self.result, self.calls = proxy, result, []

    async def get_proxy(self, lid): return self.proxy

    async def proxy_confirm(self, lid):
        self.calls.append(("confirm", lid))
        return self.result or "CONFIRMED"

    async def proxy_reject(self, lid):
        self.calls.append(("reject", lid))
        return self.result or "REJECTED"


async def start(d):
    return await handle_event(d, None, Event(kind="start", call_id="p1", phone="+919800000001", job=JOB))


async def key(d, s, k):
    return await handle_event(d, s, Event(kind="timeout" if k is None else "digits", digits=k or "", call_id="p1", phone="+919800000001"))


async def test_readback_reads_the_stored_values():
    a, s = await start(ProxyDeps())
    assert a.state == "PROXY_READBACK" and s["kind"] == "PROXY_CONFIRM" and a.max_digits == 1
    assert a.clips == ["proxy_intro", "crop_ragi", "qty_17", "at_price", "d_3", "d_6", "d_0", "d_0", "rupees_per_qtl", "proxy_confirm_keys"]


async def test_one_confirms_and_two_declines():
    d = ProxyDeps()
    a, s = await start(d)
    a, s = await key(d, s, "1")
    assert a.state == "DONE_PROXY" and a.hangup and a.clips == ["proxy_done"] and d.calls == [("confirm", "L1")]
    d = ProxyDeps()
    a, s = await start(d)
    a, s = await key(d, s, "2")
    assert a.state == "BYE" and a.clips == ["proxy_declined"] and d.calls == [("reject", "L1")]


async def test_other_keys_and_silence_never_confirm():
    d = ProxyDeps()
    a, s = await start(d)
    for k in ("5", None, "3"):
        a, s = await key(d, s, k)
    assert a.state == "BYE" and d.calls == []                       # three bad tries end the call, nothing stored
    d = ProxyDeps()
    a, s = await start(d)
    a, s = await key(d, s, "8")                                      # 8 repeats the readback
    assert a.state == "PROXY_READBACK" and a.clips[0] == "proxy_intro" and d.calls == []


async def test_gone_and_errors_are_not_reported_as_confirmed():
    d = ProxyDeps(result="GONE")
    a, s = await start(d)
    a, s = await key(d, s, "1")
    assert a.clips == ["proxy_gone"]

    class Boom(ProxyDeps):
        async def proxy_confirm(self, lid): raise RuntimeError("db down")
    a, s = await start(Boom())
    a, s = await key(Boom(), s, "1")
    assert a.state == "BYE" and "proxy_done" not in a.clips


async def test_nothing_waiting_hangs_up_at_once():
    a, s = await start(ProxyDeps(proxy=None))
    assert a.hangup_now and s is None


def test_every_proxy_clip_is_in_the_contract_and_prompts():
    root = Path(__file__).resolve().parents[2]
    ids = set((root / "contracts" / "clip_ids.txt").read_text(encoding="utf-8").split())
    prompts = yaml.safe_load((Path(__file__).resolve().parents[1] / "prompts.yaml").read_text(encoding="utf-8"))
    s = {"lang": "en", "data": {"proxy": {"crop": "ragi", "qty": 17, "price": 3600}}}
    clips = flows.clips_for("PROXY_READBACK", s) + flows.clips_for("DONE_PROXY", s)
    for dd in ({"proxy_declined": True}, {"proxy_gone": True}):
        clips += flows.clips_for("BYE", {"lang": "en", "data": dd})
    for c in clips:
        if re.match(r"(d_\d|qty_|crop_)", c):
            continue
        assert c in ids and c in prompts, c
        if c.startswith("proxy_"):
            assert set(prompts[c]) >= {"en", "kn", "hi"}, c


# ------------------------------------------------------------------ real database

if STACK_UP:
    from test_admin import AGENT_PHONE, CP, FPO, OTHER_AGENT, Env, client, world  # noqa: F401

pytestmark_db = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")
PH = "+919700077001"


def _farmer(e, phone=PH, consent=True):
    return e.v("""INSERT INTO farmers (phone, name, fpo_id, village, district_code, geog, collection_point_id, lang, consent_at)
        VALUES ($1, 'Test Ramesh', $2::uuid, 'Testpur', 'KA-MANDYA', ST_SetSRID(ST_MakePoint(76.9, 12.6), 4326)::geography, $3::uuid,
                'kn', CASE WHEN $4 THEN now() END) RETURNING id::text""", phone, FPO, CP, consent)


def _ticket(e, fid, phone=PH, reason="IVR_FAIL_3"):
    return e.v("""INSERT INTO triage_tickets (phone, farmer_id, reason, verbal_code, code_expires_at)
                  VALUES ($1, $2::uuid, $3, '42', now() + interval '24 hours') RETURNING id::text""", phone, fid, reason)


def _setup(client):
    e = Env(client)
    fid = _farmer(e)
    return e, fid, _ticket(e, fid)


@pytest.fixture
def stack(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytestmark_db
def test_queue_shows_village_and_first_name_never_the_phone(stack):
    e, fid, tid = _setup(stack)
    body = e.g("GET", "/api/agent/tasks").json()
    t = next(x for x in body["tickets"] if x["id"] == tid)
    assert t["village"] == "Testpur" and t["first_name"] == "Test" and t["reason"] == "IVR_FAIL_3" and t["waiting_s"] >= 0
    assert PH not in str(body) and "9700077001" not in str(body)


@pytestmark_db
def test_other_fpo_agents_do_not_see_the_ticket(stack):
    e, fid, tid = _setup(stack)
    import bcrypt
    other = stack.post("/api/auth/agent/login", json={"phone": OTHER_AGENT, "pin": "4321"}).json()["token"]
    t = stack.get("/api/agent/tasks", headers={"Authorization": f"Bearer {other}"}).json()["tickets"]
    assert tid not in [x["id"] for x in t]
    assert stack.post(f"/api/agent/triage/{tid}/claim", headers={"Authorization": f"Bearer {other}"}).status_code == 409


@pytestmark_db
def test_bridge_needs_a_claim_shows_the_code_once_and_keeps_the_ticket_open(stack):
    e, fid, tid = _setup(stack)
    assert e.g("POST", f"/api/agent/triage/{tid}/bridge").status_code == 409                     # not claimed yet
    assert e.g("POST", f"/api/agent/triage/{tid}/claim").json() == {"status": "ASSIGNED"}
    r = e.g("POST", f"/api/agent/triage/{tid}/bridge")
    assert r.status_code == 200 and r.json() == {"verbal_code": "42", "mode": "simulated"}
    r2 = e.g("POST", f"/api/agent/triage/{tid}/bridge")
    assert r2.status_code == 409 and r2.json()["error"] == "CODE_USED" and "42" not in r2.text
    assert e.v("SELECT status FROM triage_tickets WHERE id = $1::uuid", tid) == "ASSIGNED"        # still open until resolved


@pytestmark_db
def test_code_expires_after_24_hours(stack):
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    e.db(db.pool.execute, "UPDATE triage_tickets SET code_expires_at = now() - interval '1 second' WHERE id = $1::uuid", tid)
    r = e.g("POST", f"/api/agent/triage/{tid}/bridge")
    assert r.status_code == 409 and r.json()["error"] == "CODE_EXPIRED" and "42" not in r.text


@pytestmark_db
def test_failed_real_call_gives_the_code_back(stack, monkeypatch):
    from app.api import agent as agent_api
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")

    async def fail(*a):
        return None
    monkeypatch.setattr(agent_api, "_place_bridge", fail)
    r = e.g("POST", f"/api/agent/triage/{tid}/bridge")
    assert r.status_code == 502 and "42" not in r.text
    assert e.v("SELECT code_used FROM triage_tickets WHERE id = $1::uuid", tid) is False


@pytestmark_db
def test_real_bridge_is_only_placed_for_whitelisted_real_numbers(stack, monkeypatch):
    from app.api import agent as agent_api
    from app.config import settings
    from app.telephony import base, exotel
    calls = []

    async def fake(a, f, t):
        calls.append((a, f))
        return True
    monkeypatch.setattr(exotel, "bridge", fake)
    base.set_provider(exotel)
    try:
        assert asyncio.run(agent_api._place_bridge("+919800000001", "+919800000002", "t")) == "simulated"      # made-up demo numbers
        assert calls == []
        object.__setattr__(settings, "team_phones", frozenset({"9611111111", "9622222222"}))
        assert asyncio.run(agent_api._place_bridge("+919611111111", "+919633333333", "t")) == "simulated"      # farmer not listed
        assert asyncio.run(agent_api._place_bridge("+919611111111", "+919622222222", "t")) == "exotel"
        assert calls == [("+919611111111", "+919622222222")]
    finally:
        base.set_provider(None)
        object.__setattr__(settings, "team_phones", frozenset())


@pytestmark_db
def test_resolve_needs_a_reason_and_closes_the_ticket(stack):
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    assert e.g("POST", f"/api/agent/triage/{tid}/resolve", json={"reason": "whatever"}).status_code == 422
    assert e.g("POST", f"/api/agent/triage/{tid}/resolve", json={"reason": "HELPED", "note": "explained the keys"}).json() == {"status": "RESOLVED"}
    assert tid not in [x["id"] for x in e.g("GET", "/api/agent/tasks").json()["tickets"]]
    assert e.v("SELECT resolution FROM triage_tickets WHERE id = $1::uuid", tid) == "HELPED"


def _proxy(e, tid, **kw):
    body = {"crop_code": "ragi", "qty_qtl": 17, "ask_price": 3600} | kw
    return e.g("POST", f"/api/agent/triage/{tid}/proxy-listing", json=body)


@pytestmark_db
def test_proxy_listing_is_pending_uncounted_and_queues_a_confirm_call(stack):
    e, fid, tid = _setup(stack)
    assert _proxy(e, tid).status_code == 409                                                      # not claimed
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    r = _proxy(e, tid)
    assert r.status_code == 201 and r.json()["status"] == "PENDING_CONFIRM"
    lid = r.json()["listing_id"]
    row = e.q("SELECT status, source, proxy_ticket_id::text AS t FROM listings WHERE id = $1::uuid", lid)[0]
    assert (row["status"], row["source"], row["t"]) == ("PENDING_CONFIRM", "AGENT_PROXY", tid)
    assert e.v("SELECT c.total_qtl FROM clusters c JOIN listings l ON l.cluster_id = c.id WHERE l.id = $1::uuid", lid) == 0   # not counted
    job = e.q("SELECT kind, phone, status FROM call_jobs WHERE payload->>'listing_id' = $1", lid)
    assert [(j["kind"], j["phone"], j["status"]) for j in job] == [("PROXY_CONFIRM", PH, "QUEUED")]
    t = next(x for x in e.g("GET", "/api/agent/tasks").json()["tickets"] if x["id"] == tid)
    assert t["proxy"]["status"] == "PENDING_CONFIRM" and t["proxy"]["qty_qtl"] == 17


@pytestmark_db
def test_proxy_listing_checks(stack):
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    assert _proxy(e, tid, crop_code="nope").json()["error"] == "BAD_CROP"
    assert _proxy(e, tid, qty_qtl=0).json()["error"] == "BAD_QTY"
    assert _proxy(e, tid, qty_qtl=12.5).json()["error"] == "BAD_NUMBER"                           # the phone can only read whole numbers
    assert _proxy(e, tid, ask_price=1).json()["error"] == "BAD_PRICE"
    assert _proxy(e, tid).status_code == 201
    assert _proxy(e, tid).json()["error"] == "ALREADY_LISTED"
    t2 = _ticket(e, _farmer(e, "+919700077002", consent=False), "+919700077002")
    e.g("POST", f"/api/agent/triage/{t2}/claim")
    assert _proxy(e, t2).json()["error"] == "NO_CONSENT"
    t3 = e.v("INSERT INTO triage_tickets (phone, reason, verbal_code) VALUES ('+919700077003', 'UNKNOWN_CALLER', '11') RETURNING id::text")
    e.g("POST", f"/api/agent/triage/{t3}/claim")
    assert _proxy(e, t3).json()["error"] == "NO_FARMER"


@pytestmark_db
def test_confirmed_proxy_listing_goes_live_and_counts_in_the_cluster(stack):
    from app.engine.deps import PgDeps
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    lid = _proxy(e, tid).json()["listing_id"]
    pg = PgDeps(db.pool)
    pr = e.db(pg.get_proxy, lid)
    assert (pr["crop"], pr["qty"], pr["price"]) == ("ragi", 17, 3600)                              # what the farmer will hear
    assert e.db(pg.proxy_confirm, lid) == "CONFIRMED"
    assert e.db(pg.proxy_confirm, lid) == "ALREADY"                                               # pressed twice
    row = e.q("""SELECT l.status, c.total_qtl, c.listing_count, c.status AS cs FROM listings l JOIN clusters c ON c.id = l.cluster_id
                 WHERE l.id = $1::uuid""", lid)[0]
    assert row["status"] == "ACTIVE" and float(row["total_qtl"]) == 17 and row["listing_count"] == 1
    assert e.db(pg.get_proxy, lid) is None
    assert e.v("SELECT status FROM call_jobs WHERE payload->>'listing_id' = $1", lid) == "DONE"


@pytestmark_db
def test_rejected_proxy_listing_never_reaches_buyers_and_flags_the_ticket(stack):
    from app.engine.deps import PgDeps
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    lid = _proxy(e, tid).json()["listing_id"]
    pg = PgDeps(db.pool)
    assert e.db(pg.proxy_reject, lid) == "REJECTED"
    assert e.db(pg.proxy_confirm, lid) == "GONE"                                                  # a late 1 cannot revive it
    assert e.v("SELECT status FROM listings WHERE id = $1::uuid", lid) == "WITHDRAWN"
    assert e.v("SELECT COALESCE(sum(total_qtl), 0) FROM clusters WHERE collection_point_id = $1::uuid", CP) == 0
    t = next(x for x in e.g("GET", "/api/agent/tasks").json()["tickets"] if x["id"] == tid)
    assert t["needs_review"] is True and t["review_note"] == "FARMER_DECLINED" and t["proxy"]["status"] == "WITHDRAWN"
    assert e.db(pg.has_live_listing, fid, "ragi") is False                                         # the farmer can list it themselves


@pytestmark_db
def test_unconfirmed_proxy_listing_expires_after_48_hours(stack):
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    lid = _proxy(e, tid).json()["listing_id"]
    e.db(db.pool.execute, "UPDATE listings SET created_at = now() - interval '49 hours' WHERE id = $1::uuid", lid)
    from app.services import clustering
    out = e.db(clustering.expire_listings, db.pool)
    assert out["expired_unconfirmed"] >= 1
    assert e.v("SELECT status FROM listings WHERE id = $1::uuid", lid) == "EXPIRED"
    assert e.v("SELECT status FROM call_jobs WHERE payload->>'listing_id' = $1", lid) == "CANCELLED"
    assert e.v("SELECT needs_review FROM triage_tickets WHERE id = $1::uuid", tid) is True


@pytestmark_db
def test_resolving_withdraws_a_proxy_lot_still_waiting(stack):
    e, fid, tid = _setup(stack)
    e.g("POST", f"/api/agent/triage/{tid}/claim")
    lid = _proxy(e, tid).json()["listing_id"]
    e.g("POST", f"/api/agent/triage/{tid}/resolve", json={"reason": "OTHER"})
    assert e.v("SELECT status FROM listings WHERE id = $1::uuid", lid) == "WITHDRAWN"
    assert e.v("SELECT status FROM call_jobs WHERE payload->>'listing_id' = $1", lid) == "CANCELLED"


@pytestmark_db
def test_three_failed_calls_open_exactly_one_ticket_and_tell_the_agents(stack):
    from app.engine.deps import PgDeps
    e, fid, _ = _setup(stack)
    e.db(db.pool.execute, "DELETE FROM triage_tickets WHERE phone = $1", PH)
    before = e.v("SELECT COALESCE(max(seq), 0) FROM events")
    pg = PgDeps(db.pool)
    codes = {e.db(pg.open_ticket, PH, fid, "IVR_FAIL_3") for _ in range(3)}
    assert len(codes) == 1
    assert e.v("SELECT count(*) FROM triage_tickets WHERE phone = $1 AND status IN ('OPEN','ASSIGNED')", PH) == 1
    ev = e.q("SELECT type, audience, payload FROM events WHERE seq > $1 AND type = 'task.created'", before)
    assert len(ev) == 1 and ev[0]["audience"] == "agent" and ev[0]["payload"]["kind"] == "TRIAGE"
    assert PH not in str(ev[0]["payload"])
