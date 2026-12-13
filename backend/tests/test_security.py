"""Phase 6 / D6.2: every endpoint against every role, phone masking, rate limits, headers, log hygiene."""
import re
import uuid

import pytest
from fastapi.routing import APIRoute

from app import db
from app.api.auth import make_token
from app.main import app
from app.services import limits, obs
from test_d5 import hdr
from test_reliability import STACK_UP

ROLES = ("buyer", "agent", "admin", "warehouse", "lender", "fpo_manager")
# no token needed. Everything else MUST require a role: adding an endpoint without one fails this file.
PUBLIC = {"/health", "/demo", "/demo/sample.jpg", "/audio/mix/{name}", "/media/v/{name}", "/api/auth/buyer/login", "/api/auth/admin/login",
          "/api/auth/partner/login", "/api/auth/buyer/register", "/api/auth/fpo/login", "/api/auth/agent/login", "/api/agent/login"}
# prefix -> roles that may call it (admin also passes wherever a buyer may)
RULES = [("/api/admin", {"admin"}), ("/api/ops", {"admin"}), ("/api/agent", {"agent"}), ("/api/warehouse", {"warehouse"}),
         ("/api/lender", {"lender"}), ("/api/fpo", {"fpo_manager"}), ("/api/watches", {"buyer", "admin"}), ("/api/advice", {"agent", "buyer", "admin"}),
         ("/api/requirements/options", {"buyer", "agent", "admin"}), ("/api/requirements", {"buyer", "admin"}), ("/api/clusters", {"buyer", "admin"}),
         ("/api/bids", {"buyer", "admin"}), ("/api/deals", {"buyer", "admin"})]


def all_routes():
    for r in app.routes:
        yield from (r.original_router.routes if hasattr(r, "original_router") else [r])


def api_routes():
    for r in all_routes():
        if isinstance(r, APIRoute):
            for m in sorted(r.methods - {"HEAD"}):
                yield m, r.path


def allowed(path):
    return next((roles for prefix, roles in RULES if path.startswith(prefix)), None)


def concrete(path):
    return re.sub(r"\{[^}]+\}", str(uuid.UUID(int=1)), path)


def test_every_endpoint_has_a_rule():
    seen = 0
    for _, path in api_routes():
        if path.startswith("/tel/exotel/"):
            continue                                              # guarded by the secret in the path (below)
        assert path in PUBLIC or allowed(path), f"{path} is neither public nor under a role rule"
        seen += 1
    assert seen > 80


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_authorisation_matrix():
    from fastapi.testclient import TestClient
    tokens = {r: make_token(str(uuid.uuid4()), r) for r in ROLES}
    wrong = []
    with TestClient(app) as client:
        for method, path in api_routes():
            if path in PUBLIC or path.startswith("/tel/exotel/"):
                continue
            url, ok = concrete(path), allowed(path)
            got = client.request(method, url).status_code
            if got != 401:
                wrong.append(f"anonymous {method} {path} -> {got}")
            for role in ROLES:
                if role in ok:
                    continue
                got = client.request(method, url, headers=hdr(tokens[role])).status_code
                if got != 403:
                    wrong.append(f"{role} {method} {path} -> {got}")
        assert not wrong, "\n".join(wrong)
        assert client.get("/tel/exotel/not-the-secret/gather").status_code in (401, 403, 404)
        assert client.get("/api/admin/buyers", headers=hdr("not-a-token")).status_code == 401


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_no_farmer_phone_in_any_buyer_agent_or_partner_answer():
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        run = client.portal.call
        phones = [r["phone"][-10:] for r in run(db.pool.fetch, "SELECT phone FROM farmers WHERE length(phone) >= 10")]
        who = {"buyer": run(db.pool.fetchval, "SELECT id::text FROM buyers WHERE status = 'APPROVED' LIMIT 1"),
               "agent": run(db.pool.fetchval, "SELECT id::text FROM agents WHERE active LIMIT 1")}
        assert phones and all(who.values())
        checked = 0
        for role, sub in who.items():
            h = hdr(make_token(sub, role))
            paths = [p for m, p in api_routes() if m == "GET" and p not in PUBLIC and role in (allowed(p) or ())]
            ids, queue = set(), [p for p in paths if "{" not in p]
            bodies = []
            for p in queue:
                r = client.get(p, headers=h)
                bodies.append((p, r.text))
                ids |= set(re.findall(r'"(?:id|cluster_id|deal_id)":\s*"([0-9a-f-]{36})"', r.text))
            for p in (p for p in paths if p.count("{") == 1):
                for i in list(ids)[:25]:
                    r = client.get(re.sub(r"\{[^}]+\}", i, p), headers=h)
                    bodies.append((p, r.text))
            for p, text in bodies:
                checked += 1
                leaked = [ph for ph in phones if ph in text]
                if p == "/api/agent/me":                          # the agent's own number
                    continue
                assert not leaked, f"{role} {p} shows a farmer phone"
        assert checked > 8


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_wrong_passwords_are_limited_per_address_and_answers_carry_headers():
    from fastapi.testclient import TestClient
    from app import cache
    with TestClient(app) as client:
        client.portal.call(cache.redis.delete, "rl:loginip:testclient")
        try:
            codes = [client.post("/api/auth/buyer/login", json={"email": f"x{i}@nobody.test", "password": "wrong"}).status_code
                     for i in range(limits.IP_FAILS + 1)]
            assert codes[0] == 401 and codes[-1] == 429                     # a new account each time does not get round it
        finally:
            client.portal.call(cache.redis.delete, "rl:loginip:testclient")
        r = client.get("/api/clusters", headers={"X-Request-ID": "abc-123"})
        assert r.headers["x-request-id"] == "abc-123" and r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"
        assert client.get("/health", headers={"X-Request-ID": "bad id\twith tabs"}).headers["x-request-id"] != "bad id\twith tabs"


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_health_reports_queue_budget_and_masked_exotel_error():
    import logging
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        logging.getLogger("exotel").error("Exotel connect refused: HTTP 400 number +919876543210 rejected")
        h = client.get("/health").json()
        assert h["queue_depth"] >= 0 and h["budget"]["limit"] > 0
        assert "9876543210" not in str(h) and "refused" in h["last_exotel_error"]["message"]


def test_the_exotel_secret_never_reaches_the_log():
    assert obs.clean_path("/tel/exotel/s3cret/gather") == "/tel/exotel/***/gather"


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_a_call_checkpoint_publishes_a_masked_admin_only_event():
    from fastapi.testclient import TestClient
    from app.engine import session
    with TestClient(app) as client:
        sid = str(uuid.uuid4())
        s = {"id": sid, "phone": "+919700012345", "farmer_id": None, "kind": "UNKNOWN_CALLER", "provider": "sim", "call_id": "c",
             "state": "NOT_REGISTERED", "data": {}, "version": 1}
        try:
            client.portal.call(session.checkpoint, s)
            e = client.portal.call(db.pool.fetchrow, "SELECT audience, payload FROM events WHERE type = 'call.state' AND payload->>'session_id' = $1", sid)
            assert e["audience"] == "ops" and e["payload"]["state"] == "NOT_REGISTERED" and e["payload"]["ended"]
            assert "9700012345" not in str(e["payload"])
        finally:
            client.portal.call(db.pool.execute, "DELETE FROM events WHERE payload->>'session_id' = $1", sid)
            client.portal.call(db.pool.execute, "DELETE FROM call_sessions WHERE id = $1::uuid", sid)


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_only_a_capture_queued_offline_may_be_older_than_ten_minutes():
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    from test_d4 import PASSWORD  # noqa: F401  (seed accounts exist)
    with TestClient(app) as client:
        agent = client.portal.call(db.pool.fetchval, "SELECT id::text FROM agents WHERE active LIMIT 1")
        h = hdr(make_token(agent, "agent"))
        url = f"/api/agent/clusters/{uuid.UUID(int=7)}/verify"
        def post(age, offline):
            data = {"grade": "A", "lat": "12.6", "lon": "76.9", "captured_at": (datetime.now(timezone.utc) - age).isoformat()}
            if offline:
                data["queued_offline"] = "true"
            return client.post(url, headers=h, data=data, files={"photo": ("p.jpg", b"\xff\xd8\xff" + b"0" * 20, "image/jpeg")}).json()["error"]
        assert post(timedelta(hours=2), False) == "STALE_CAPTURE"
        assert post(timedelta(hours=2), True) == "NOT_FOUND"              # past the age check, stopped at the made-up cluster
        assert post(timedelta(hours=13), True) == "STALE_CAPTURE"
