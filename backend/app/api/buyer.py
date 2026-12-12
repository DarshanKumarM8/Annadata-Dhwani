"""Buyer bids and deals (contract C4). Owner: Darshan."""
from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse

from .. import db
from ..services import limits, bidding, events
from .auth import ApiError, require

router = APIRouter(prefix="/api")


@router.post("/clusters/{cid}/bids")
async def place_bid(cid: str, body: dict, idempotency_key: str | None = Header(default=None),
                    who: dict = Depends(require("buyer"))):
    if not idempotency_key:
        raise ApiError(400, "IDEMPOTENCY_KEY_REQUIRED")
    if who["role"] == "admin":
        raise ApiError(403, "FORBIDDEN")
    if await limits.too_many(f"bid:{who['sub']}", limits.BIDS_PER_MIN, 60):
        raise ApiError(429, "TOO_MANY_BIDS")
    try:
        bid, created = await bidding.place_bid(db.pool, who["sub"], cid, body.get("price_per_qtl"),
                                               body.get("min_qty_qtl"), idempotency_key)
    except ValueError:                                   # malformed cluster uuid
        raise ApiError(404, "NOT_FOUND")
    return JSONResponse(bid, status_code=201 if created else 200)


@router.get("/bids/mine")
async def bids_mine(who: dict = Depends(require("buyer"))):
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("""SELECT id, cluster_id::text, price_per_qtl, min_qty_qtl, status
                                   FROM bids WHERE buyer_id = $1::uuid ORDER BY created_at DESC""", who["sub"])
        out = []
        for r in rows:
            prog = await bidding._progress(conn, r["id"]) if r["status"] in ("CONFIRMING", "DEAL", "FAILED") else None
            out.append({"id": str(r["id"]), "cluster_id": r["cluster_id"], "price_per_qtl": float(r["price_per_qtl"]),
                        "min_qty_qtl": float(r["min_qty_qtl"]), "status": r["status"], "progress": prog})
    return {"bids": out}


DEAL_SQL = """
SELECT d.id::text, d.cluster_id::text, d.qty_qtl, d.price_per_qtl, d.gross_value, d.platform_fee, d.status,
       d.pickup_by, d.payment_ref, d.created_at, d.payment_reported_at, d.paid_at, d.picked_up_at, d.cancelled_at,
       d.cancel_reason, c.code AS cluster_code, cr.name_en AS crop_name, cp.name AS cp_name, f.name AS fpo_name, f.payee_details
FROM deals d JOIN clusters c ON c.id = d.cluster_id JOIN crops cr ON cr.code = c.crop_code
JOIN collection_points cp ON cp.id = c.collection_point_id JOIN fpos f ON f.id = cp.fpo_id
"""


def _iso(x):
    return x.isoformat() if x else None


def _deal(r) -> dict:
    return {"id": r["id"], "cluster_id": r["cluster_id"], "cluster_code": r["cluster_code"], "crop_name": r["crop_name"],
            "collection_point": r["cp_name"], "qty_qtl": float(r["qty_qtl"]), "price_per_qtl": float(r["price_per_qtl"]),
            "gross_value": float(r["gross_value"]), "platform_fee": float(r["platform_fee"]), "status": r["status"],
            "pickup_by": r["pickup_by"].isoformat(), "payment_ref": r["payment_ref"],
            "timeline": {"confirmed": _iso(r["created_at"]), "payment_reported": _iso(r["payment_reported_at"]),
                         "paid": _iso(r["paid_at"]), "picked_up": _iso(r["picked_up_at"]), "cancelled": _iso(r["cancelled_at"])},
            "cancel_reason": r["cancel_reason"],
            "fpo": {"name": r["fpo_name"], "payee_details": r["payee_details"]}}


@router.get("/deals/mine")
async def deals_mine(who: dict = Depends(require("buyer"))):
    rows = await db.pool.fetch(DEAL_SQL + " WHERE d.buyer_id = $1::uuid ORDER BY d.created_at DESC", who["sub"])
    return {"deals": [_deal(r) for r in rows]}


@router.get("/deals/{did}/statement")
async def deal_statement(did: str, who: dict = Depends(require("buyer"))):
    """One page for the buyer's records: lots with agreed and weighed quantities, amount, platform fee, who to pay."""
    try:
        r = await db.pool.fetchrow(DEAL_SQL + " WHERE d.id = $1::uuid AND d.buyer_id = $2::uuid", did, who["sub"])
    except __import__("asyncpg").DataError:
        raise ApiError(404, "NOT_FOUND")
    if not r:
        raise ApiError(404, "NOT_FOUND")
    lots = await db.pool.fetch("""SELECT dl.agreed_qtl, dl.actual_qtl FROM deal_lots dl JOIN listings l ON l.id = dl.listing_id
                                  WHERE dl.deal_id = $1::uuid ORDER BY l.code""", did)
    org = await db.pool.fetchval("SELECT org_name FROM buyers WHERE id = $1::uuid", who["sub"])
    return {**_deal(r), "buyer": org, "lots": [{"lot_no": i + 1, "agreed_qtl": float(x["agreed_qtl"]),
            "weighed_qtl": None if x["actual_qtl"] is None else float(x["actual_qtl"])} for i, x in enumerate(lots)]}


@router.post("/deals/{did}/payment-reported")
async def payment_reported(did: str, body: dict, who: dict = Depends(require("buyer"))):
    ref = str(body.get("payment_ref", "")).strip()
    if not ref:
        raise ApiError(422, "PAYMENT_REF_REQUIRED")
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            d = await conn.fetchrow("""UPDATE deals SET status = 'PAYMENT_REPORTED', payment_ref = $3, payment_reported_at = now(), updated_at = now()
                                       WHERE id = $1::uuid AND buyer_id = $2::uuid AND status = 'CONFIRMED'
                                       RETURNING id::text""", did, who["sub"], ref[:60])
            if not d:
                cur = await conn.fetchval("SELECT status FROM deals WHERE id = $1::uuid AND buyer_id = $2::uuid",
                                          did, who["sub"])
                if cur is None:
                    raise ApiError(404, "NOT_FOUND")
                return {"status": cur}                  # already reported: idempotent
            s1 = await events.emit(conn, "deal.updated", {"deal_id": did, "status": "PAYMENT_REPORTED",
                                                          "for_buyer": who["sub"]}, "buyer")
            s2 = await events.emit(conn, "deal.updated", {"deal_id": did, "status": "PAYMENT_REPORTED"}, "agent")
    except (ValueError, __import__("asyncpg").DataError):
        raise ApiError(404, "NOT_FOUND")
    await events.publish([s1, s2])
    return {"status": "PAYMENT_REPORTED"}
