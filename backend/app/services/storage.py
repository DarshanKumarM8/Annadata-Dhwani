"""Store & Borrow (D5.4). Owner: Darshan.

A farmer's live lot is booked at the nearest warehouse with space; the warehouse records the deposit; a lender offers a loan against it;
the farmer accepts or declines on an outbound call; the lender marks the money paid (outside the platform). When the lot is later sold,
the ledger records the storage fee and the loan repayment first. The platform never holds money.
"""
import math
from datetime import timedelta
from decimal import Decimal

from ..api.auth import ApiError
from . import pricing

LIVE_LOAN = ("REQUESTED", "OFFERED", "ACCEPTED", "DISBURSED")


def _km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _money(x) -> Decimal:
    return Decimal(x).quantize(Decimal("0.01"))


async def book(pool, listing_id, booked_by: str, farmer_id=None, fpo_id=None) -> dict:
    """Reserve space for one live lot at the nearest warehouse that has room. `farmer_id` / `fpo_id` limit whose lot may be booked."""
    async with pool.acquire() as conn, conn.transaction():
        l = await conn.fetchrow("""SELECT l.id, l.qty_qtl, l.status, cp.district_code, cp.fpo_id, l.farmer_id,
                                          ST_Y(cp.geog::geometry) AS lat, ST_X(cp.geog::geometry) AS lon
                                   FROM listings l JOIN clusters c ON c.id = l.cluster_id JOIN collection_points cp ON cp.id = c.collection_point_id
                                   WHERE l.id = $1::uuid FOR UPDATE OF l""", str(listing_id))
        if not l or (farmer_id and str(l["farmer_id"]) != str(farmer_id)) or (fpo_id and l["fpo_id"] != fpo_id):
            raise ApiError(404, "NOT_FOUND")
        if l["status"] != "ACTIVE":
            raise ApiError(409, "NOT_STORABLE", listing_status=l["status"])
        if await conn.fetchval("SELECT 1 FROM storage_lots WHERE listing_id = $1 AND status IN ('BOOKED','DEPOSITED')", l["id"]):
            raise ApiError(409, "ALREADY_STORED")
        # lock the district's warehouses so two bookings cannot take the same space
        rows = await conn.fetch("SELECT * FROM warehouses WHERE district_code = $1 AND active ORDER BY id FOR UPDATE", l["district_code"])
        used = {r["warehouse_id"]: r["q"] for r in await conn.fetch(
            "SELECT warehouse_id, sum(qty_qtl) AS q FROM storage_lots WHERE status IN ('BOOKED','DEPOSITED') GROUP BY warehouse_id")}
        room = [w for w in rows if w["capacity_qtl"] - used.get(w["id"], 0) >= l["qty_qtl"]]
        if not room:
            raise ApiError(409, "NO_SPACE")
        w = min(room, key=lambda w: _km(l["lat"], l["lon"], w["lat"], w["lon"]))
        lot = await conn.fetchval("""INSERT INTO storage_lots (listing_id, warehouse_id, qty_qtl, booked_by)
                                     VALUES ($1, $2, $3, $4) RETURNING id""", l["id"], w["id"], l["qty_qtl"], booked_by)
    return {"lot_id": str(lot), "warehouse": w["name"], "sample": w["sample"], "rate_qtl_month": float(w["rate_qtl_month"]),
            "distance_km": round(_km(l["lat"], l["lon"], w["lat"], w["lon"])), "qty_qtl": float(l["qty_qtl"]), "status": "BOOKED"}


async def deposit(pool, warehouse_id, lot_id, qty, grade: str, receipt_no: str) -> dict:
    try:
        q = Decimal(str(qty))
    except Exception:
        raise ApiError(422, "BAD_QTY")
    receipt_no = str(receipt_no or "").strip()
    if grade not in ("A", "B", "C"):
        raise ApiError(422, "BAD_GRADE")
    if not receipt_no or len(receipt_no) > 40:
        raise ApiError(422, "BAD_RECEIPT")
    async with pool.acquire() as conn, conn.transaction():
        lot = await conn.fetchrow("SELECT * FROM storage_lots WHERE id = $1::uuid AND warehouse_id = $2::uuid FOR UPDATE", str(lot_id), str(warehouse_id))
        if not lot:
            raise ApiError(404, "NOT_FOUND")
        if lot["status"] != "BOOKED":
            raise ApiError(409, "BAD_STATE", current=lot["status"])
        if not q.is_finite() or not 0 < q <= lot["qty_qtl"] * Decimal("1.10"):
            raise ApiError(422, "BAD_QTY")
        if await conn.fetchval("SELECT 1 FROM storage_lots WHERE warehouse_id = $1 AND receipt_no = $2", lot["warehouse_id"], receipt_no):
            raise ApiError(409, "RECEIPT_USED")
        await conn.execute("""UPDATE storage_lots SET status = 'DEPOSITED', qty_qtl = $2, grade = $3, receipt_no = $4, deposited_at = now()
                              WHERE id = $1""", lot["id"], q, grade, receipt_no)
    return {"status": "DEPOSITED"}


async def release(pool, warehouse_id, lot_id) -> dict:
    """The grain leaves unsold. Not while a lender has money in it."""
    async with pool.acquire() as conn, conn.transaction():
        lot = await conn.fetchrow("SELECT * FROM storage_lots WHERE id = $1::uuid AND warehouse_id = $2::uuid FOR UPDATE", str(lot_id), str(warehouse_id))
        if not lot:
            raise ApiError(404, "NOT_FOUND")
        if lot["status"] not in ("BOOKED", "DEPOSITED"):
            raise ApiError(409, "BAD_STATE", current=lot["status"])
        if await conn.fetchval("SELECT 1 FROM loans WHERE storage_lot_id = $1 AND status IN ('ACCEPTED','DISBURSED')", lot["id"]):
            raise ApiError(409, "LOAN_OUTSTANDING")
        await conn.execute("UPDATE loans SET status = 'CLOSED' WHERE storage_lot_id = $1 AND status IN ('REQUESTED','OFFERED')", lot["id"])
        await conn.execute("UPDATE storage_lots SET status = 'RELEASED', closed_at = now() WHERE id = $1", lot["id"])
    return {"status": "RELEASED"}


LOT_SQL = """
SELECT s.id::text AS lot_id, s.status, s.qty_qtl, s.grade, s.receipt_no, s.booked_at, s.deposited_at, cl.crop_code, cp.name AS village,
       w.name AS warehouse, '/media/v/' || regexp_replace(v.photo_path, '^.*[/\\\\]', '') AS photo_url, v.captured_at AS photo_at, ln.id::text AS loan_id, ln.status AS loan_status, ln.principal,
       ln.rate_pct_year, ln.due_date, ln.lender_id::text AS lender_id, pf.modal_price, pf.as_of AS price_date
FROM storage_lots s
JOIN listings l ON l.id = s.listing_id
JOIN clusters cl ON cl.id = l.cluster_id
JOIN collection_points cp ON cp.id = cl.collection_point_id
JOIN warehouses w ON w.id = s.warehouse_id
LEFT JOIN LATERAL (SELECT photo_path, captured_at FROM verifications WHERE cluster_id = cl.id ORDER BY created_at DESC LIMIT 1) v ON true
LEFT JOIN LATERAL (SELECT * FROM loans WHERE storage_lot_id = s.id ORDER BY offered_at DESC LIMIT 1) ln ON true
LEFT JOIN LATERAL (SELECT modal_price, as_of FROM price_floors WHERE district_code = cp.district_code AND crop_code = cl.crop_code
                   AND COALESCE(price_date, as_of) >= CURRENT_DATE - 7 ORDER BY as_of DESC LIMIT 1) pf ON true
"""


def _lot(r) -> dict:
    """One stored lot as warehouse and lender screens see it: village, never the farmer's name or phone."""
    d = dict(r)
    d["value_today"] = float(_money(r["qty_qtl"] * r["modal_price"])) if r["modal_price"] is not None else None
    for k in ("qty_qtl", "principal", "rate_pct_year", "modal_price"):
        d[k] = None if d[k] is None else float(d[k])
    for k in ("booked_at", "deposited_at", "photo_at", "due_date", "price_date"):
        d[k] = d[k].isoformat() if d[k] else None
    return d


async def warehouse_lots(pool, warehouse_id) -> list[dict]:
    rows = await pool.fetch(LOT_SQL + " WHERE s.warehouse_id = $1::uuid ORDER BY s.booked_at DESC LIMIT 200", str(warehouse_id))
    return [{k: v for k, v in _lot(r).items() if k not in ("principal", "rate_pct_year", "lender_id", "due_date")} for r in rows]


async def lender_lots(pool, lender_id) -> list[dict]:
    """Deposited lots this lender may lend against (no live loan from someone else), and this lender's own loans."""
    rows = await pool.fetch(LOT_SQL + """ WHERE (s.status = 'DEPOSITED' AND (ln.id IS NULL OR ln.status IN ('DECLINED','CLOSED','REPAID')))
                                               OR ln.lender_id = $1::uuid ORDER BY s.deposited_at DESC NULLS LAST LIMIT 200""", str(lender_id))
    out = []
    for r in rows:
        d = _lot(r)
        if d["lender_id"] != str(lender_id):
            d.update(loan_id=None, loan_status=None, principal=None, rate_pct_year=None, due_date=None)
        d.pop("lender_id")
        out.append(d)
    return out


async def offer(pool, lender_id, lot_id, amount) -> dict:
    try:
        amt = _money(str(amount))
    except Exception:
        raise ApiError(422, "BAD_AMOUNT")
    async with pool.acquire() as conn, conn.transaction():
        lender = await conn.fetchrow("SELECT * FROM lenders WHERE id = $1::uuid AND active", str(lender_id))
        if not lender:
            raise ApiError(403, "FORBIDDEN")
        lot = await conn.fetchrow("SELECT * FROM storage_lots WHERE id = $1::uuid FOR UPDATE", str(lot_id))
        if not lot:
            raise ApiError(404, "NOT_FOUND")
        if lot["status"] != "DEPOSITED":
            raise ApiError(409, "BAD_STATE", current=lot["status"])
        if await conn.fetchval("SELECT 1 FROM loans WHERE storage_lot_id = $1 AND status = ANY($2)", lot["id"], list(LIVE_LOAN)):
            raise ApiError(409, "LOAN_EXISTS")
        r = await conn.fetchrow(LOT_SQL + " WHERE s.id = $1", lot["id"])
        if r["modal_price"] is None:
            raise ApiError(409, "NO_PRICE_DATA")
        value = _money(r["qty_qtl"] * r["modal_price"])
        limit = _money(value * lender["ltv_pct"] / 100)
        if not amt.is_finite() or not Decimal(1000) <= amt <= limit:
            raise ApiError(422, "AMOUNT_OUT_OF_RANGE", min=1000, max=float(limit))
        loan = await conn.fetchval("""INSERT INTO loans (storage_lot_id, lender_id, principal, rate_pct_year, value_at_offer)
                                      VALUES ($1, $2, $3, $4, $5) RETURNING id""", lot["id"], lender["id"], amt, lender["rate_pct_year"], value)
        await conn.execute("""INSERT INTO call_jobs (phone, farmer_id, kind, payload, dedupe_key)
                              SELECT f.phone, f.id, 'LOAN_OFFER', jsonb_build_object('loan_id', $1::text), 'loan:' || $1::text
                              FROM listings l JOIN farmers f ON f.id = l.farmer_id WHERE l.id = $2 ON CONFLICT (dedupe_key) DO NOTHING""",
                           str(loan), lot["listing_id"])
    return {"status": "OFFERED", "loan_id": str(loan), "principal": float(amt), "limit": float(limit)}


async def loan_for_call(pool, loan_id) -> dict | None:
    r = await pool.fetchrow("""SELECT f.id::text AS farmer_id, f.district_code, f.lang, ln.principal, ln.rate_pct_year
                               FROM loans ln JOIN storage_lots s ON s.id = ln.storage_lot_id JOIN listings l ON l.id = s.listing_id
                               JOIN farmers f ON f.id = l.farmer_id
                               WHERE ln.id = $1::uuid AND ln.status = 'OFFERED' AND s.status = 'DEPOSITED'""", str(loan_id))
    if not r:
        return None
    return dict(r) | {"principal": float(r["principal"]), "rate_pct_year": float(r["rate_pct_year"])}


async def answer(pool, loan_id, accept: bool) -> str:
    """The farmer's keypad answer. 'ACCEPTED', 'DECLINED', 'ALREADY' (same answer again) or 'GONE'."""
    want = "ACCEPTED" if accept else "DECLINED"
    async with pool.acquire() as conn, conn.transaction():
        cur = await conn.fetchval("SELECT status FROM loans WHERE id = $1::uuid FOR UPDATE", str(loan_id))
        if cur == want:
            return "ALREADY"
        if cur != "OFFERED":
            return "GONE"
        await conn.execute("UPDATE loans SET status = $2, accepted_at = CASE WHEN $2 = 'ACCEPTED' THEN now() END WHERE id = $1::uuid",
                           str(loan_id), want)
    return want


async def lender_step(pool, lender_id, loan_id, step: str) -> dict:
    """DISBURSED after the lender paid the farmer; REPAID if it was repaid outside a sale."""
    frm, to = {"disburse": ("ACCEPTED", "DISBURSED"), "repaid": ("DISBURSED", "REPAID")}[step]
    async with pool.acquire() as conn, conn.transaction():
        ln = await conn.fetchrow("""SELECT ln.id, ln.status, d.max_days FROM loans ln JOIN lenders d ON d.id = ln.lender_id
                                    WHERE ln.id = $1::uuid AND ln.lender_id = $2::uuid FOR UPDATE OF ln""", str(loan_id), str(lender_id))
        if not ln:
            raise ApiError(404, "NOT_FOUND")
        if ln["status"] != frm:
            raise ApiError(409, "BAD_STATE", current=ln["status"])
        if to == "DISBURSED":
            await conn.execute("UPDATE loans SET status = $2, disbursed_at = now(), due_date = $3 WHERE id = $1",
                               ln["id"], to, pricing.today_ist() + timedelta(days=ln["max_days"]))
        else:
            await conn.execute("UPDATE loans SET status = $2, repaid_at = now() WHERE id = $1", ln["id"], to)
    return {"status": to}


async def settle_at_pickup(conn, deal_id, listing_id, qty_sold) -> dict | None:
    """Inside the pickup transaction, for a lot that was sold: record the storage fee and the loan repayment, close the lot."""
    lot = await conn.fetchrow("""SELECT s.id, s.qty_qtl, s.status, s.deposited_at, w.rate_qtl_month FROM storage_lots s
                                 JOIN warehouses w ON w.id = s.warehouse_id
                                 WHERE s.listing_id = $1::uuid AND s.status IN ('BOOKED','DEPOSITED') FOR UPDATE OF s""", str(listing_id))
    if not lot:
        return None
    fee = repay = Decimal(0)
    today = pricing.today_ist()
    if lot["status"] == "DEPOSITED":
        days = max((today - lot["deposited_at"].date()).days, 1)
        fee = _money(lot["rate_qtl_month"] * lot["qty_qtl"] * ((days + 29) // 30))        # charged per started month
    ln = await conn.fetchrow("SELECT * FROM loans WHERE storage_lot_id = $1 AND status = 'DISBURSED' FOR UPDATE", lot["id"])
    if ln:
        days = max((today - ln["disbursed_at"].date()).days, 1)
        repay = _money(ln["principal"] + ln["principal"] * ln["rate_pct_year"] / 100 * days / 365)
        await conn.execute("UPDATE loans SET status = 'REPAID', repaid_at = now() WHERE id = $1", ln["id"])
    await conn.execute("UPDATE loans SET status = 'CLOSED' WHERE storage_lot_id = $1 AND status IN ('REQUESTED','OFFERED','ACCEPTED')", lot["id"])
    await conn.execute("UPDATE storage_lots SET status = 'SOLD', closed_at = now() WHERE id = $1", lot["id"])
    for entry, amount in (("STORAGE_FEE", fee), ("LOAN_REPAYMENT", repay)):
        if amount > 0:
            await conn.execute("""INSERT INTO ledger (deal_id, entry, amount) VALUES ($1, $2, $3)
                                  ON CONFLICT (deal_id, entry) DO UPDATE SET amount = ledger.amount + EXCLUDED.amount""", deal_id, entry, amount)
    return {"listing_id": str(listing_id), "storage_fee": float(fee), "loan_repayment": float(repay)}
