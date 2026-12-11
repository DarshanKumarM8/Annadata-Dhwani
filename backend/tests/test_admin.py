"""Phase 3: admin accounts and console API, buyer self-registration, farmer import, deletion on request, agent ID and location checks.
Real Postgres + Valkey (skipped if they are not up)."""
import asyncio
import json
import uuid

import asyncpg
import bcrypt
import pytest

from app import db
from app.config import settings
from app.services import clustering, roster
from test_d4 import PASSWORD, seed, session
from test_d5 import hdr
from test_reliability import STACK_UP

pytestmark = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")

FPO, CP = "3a000000-0000-0000-0000-000000000001", "3a000000-0000-0000-0000-000000000011"
OTHER_FPO, OTHER_CP = "3a000000-0000-0000-0000-000000000002", "3a000000-0000-0000-0000-000000000012"
AGENT_PHONE, AGENT_PIN = "+919700099001", "4321"
OTHER_AGENT = "+919700099002"
P = "+9197000"                                                       # every farmer phone this module creates starts like this
BUYER_EMAIL = "reg-test@demo.test"


async def _clean(conn) -> None:
    f = "(SELECT id FROM farmers WHERE fpo_id = ANY($1::uuid[]))"
    ids = [FPO, OTHER_FPO] + [str(r["id"]) for r in await conn.fetch("SELECT id FROM fpos WHERE name = 'Adm Created FPO'")]
    await conn.execute(f"DELETE FROM deal_lots WHERE listing_id IN (SELECT id FROM listings WHERE farmer_id IN {f})", ids)
    await conn.execute(f"DELETE FROM listings WHERE farmer_id IN {f}", ids)
    await conn.execute("DELETE FROM clusters WHERE collection_point_id = ANY($1::uuid[])", [CP, OTHER_CP])
    await conn.execute(f"DELETE FROM consent_log WHERE farmer_id IN {f}", ids)
    await conn.execute(f"DELETE FROM triage_tickets WHERE farmer_id IN {f}", ids)
    await conn.execute(f"DELETE FROM call_jobs WHERE farmer_id IN {f}", ids)
    await conn.execute(f"DELETE FROM call_sessions WHERE farmer_id IN {f}", ids)
    await conn.execute("DELETE FROM farmers WHERE fpo_id = ANY($1::uuid[])", ids)
    await conn.execute("""DELETE FROM triage_tickets WHERE agent_id IN (SELECT id FROM agents WHERE fpo_id = ANY($1::uuid[]) OR phone = ANY($2))
                          OR phone LIKE '+9197000770%'""", ids, [AGENT_PHONE, OTHER_AGENT, "+919700099003"])
    await conn.execute("DELETE FROM agents WHERE fpo_id = ANY($1::uuid[]) OR phone = ANY($2)", ids, [AGENT_PHONE, OTHER_AGENT, "+919700099003"])
    await conn.execute("DELETE FROM collection_points WHERE fpo_id = ANY($1::uuid[])", ids)
    await conn.execute("DELETE FROM fpos WHERE id = ANY($1::uuid[])", ids)
    await conn.execute("DELETE FROM buyers WHERE email = $1", BUYER_EMAIL)
    await conn.execute("DELETE FROM audit_log WHERE actor_label = 'admin@demo.test' AND at > now() - interval '1 hour'")


async def _setup() -> None:
    await seed.main(None, False)
    c = await asyncpg.connect(settings.database_url)
    await _clean(c)
    pin = bcrypt.hashpw(AGENT_PIN.encode(), bcrypt.gensalt(rounds=4)).decode()
    for fid, cp, name, lon, lat, ph in ((FPO, CP, "Adm Test FPO", 76.90, 12.60, AGENT_PHONE),
                                        (OTHER_FPO, OTHER_CP, "Adm Other FPO", 77.50, 13.10, OTHER_AGENT)):
        await c.execute("INSERT INTO fpos (id, name, district_code) VALUES ($1::uuid, $2, 'KA-MANDYA')", fid, name)
        await c.execute("""INSERT INTO collection_points (id, fpo_id, name, district_code, geog)
                           VALUES ($1::uuid, $2::uuid, $3, 'KA-MANDYA', ST_SetSRID(ST_MakePoint($4, $5), 4326)::geography)""",
                        cp, fid, name + " yard", lon, lat)
        await c.execute("INSERT INTO agents (fpo_id, name, phone, pin_hash) VALUES ($1::uuid, 'Agent', $2, $3)", fid, ph, pin)
    await c.close()


async def _teardown() -> None:
    c = await asyncpg.connect(settings.database_url)
    await _clean(c)
    await c.close()


@pytest.fixture
def world():
    asyncio.run(_setup())
    yield
    asyncio.run(_teardown())


class Env:
    def __init__(self, client):
        self.c = client
        self.admin = client.post("/api/auth/admin/login", json={"email": "admin@demo.test", "password": PASSWORD}).json()["token"]
        self.agent = client.post("/api/auth/agent/login", json={"phone": AGENT_PHONE, "pin": AGENT_PIN}).json()["token"]

    def a(self, method, path, **kw):
        return self.c.request(method, path, headers=hdr(self.admin), **kw)

    def g(self, method, path, **kw):
        return self.c.request(method, path, headers=hdr(self.agent), **kw)

    def db(self, fn, *a):
        return self.c.portal.call(fn, *a)

    def q(self, sql, *a):
        return self.c.portal.call(db.pool.fetch, sql, *a)

    def v(self, sql, *a):
        return self.c.portal.call(db.pool.fetchval, sql, *a)


def client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


CSV_HEAD = "phone,name,village,lat,lon,fpo_name,farmer_id_no\n"


def roster_csv(n: int, bad: int = 0, start: int = 0) -> str:
    rows = []
    for i in range(n):
        phone = f"97000{start + i:05d}"
        lat, lon = 12.60 + (i % 10) * 0.001, 76.90 + (i % 7) * 0.001
        if i < bad:                                                  # 5 kinds of bad row
            kind = i % 5
            phone = ["12345", phone, phone, phone, phone][kind]
            lat, lon = [lat, 12.60 + 0.5, lat, lat, lat][kind], lon
        name = "" if i < bad and i % 5 == 2 else f"Farmer {start + i}"
        fpo = "Nowhere FPO" if i < bad and i % 5 == 3 else "Adm Test FPO"
        idn = "12ab" if i < bad and i % 5 == 4 else ""
        rows.append(f"{phone},{name},Testgram,{lat},{lon},{fpo},{idn}")
    return CSV_HEAD + "\n".join(rows) + "\n"


# ---------------------------------------------------------------- admin accounts

def test_admin_login_roles_and_lockout(world):
    with client() as c:
        e = Env(c)
        assert c.post("/api/auth/admin/login", json={"email": "admin@demo.test", "password": "wrong-password"}).status_code == 401
        assert e.a("GET", "/api/admin/buyers").status_code == 200
        buyer = c.post("/api/auth/buyer/login", json={"email": "buyer1@demo.test", "password": PASSWORD}).json()["token"]
        assert c.get("/api/admin/buyers", headers=hdr(buyer)).status_code == 403          # a buyer is not an admin
        assert c.get("/api/admin/buyers", headers=hdr(e.agent)).status_code == 403        # nor an agent
        assert c.get("/api/admin/buyers").status_code == 401
        # the old special case is gone: an admin email cannot log in as a buyer
        assert c.post("/api/auth/buyer/login", json={"email": "admin@demo.test", "password": PASSWORD}).status_code == 401
        assert e.v("SELECT count(*) FROM buyers WHERE email LIKE 'admin@%'") == 0
        for _ in range(5):
            c.post("/api/auth/admin/login", json={"email": "lock-me@demo.test", "password": "x"})
        assert c.post("/api/auth/admin/login", json={"email": "lock-me@demo.test", "password": "x"}).status_code == 429
        e.db(__import__("app.cache", fromlist=["redis"]).redis.delete, "rl:login:admin:lock-me@demo.test")


# ---------------------------------------------------------------- buyers

def test_registration_approval_suspension_and_audit(world):
    with client() as c:
        e = Env(c)
        bad = c.post("/api/auth/buyer/register", json={"org_name": "A", "email": "nope", "password": "short", "phone": "12", "license_no": "1"})
        assert bad.status_code == 422 and set(bad.json()["fields"]) == {"org_name", "email", "password", "phone", "license_no"}
        good = {"org_name": "Reg Test Traders", "email": BUYER_EMAIL, "password": "a-long-password", "phone": "98765 43210", "license_no": "GST29ABCDE1234F1Z5"}
        assert c.post("/api/auth/buyer/register", json=good).status_code == 201
        assert c.post("/api/auth/buyer/register", json=good).status_code == 409              # email already used
        login = c.post("/api/auth/buyer/login", json={"email": BUYER_EMAIL, "password": "a-long-password"})
        assert login.status_code == 403 and login.json()["error"] == "NOT_APPROVED" and "awaiting approval" in login.json()["message"]
        listing = e.a("GET", "/api/admin/buyers").json()["buyers"]
        assert listing[0]["email"] == BUYER_EMAIL and listing[0]["status"] == "PENDING"      # new registrations on top
        assert listing[0]["license_no"] == "GST29ABCDE1234F1Z5" and listing[0]["phone"] == "+919876543210"
        bid = listing[0]["id"]
        assert e.a("POST", f"/api/admin/buyers/{bid}/reinstate").status_code == 409          # not suspended
        assert e.a("POST", f"/api/admin/buyers/{bid}/approve").json() == {"status": "APPROVED"}
        assert c.post("/api/auth/buyer/login", json={"email": BUYER_EMAIL, "password": "a-long-password"}).status_code == 200
        e.db(db.pool.execute, "UPDATE buyers SET strikes = 3 WHERE id = $1::uuid", bid)
        assert e.a("POST", f"/api/admin/buyers/{bid}/suspend", json={"note": "3 no-shows"}).json() == {"status": "SUSPENDED"}
        assert c.post("/api/auth/buyer/login", json={"email": BUYER_EMAIL, "password": "a-long-password"}).status_code == 403
        assert e.a("POST", f"/api/admin/buyers/{bid}/reinstate").json() == {"status": "APPROVED"}
        assert e.v("SELECT strikes FROM buyers WHERE id = $1::uuid", bid) == 0                # reinstating resets strikes
        trail = e.a("GET", "/api/admin/audit?target_type=buyer").json()["entries"]
        assert [t["action"] for t in trail[:3]] == ["buyer.reinstate", "buyer.suspend", "buyer.approve"]
        assert trail[1]["before"]["status"] == "APPROVED" and trail[1]["after"]["note"] == "3 no-shows" and trail[0]["actor_label"] == "admin@demo.test"
        assert e.a("POST", f"/api/admin/buyers/{uuid.uuid4()}/approve").status_code == 404
        assert e.a("POST", "/api/admin/buyers/not-a-uuid/approve").status_code == 404


# ---------------------------------------------------------------- farmer import

def test_import_200_rows_with_5_bad_imports_195(world):
    with client() as c:
        e = Env(c)
        text = roster_csv(200, bad=5)
        pre = e.a("POST", "/api/admin/farmers/import", json={"csv": text, "apply": False}).json()
        assert pre["applied"] is False and pre["ok"] == 195 and pre["rejected"] == 5
        assert e.v("SELECT count(*) FROM farmers WHERE phone LIKE $1", P + "%") == 0         # the preview wrote nothing
        errs = {r["line"]: r["errors"][0] for r in pre["rows"] if not r["ok"]}
        assert len(errs) == 5
        assert any("valid Indian mobile" in x for x in errs.values()) and any("5 km" in x and "km from the nearest collection point" in x for x in errs.values())
        assert any("name must be" in x for x in errs.values()) and any("unknown FPO" in x for x in errs.values()) and any("8 to 16 digits" in x for x in errs.values())
        res = e.a("POST", "/api/admin/farmers/import", json={"csv": text, "apply": True}).json()
        assert res["applied"] and res["ok"] == 195 and res["created"] == 195 and res["rejected"] == 5
        assert e.v("SELECT count(*) FROM farmers WHERE phone LIKE $1", P + "%") == 195
        again = e.a("POST", "/api/admin/farmers/import", json={"csv": text, "apply": True}).json()
        assert again["created"] == 0 and again["updated"] == 195 and again["rejected"] == 5   # upsert by phone, no duplicates
        assert e.v("SELECT count(*) FROM farmers WHERE phone LIKE $1", P + "%") == 195
        assert e.v("SELECT action FROM audit_log WHERE action = 'farmers.import' ORDER BY id DESC LIMIT 1") == "farmers.import"
        # nearest collection point of the FPO is assigned, district comes from it
        assert e.v("SELECT count(*) FROM farmers WHERE phone LIKE $1 AND collection_point_id = $2::uuid AND district_code = 'KA-MANDYA'", P + "%", CP) == 195


def test_import_rules_phone_forms_duplicates_name_change_and_agent_gps(world):
    with client() as c:
        e = Env(c)
        text = CSV_HEAD + "\n".join([
            "097000 00001,Lakshmi,Testgram,12.6005,76.9005,Adm Test FPO,",                   # leading 0 and spaces
            "+91 97000-00002,Ravi,Testgram,12.6005,76.9005,adm test fpo,",                   # FPO name is case-insensitive
            "9700000001,Lakshmi again,Testgram,12.6005,76.9005,Adm Test FPO,",               # same phone as the first row
            "9700000003,Far Away,Elsewhere,12.9,77.3,Adm Test FPO,"]) + "\n"
        res = e.a("POST", "/api/admin/farmers/import", json={"csv": text, "apply": True}).json()
        assert res["ok"] == 2 and res["rejected"] == 2
        bad = {r["line"]: r["errors"] for r in res["rows"] if not r["ok"]}
        assert any("twice" in x for x in bad[4]) and any("km" in x for x in bad[5])
        assert e.v("SELECT name FROM farmers WHERE phone = '+919700000001'") == "Lakshmi"
        fid = e.v("SELECT id::text FROM farmers WHERE phone = '+919700000001'")
        e.db(db.pool.execute, "UPDATE farmers SET lang = 'kn', consent_version = 'v1', consent_at = now() WHERE id = $1::uuid", fid)
        # same name: language and consent stay; the agent's GPS reading beats the village centre
        e.db(db.pool.execute, "UPDATE farmers SET location_source = 'AGENT_GPS', geog = ST_SetSRID(ST_MakePoint(76.91, 12.61), 4326)::geography WHERE id = $1::uuid", fid)
        one = CSV_HEAD + "9700000001,lakshmi,Testgram,12.6,76.9,Adm Test FPO,\n"
        assert e.a("POST", "/api/admin/farmers/import", json={"csv": one, "apply": True}).json()["updated"] == 1
        row = e.q("SELECT lang, consent_at, ST_X(geog::geometry) AS lon FROM farmers WHERE id = $1::uuid", fid)[0]
        assert row["lang"] == "kn" and row["consent_at"] is not None and abs(row["lon"] - 76.91) < 1e-6
        # the name changed: the number may have a new owner, so language and consent are reset
        two = CSV_HEAD + "9700000001,Someone Else,Testgram,12.6,76.9,Adm Test FPO,\n"
        out = e.a("POST", "/api/admin/farmers/import", json={"csv": two, "apply": True}).json()
        assert out["rows"][0]["reset_consent"] is True
        row = e.q("SELECT lang, consent_at, consent_version FROM farmers WHERE id = $1::uuid", fid)[0]
        assert row["lang"] is None and row["consent_at"] is None and row["consent_version"] is None


def test_import_file_problems_and_farmer_id_numbers(world):
    with client() as c:
        e = Env(c)
        r = e.a("POST", "/api/admin/farmers/import", json={"csv": "phone,name\n1,2\n", "apply": True})
        assert r.status_code == 422 and "missing column" in r.json()["message"]
        ok = CSV_HEAD + "9700000010,A Farmer,Testgram,12.6,76.9,Adm Test FPO,123456789012\n9700000011,B Farmer,Testgram,12.6,76.9,Adm Test FPO,123456789012\n"
        res = e.a("POST", "/api/admin/farmers/import", json={"csv": ok, "apply": True}).json()
        assert res["ok"] == 1 and "another farmer" in res["rows"][0]["errors"][0]            # an ID number belongs to one farmer
        assert e.v("SELECT farmer_id_no FROM farmers WHERE phone = '+919700000010'") == "123456789012"


# ---------------------------------------------------------------- farmers list, block, delete on request

def _farmers(e, n=3):
    e.a("POST", "/api/admin/farmers/import", json={"csv": roster_csv(n), "apply": True})
    return [(r["phone"], r["id"]) for r in e.q("SELECT phone, id::text FROM farmers WHERE phone LIKE $1 ORDER BY phone", P + "%")]


def test_search_block_unblock(world):
    with client() as c:
        e = Env(c)
        fs = _farmers(e, 3)
        r = e.a("GET", "/api/admin/farmers?q=Farmer 1").json()["farmers"]
        assert [x["name"] for x in r] == ["Farmer 1"] and r[0]["phone"] == fs[1][0]           # full phone, admin only
        assert e.a("GET", "/api/admin/farmers?q=Testgram").json()["farmers"] and r[0]["consented"] is False
        assert e.a("POST", f"/api/admin/farmers/{fs[0][1]}/block").json() == {"status": "BLOCKED"}
        # a blocked farmer is not known to the call engine
        from app.engine.deps import PgDeps
        assert e.db(PgDeps(db.pool).get_farmer, fs[0][0]) is None
        assert e.a("POST", f"/api/admin/farmers/{fs[0][1]}/unblock").json() == {"status": "ACTIVE"}
        assert e.db(PgDeps(db.pool).get_farmer, fs[0][0]) is not None
        assert [t["action"] for t in e.a("GET", "/api/admin/audit?target_type=farmer").json()["entries"][:2]] == ["farmer.unblock", "farmer.block"]


def test_deleting_a_farmer_leaves_no_name_or_phone_anywhere(world):
    with client() as c:
        e = Env(c)
        fs = _farmers(e, 2)
        (phone, fid), (_, other) = fs
        e.db(clustering.commit_listing, db.pool, session(phone, fid, 5, 3000, crop="maize"))
        e.db(db.pool.execute, "INSERT INTO triage_tickets (phone, farmer_id, reason, verbal_code) VALUES ($1, $2::uuid, 'HELP_KEY', '07')", phone, fid)
        e.db(db.pool.execute, """INSERT INTO call_jobs (phone, farmer_id, kind, dedupe_key) VALUES ($1, $2::uuid, 'CALLBACK', 'del-test-1')""", phone, fid)
        assert e.v("SELECT count(*) FROM listings WHERE farmer_id = $1::uuid AND status = 'ACTIVE'", fid) == 1
        out = e.a("POST", f"/api/admin/farmers/{fid}/delete").json()
        assert out == {"status": "DELETED", "lots_withdrawn": 1}
        row = e.q("SELECT name, phone, village, status, farmer_id_no, lang FROM farmers WHERE id = $1::uuid", fid)[0]
        assert row["name"] == "Deleted farmer" and row["status"] == "BLOCKED" and row["phone"].startswith("deleted:") and phone not in row["phone"]
        assert row["village"] == "Deleted" and row["lang"] is None
        assert e.v("SELECT status FROM listings WHERE farmer_id = $1::uuid", fid) == "WITHDRAWN"
        assert e.v("SELECT count(*) FROM consent_log WHERE farmer_id = $1::uuid AND version = 'DELETION'", fid) == 1
        # trade rows survive but carry no personal data; nothing else in the database holds the number
        blob = json.dumps([dict(r) for t in ("call_sessions", "call_jobs", "triage_tickets") for r in e.q(f"SELECT * FROM {t} WHERE farmer_id = $1::uuid", fid)], default=str)
        assert phone not in blob and "Farmer 0" not in blob
        for path in ("/api/admin/farmers?q=Farmer", "/api/admin/farmers?q=" + phone[-8:]):
            body = json.dumps(e.a("GET", path).json())
            assert phone not in body and "Farmer 0" not in body                               # not even by searching for it
        agent_view = json.dumps(e.g("GET", "/api/agent/farmers").json())
        assert phone not in agent_view and "Farmer 0" not in agent_view
        assert e.a("POST", f"/api/admin/farmers/{fid}/delete").json()["repeat"] is True       # a second request changes nothing
        assert e.v("SELECT count(*) FROM consent_log WHERE farmer_id = $1::uuid AND version = 'DELETION'", fid) == 1
        assert e.a("POST", f"/api/admin/farmers/{other}/delete").json()["status"] == "DELETED"
        # re-importing the old number does not bring the old record back
        re = e.a("POST", "/api/admin/farmers/import", json={"csv": roster_csv(1), "apply": True}).json()
        assert re["created"] == 1 and e.v("SELECT count(*) FROM farmers WHERE phone = $1", phone) == 1


def test_deleting_is_refused_while_a_lot_is_in_an_auction(world):
    with client() as c:
        e = Env(c)
        (phone, fid), _ = _farmers(e, 2)
        e.db(clustering.commit_listing, db.pool, session(phone, fid, 5, 3000, crop="maize"))
        e.db(db.pool.execute, "UPDATE clusters SET status = 'BIDDING' WHERE collection_point_id = $1::uuid", CP)
        r = e.a("POST", f"/api/admin/farmers/{fid}/delete")
        assert r.status_code == 409 and r.json()["error"] == "LIVE_TRADE"
        assert e.v("SELECT name FROM farmers WHERE id = $1::uuid", fid) == "Farmer 0"         # nothing was changed


# ---------------------------------------------------------------- agent: ID card and farm location

def test_agent_id_seen_and_farm_location(world):
    with client() as c:
        e = Env(c)
        e.a("POST", "/api/admin/farmers/import", json={"csv": CSV_HEAD + "9700000020,Id Farmer,Testgram,12.6,76.9,Adm Test FPO,123456789012\n"
                                                      "9700000021,No Id,Testgram,12.6,76.9,Adm Test FPO,\n", "apply": True})
        ids = {r["name"]: r["id"] for r in e.q("SELECT name, id::text FROM farmers WHERE phone LIKE $1", P + "%")}
        listing = e.g("GET", "/api/agent/farmers").json()
        mine = next(f for f in listing if f["name"] == "Id Farmer")
        assert mine["phone_masked"].endswith("0020") and "9700000020" not in json.dumps(listing) and "123456789012" not in json.dumps(listing)
        assert mine["has_id"] is True and mine["id_verification"] == "UNVERIFIED" and mine["location_source"] == "ROSTER_VILLAGE"
        fid = ids["Id Farmer"]
        wrong = e.g("POST", f"/api/agent/farmers/{fid}/id-seen", json={"last4": "0000"})
        assert wrong.status_code == 422 and wrong.json()["error"] == "ID_MISMATCH"
        assert e.v("SELECT id_verification FROM farmers WHERE id = $1::uuid", fid) == "UNVERIFIED"
        assert e.g("POST", f"/api/agent/farmers/{fid}/id-seen", json={"last4": "9012"}).json() == {"id_verification": "SEEN_BY_AGENT"}
        assert e.v("SELECT id_verified_by IS NOT NULL AND id_verified_at IS NOT NULL FROM farmers WHERE id = $1::uuid", fid) is True
        assert e.g("POST", f"/api/agent/farmers/{ids['No Id']}/id-seen", json={"last4": "1234"}).json()["error"] == "NO_ID_ON_FILE"
        for _ in range(5):
            e.g("POST", f"/api/agent/farmers/{fid}/id-seen", json={"last4": "1111"})
        assert e.g("POST", f"/api/agent/farmers/{fid}/id-seen", json={"last4": "9012"}).status_code == 429     # guessing is limited
        e.db(__import__("app.cache", fromlist=["redis"]).redis.delete, f"rl:idcheck:{fid}")
        # location: 50 m accuracy or better, within 5 km of the collection point
        loc = lambda **k: e.g("POST", f"/api/agent/farmers/{fid}/location", json={"lat": 12.605, "lon": 76.905, "accuracy_m": 20, **k})
        assert loc(accuracy_m=80).json()["error"] == "LOW_ACCURACY"
        assert loc(lat=12.9, lon=77.3).json()["error"] == "TOO_FAR"
        assert e.v("SELECT location_source FROM farmers WHERE id = $1::uuid", fid) == "ROSTER_VILLAGE"
        assert loc().json()["location_source"] == "AGENT_GPS"
        row = e.q("SELECT location_accuracy_m, ST_Y(geog::geometry) AS lat FROM farmers WHERE id = $1::uuid", fid)[0]
        assert float(row["location_accuracy_m"]) == 20 and abs(row["lat"] - 12.605) < 1e-6
        # another FPO's agent cannot touch these farmers
        other = c.post("/api/auth/agent/login", json={"phone": OTHER_AGENT, "pin": AGENT_PIN}).json()["token"]
        assert c.post(f"/api/agent/farmers/{fid}/location", headers=hdr(other), json={"lat": 12.6, "lon": 76.9, "accuracy_m": 10}).status_code == 404
        assert c.post(f"/api/agent/farmers/{fid}/id-seen", headers=hdr(other), json={"last4": "9012"}).status_code == 404
        assert c.get("/api/agent/farmers", headers=hdr(other)).json() == []
        # buyers never see any of it
        buyer = c.post("/api/auth/buyer/login", json={"email": "buyer1@demo.test", "password": PASSWORD}).json()["token"]
        assert c.get("/api/agent/farmers", headers=hdr(buyer)).status_code == 403


def test_registry_switch_off_makes_no_outside_call(monkeypatch):
    import httpx
    from app.services import farmer_registry as reg
    assert settings.farmer_registry_enabled is False and reg.enabled() is False

    def boom(*a, **k):
        raise AssertionError("an outside call was attempted")
    monkeypatch.setattr(httpx.AsyncClient, "send", boom)
    monkeypatch.setattr(httpx, "get", boom)
    for fn in (reg.verify, reg.fetch):
        with pytest.raises(reg.RegistryDisabled):
            asyncio.run(fn("123456789012"))
    # even switched on, nothing is sent until the approved endpoint is connected (N3.4)
    object.__setattr__(settings, "farmer_registry_enabled", True)
    try:
        with pytest.raises(NotImplementedError):
            asyncio.run(reg.verify("123456789012"))
    finally:
        object.__setattr__(settings, "farmer_registry_enabled", False)


# ---------------------------------------------------------------- FPOs, agents, crops, prices, deals, system

def test_fpo_points_and_agents(world):
    with client() as c:
        e = Env(c)
        f = e.a("POST", "/api/admin/fpos", json={"name": "Adm Created FPO", "district_code": "KA-MANDYA", "payee_details": "UPI x@y"}).json()
        assert e.a("POST", "/api/admin/fpos", json={"name": "X", "district_code": "KA-MANDYA"}).status_code == 422
        assert e.a("POST", "/api/admin/fpos", json={"name": "Valid Name", "district_code": "NOPE"}).status_code == 422
        assert e.a("PUT", f"/api/admin/fpos/{f['id']}", json={"payee_details": "UPI new@bank"}).json()["payee_details"] == "UPI new@bank"
        p = e.a("POST", "/api/admin/collection-points", json={"fpo_id": f["id"], "name": "New yard", "lat": 12.5, "lon": 76.8}).json()
        assert p["lat"] == 12.5 and p["district_code"] == "KA-MANDYA"
        assert e.a("POST", "/api/admin/collection-points", json={"fpo_id": f["id"], "name": "Sea", "lat": 0, "lon": 0}).status_code == 422
        moved = e.a("PUT", f"/api/admin/collection-points/{p['id']}", json={"lat": 12.55, "lon": 76.85}).json()
        assert moved["lat"] == 12.55 and moved["name"] == "New yard"
        listing = e.a("GET", "/api/admin/fpos").json()
        mine = next(x for x in listing["fpos"] if x["id"] == f["id"])
        assert [x["name"] for x in mine["points"]] == ["New yard"] and mine["points"][0]["lon"] == 76.85
        # agents: temporary PIN shown once, only a hash stored, reset and deactivate work
        a = e.a("POST", "/api/admin/agents", json={"fpo_id": f["id"], "name": "New Agent", "phone": "97000 99003"}).json()
        pin = a["temporary_pin"]
        assert len(pin) == 4 and a["phone"] == "+919700099003"
        assert e.a("POST", "/api/admin/agents", json={"fpo_id": f["id"], "name": "Dup", "phone": "9700099003"}).status_code == 409
        assert pin not in e.v("SELECT pin_hash FROM agents WHERE id = $1::uuid", a["id"])
        assert "temporary_pin" not in json.dumps(e.a("GET", "/api/admin/agents").json())
        assert c.post("/api/auth/agent/login", json={"phone": "+919700099003", "pin": pin}).status_code == 200
        new = e.a("POST", f"/api/admin/agents/{a['id']}/reset-pin").json()["temporary_pin"]
        assert c.post("/api/auth/agent/login", json={"phone": "+919700099003", "pin": new}).status_code == 200
        if new != pin:
            assert c.post("/api/auth/agent/login", json={"phone": "+919700099003", "pin": pin}).status_code == 401
        assert e.a("POST", f"/api/admin/agents/{a['id']}/deactivate").json() == {"active": False}
        assert c.post("/api/auth/agent/login", json={"phone": "+919700099003", "pin": new}).status_code == 401
        assert e.a("POST", f"/api/admin/agents/{a['id']}/activate").json() == {"active": True}
        actions = [t["action"] for t in e.a("GET", "/api/admin/audit?limit=20").json()["entries"]]
        assert {"fpo.create", "fpo.update", "collection_point.create", "collection_point.update", "agent.create", "agent.reset_pin", "agent.deactivate"} <= set(actions)
        assert not any("pin" in json.dumps(t).lower() and pin in json.dumps(t) for t in e.a("GET", "/api/admin/audit?limit=50").json()["entries"])


def test_crops_rules_calendar_prices_and_manual_price(world):
    with client() as c:
        e = Env(c)
        try:
            assert e.a("PUT", "/api/admin/crops/tur", json={"min_price": 9000, "max_price": 8000}).status_code == 422
            assert e.a("PUT", "/api/admin/crops/tur", json={"max_listing_qtl": 80}).status_code == 422
            assert e.a("PUT", "/api/admin/crops/tur", json={"msp": 7550}).json()["msp"] == 7550
            assert e.a("PUT", "/api/admin/crops/nope", json={"msp": 1}).status_code == 404
            # deduction rules need a source note
            assert e.a("PUT", "/api/admin/deduction-rules/KA-MANDYA", json={"transport_per_qtl": 50, "handling_per_qtl": 10, "pct_deduction": 0.02}).status_code == 422
            before = e.a("GET", "/api/admin/deduction-rules").json()["rules"]
            # crop calendar
            assert e.a("PUT", "/api/admin/crop-calendar", json={"district_code": "KA-MANDYA", "month": 5, "crops": ["maize", "ragi", "maize"]}).status_code == 422
            e.a("PUT", "/api/admin/crop-calendar", json={"district_code": "KA-MANDYA", "month": 5, "crops": ["maize", "tur", "ragi"]})
            assert [x["crop_code"] for x in e.a("GET", "/api/admin/crop-calendar?district=KA-MANDYA&month=5").json()["crops"]] == ["maize", "tur", "ragi"]
            # manual price: floor is recomputed for today and the cache is dropped
            prices = e.a("GET", "/api/admin/prices/status").json()["prices"]
            assert any(p["crop_code"] == "tur" and p["district_code"] == "KA-MANDYA" for p in prices)
            body = {"district_code": "KA-MANDYA", "crop_code": "tur", "market": "Mandya APMC", "modal_price": 7000, "source_note": "told by the market clerk"}
            assert e.a("POST", "/api/admin/prices/manual", json={**body, "source_note": ""}).status_code == 422
            assert e.a("POST", "/api/admin/prices/manual", json={**body, "modal_price": 99}).status_code == 422
            assert e.a("POST", "/api/admin/prices/manual", json={**body, "price_date": "2020-01-01"}).status_code == 422
            out = e.a("POST", "/api/admin/prices/manual", json=body).json()
            rule = next(r for r in before if r["district_code"] == "KA-MANDYA")
            assert out["afpp"] == int((7000 * (1 - rule["pct_deduction"]) - rule["transport_per_qtl"] - rule["handling_per_qtl"]) // 10 * 10)
            from app.engine.deps import PgDeps
            floor = e.db(PgDeps(db.pool).get_floor, "KA-MANDYA", "tur")
            assert floor["afpp"] == out["afpp"] and floor["modal_price"] == 7000
            assert e.v("SELECT source FROM mandi_prices WHERE crop_code = 'tur' AND market = 'Mandya APMC' ORDER BY id DESC LIMIT 1") == "manual"
            entry = e.a("GET", "/api/admin/audit?target_type=price").json()["entries"][0]
            assert entry["action"] == "price.manual" and entry["after"]["source_note"] == "told by the market clerk"
        finally:
            e.db(db.pool.execute, "UPDATE crops SET msp = NULL WHERE code = 'tur'")
            e.db(db.pool.execute, "DELETE FROM crop_calendar WHERE district_code = 'KA-MANDYA' AND month = 5 AND source_note = 'set by admin'")
            e.db(db.pool.execute, "DELETE FROM price_floors WHERE crop_code = 'tur' AND district_code = 'KA-MANDYA' AND as_of = current_date")
            e.db(db.pool.execute, "DELETE FROM mandi_prices WHERE source = 'manual' AND market = 'Mandya APMC'")
            e.db(__import__("app.cache", fromlist=["redis"]).redis.delete, "floor:KA-MANDYA:tur")


def test_deals_ledger_export_and_system(world):
    with client() as c:
        e = Env(c)
        r = e.a("GET", "/api/admin/deals").json()
        assert "deals" in r and "ledger" in r
        assert e.a("GET", "/api/admin/deals?since=garbage").status_code == 422
        csv_resp = e.a("GET", "/api/admin/deals.csv")
        assert csv_resp.headers["content-type"].startswith("text/csv") and csv_resp.text.splitlines()[0].startswith("deal_id,cluster,crop,buyer")
        s = e.a("GET", "/api/admin/system").json()
        assert s["db"] == "up" and s["redis"] == "up" and s["provider"] and "calls_today" in s and "queue" in s and isinstance(s["recent_errors"], list)
        assert s["farmer_registry_enabled"] is False
        assert c.get("/api/admin/system", headers=hdr(e.agent)).status_code == 403
        # every console route needs the admin role
        for path in ("/api/admin/buyers", "/api/admin/farmers", "/api/admin/fpos", "/api/admin/agents", "/api/admin/crops", "/api/admin/deduction-rules",
                     "/api/admin/prices/status", "/api/admin/deals", "/api/admin/deals.csv", "/api/admin/system", "/api/admin/audit"):
            assert c.get(path).status_code == 401, path


def test_create_admin_script_makes_a_working_login_and_resets_it(world):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import create_admin

    async def go(pw):
        c = await asyncpg.connect(settings.database_url)
        try:
            return await create_admin.create(c, "Script-Admin@Demo.test", "Script Admin", pw)
        finally:
            await c.close()
    try:
        with pytest.raises(SystemExit):
            asyncio.run(go("short"))                                                  # 12 characters minimum
        assert asyncio.run(go("a-very-long-pass-1")) == "created"
        with client() as c:
            assert c.post("/api/auth/admin/login", json={"email": "script-admin@demo.test", "password": "a-very-long-pass-1"}).status_code == 200
            assert asyncio.run(go("another-long-pass-2")) == "updated"
            assert c.post("/api/auth/admin/login", json={"email": "script-admin@demo.test", "password": "a-very-long-pass-1"}).status_code == 401
            assert c.post("/api/auth/admin/login", json={"email": "script-admin@demo.test", "password": "another-long-pass-2"}).status_code == 200
    finally:
        async def drop():
            c = await asyncpg.connect(settings.database_url)
            await c.execute("DELETE FROM admins WHERE email = 'script-admin@demo.test'")
            await c.close()
        asyncio.run(drop())
