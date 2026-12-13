"""Phase 7: the FPO manager. Own FPO only; settlement shares by weighed quantity; a farmer is marked paid once."""
import asyncio

import asyncpg
import pytest

from app import migrate
from app.config import settings
from test_d5 import clean5, hdr, login, teardown5  # noqa: F401  (clean5 is a fixture)
from test_deals import Trade, _buyers
from test_reliability import STACK_UP

pytestmark = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")

EMAIL = "mgr@fpo.test"
OTHER = "Other FPO (test)"


async def _clear():
    await migrate.apply_url(settings.database_url)          # a fresh database may not have the new tables yet
    c = await asyncpg.connect(settings.database_url)
    await c.execute("DELETE FROM farmer_payouts")
    await c.execute("DELETE FROM fpo_managers")
    await c.execute("DELETE FROM agents WHERE name = 'Mgr test agent'")
    await c.execute("DELETE FROM fpo_crop_menu")
    await c.execute("DELETE FROM farmers WHERE name LIKE 'Mgr test%'")
    await c.execute("DELETE FROM fpos WHERE name = $1", OTHER)
    await c.close()


@pytest.fixture
def world(clean5):
    asyncio.run(_clear())
    asyncio.run(teardown5())
    asyncio.run(_buyers(True))
    yield
    asyncio.run(_clear())
    asyncio.run(teardown5())
    asyncio.run(_buyers(False))


def _manager(client, t, fpo_id):
    r = client.post("/api/admin/fpo-managers", headers=hdr(t.ta), json={"fpo_id": fpo_id, "name": "Meera", "email": EMAIL})
    assert r.status_code == 200, r.text
    pw = r.json()["temporary_password"]
    tok = client.post("/api/auth/fpo/login", json={"email": EMAIL, "password": pw})
    assert tok.status_code == 200, tok.text
    return r.json()["id"], tok.json()["token"]


def test_settlement_shares_payout_once_and_export(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        fpo_id = t.v("SELECT fpo_id::text FROM collection_points WHERE name = 'D4 test yard'")
        _, m = _manager(client, t, fpo_id)
        t.verify()
        d = t.bid_and_deal()
        lot = t.lots(d)[0]["listing_id"]
        r = client.post(f"/api/fpo/settlements/{d}/lots/{lot}/paid", headers=hdr(m), json={})
        assert r.status_code == 409 and r.json()["error"] == "NOT_WEIGHED"
        t.pay(d)
        assert t.pickup(d, t.weights(d, each=4)).status_code == 200
        deal = next(x for x in client.get("/api/fpo/settlements", headers=hdr(m)).json()["deals"] if x["id"] == d)
        assert deal["payable"] and len(deal["lots"]) == 5 and {x["amount"] for x in deal["lots"]} == {4 * 3100}
        assert all("•" in x["phone"] or "*" in x["phone"] for x in deal["lots"])       # masked on screen
        assert client.post(f"/api/fpo/settlements/{d}/lots/{lot}/paid", headers=hdr(m), json={"reference": "UPI1"}).status_code == 200
        again = client.post(f"/api/fpo/settlements/{d}/lots/{lot}/paid", headers=hdr(m), json={})
        assert again.status_code == 409 and again.json()["error"] == "ALREADY_PAID"
        out = client.get(f"/api/fpo/settlements/{d}/export.csv", headers=hdr(m))
        assert out.status_code == 200 and out.text.count("\n") == 6 and "UPI1" in out.text
        rep = client.get("/api/fpo/reports", headers=hdr(m)).json()
        assert rep["months"][0]["qty"] == 20 and rep["months"][0]["farmer_value"] == 62000
        assert client.get("/api/fpo/demand", headers=hdr(m)).status_code == 200
        assert client.get("/api/fpo/stock", headers=hdr(m)).status_code == 200


def test_a_manager_cannot_reach_another_fpo(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        district = t.v("SELECT district_code FROM collection_points WHERE name = 'D4 test yard'")
        other = t.v("INSERT INTO fpos (name, district_code) VALUES ($1, $2) RETURNING id::text", OTHER, district)
        mid, m = _manager(client, t, other)
        mine = t.farmers[0][1]
        point = t.v("SELECT id::text FROM collection_points WHERE name = 'D4 test yard'")
        assert client.get("/api/fpo/members", headers=hdr(m)).json()["members"] == []
        assert client.get("/api/fpo/settlements", headers=hdr(m)).json()["deals"] == []
        assert client.put(f"/api/fpo/members/{mine}", headers=hdr(m), json={"village": "X"}).status_code == 404
        assert client.put(f"/api/fpo/points/{point}", headers=hdr(m), json={"name": "Stolen"}).status_code == 404
        agent = t.v("SELECT id::text FROM agents WHERE phone = '+919800000099'")
        assert client.post(f"/api/fpo/agents/{agent}/reset-pin", headers=hdr(m), json={}).status_code == 404
        # importing a number that belongs to another FPO's member is refused
        csv = f"phone,name,village,lat,lon\n{t.farmers[0][0]},Mgr test taken,V,12.55,76.95\n"
        r = client.post("/api/fpo/members/import", headers=hdr(m), json={"csv": csv, "apply": True}).json()
        assert r["ok"] == 0 and r["rejected"] == 1, r
        # own point and agent work
        p = client.post("/api/fpo/points", headers=hdr(m), json={"name": "Own yard", "lat": 12.55, "lon": 76.95})
        assert p.status_code == 200 and str(p.json()["fpo_id"]) == other, p.text
        a = client.post("/api/fpo/agents", headers=hdr(m), json={"name": "Mgr test agent", "phone": "+919800000088"})
        assert a.status_code == 200 and len(a.json()["temporary_pin"]) == 4
        csv = "phone,name,village,lat,lon\n+919811100001,Mgr test farmer,V,12.55,76.95\n"
        r = client.post("/api/fpo/members/import", headers=hdr(m), json={"csv": csv, "apply": True}).json()
        assert r["created"] == 1, r
        assert client.get("/api/fpo/members", headers=hdr(m)).json()["members"][0]["village"] == "V"
        t.c.portal.call(__import__("app.db", fromlist=["pool"]).pool.execute, "DELETE FROM farmers WHERE name LIKE 'Mgr test%'")
        t.c.portal.call(__import__("app.db", fromlist=["pool"]).pool.execute,
                        "DELETE FROM collection_points WHERE name = 'Own yard'")
        t.c.portal.call(__import__("app.db", fromlist=["pool"]).pool.execute, "DELETE FROM agents WHERE name = 'Mgr test agent'")
        # deactivated at once
        client.post(f"/api/admin/fpo-managers/{mid}/deactivate", headers=hdr(t.ta))
        assert client.get("/api/fpo/me", headers=hdr(m)).status_code == 403


def test_the_fpo_menu_replaces_the_district_ranking_for_its_members_only(world):
    from fastapi.testclient import TestClient
    from app import db
    from app.engine.deps import PgDeps
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        fpo_id = t.v("SELECT fpo_id::text FROM collection_points WHERE name = 'D4 test yard'")
        _, m = _manager(client, t, fpo_id)
        put = lambda month, crops: client.put("/api/fpo/crop-menu", headers=hdr(m), json={"month": month, "crops": crops})
        for bad in (["maize"], ["maize", "maize", "ragi"], ["maize", "ragi", "gold"]):
            assert put(0, bad).status_code == 422
        assert put(13, []).status_code == 422
        assert put(0, ["sunflower", "tur", "jowar"]).status_code == 200
        assert client.get("/api/fpo/crop-menu?month=0", headers=hdr(m)).json()["crops"] == ["sunflower", "tur", "jowar"]
        member = t.v("""INSERT INTO farmers (phone, name, fpo_id, village, district_code, geog, collection_point_id)
            SELECT '+919700012396', 'Mgr test menu', p.fpo_id, 'V', p.district_code, p.geog, p.id FROM collection_points p
            WHERE p.name = 'D4 test yard' RETURNING id::text""")
        pg = PgDeps(db.pool)
        menu = lambda month: client.portal.call(pg.crop_menu, "KA-MANDYA", month, member)
        assert menu(3) == ["sunflower", "tur", "jowar"]                        # "every month" list
        assert put(3, ["ragi", "maize", "tur"]).status_code == 200
        assert menu(3) == ["ragi", "maize", "tur"] and menu(4) == ["sunflower", "tur", "jowar"]
        assert put(3, []).status_code == 200 and put(0, []).status_code == 200
        assert len(menu(3)) >= 3 and menu(3) != ["sunflower", "tur", "jowar"]  # back to the district ranking
