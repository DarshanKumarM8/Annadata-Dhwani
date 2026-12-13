"""FPO manager endpoints (Phase 7, problem 3): the FPO's own members, points, agents, stock, settlement, demand and reports.
Owner: Darshan.

Every query is limited to the manager's own FPO. Places, agents and the roster reuse the admin code, after checking ownership.
The platform never holds money: the buyer pays the FPO; the FPO pays each farmer and marks it here.
"""
import asyncio
import csv
import io
import uuid
from datetime import date
from decimal import Decimal

import asyncpg
import bcrypt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from .. import cache, db
from ..services import audit, limits, requirements, roster
from ..services.phones import mask
from . import admin as adm
from .auth import ApiError, make_token, require

router = APIRouter(prefix="/api")


@router.post("/auth/fpo/login")
async def login(body: dict, request: Request):
    email, password = str(body.get("email", "")).strip().lower(), str(body.get("password", ""))
    if not email or not password:
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    if await limits.ip_blocked(request):
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    key = f"rl:login:fpo:{email}"
    if int(await cache.redis.get(key) or 0) >= 5:
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    m = await db.pool.fetchrow("SELECT id, name, password_hash FROM fpo_managers WHERE email = $1 AND active", email)
    ok = bool(m) and await asyncio.to_thread(bcrypt.checkpw, password.encode(), m["password_hash"].encode())
    if not ok:
        await limits.ip_failed(request)
        if await cache.redis.incr(key) == 1:
            await cache.redis.expire(key, 900)
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    await cache.redis.delete(key)
    return {"token": make_token(str(m["id"]), "fpo_manager"), "manager": {"id": str(m["id"]), "name": m["name"]}}


async def manager(who: dict = Depends(require("fpo_manager"))) -> dict:
    """The signed-in manager and their FPO. A deactivated manager is refused at once, not when the token expires."""
    m = await db.pool.fetchrow("""SELECT m.fpo_id, m.name, f.name AS fpo_name, f.district_code, f.payee_details
                                  FROM fpo_managers m JOIN fpos f ON f.id = m.fpo_id WHERE m.id = $1::uuid AND m.active""", who["sub"])
    if not m:
        raise ApiError(403, "FORBIDDEN")
    return {**who, "fpo": str(m["fpo_id"]), "district": m["district_code"], "name": m["name"], "fpo_name": m["fpo_name"],
            "payee": m["payee_details"]}


async def _own(table: str, rid: str, fpo: str) -> None:
    """404 unless this row belongs to the manager's FPO (the same answer as for a row that does not exist)."""
    try:
        uuid.UUID(rid)
    except ValueError:
        raise ApiError(404, "NOT_FOUND")
    if not await db.pool.fetchval(f"SELECT 1 FROM {table} WHERE id = $1::uuid AND fpo_id = $2::uuid", rid, fpo):
        raise ApiError(404, "NOT_FOUND")


@router.get("/fpo/me")
async def me(m: dict = Depends(manager)):
    return {"manager": m["name"], "fpo": m["fpo_name"], "district": m["district"], "payee_details": m["payee"]}


@router.put("/fpo/me")
async def set_payee(body: dict, m: dict = Depends(manager)):
    """Where buyers pay this FPO (shown to the buyer on the deal note)."""
    payee = " ".join(str(body.get("payee_details", "")).split())[:200]
    if len(payee) < 3:
        raise ApiError(422, "INVALID", message="Enter the UPI id or account details.")
    async with db.pool.acquire() as conn, conn.transaction():
        await conn.execute("UPDATE fpos SET payee_details = $2 WHERE id = $1::uuid", m["fpo"], payee)
        await audit.log(conn, m, "fpo.payee", "fpo", m["fpo"], {"payee_details": m["payee"]}, {"payee_details": payee})
    return {"payee_details": payee}


# ---------------------------------------------------------------- members

@router.get("/fpo/members")
async def members(q: str = "", m: dict = Depends(manager)):
    like = f"%{q.strip()}%"
    rows = await db.pool.fetch("""
        SELECT f.id::text, f.name, f.phone, f.village, f.status, f.lang, (f.consent_at IS NOT NULL) AS consented,
               f.collection_point_id::text, cp.name AS point,
               (SELECT count(*) FROM listings l WHERE l.farmer_id = f.id AND l.status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')) AS live_lots
        FROM farmers f JOIN collection_points cp ON cp.id = f.collection_point_id
        WHERE f.fpo_id = $1::uuid AND f.deleted_at IS NULL AND ($2 = '%%' OR f.name ILIKE $2 OR f.village ILIKE $2 OR f.phone LIKE $2)
        ORDER BY f.name LIMIT 500""", m["fpo"], like)
    return {"members": [{**dict(r), "phone": mask(r["phone"])} for r in rows]}


@router.post("/fpo/members/import")
async def members_import(body: dict, m: dict = Depends(manager)):
    """CSV with the roster columns (fpo_name is filled in). apply=false previews and writes nothing."""
    text = str(body.get("csv", ""))
    try:
        rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
        out = io.StringIO()
        cols = [c for c in (rows[0] if rows else {}) if c and c.strip().lower() != "fpo_name"] or ["phone", "name", "village", "lat", "lon"]
        w = csv.DictWriter(out, fieldnames=cols + ["fpo_name"], extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "fpo_name": m["fpo_name"]})
        return await roster.import_csv(db.pool, m, out.getvalue(), bool(body.get("apply", False)), only_fpo=m["fpo"])
    except (ValueError, csv.Error) as e:
        raise ApiError(422, "BAD_FILE", message=str(e))


@router.put("/fpo/members/{fid}")
async def member_update(fid: str, body: dict, m: dict = Depends(manager)):
    """Correct a member's village or move them to another of this FPO's collection points."""
    await _own("farmers", fid, m["fpo"])
    village = " ".join(str(body.get("village", "")).split())
    point = str(body.get("collection_point_id", ""))
    if point:
        await _own("collection_points", point, m["fpo"])
    async with db.pool.acquire() as conn, conn.transaction():
        f = await conn.fetchrow("SELECT village, collection_point_id::text AS point, deleted_at FROM farmers WHERE id = $1::uuid FOR UPDATE", fid)
        if f["deleted_at"]:
            raise ApiError(404, "NOT_FOUND")
        if point and point != f["point"] and await conn.fetchval(
                "SELECT 1 FROM listings WHERE farmer_id = $1::uuid AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')", fid):
            raise ApiError(409, "LIVE_TRADE", message="This farmer has a live lot. Move them after it ends.")
        await conn.execute("""UPDATE farmers SET village = COALESCE(NULLIF($2, ''), village),
                collection_point_id = COALESCE(NULLIF($3, '')::uuid, collection_point_id),
                district_code = COALESCE((SELECT district_code FROM collection_points WHERE id = NULLIF($3, '')::uuid), district_code)
            WHERE id = $1::uuid""", fid, village, point)
        await audit.log(conn, m, "farmer.update", "farmer", fid, {"village": f["village"], "collection_point_id": f["point"]},
                        {"village": village or f["village"], "collection_point_id": point or f["point"]})
    return {"ok": True}


# ---------------------------------------------------------------- collection points and agents (the admin code, own FPO only)

@router.get("/fpo/places")
async def places(m: dict = Depends(manager)):
    p = await db.pool.fetch("""SELECT id::text, name, district_code, ST_Y(geog::geometry) AS lat, ST_X(geog::geometry) AS lon
                               FROM collection_points WHERE fpo_id = $1::uuid ORDER BY name""", m["fpo"])
    a = await db.pool.fetch("SELECT id::text, name, phone, active FROM agents WHERE fpo_id = $1::uuid ORDER BY name", m["fpo"])
    return {"points": [dict(r) for r in p], "agents": [dict(r) for r in a]}


@router.post("/fpo/points")
async def point_create(body: dict, m: dict = Depends(manager)):
    return await adm.point_create({**body, "fpo_id": m["fpo"]}, m)


@router.put("/fpo/points/{pid}")
async def point_update(pid: str, body: dict, m: dict = Depends(manager)):
    await _own("collection_points", pid, m["fpo"])
    return await adm.point_update(pid, body, m)


@router.post("/fpo/agents")
async def agent_create(body: dict, m: dict = Depends(manager)):
    return await adm.agent_create({**body, "fpo_id": m["fpo"]}, m)


@router.post("/fpo/agents/{aid}/{action}")
async def agent_action(aid: str, action: str, m: dict = Depends(manager)):
    fn = {"reset-pin": adm.agent_reset_pin, "activate": adm.agent_activate, "deactivate": adm.agent_deactivate}.get(action)
    if not fn:
        raise ApiError(404, "NOT_FOUND")
    await _own("agents", aid, m["fpo"])
    return await fn(aid, m)


# ---------------------------------------------------------------- stock, demand, reports

@router.get("/fpo/stock")
async def stock(m: dict = Depends(manager)):
    """Where the members' produce is now: listed and pooling, in auction, sold and waiting for pickup, or in storage."""
    rows = await db.pool.fetch("""
        SELECT cp.name AS point, cr.name_en AS crop,
               CASE WHEN s.listing_id IS NOT NULL THEN 'IN_STORAGE'
                    WHEN c.status IN ('OPEN','NO_BID','FAILED') THEN 'POOLING' WHEN c.status = 'READY' THEN 'TO_VERIFY'
                    WHEN c.status IN ('BIDDING','CONFIRMING') THEN 'AUCTION' ELSE 'SOLD_AWAITING_PICKUP' END AS stage,
               sum(l.qty_qtl) AS qty, count(*) AS lots
        FROM listings l JOIN clusters c ON c.id = l.cluster_id JOIN collection_points cp ON cp.id = c.collection_point_id
        JOIN crops cr ON cr.code = l.crop_code
        LEFT JOIN storage_lots s ON s.listing_id = l.id AND s.status IN ('BOOKED','DEPOSITED')
        WHERE cp.fpo_id = $1::uuid AND l.status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')
        GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", m["fpo"])
    return {"stock": [{**dict(r), "qty": float(r["qty"])} for r in rows]}


# ---------------------------------------------------------------- the keypad crop menu

async def _menu_rows(fpo: str, month: int) -> list[str]:
    rows = await db.pool.fetch("SELECT crop_code FROM fpo_crop_menu WHERE fpo_id = $1::uuid AND month = $2 ORDER BY rank", fpo, month)
    return [r["crop_code"] for r in rows]


@router.get("/fpo/crop-menu")
async def crop_menu(month: int = 0, m: dict = Depends(manager)):
    """This FPO's list for a month (0 = every month), with the automatic district ranking shown beside it."""
    if not 0 <= month <= 12:
        raise ApiError(422, "INVALID", message="Choose a month.")
    auto = await db.pool.fetch("SELECT crop_code FROM crop_calendar WHERE district_code = $1 AND month = $2 ORDER BY rank, crop_code",
                               m["district"], month or date.today().month)
    crops = await db.pool.fetch("SELECT code, name_en AS name FROM crops ORDER BY name_en")
    return {"month": month, "crops": await _menu_rows(m["fpo"], month), "automatic": [r["crop_code"] for r in auto][:10],
            "all": [dict(r) for r in crops]}


@router.put("/fpo/crop-menu")
async def set_crop_menu(body: dict, m: dict = Depends(manager)):
    """Set the order members hear on the phone. An empty list goes back to the automatic one."""
    month, crops = body.get("month"), body.get("crops")
    if type(month) is not int or not 0 <= month <= 12 or not isinstance(crops, list) or not all(isinstance(c, str) for c in crops):
        raise ApiError(422, "INVALID", message="Choose a month and a list of crops.")
    if crops and not 3 <= len(crops) <= 10 or len(set(crops)) != len(crops):
        raise ApiError(422, "INVALID", message="Choose 3 to 10 different crops, or none for the automatic list.")
    if crops and await db.pool.fetchval("SELECT count(*) FROM crops WHERE code = ANY($1::text[])", crops) != len(crops):
        raise ApiError(422, "INVALID", message="Unknown crop.")
    before = await _menu_rows(m["fpo"], month)
    async with db.pool.acquire() as conn, conn.transaction():
        await conn.execute("DELETE FROM fpo_crop_menu WHERE fpo_id = $1::uuid AND month = $2", m["fpo"], month)
        await conn.executemany("INSERT INTO fpo_crop_menu (fpo_id, month, crop_code, rank) VALUES ($1::uuid, $2, $3, $4)",
                               [(m["fpo"], month, c, i) for i, c in enumerate(crops, start=1)])
        await audit.log(conn, m, "fpo.crop_menu", "fpo", m["fpo"], {"month": month, "crops": before}, {"month": month, "crops": crops})
    return {"month": month, "crops": crops}


@router.get("/fpo/demand")
async def demand(m: dict = Depends(manager)):
    return {"requirements": await requirements.open_list(db.pool, None, True, m["district"])}


@router.get("/fpo/reports")
async def reports(m: dict = Depends(manager)):
    """By month of pickup. mandi_value uses the fair price quoted when each lot was listed; only lots with one are compared."""
    rows = await db.pool.fetch("""
        SELECT to_char(d.picked_up_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM') AS month, count(DISTINCT d.id) AS deals,
               count(DISTINCT l.farmer_id) AS farmers, sum(dl.actual_qtl) AS qty, sum(dl.actual_qtl * d.price_per_qtl) AS farmer_value,
               sum(dl.actual_qtl * d.price_per_qtl) FILTER (WHERE l.afpp_at_listing IS NOT NULL) AS compared_value,
               sum(dl.actual_qtl * l.afpp_at_listing) AS mandi_value
        FROM deals d JOIN clusters c ON c.id = d.cluster_id JOIN collection_points cp ON cp.id = c.collection_point_id
        JOIN deal_lots dl ON dl.deal_id = d.id JOIN listings l ON l.id = dl.listing_id
        WHERE cp.fpo_id = $1::uuid AND d.status = 'PICKED_UP' AND dl.actual_qtl > 0
        GROUP BY 1 ORDER BY 1 DESC LIMIT 24""", m["fpo"])
    fees = await db.pool.fetch("""
        SELECT g.entry, g.status, sum(g.amount) AS total FROM ledger g JOIN deals d ON d.id = g.deal_id
        JOIN clusters c ON c.id = d.cluster_id JOIN collection_points cp ON cp.id = c.collection_point_id
        WHERE cp.fpo_id = $1::uuid AND g.status <> 'VOID' GROUP BY 1, 2 ORDER BY 1, 2""", m["fpo"])
    num = lambda r: {k: float(v) if isinstance(v, Decimal) else v for k, v in dict(r).items()}
    return {"months": [num(r) for r in rows], "fees": [num(r) for r in fees]}


# ---------------------------------------------------------------- settlement

_LOTS = """
    SELECT d.id::text AS deal_id, c.code AS cluster_code, cr.name_en AS crop, d.status, d.price_per_qtl, d.payment_ref,
           l.id::text AS listing_id, f.name AS farmer, f.village, f.phone, dl.actual_qtl,
           round(dl.actual_qtl * d.price_per_qtl, 2) AS amount, p.paid_at, p.reference
    FROM deals d JOIN clusters c ON c.id = d.cluster_id JOIN crops cr ON cr.code = c.crop_code
    JOIN collection_points cp ON cp.id = c.collection_point_id
    JOIN deal_lots dl ON dl.deal_id = d.id JOIN listings l ON l.id = dl.listing_id JOIN farmers f ON f.id = l.farmer_id
    LEFT JOIN farmer_payouts p ON p.deal_id = d.id AND p.listing_id = l.id
    WHERE cp.fpo_id = $1::uuid AND d.status <> 'CANCELLED' AND ($2::uuid IS NULL OR d.id = $2::uuid)
    ORDER BY d.created_at DESC, f.name"""


async def _lots(fpo: str, deal: str | None):
    try:
        return await db.pool.fetch(_LOTS, fpo, str(uuid.UUID(deal)) if deal else None)
    except ValueError:
        raise ApiError(404, "NOT_FOUND")


@router.get("/fpo/settlements")
async def settlements(m: dict = Depends(manager)):
    """Each deal with each farmer's share by weighed quantity. Shares can be paid once the lots are weighed (PICKED_UP)."""
    deals: dict[str, dict] = {}
    for r in await _lots(m["fpo"], None):
        d = deals.setdefault(r["deal_id"], {"id": r["deal_id"], "cluster_code": r["cluster_code"], "crop": r["crop"],
                                            "status": r["status"], "price_per_qtl": float(r["price_per_qtl"]),
                                            "payment_ref": r["payment_ref"], "payable": r["status"] == "PICKED_UP", "lots": []})
        d["lots"].append({"listing_id": r["listing_id"], "farmer": r["farmer"], "village": r["village"], "phone": mask(r["phone"]),
                          "actual_qtl": None if r["actual_qtl"] is None else float(r["actual_qtl"]),
                          "amount": None if r["amount"] is None else float(r["amount"]),
                          "paid_at": r["paid_at"].isoformat() if r["paid_at"] else None, "reference": r["reference"]})
    return {"deals": list(deals.values())}


@router.post("/fpo/settlements/{deal_id}/lots/{listing_id}/paid")
async def mark_paid(deal_id: str, listing_id: str, body: dict, m: dict = Depends(manager)):
    reference = " ".join(str(body.get("reference", "")).split())[:100] or None
    rows = [r for r in await _lots(m["fpo"], deal_id) if r["listing_id"] == listing_id]
    if not rows:
        raise ApiError(404, "NOT_FOUND")
    r = rows[0]
    if r["status"] != "PICKED_UP" or r["amount"] is None:
        raise ApiError(409, "NOT_WEIGHED", message="Pay after the pickup is weighed.")
    async with db.pool.acquire() as conn, conn.transaction():
        done = await conn.fetchval("""INSERT INTO farmer_payouts (deal_id, listing_id, amount, reference, marked_by)
            VALUES ($1::uuid, $2::uuid, $3, $4, $5::uuid) ON CONFLICT DO NOTHING RETURNING 1""",
                                   deal_id, listing_id, r["amount"], reference, m["sub"])
        if not done:
            raise ApiError(409, "ALREADY_PAID")
        await audit.log(conn, m, "farmer.payout", "deal", deal_id, None,
                        {"listing_id": listing_id, "amount": float(r["amount"]), "reference": reference})
    return {"ok": True}


def _cell(v):
    """A spreadsheet must not run a farmer's name as a formula."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


@router.get("/fpo/settlements/{deal_id}/export.csv")
async def export(deal_id: str, m: dict = Depends(manager)):
    """The list for the bank: name, village, phone, weight, amount, and whether already paid."""
    rows = await _lots(m["fpo"], deal_id)
    if not rows:
        raise ApiError(404, "NOT_FOUND")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["farmer", "village", "phone", "crop", "weighed_qtl", "price_per_qtl", "amount", "paid_at", "reference"])
    for r in rows:
        w.writerow([_cell(r["farmer"]), _cell(r["village"]), r["phone"][-10:], r["crop"], r["actual_qtl"], r["price_per_qtl"], r["amount"],
                    r["paid_at"].isoformat() if r["paid_at"] else "", _cell(r["reference"])])
    async with db.pool.acquire() as conn:
        await audit.log(conn, m, "fpo.export", "deal", deal_id, None, {"rows": len(rows)})
    return Response(out.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="settlement.csv"'})
