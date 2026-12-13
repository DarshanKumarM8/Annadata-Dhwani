"""Phase 7: buyer requirements (post, who sees what, standing bid, filled) and the real-call switch."""
import asyncio
from datetime import date, timedelta

import asyncpg
import pytest

from app import db
from app import migrate
from app.config import settings
from test_d5 import clean5, hdr, login, teardown5  # noqa: F401  (clean5 is a fixture)
from test_deals import TEST_BUYERS, Trade, _buyers
from test_engine import FakeDeps, walk
from test_reliability import STACK_UP

db_only = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")


async def _clear():
    await migrate.apply_url(settings.database_url)          # a fresh database may not have the new tables yet
    c = await asyncpg.connect(settings.database_url)
    await c.execute("UPDATE bids SET requirement_id = NULL WHERE requirement_id IS NOT NULL")
    await c.execute("DELETE FROM buyer_requirements")
    await c.execute("DELETE FROM app_flags")
    await c.close()


@pytest.fixture
def rworld(clean5):
    asyncio.run(_clear())
    asyncio.run(teardown5())
    asyncio.run(_buyers(True))
    yield
    asyncio.run(_clear())
    asyncio.run(teardown5())
    asyncio.run(_buyers(False))


def _req(**kw):
    return {"crop": "maize", "qty_qtl": 25, "min_grade": "B", "price_per_qtl": 3200,
            "need_by": (date.today() + timedelta(days=10)).isoformat(), "districts": ["KA-MANDYA"], **kw}


@db_only
def test_post_rules_and_who_sees_whom(rworld):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        tb2, _ = login(client, TEST_BUYERS[1])
        bad = [_req(qty_qtl=0), _req(min_grade="Z"), _req(need_by=date.today().isoformat()), _req(crop="gold"),
               _req(price_per_qtl=1), _req(districts=["XX-NOWHERE"])]
        for b in bad:
            assert client.post("/api/requirements", headers=hdr(t.tb), json=b).status_code == 422, b
        r = client.post("/api/requirements", headers=hdr(t.tb), json=_req(note="dry, clean"))
        assert r.status_code == 201, r.text
        assert r.json()["code"].startswith("R-") and r.json()["remaining_qtl"] <= 25
        # another buyer sees the demand but not who posted it; the agent and admin see the buyer and their record
        other = client.get("/api/requirements", headers=hdr(tb2)).json()["requirements"]
        assert len(other) == 1 and "buyer" not in other[0] and other[0]["mine"] is False
        assert client.get("/api/requirements", headers=hdr(t.tb)).json()["requirements"][0]["mine"] is True
        ag = client.get("/api/agent/requirements", headers=hdr(t.tag)).json()
        assert ag["requirements"][0]["buyer"]["org_name"].startswith("Deals test")
        # a buyer with a no-show strike cannot promise demand to farmers
        t.c.portal.call(db.pool.execute, "UPDATE buyers SET strikes = 1 WHERE email = $1", TEST_BUYERS[1])
        assert client.post("/api/requirements", headers=hdr(tb2), json=_req()).json()["error"] == "HAS_STRIKES"
        # cancel: only the owner
        rid = r.json()["id"]
        assert client.post(f"/api/requirements/{rid}/cancel", headers=hdr(tb2)).status_code == 404
        assert client.post(f"/api/requirements/{rid}/cancel", headers=hdr(t.tb)).json()["status"] == "CANCELLED"
        assert client.get("/api/requirements", headers=hdr(tb2)).json()["requirements"] == []


@db_only
def test_verified_cluster_gets_a_standing_bid_and_the_requirement_fills(rworld):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.services import requirements
    with TestClient(app) as client:
        t = Trade(client)
        rid = client.post("/api/requirements", headers=hdr(t.tb), json=_req()).json()["id"]
        t.verify()                                                   # grade A meets "B or better": bid at once
        bid = t.q("SELECT price_per_qtl, min_qty_qtl, status, requirement_id::text FROM bids WHERE cluster_id = $1::uuid", t.cid)
        assert len(bid) == 1 and float(bid[0]["price_per_qtl"]) == 3200 and bid[0]["requirement_id"] == rid
        assert float(bid[0]["min_qty_qtl"]) == 25 and bid[0]["status"] == "LEADING"
        client.portal.call(requirements.tick, db.pool)               # no second bid on the same round
        assert t.v("SELECT count(*) FROM bids WHERE cluster_id = $1::uuid", t.cid) == 1
        assert client.post(f"/api/admin/clusters/{t.cid}/close-auction", headers=hdr(t.ta)).json() == {"status": "CONFIRMING"}
        out = client.post(f"/api/admin/clusters/{t.cid}/simulate-farmers", headers=hdr(t.ta), json={"accept": True}).json()
        assert out["outcome"] == "DEAL"
        client.portal.call(requirements.tick, db.pool)
        mine = client.get("/api/requirements/mine", headers=hdr(t.tb)).json()["requirements"][0]
        assert mine["status"] == "FILLED" and mine["bought_qtl"] == 25


@db_only
def test_grade_too_low_or_price_below_the_ask_gets_no_bid(rworld):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        client.post("/api/requirements", headers=hdr(t.tb), json=_req(min_grade="A", price_per_qtl=2900))   # below every ask
        t.verify()
        assert t.v("SELECT count(*) FROM bids WHERE cluster_id = $1::uuid", t.cid) == 0


@db_only
def test_alert_calls_go_once_to_farmers_who_sold_the_crop_before(rworld):
    from fastapi.testclient import TestClient
    from app.engine.deps import PgDeps
    from app.main import app
    from app.services import requirements
    with TestClient(app) as client:
        run = client.portal.call
        t = Trade(client)
        lid = run(db.pool.fetchval, "SELECT id::text FROM listings LIMIT 1")
        if lid is None:
            run(db.pool.execute, """INSERT INTO listings (farmer_id, cluster_id, crop_code, qty_qtl, ask_price, source, status)
                SELECT f.id, NULL, 'maize', 5, 3000, 'IVR', 'WITHDRAWN' FROM farmers f WHERE f.status = 'ACTIVE' ORDER BY f.phone LIMIT 1""")
        f = run(db.pool.fetchrow, """SELECT f.id::text, f.phone FROM farmers f WHERE f.status = 'ACTIVE' ORDER BY f.phone LIMIT 1""")
        run(db.pool.execute, "UPDATE farmers SET consent_at = now(), alerts_off = false WHERE id = $1::uuid", f["id"])
        run(db.pool.execute, "DELETE FROM call_jobs WHERE kind = 'REQ_ALERT'")
        run(db.pool.execute, """UPDATE listings SET status = 'WITHDRAWN', crop_code = 'maize' WHERE farmer_id = $1::uuid""", f["id"])
        r = client.post("/api/requirements", json=_req(), headers=hdr(t.tb))
        assert r.status_code == 201, r.text
        rid = r.json()["id"]
        jobs = run(db.pool.fetch, "SELECT phone, max_attempts FROM call_jobs WHERE kind = 'REQ_ALERT'")
        assert f["phone"] in [j["phone"] for j in jobs] and all(j["max_attempts"] == 1 for j in jobs)
        assert run(requirements.alert_farmers, db.pool, rid) == 0                        # not a second time
        pg = PgDeps(db.pool)
        said = run(pg.get_alert, rid, f["phone"])
        assert said["crop"] == "maize" and said["price"] == 3200
        run(pg.stop_alerts, f["id"])
        assert run(pg.get_alert, rid, f["phone"]) is None
        run(db.pool.execute, "UPDATE farmers SET alerts_off = false WHERE id = $1::uuid", f["id"])
        run(db.pool.execute, "DELETE FROM call_jobs WHERE kind = 'REQ_ALERT'")


@db_only
def test_real_call_switch_and_daily_cap():
    from app import cache
    from app.services import realcalls

    async def go():
        await db.connect()
        await cache.connect()
        saved = (settings.real_calls_default, settings.real_calls_per_day)
        try:
            await db.pool.execute("DELETE FROM app_flags")
            await cache.redis.delete(f"realcalls:{realcalls._day()}")
            object.__setattr__(settings, "real_calls_default", "off")
            assert await realcalls.take() == "REAL_CALLS_OFF"         # off by default: nothing is dialled
            object.__setattr__(settings, "real_calls_per_day", 2)
            await realcalls.set_enabled(True, "test")
            assert [await realcalls.take() for _ in range(3)] == [None, None, "REAL_CALL_CAP"]
            await realcalls.give_back()
            assert await realcalls.take() is None and await realcalls.used_today() == 2
            await realcalls.set_enabled(False, "test")                 # stored: survives a restart, wins over REAL_CALLS=on
            object.__setattr__(settings, "real_calls_default", "on")
            assert await realcalls.take() == "REAL_CALLS_OFF"
        finally:
            object.__setattr__(settings, "real_calls_default", saved[0])
            object.__setattr__(settings, "real_calls_per_day", saved[1])
            await db.pool.execute("DELETE FROM app_flags")
            await cache.redis.delete(f"realcalls:{realcalls._day()}")
            await cache.close()
            await db.close()
    asyncio.run(go())


# ---------------------------------------------------------------- on the phone

WANT = [{"crop": "maize", "qty": 20, "price": 3200, "days": 9}]


class Wanted(FakeDeps):
    async def demand(self, district, crop=None):
        return [w for w in WANT if crop in (None, w["crop"])]


async def test_key_6_reads_what_buyers_want_and_1_goes_to_listing():
    acts, s = await walk(Wanted(live={"ragi"}), ["6"])
    assert s["state"] == "DEMAND"
    assert acts[-1].clips[:2] == ["demand_intro", "crop_maize"] and "demand_keys" in acts[-1].clips
    acts, s = await walk(Wanted(live={"ragi"}), ["6", "9"])
    assert s["state"] == "DEMAND"                                    # heard again
    acts, s = await walk(Wanted(live={"ragi"}), ["6", "1"])
    assert s["state"] == "CROP"


async def test_no_demand_says_so():
    acts, s = await walk(FakeDeps(live={"ragi"}), ["6"])
    assert acts[-1].clips == ["demand_none", "demand_keys"]


async def test_picking_a_wanted_crop_says_a_buyer_wants_it_before_the_quantity():
    acts, s = await walk(Wanted(), ["2"])                            # menu is ragi, maize: 2 is maize
    assert s["state"] == "QTY"
    assert acts[-1].clips[0] == "demand_crop_pre" and acts[-1].clips[-1] == "ask_qty"
    acts, s = await walk(Wanted(), ["1"])                            # ragi: nobody asked, no extra words
    assert acts[-1].clips == ["ask_qty"]


def test_every_new_clip_has_text():
    import yaml
    from pathlib import Path
    p = yaml.safe_load((Path(__file__).resolve().parents[1] / "prompts.yaml").read_text(encoding="utf-8"))
    for c in ["main_menu_v4", "demand_intro", "demand_none", "demand_crop_pre", "quintals", "demand_price", "demand_within",
              "days", "demand_keys"]:
        assert all(p[c].get(lang) for lang in ("en", "kn", "hi")), c
