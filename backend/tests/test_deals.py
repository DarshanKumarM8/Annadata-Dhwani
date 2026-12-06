"""Phase 1 rules after the deal: pickup with weighing, ledger, buyer no-show and strikes, disputes, no-bid repool, listing expiry.
Real Postgres + Valkey (skipped if they are not up)."""
import asyncio
import json

import asyncpg
import bcrypt
import pytest

from app import db
from app.config import settings
from app.services import clustering
from test_d4 import CP, PASSWORD, session, setup_farmers
from test_d5 import clean5, hdr, login, photo, teardown5, vform  # noqa: F401  (clean5 is a fixture)
from test_reliability import STACK_UP

pytestmark = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")

TEST_BUYERS = ["deals-a@demo.test", "deals-b@demo.test"]


async def _buyers(create: bool) -> None:
    c = await asyncpg.connect(settings.database_url)
    await c.execute("DELETE FROM bids WHERE buyer_id IN (SELECT id FROM buyers WHERE email = ANY($1))", TEST_BUYERS)
    await c.execute("DELETE FROM buyers WHERE email = ANY($1)", TEST_BUYERS)
    if create:
        h = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()
        for e in TEST_BUYERS:
            await c.execute("""INSERT INTO buyers (org_name, email, password_hash, phone, status)
                               VALUES ($1, $2, $3, '+919000000000', 'APPROVED')""", "Deals test " + e[:7], e, h)
    await c.close()


@pytest.fixture
def world(clean5):
    asyncio.run(teardown5())
    asyncio.run(_buyers(True))
    yield
    asyncio.run(teardown5())
    asyncio.run(_buyers(False))


class Trade:
    """One pooled, verified lot of 5 x 5 q at a private pickup point, with helpers to move it through the trade."""

    def __init__(self, client):
        self.c = client
        self.farmers = asyncio.run(setup_farmers(5))
        for i, (p, f) in enumerate(self.farmers):
            client.portal.call(clustering.commit_listing, db.pool, session(p, f, 5, 3000 + 10 * i))
        self.tb, self.bid_id = login(client, TEST_BUYERS[0])
        self.ta, _ = login(client, "admin@demo.test")
        self.tag = client.post("/api/auth/agent/login", json={"phone": "+919800000099", "pin": "1234"}).json()["token"]
        self.cid = next(c["id"] for c in client.get("/api/clusters?status=READY", headers=hdr(self.tb)).json()["clusters"]
                        if c["collection_point"]["name"] == "D4 test yard")
        self.n = 0

    def verify(self):
        r = self.c.post(f"/api/agent/clusters/{self.cid}/verification", headers=hdr(self.tag), data=vform(), files=photo())
        assert r.status_code == 201, r.text

    def bid_and_deal(self, token=None, price=3100):
        token = token or self.tb
        self.n += 1
        r = self.c.post(f"/api/clusters/{self.cid}/bids", headers=hdr(token, f"k{self.n}-{price}"),
                        json={"price_per_qtl": price, "min_qty_qtl": 20})
        assert r.status_code == 201, r.text
        assert self.c.post(f"/api/admin/clusters/{self.cid}/close-auction", headers=hdr(self.ta)).json() == {"status": "CONFIRMING"}
        out = self.c.post(f"/api/admin/clusters/{self.cid}/simulate-farmers", headers=hdr(self.ta), json={"accept": True}).json()
        assert out["outcome"] == "DEAL", out
        return self.c.portal.call(db.pool.fetchval, "SELECT id::text FROM deals WHERE cluster_id = $1::uuid AND status <> 'CANCELLED'",
                                  self.cid)

    def pay(self, deal_id, token=None):
        r = self.c.post(f"/api/deals/{deal_id}/payment-reported", headers=hdr(token or self.tb), json={"payment_ref": "UTR1"})
        assert r.json() == {"status": "PAYMENT_REPORTED"}
        assert self.c.post(f"/api/agent/deals/{deal_id}/payment-confirmed", headers=hdr(self.tag)).json() == {"status": "PAID"}

    def lots(self, deal_id):
        return self.c.get(f"/api/agent/deals/{deal_id}", headers=hdr(self.tag)).json()["lots"]

    def weights(self, deal_id, each=5, override=None):
        """One weight per lot (lot index -> weight overrides the default)."""
        override = override or {}
        return [{"listing_id": lot["listing_id"], "actual_qtl": override.get(i, each)} for i, lot in enumerate(self.lots(deal_id))]

    def pickup(self, deal_id, weights):
        return self.c.post(f"/api/agent/deals/{deal_id}/pickup", headers=hdr(self.tag), json={"weights": weights})

    def q(self, sql, *a):
        return self.c.portal.call(db.pool.fetch, sql, *a)

    def v(self, sql, *a):
        return self.c.portal.call(db.pool.fetchval, sql, *a)


def new_trade(client) -> Trade:
    return Trade(client)


def test_pickup_is_refused_until_the_deal_is_paid(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal()
        r = t.pickup(d, t.weights(d))
        assert r.status_code == 409 and r.json()["error"] == "NOT_PAID"
        assert t.c.post(f"/api/deals/{d}/payment-reported", headers=hdr(t.tb), json={"payment_ref": "U"}).status_code == 200
        assert t.pickup(d, t.weights(d)).json()["error"] == "NOT_PAID"          # reported is not paid


def test_agent_sees_lots_without_phone_numbers(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal()
        body = client.get(f"/api/agent/deals/{d}", headers=hdr(t.tag)).json()
        assert [l["lot_no"] for l in body["lots"]] == [1, 2, 3, 4, 5]
        assert all(l["agreed_qtl"] == 5 and l["first_name"] == "T" and l["village"] == "Testgram" for l in body["lots"])
        assert "+91" not in json.dumps(body)
        assert any(x["id"] == d and x["status"] == "CONFIRMED" for x in client.get("/api/agent/deals", headers=hdr(t.tag)).json()["deals"])
        assert client.get(f"/api/agent/deals/{d}", headers=hdr(t.tb)).status_code == 403          # a buyer is not an agent


def test_weights_are_checked(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal()
        t.pay(d)
        too_heavy = t.pickup(d, t.weights(d, override={0: 5.6}))
        assert too_heavy.status_code == 422 and too_heavy.json()["error"] == "WEIGHT_OUT_OF_RANGE"
        assert t.pickup(d, t.weights(d, override={1: -1})).json()["error"] == "WEIGHT_OUT_OF_RANGE"
        assert t.pickup(d, t.weights(d)[:4]).json()["error"] == "MISSING_LOT"
        assert t.pickup(d, t.weights(d, each=0)).json()["error"] == "NOTHING_WEIGHED"
        assert t.pickup(d, [{"listing_id": "00000000-0000-0000-0000-000000000000", "actual_qtl": 1}] + t.weights(d)
                        ).json()["error"] == "UNKNOWN_LOT"
        assert t.v("SELECT status FROM deals WHERE id = $1::uuid", d) == "PAID"           # nothing changed
        assert t.v("SELECT count(*) FROM ledger WHERE deal_id = $1::uuid", d) == 0
        assert t.pickup(d, t.weights(d, override={0: 5.5})).status_code == 200                   # exactly 110 % is allowed


def test_pickup_changes_the_amount_writes_the_ledger_once_and_repools_the_missing_lot(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal(price=3100)
        t.pay(d)
        base = t.v("SELECT COALESCE(MAX(seq),0) FROM events")
        r = t.pickup(d, t.weights(d, override={4: 0, 0: 4.5}))             # lot 5 never arrived; lot 1 weighed 4.5
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "PICKED_UP" and body["qty_qtl"] == 19.5 and body["gross_value"] == 60450.0
        assert body["platform_fee"] == 906.75 and body["repeat"] is False
        deal = t.q("SELECT status, qty_qtl, gross_value, platform_fee FROM deals WHERE id = $1::uuid", d)[0]
        assert deal["status"] == "PICKED_UP" and float(deal["qty_qtl"]) == 19.5
        rows = {r["entry"]: (float(r["amount"]), r["status"]) for r in t.q("SELECT entry, amount, status FROM ledger WHERE deal_id = $1::uuid", d)}
        assert rows == {"PLATFORM_FEE": (906.75, "DUE"), "FPO_VERIFICATION_FEE": (50.0, "DUE")}
        status = sorted(r["status"] for r in t.q("""SELECT l.status FROM listings l JOIN deal_lots dl ON dl.listing_id = l.id
                                                   WHERE dl.deal_id = $1::uuid""", d))
        assert status == ["ACTIVE", "SOLD", "SOLD", "SOLD", "SOLD"]
        assert float(t.v("SELECT actual_qtl FROM listings WHERE status = 'SOLD' ORDER BY actual_qtl LIMIT 1")) == 4.5
        # the lot that did not arrive is offered again in a joinable cluster
        moved = t.q("""SELECT c.status, c.id::text FROM listings l JOIN clusters c ON c.id = l.cluster_id
                       WHERE l.status = 'ACTIVE' AND l.farmer_id IN (SELECT id FROM farmers WHERE phone LIKE '+9177%')""")
        assert len(moved) == 1 and moved[0]["status"] == "OPEN" and moved[0]["id"] != t.cid
        # the buyer sees the final amount, live and on the deals list
        ev = [json.loads(x["payload"]) if isinstance(x["payload"], str) else x["payload"]
              for x in t.q("SELECT payload FROM events WHERE seq > $1 AND type = 'deal.updated' AND audience = 'buyer'", base)]
        assert ev and ev[-1]["qty_qtl"] == 19.5 and ev[-1]["gross_value"] == 60450.0 and ev[-1]["status"] == "PICKED_UP"
        mine = next(x for x in client.get("/api/deals/mine", headers=hdr(t.tb)).json()["deals"] if x["id"] == d)
        assert mine["status"] == "PICKED_UP" and mine["qty_qtl"] == 19.5 and mine["platform_fee"] == 906.75
        # retry: same answer, no duplicate ledger rows, no second change
        again = t.pickup(d, t.weights(d, override={4: 0, 0: 4.5})).json()
        assert again["repeat"] is True and again["qty_qtl"] == 19.5
        assert t.v("SELECT count(*) FROM ledger WHERE deal_id = $1::uuid", d) == 2


def test_three_no_shows_suspend_the_buyer_and_the_grain_is_offered_again(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        assert settings.demo_mode                               # outside demo mode a no-show waits for pickup_by
        for strike in (1, 2, 3):
            d = t.bid_and_deal(price=3000 + 10 * strike)
            r = client.post(f"/api/agent/deals/{d}/no-show", headers=hdr(t.tag), json={"reason": "did not come"})
            assert r.status_code == 200 and r.json()["status"] == "CANCELLED", r.text
            assert r.json()["buyer_suspended"] is (strike == 3)
            assert t.v("SELECT strikes FROM buyers WHERE id = $1::uuid", t.bid_id) == strike
            assert t.v("SELECT status FROM deals WHERE id = $1::uuid", d) == "CANCELLED"
            # farmers' grain is offered again: the cluster is back in bidding, the lots are active, no best bid
            c = client.get(f"/api/clusters/{t.cid}", headers=hdr(t.ta)).json()
            assert c["status"] == "BIDDING" and c["best_bid"] is None and c["total_qtl"] == 25
            assert t.v("SELECT count(*) FROM listings WHERE cluster_id = $1::uuid AND status = 'ACTIVE'", t.cid) == 5
            if strike == 1:
                assert client.post(f"/api/agent/deals/{d}/no-show", headers=hdr(t.tag), json={}).json()["repeat"] is True
                assert t.v("SELECT strikes FROM buyers WHERE id = $1::uuid", t.bid_id) == 1       # a retry adds no strike
        assert t.v("SELECT status FROM buyers WHERE id = $1::uuid", t.bid_id) == "SUSPENDED"
        login_try = client.post("/api/auth/buyer/login", json={"email": TEST_BUYERS[0], "password": PASSWORD})
        assert login_try.status_code == 403 and login_try.json()["error"] == "NOT_APPROVED"
        late = client.post(f"/api/clusters/{t.cid}/bids", headers=hdr(t.tb, "late"), json={"price_per_qtl": 4000, "min_qty_qtl": 10})
        assert late.status_code == 403 and late.json()["error"] == "BUYER_NOT_APPROVED"      # an old token no longer bids
        # another buyer can buy the same grain
        tb2, _ = login(client, TEST_BUYERS[1])
        d = t.bid_and_deal(token=tb2, price=3200)
        assert t.v("SELECT buyer_id::text FROM deals WHERE id = $1::uuid", d) != t.bid_id


def test_no_show_voids_the_ledger_and_waits_for_pickup_by_outside_demo_mode(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal()
        t.q("INSERT INTO ledger (deal_id, entry, amount) VALUES ($1::uuid, 'PLATFORM_FEE', 10)", d)
        object.__setattr__(settings, "demo_mode", False)
        try:
            early = client.post(f"/api/agent/deals/{d}/no-show", headers=hdr(t.tag), json={})
            assert early.status_code == 409 and early.json()["error"] == "TOO_EARLY"
            t.q("UPDATE deals SET pickup_by = current_date - 1 WHERE id = $1::uuid", d)
            assert client.post(f"/api/agent/deals/{d}/no-show", headers=hdr(t.tag), json={}).status_code == 200
        finally:
            object.__setattr__(settings, "demo_mode", True)
        assert [r["status"] for r in t.q("SELECT status FROM ledger WHERE deal_id = $1::uuid", d)] == ["VOID"]


def test_overdue_deals_are_flagged_not_cancelled(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal()
        t.q("UPDATE deals SET pickup_by = current_date - 2 WHERE id = $1::uuid", d)
        row = next(x for x in client.get("/api/agent/deals", headers=hdr(t.tag)).json()["deals"] if x["id"] == d)
        assert row["overdue"] is True and row["status"] == "CONFIRMED"


def test_a_dispute_is_resolved_by_the_admin(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal()
        assert client.post(f"/api/agent/deals/{d}/dispute", headers=hdr(t.tag), json={"note": " "}).json()["error"] == "NOTE_REQUIRED"
        assert client.post(f"/api/agent/deals/{d}/dispute", headers=hdr(t.tag), json={"note": "wrong grade"}).json() == {"status": "DISPUTED"}
        assert t.pickup(d, t.weights(d)).json()["error"] == "NOT_PAID"
        assert client.post(f"/api/admin/deals/{d}/resolve", headers=hdr(t.tb), json={"outcome": "CANCELLED"}).status_code == 403
        assert client.post(f"/api/admin/deals/{d}/resolve", headers=hdr(t.ta), json={"outcome": "?"}).json()["error"] == "BAD_OUTCOME"
        assert client.post(f"/api/admin/deals/{d}/resolve", headers=hdr(t.ta), json={"outcome": "CANCELLED"}).json()["status"] == "CANCELLED"
        assert t.v("SELECT strikes FROM buyers WHERE id = $1::uuid", t.bid_id) == 0          # no strike for a dispute
        assert client.get(f"/api/clusters/{t.cid}", headers=hdr(t.ta)).json()["status"] == "BIDDING"
        assert client.post(f"/api/admin/deals/{d}/resolve", headers=hdr(t.ta), json={"outcome": "PICKED_UP"}).json()["error"] == "NOT_DISPUTED"


def test_after_no_bid_the_lots_move_to_a_joinable_cluster(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        assert client.post(f"/api/admin/clusters/{t.cid}/close-auction", headers=hdr(t.ta)).json() == {"status": "NO_BID"}
        old = client.get(f"/api/clusters/{t.cid}", headers=hdr(t.ta)).json()
        assert old["status"] == "NO_BID" and old["total_qtl"] == 0
        new = t.q("""SELECT DISTINCT c.id::text, c.status, c.total_qtl FROM listings l JOIN clusters c ON c.id = l.cluster_id
                     WHERE l.status = 'ACTIVE' AND l.farmer_id IN (SELECT id FROM farmers WHERE phone LIKE '+9177%')""")
        assert len(new) == 1 and new[0]["id"] != t.cid and new[0]["status"] == "READY" and float(new[0]["total_qtl"]) == 25
        # and they pool with a new farmer's lot
        extra = asyncio.run(setup_farmers(1))[0]
        client.portal.call(clustering.commit_listing, db.pool, session(extra[0], extra[1], 4, 3000))
        assert float(t.v("SELECT total_qtl FROM clusters WHERE id = $1::uuid", new[0]["id"])) == 29


def test_listings_expire_and_the_farmer_can_list_again(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        farmers = asyncio.run(setup_farmers(2))
        for i, (p, f) in enumerate(farmers):
            client.portal.call(clustering.commit_listing, db.pool, session(p, f, 3, 3000))
        (p0, f0), (p1, f1) = farmers
        cid = client.portal.call(db.pool.fetchval, "SELECT cluster_id::text FROM listings WHERE farmer_id = $1::uuid", f0)
        assert float(client.portal.call(db.pool.fetchval, "SELECT total_qtl FROM clusters WHERE id = $1::uuid", cid)) == 6
        client.portal.call(db.pool.execute, "UPDATE listings SET expires_at = now() - interval '1 hour' WHERE farmer_id = $1::uuid", f0)
        out = client.portal.call(clustering.expire_listings, db.pool)
        assert out["expired"] >= 1
        assert client.portal.call(db.pool.fetchval, "SELECT status FROM listings WHERE farmer_id = $1::uuid", f0) == "EXPIRED"
        assert client.portal.call(db.pool.fetchval, "SELECT status FROM listings WHERE farmer_id = $1::uuid", f1) == "ACTIVE"
        assert float(client.portal.call(db.pool.fetchval, "SELECT total_qtl FROM clusters WHERE id = $1::uuid", cid)) == 3
        # an unconfirmed proxy lot older than 48 hours expires too
        client.portal.call(db.pool.execute, """UPDATE listings SET status = 'PENDING_CONFIRM', created_at = now() - interval '49 hours'
                                               WHERE farmer_id = $1::uuid""", f1)
        assert client.portal.call(clustering.expire_listings, db.pool)["expired_unconfirmed"] >= 1
        # the farmer can list that crop again
        client.portal.call(clustering.commit_listing, db.pool, session(p0, f0, 4, 3100))
        assert client.portal.call(db.pool.fetchval, "SELECT count(*) FROM listings WHERE farmer_id = $1::uuid AND status = 'ACTIVE'", f0) == 1


def test_a_lot_in_an_auction_does_not_expire_under_the_buyers(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()                                              # cluster is BIDDING
        t.q("UPDATE listings SET expires_at = now() - interval '1 day' WHERE cluster_id = $1::uuid", t.cid)
        client.portal.call(clustering.expire_listings, db.pool)
        assert t.v("SELECT count(*) FROM listings WHERE cluster_id = $1::uuid AND status = 'ACTIVE'", t.cid) == 5


def test_buyer_statement_matches_the_final_deal(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = new_trade(client)
        t.verify()
        d = t.bid_and_deal(price=3100)
        t.pay(d)
        assert t.pickup(d, t.weights(d, override={4: 0, 0: 4.5})).status_code == 200
        st = client.get(f"/api/deals/{d}/statement", headers=hdr(t.tb)).json()
        assert st["status"] == "PICKED_UP" and st["qty_qtl"] == 19.5 and st["gross_value"] == 60450.0
        assert st["platform_fee"] == 906.75 and st["fpo"]["name"] == "Dev FPO" and st["crop_name"] == "Maize"
        assert [(l["agreed_qtl"], l["weighed_qtl"]) for l in st["lots"]] == [(5, 4.5), (5, 5), (5, 5), (5, 5), (5, 0)]
        assert all(st["timeline"][k] for k in ("confirmed", "payment_reported", "paid", "picked_up"))
        assert "+91" not in json.dumps(st)
        tb2, _ = login(client, TEST_BUYERS[1])
        assert client.get(f"/api/deals/{d}/statement", headers=hdr(tb2)).status_code == 404          # someone else's deal
        assert [x["id"] for x in client.get("/api/deals/mine", headers=hdr(tb2)).json()["deals"]] == []
