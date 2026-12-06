"""Phase 2 against real Postgres: what the farmer hears at "status", and withdrawing by keypad."""
import asyncio

import pytest

from app import db
from app.engine.deps import PgDeps
from app.services import clustering
from test_d4 import CP, session, setup_farmers
from test_deals import Trade, world  # noqa: F401  (world is a fixture)
from test_d5 import clean5, hdr  # noqa: F401  (clean5 is a fixture world needs)
from test_reliability import STACK_UP

pytestmark = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")


def test_status_follows_the_trade_and_withdraw_is_locked_during_the_auction(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        (phone, fid) = t.farmers[0]
        call = client.portal.call
        pg = PgDeps(db.pool)
        rows = call(pg.my_listings, fid)
        assert [(r["crop"], r["qty"], r["state"], r["price"]) for r in rows] == [("maize", 5, "WAITING", None)]

        t.verify()
        assert client.post(f"/api/clusters/{t.cid}/bids", headers=hdr(t.tb, "p2-1"), json={"price_per_qtl": 3100, "min_qty_qtl": 20}).status_code == 201
        # while buyers are bidding the lot cannot be withdrawn, and the farmer is told why
        assert call(pg.withdraw, fid, rows[0]["id"]) == "LOCKED"
        client.post(f"/api/admin/clusters/{t.cid}/close-auction", headers=hdr(t.ta))
        rows = call(pg.my_listings, fid)
        assert rows[0]["state"] == "OFFER" and rows[0]["price"] == 3100
        assert call(pg.withdraw, fid, rows[0]["id"]) == "LOCKED"           # CONFIRMING

        out = client.post(f"/api/admin/clusters/{t.cid}/simulate-farmers", headers=hdr(t.ta), json={"accept": True}).json()
        assert out["outcome"] == "DEAL"
        rows = call(pg.my_listings, fid)
        assert rows[0]["state"] == "SOLD" and rows[0]["price"] == 3100 and rows[0]["live"] is True
        assert call(pg.withdraw, fid, rows[0]["id"]) == "LOCKED"           # DEAL
        assert call(pg.live_lots, fid)[0]["qty"] == 5


def test_withdraw_a_waiting_lot_recomputes_the_cluster(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)                                                   # 5 lots of 5 q: READY (25 q)
        call = client.portal.call
        pg = PgDeps(db.pool)
        (phone, fid) = t.farmers[0]
        lot = call(pg.live_lots, fid)[0]
        before = call(db.pool.fetchrow, "SELECT status, total_qtl, listing_count FROM clusters WHERE id = $1::uuid", t.cid)
        assert before["status"] == "READY" and float(before["total_qtl"]) == 25
        assert call(pg.withdraw, fid, lot["id"]) == "WITHDRAWN"
        after = call(db.pool.fetchrow, "SELECT status, total_qtl, listing_count FROM clusters WHERE id = $1::uuid", t.cid)
        assert float(after["total_qtl"]) == 20 and after["listing_count"] == 4 and after["status"] == "READY"
        assert call(pg.withdraw, fid, lot["id"]) == "GONE"                  # already withdrawn
        assert call(pg.live_lots, fid) == [] and call(pg.my_listings, fid) == []       # withdrawn lots are not read out
        # the farmer can list the crop again straight away
        client.portal.call(clustering.commit_listing, db.pool, session(phone, fid, 6, 3200))
        assert call(pg.live_lots, fid)[0]["qty"] == 6
        # 4 x 5 q + the new 6 q = 26 q. Two more withdrawals take it to 16 q: below the READY threshold, so the cluster goes back to OPEN
        (_, f1), (_, f2) = t.farmers[1], t.farmers[2]
        assert call(pg.withdraw, f1, call(pg.live_lots, f1)[0]["id"]) == "WITHDRAWN"
        assert call(db.pool.fetchval, "SELECT status FROM clusters WHERE id = $1::uuid", t.cid) == "READY"      # 21 q
        assert call(pg.withdraw, f2, call(pg.live_lots, f2)[0]["id"]) == "WITHDRAWN"
        row = call(db.pool.fetchrow, "SELECT status, total_qtl FROM clusters WHERE id = $1::uuid", t.cid)
        assert row["status"] == "OPEN" and float(row["total_qtl"]) == 16


def test_nobody_can_withdraw_someone_elses_lot(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        pg = PgDeps(db.pool)
        call = client.portal.call
        (_, f0), (_, f1) = t.farmers[0], t.farmers[1]
        lot0 = call(pg.live_lots, f0)[0]
        assert call(pg.withdraw, f1, lot0["id"]) == "GONE"
        assert call(pg.live_lots, f0)[0]["id"] == lot0["id"]


def test_crop_menu_puts_my_crops_first_then_the_ranking_up_to_ten(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)                                                   # the farmers listed maize
        pg = PgDeps(db.pool)
        call = client.portal.call
        (_, fid) = t.farmers[0]
        menu = call(pg.crop_menu, "KA-MANDYA", 12, fid)
        assert menu[0] == "maize" and len(menu) == len(set(menu)) and 3 < len(menu) <= 10
        assert call(pg.crop_menu, "KA-MANDYA", 12, None)[:3] == ["ragi", "paddy_common", "maize"]
        assert len(call(pg.crop_menu, "KA-MANDYA", 12, None)) == 10
        assert len(call(pg.crop_menu, "NO-SUCH-DISTRICT", 1, None)) >= 3     # never a dead end
