"""Phase 5 / D5.4: Store & Borrow. Keypad flows, then the whole path on real Postgres: book, receipt, offer, accept, disburse, sell, repay."""
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from app import db
from app.engine.engine import handle_event
from app.engine.actions import Event
from app.services import deals, pricing, storage
from test_d5 import hdr
from test_engine import FakeDeps, walk
from test_reliability import STACK_UP

LOT = {"id": "L1", "crop": "ragi", "qty": 8}


class StoreDeps(FakeDeps):
    def __init__(self, lots=(LOT,), book="BOOKED", answer="ACCEPTED", **kw):
        super().__init__(live=[l["crop"] for l in lots], **kw)
        self.lots, self.result, self.reply = list(lots), book, answer
        self.booked, self.answers = [], []

    async def live_lots(self, fid):
        return self.lots

    async def book_storage(self, fid, lid):
        self.booked.append(lid)
        return self.result

    async def get_loan(self, loan_id):
        return {"farmer_id": "f1", "district_code": "KA-MANDYA", "lang": "kn", "principal": 20000, "rate_pct_year": 9.0}

    async def loan_answer(self, loan_id, accept):
        self.answers.append(accept)
        return self.reply if accept else "DECLINED"


async def test_key_5_picks_a_lot_and_books_it_only_on_1():
    d = StoreDeps()
    acts, s = await walk(d, ["5", "1", "1"])
    assert [a.state for a in acts][1:] == ["STORE_PICK", "STORE_CONFIRM", "MAIN"] and d.booked == ["L1"] and acts[-1].clips[0] == "store_booked"
    d = StoreDeps()
    acts, _ = await walk(d, ["5", "1", "2"])
    assert d.booked == [] and acts[-1].state == "MAIN"
    acts, _ = await walk(StoreDeps(book="NO_SPACE"), ["5", "1", "1"])
    assert acts[-1].clips[0] == "store_no_space"
    d = StoreDeps(lots=())
    d.live = {"ragi"}                     # listed, but the lot is committed to a sale: nothing left to store
    acts, _ = await walk(d, ["5"])
    assert acts[-1].clips[0] == "store_nothing"


async def _loan_call(deps, keys):
    s = None
    a, s = await handle_event(deps, s, Event(kind="start", call_id="c1", phone="+919800000001",
                                             job={"id": "j1", "kind": "LOAN_OFFER", "payload": {"loan_id": "n1"}}))
    out = [a]
    for k in keys:
        a, s = await handle_event(deps, s, Event(kind="digits", digits=k, call_id="c1", phone="+919800000001"))
        out.append(a)
    return out


@pytest.mark.parametrize("keys,answers,last", [(["1", "1"], [True], "DONE_LOAN"), (["2"], [False], "BYE"),
                                              (["1", "2"], [], "LOAN_OFFER"), (["7"], [], "LOAN_OFFER")])
async def test_loan_offer_call_takes_the_loan_only_after_two_presses(keys, answers, last):
    d = StoreDeps()
    acts = await _loan_call(d, keys)
    assert d.answers == answers and acts[-1].state == last and "loan_offer_pre" in acts[0].clips


def test_every_store_and_loan_clip_is_in_the_contract_and_prompts():
    root = Path(__file__).resolve().parents[2]
    ids = set((root / "contracts" / "clip_ids.txt").read_text(encoding="utf-8").split())
    prompts = yaml.safe_load((root / "backend" / "prompts.yaml").read_text(encoding="utf-8"))
    for c in ("store_pick_intro store_confirm_intro store_confirm_keys store_booked store_no_space store_already store_nothing "
              "store_unavailable loan_offer_pre rupees loan_offer_rate loan_offer_post loan_confirm loan_done loan_declined loan_gone").split():
        assert c in ids and set(prompts[c]) >= {"en", "kn", "hi"}, c


# ------------------------------------------------------------------ the whole path on the real stack

PHONE, CROP = "+919700055001", "horse_gram"
W_MAIL, L_MAIL, PW = "wh@test.local", "bank@test.local", "partner-pass-123"


async def _clean(pool):
    async with pool.acquire() as c:
        cids = [r["cluster_id"] for r in await c.fetch("SELECT DISTINCT cluster_id FROM listings WHERE farmer_id IN (SELECT id FROM farmers WHERE phone = $1)", PHONE)]
        await c.execute("DELETE FROM loans WHERE lender_id IN (SELECT id FROM lenders WHERE email = $1)", L_MAIL)
        await c.execute("DELETE FROM storage_lots WHERE warehouse_id IN (SELECT id FROM warehouses WHERE email = $1)", W_MAIL)
        await c.execute("DELETE FROM ledger WHERE deal_id IN (SELECT id FROM deals WHERE cluster_id = ANY($1))", cids)
        await c.execute("DELETE FROM deal_lots WHERE deal_id IN (SELECT id FROM deals WHERE cluster_id = ANY($1))", cids)
        await c.execute("DELETE FROM deals WHERE cluster_id = ANY($1)", cids)
        await c.execute("UPDATE clusters SET best_bid_id = NULL WHERE id = ANY($1)", cids)
        await c.execute("DELETE FROM bids WHERE cluster_id = ANY($1)", cids)
        await c.execute("DELETE FROM call_jobs WHERE phone = $1", PHONE)
        await c.execute("DELETE FROM listings WHERE farmer_id IN (SELECT id FROM farmers WHERE phone = $1)", PHONE)
        await c.execute("DELETE FROM verifications WHERE cluster_id = ANY($1)", cids)
        await c.execute("DELETE FROM clusters WHERE id = ANY($1)", cids)
        await c.execute("DELETE FROM farmers WHERE phone = $1", PHONE)
        await c.execute("DELETE FROM warehouses WHERE email = $1", W_MAIL)
        await c.execute("DELETE FROM lenders WHERE email = $1", L_MAIL)
        await c.execute("DELETE FROM price_floors WHERE crop_code = $1", CROP)


async def _seed(pool):
    await _clean(pool)
    async with pool.acquire() as c:
        cp = await c.fetchrow("SELECT id, fpo_id, district_code, ST_Y(geog::geometry) lat, ST_X(geog::geometry) lon FROM collection_points LIMIT 1")
        fid = await c.fetchval("""INSERT INTO farmers (phone, name, fpo_id, village, district_code, geog, collection_point_id)
                                  VALUES ($1, 'Store Test', $2, 'V', $3, ST_SetSRID(ST_MakePoint($4, $5), 4326)::geography, $6) RETURNING id""",
                               PHONE, cp["fpo_id"], cp["district_code"], cp["lon"], cp["lat"], cp["id"])
        cid = await c.fetchval("INSERT INTO clusters (collection_point_id, crop_code, status) VALUES ($1, $2, 'OPEN') RETURNING id", cp["id"], CROP)
        lid = await c.fetchval("""INSERT INTO listings (farmer_id, cluster_id, crop_code, qty_qtl, ask_price, source)
                                  VALUES ($1, $2, $3, 10, 5000, 'IVR') RETURNING id""", fid, cid, CROP)
        await c.execute("""INSERT INTO price_floors (district_code, crop_code, as_of, modal_price, afpp, basis)
                           VALUES ($1, $2, $3, 5000, 4700, 'DISTRICT_FRESH')""", cp["district_code"], CROP, pricing.today_ist())
    return cp, fid, cid, lid


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_store_borrow_sell_and_repay_end_to_end():
    from fastapi.testclient import TestClient
    from app.main import app
    from test_d4 import PASSWORD
    with TestClient(app) as client:
        run = client.portal.call
        cp, fid, cid, lid = run(_seed, db.pool)
        try:
            adm = client.post("/api/auth/admin/login", json={"email": "admin@demo.test", "password": PASSWORD}).json()["token"]
            r = client.post("/api/admin/partners/warehouses", headers=hdr(adm), json={
                "name": "Test sample godown", "district_code": cp["district_code"], "lat": cp["lat"], "lon": cp["lon"],
                "capacity_qtl": 100, "rate_qtl_month": 12, "email": W_MAIL, "password": PW})
            assert r.status_code == 200, r.text
            assert client.post("/api/admin/partners/lenders", headers=hdr(adm), json={
                "name": "Test sample bank", "ltv_pct": 70, "rate_pct_year": 9, "max_days": 180, "email": L_MAIL, "password": PW}).status_code == 200
            assert "password_hash" not in client.get("/api/admin/partners", headers=hdr(adm)).text
            login = lambda role, mail: client.post("/api/auth/partner/login", json={"role": role, "email": mail, "password": PW}).json()["token"]
            wh, bank = login("warehouse", W_MAIL), login("lender", L_MAIL)
            assert client.get("/api/lender/lots", headers=hdr(wh)).status_code == 403

            assert run(storage.book, db.pool, str(lid), "FARMER", fid)["status"] == "BOOKED"
            with pytest.raises(storage.ApiError) as e:
                run(storage.book, db.pool, str(lid), "FARMER", fid)
            assert e.value.body["error"] == "ALREADY_STORED"

            lot = client.get("/api/warehouse/lots", headers=hdr(wh)).json()["lots"][0]
            assert PHONE not in str(lot) and "Store Test" not in str(lot)
            dep = f"/api/warehouse/lots/{lot['lot_id']}/deposit"
            assert client.post(dep, headers=hdr(wh), json={"qty_qtl": 50, "grade": "A", "receipt_no": "R-1"}).json()["error"] == "BAD_QTY"
            assert client.post(dep, headers=hdr(wh), json={"qty_qtl": 10, "grade": "A", "receipt_no": "R-1"}).json()["status"] == "DEPOSITED"

            seen = client.get("/api/lender/lots", headers=hdr(bank)).json()["lots"]
            mine = next(x for x in seen if x["lot_id"] == lot["lot_id"])
            assert mine["value_today"] == 50000 and PHONE not in str(seen) and "Store Test" not in str(seen)
            off = f"/api/lender/lots/{lot['lot_id']}/offer"
            assert client.post(off, headers=hdr(bank), json={"amount": 36000}).json()["error"] == "AMOUNT_OUT_OF_RANGE"   # over 70 %
            loan = client.post(off, headers=hdr(bank), json={"amount": 30000}).json()
            assert loan["status"] == "OFFERED"
            job = run(db.pool.fetchrow, "SELECT kind, status FROM call_jobs WHERE dedupe_key = $1", f"loan:{loan['loan_id']}")
            assert job["kind"] == "LOAN_OFFER"
            step = f"/api/lender/loans/{loan['loan_id']}"
            assert client.post(step + "/disburse", headers=hdr(bank)).json()["error"] == "BAD_STATE"                       # not accepted yet
            assert run(storage.answer, db.pool, loan["loan_id"], True) == "ACCEPTED"
            assert run(storage.answer, db.pool, loan["loan_id"], True) == "ALREADY"
            assert run(storage.answer, db.pool, loan["loan_id"], False) == "GONE"
            assert client.post(f"/api/warehouse/lots/{lot['lot_id']}/release", headers=hdr(wh)).json()["error"] == "LOAN_OUTSTANDING"
            assert client.post(step + "/disburse", headers=hdr(bank)).json()["status"] == "DISBURSED"

            async def sell(pool):                                   # the normal auction result, paid, ready for pickup
                async with pool.acquire() as c:
                    buyer = await c.fetchval("SELECT id FROM buyers LIMIT 1")
                    bid = await c.fetchval("""INSERT INTO bids (cluster_id, buyer_id, price_per_qtl, min_qty_qtl, status, idempotency_key)
                                              VALUES ($1, $2, 5200, 1, 'DEAL', 'store-test') RETURNING id""", cid, buyer)
                    did = await c.fetchval("""INSERT INTO deals (cluster_id, bid_id, buyer_id, qty_qtl, price_per_qtl, gross_value, platform_fee,
                                              status, pickup_by) VALUES ($1, $2, $3, 10, 5200, 52000, 780, 'PAID', current_date) RETURNING id""",
                                           cid, bid, buyer)
                    await c.execute("INSERT INTO deal_lots (deal_id, listing_id, agreed_qtl) VALUES ($1, $2, 10)", did, lid)
                    await c.execute("UPDATE clusters SET status = 'DEAL' WHERE id = $1", cid)
                return did
            did = run(sell, db.pool)
            out = run(deals.pickup, db.pool, str(did), cp["fpo_id"], [{"listing_id": str(lid), "actual_qtl": 10}])
            took = out["stored_lots"][0]
            assert took["storage_fee"] == 120.0                                            # 12 per quintal, one started month
            assert took["loan_repayment"] == float((Decimal(30000) + Decimal(30000) * 9 / 100 / 365).quantize(Decimal("0.01")))
            rows = run(db.pool.fetch, "SELECT entry, amount FROM ledger WHERE deal_id = $1", did)
            led = {r["entry"]: float(r["amount"]) for r in rows}
            assert led["STORAGE_FEE"] == 120.0 and led["LOAN_REPAYMENT"] == took["loan_repayment"] and led["PLATFORM_FEE"] > 0
            state = run(db.pool.fetchrow, """SELECT s.status, l.status AS loan FROM storage_lots s JOIN loans l ON l.storage_lot_id = s.id
                                             WHERE s.id = $1::uuid""", lot["lot_id"])
            assert (state["status"], state["loan"]) == ("SOLD", "REPAID")
        finally:
            run(_clean, db.pool)
