"""FPO agent endpoints: login, tasks, verification, triage, payment confirmation (contract C4). Owner: Darshan."""
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg
import bcrypt
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from .. import cache, db
from ..config import settings
from ..telephony import base as telephony
from ..services import deals as deal_svc
from ..services import events, helper, limits, requirements, storage, urgency, views
from .auth import ApiError, make_token, require

MAX_CAPTURE_AGE, MAX_OFFLINE_AGE = timedelta(minutes=10), timedelta(hours=12)
router = APIRouter(prefix="/api")
log = logging.getLogger("agent")
MAX_PHOTO = 2 * 1024 * 1024


@router.post("/auth/agent/login")
async def agent_login(body: dict, request: Request = None):
    phone, pin = str(body.get("phone", "")).strip(), str(body.get("pin", ""))
    if not phone or not pin:
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    if request and await limits.ip_blocked(request):
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    key = f"rl:login:{phone}"
    if int(await cache.redis.get(key) or 0) >= 5:
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    a = await db.pool.fetchrow("SELECT id, name, fpo_id, pin_hash FROM agents WHERE phone = $1 AND active", phone)
    ok = bool(a) and await asyncio.to_thread(bcrypt.checkpw, pin.encode(), a["pin_hash"].encode())
    if not ok:
        if request:
            await limits.ip_failed(request)
        if await cache.redis.incr(key) == 1:
            await cache.redis.expire(key, 900)
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    await cache.redis.delete(key)
    return {"token": make_token(str(a["id"]), "agent"),
            "agent": {"id": str(a["id"]), "name": a["name"], "fpo_id": str(a["fpo_id"])}}


async def _fpo(agent_id: str):
    f = await db.pool.fetchval("SELECT fpo_id FROM agents WHERE id = $1::uuid", agent_id)
    if not f:
        raise ApiError(403, "FORBIDDEN")
    return f


@router.get("/agent/tasks")
async def tasks(who: dict = Depends(require("agent"))):
    fpo = await _fpo(who["sub"])
    async with db.pool.acquire() as conn:
        verify = await views.cluster_list(conn, ["READY"], None, None, fpo)
        tickets = await helper.tickets_for(conn, fpo, who["sub"])
        deals = await conn.fetch("""
            SELECT d.id::text, c.code AS cluster_code, d.status, d.qty_qtl, d.gross_value
            FROM deals d JOIN clusters c ON c.id = d.cluster_id
            JOIN collection_points cp ON cp.id = c.collection_point_id
            WHERE cp.fpo_id = $1 AND d.status IN ('CONFIRMED','PAYMENT_REPORTED','PAID') ORDER BY d.created_at""", fpo)
    return {"verify": verify,
            "tickets": tickets,
            "deals": [{"id": d["id"], "cluster_code": d["cluster_code"], "status": d["status"],
                       "qty_qtl": float(d["qty_qtl"]), "gross_value": float(d["gross_value"])} for d in deals]}


@router.post("/agent/clusters/{cid}/verification")
async def verification(cid: str, photo: UploadFile = File(...), grade: str = Form(...), lat: float = Form(...),
                       lon: float = Form(...), accuracy_m: float = Form(...), captured_at: str = Form(...),
                       moisture_pct: float | None = Form(default=None), who: dict = Depends(require("agent"))):
    return await verify_capture(cid, photo, grade, lat, lon, accuracy_m, captured_at, moisture_pct, who)


async def verify_capture(cid, photo, grade, lat, lon, accuracy_m, captured_at, moisture_pct, who, max_age=MAX_CAPTURE_AGE):
    """The checks and the change. `max_age` is longer only for a capture that waited on the phone for a network."""
    if grade not in ("A", "B", "C", "REJECT"):
        raise ApiError(422, "BAD_GRADE")
    if accuracy_m > 200:
        raise ApiError(422, "LOW_ACCURACY")
    try:
        cap = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        if cap.tzinfo is None:
            cap = cap.replace(tzinfo=timezone.utc)
    except ValueError:
        raise ApiError(422, "BAD_CAPTURED_AT")
    now = datetime.now(timezone.utc)
    if now - cap > max_age or cap - now > timedelta(minutes=2):
        raise ApiError(422, "STALE_CAPTURE")
    if not (photo.content_type or "").startswith("image/"):
        raise ApiError(422, "BAD_PHOTO")
    data = await photo.read(MAX_PHOTO + 1)
    if len(data) > MAX_PHOTO:
        raise ApiError(413, "PHOTO_TOO_LARGE")
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
        raise ApiError(422, "BAD_PHOTO")                       # not a JPEG, PNG or WebP (a web page or script must never be stored)
    fpo = await _fpo(who["sub"])
    seqs: list[int] = []
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            c = await conn.fetchrow("""SELECT c.id, c.status, cp.fpo_id,
                    ST_Distance(cp.geog, ST_SetSRID(ST_MakePoint($2, $3), 4326)::geography) AS dist
                    FROM clusters c JOIN collection_points cp ON cp.id = c.collection_point_id
                    WHERE c.id = $1::uuid FOR UPDATE OF c""", cid, lon, lat)
            if not c:
                raise ApiError(404, "NOT_FOUND")
            if c["fpo_id"] != fpo:
                raise ApiError(403, "FORBIDDEN")
            if c["status"] != "READY":
                raise ApiError(409, "ALREADY_VERIFIED" if c["status"] != "OPEN" else "NOT_READY")
            if c["dist"] > settings.verify_radius_m:
                raise ApiError(422, "TOO_FAR", distance_m=round(c["dist"]), radius_m=settings.verify_radius_m)
            name = f"{uuid.uuid4().hex}.jpg"
            if grade == "REJECT":
                status = "OPEN"                           # sample failed: cluster keeps collecting
            else:
                status = "BIDDING"
                settings.media_dir.joinpath("v").mkdir(parents=True, exist_ok=True)
                (settings.media_dir / "v" / name).write_bytes(data)
                await conn.execute("""INSERT INTO verifications (cluster_id, agent_id, grade, moisture_pct, photo_path,
                        geog, accuracy_m, distance_m, captured_at)
                        VALUES ($1, $2::uuid, $3, $4, $5, ST_SetSRID(ST_MakePoint($6, $7), 4326)::geography, $8, $9, $10)""",
                                   c["id"], who["sub"], grade, moisture_pct, name, lon, lat, accuracy_m, c["dist"], cap)
            ends = await conn.fetchval("""UPDATE clusters SET status = $2, grade = $3, version = version + 1,
                    bidding_ends_at = CASE WHEN $2 = 'BIDDING' THEN now() + $4 ELSE NULL END, updated_at = now()
                    WHERE id = $1 RETURNING bidding_ends_at""", c["id"], status,
                                       None if grade == "REJECT" else grade, await urgency.window_for(conn, c["id"]))
            seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, c["id"])))
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    await events.publish(seqs)
    if status == "BIDDING":
        try:
            await requirements.match_cluster(db.pool, cid)     # a buyer's standing requirement bids at once
        except Exception:
            log.exception("requirement bid failed")            # the scheduler tries again within seconds
    return JSONResponse({"cluster_id": cid, "status": status, "bidding_ends_at": ends.isoformat() if ends else None},
                        status_code=201)


@router.get("/agent/crops")
async def agent_crops(who: dict = Depends(require("agent"))):
    """Crops an agent can list for a farmer, with the limits the phone enforces."""
    rows = await db.pool.fetch("SELECT code, name_en, max_listing_qtl, min_price, max_price FROM crops ORDER BY name_en")
    return {"crops": [{"code": r["code"], "name": r["name_en"], "max_qtl": min(int(r["max_listing_qtl"]), 50),
                       "min_price": float(r["min_price"]), "max_price": float(r["max_price"])} for r in rows]}


@router.post("/agent/triage/{tid}/claim")
async def claim(tid: str, who: dict = Depends(require("agent"))):
    return await helper.claim(db.pool, tid, who["sub"], await _fpo(who["sub"]))


async def _place_bridge(agent_phone: str, farmer_phone: str, tid: str) -> str | None:
    """Returns 'exotel' when the real masked call was placed, 'simulated' when the simulator is in use (nothing rings), None on failure.
    A made-up demo number, or one outside TEAM_PHONES while a whitelist is set, is never dialled."""
    provider = telephony.get_provider(agent_phone)
    if getattr(provider, "name", "") != "exotel":
        return "simulated"
    for n in (agent_phone, farmer_phone):
        if n[-10:].startswith("980000") or (settings.team_phones and n[-10:] not in settings.team_phones):
            return "simulated"
    return "exotel" if await provider.bridge(agent_phone, farmer_phone, tid) else None


@router.get("/agent/triage/{tid}/recording")
async def recording(tid: str, who: dict = Depends(require("agent"))):
    """The crop name the farmer spoke. Only for the agent who claimed the ticket."""
    data, mime = await helper.recording_for(db.pool, tid, who["sub"], await _fpo(who["sub"]))
    return Response(data, media_type=mime, headers={"Cache-Control": "no-store"})


@router.post("/agent/triage/{tid}/bridge")
async def bridge(tid: str, who: dict = Depends(require("agent"))):
    """Masked call between the agent and the farmer. Shows the 2-digit code once (the farmer was told it on the IVR: it proves who is
    calling), and starts the call. A second try is 409 CODE_USED; after 24 hours 409 CODE_EXPIRED. The ticket stays open until resolved."""
    return await helper.start_bridge(db.pool, tid, who["sub"], await _fpo(who["sub"]), _place_bridge)


@router.post("/agent/triage/{tid}/resolve")
async def resolve(tid: str, body: dict, who: dict = Depends(require("agent"))):
    return await helper.resolve(db.pool, tid, who["sub"], await _fpo(who["sub"]), str(body.get("reason", "")), str(body.get("note", "")))


@router.post("/agent/triage/{tid}/proxy-listing", status_code=201)
async def proxy_listing(tid: str, body: dict, who: dict = Depends(require("agent"))):
    return await helper.proxy_listing(db.pool, tid, who["sub"], await _fpo(who["sub"]), str(body.get("crop_code", "")),
                                      body.get("qty_qtl"), body.get("ask_price"))


@router.post("/agent/deals/{did}/payment-confirmed")
async def payment_confirmed(did: str, who: dict = Depends(require("agent"))):
    fpo = await _fpo(who["sub"])
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            d = await conn.fetchrow("""UPDATE deals d SET status = 'PAID', paid_at = now(), updated_at = now()
                FROM clusters c, collection_points cp
                WHERE d.id = $1::uuid AND c.id = d.cluster_id AND cp.id = c.collection_point_id AND cp.fpo_id = $2
                  AND d.status = 'PAYMENT_REPORTED' RETURNING d.buyer_id::text""", did, fpo)
            if not d:
                cur = await conn.fetchval("SELECT status FROM deals WHERE id = $1::uuid", did)
                if cur == "PAID":
                    return {"status": "PAID"}
                raise ApiError(404 if cur is None else 409, "NOT_FOUND" if cur is None else "PAYMENT_NOT_REPORTED")
            s1 = await events.emit(conn, "deal.updated", {"deal_id": did, "status": "PAID", "for_buyer": d["buyer_id"]},
                                   "buyer")
            s2 = await events.emit(conn, "deal.updated", {"deal_id": did, "status": "PAID"}, "agent")
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    await events.publish([s1, s2])
    return {"status": "PAID"}


DEAL_SQL = """
SELECT d.id::text, c.code AS cluster_code, cr.name_en AS crop_name, cp.name AS cp_name, d.status, d.qty_qtl, d.price_per_qtl,
       d.gross_value, d.platform_fee, d.pickup_by, d.payment_ref, d.created_at, d.picked_up_at, d.dispute_note,
       d.cancel_reason, b.org_name AS buyer_name,
       (d.status IN ('CONFIRMED','PAYMENT_REPORTED','PAID') AND d.pickup_by < current_date) AS overdue
FROM deals d JOIN clusters c ON c.id = d.cluster_id JOIN crops cr ON cr.code = c.crop_code
JOIN collection_points cp ON cp.id = c.collection_point_id JOIN buyers b ON b.id = d.buyer_id
"""


def _deal(r) -> dict:
    return {"id": r["id"], "cluster_code": r["cluster_code"], "crop_name": r["crop_name"], "collection_point": r["cp_name"],
            "status": r["status"], "qty_qtl": float(r["qty_qtl"]), "price_per_qtl": float(r["price_per_qtl"]),
            "gross_value": float(r["gross_value"]), "platform_fee": float(r["platform_fee"]),
            "pickup_by": r["pickup_by"].isoformat(), "payment_ref": r["payment_ref"], "buyer_name": r["buyer_name"],
            "overdue": r["overdue"], "created_at": r["created_at"].isoformat(),
            "picked_up_at": r["picked_up_at"].isoformat() if r["picked_up_at"] else None,
            "dispute_note": r["dispute_note"], "cancel_reason": r["cancel_reason"]}


@router.get("/agent/deals")
async def agent_deals(history: bool = False, who: dict = Depends(require("agent"))):
    """Open deals (default) or finished ones (history=true) for this FPO's pickup points. `overdue` = past pickup_by."""
    fpo = await _fpo(who["sub"])
    states = ["PICKED_UP", "CANCELLED", "DISPUTED"] if history else ["CONFIRMED", "PAYMENT_REPORTED", "PAID", "DISPUTED"]
    rows = await db.pool.fetch(DEAL_SQL + " WHERE cp.fpo_id = $1 AND d.status = ANY($2) ORDER BY d.created_at DESC LIMIT 200",
                               fpo, states)
    return {"deals": [_deal(r) for r in rows]}


@router.get("/agent/deals/{did}")
async def agent_deal(did: str, who: dict = Depends(require("agent"))):
    fpo = await _fpo(who["sub"])
    try:
        r = await db.pool.fetchrow(DEAL_SQL + " WHERE d.id = $1::uuid AND cp.fpo_id = $2", did, fpo)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    if not r:
        raise ApiError(404, "NOT_FOUND")
    async with db.pool.acquire() as conn:
        return {**_deal(r), "lots": await deal_svc.lots(conn, did)}


@router.post("/agent/deals/{did}/pickup")
async def agent_pickup(did: str, body: dict, who: dict = Depends(require("agent"))):
    return await deal_svc.pickup(db.pool, did, await _fpo(who["sub"]), body.get("weights") or [])


@router.post("/agent/deals/{did}/no-show")
async def agent_no_show(did: str, body: dict | None = None, who: dict = Depends(require("agent"))):
    return await deal_svc.no_show(db.pool, did, await _fpo(who["sub"]), str((body or {}).get("reason", "")))


@router.post("/agent/deals/{did}/dispute")
async def agent_dispute(did: str, body: dict, who: dict = Depends(require("agent"))):
    return await deal_svc.dispute(db.pool, did, await _fpo(who["sub"]), str(body.get("note", "")))


@router.post("/agent/storage")
async def agent_store(body: dict, who: dict = Depends(require("agent"))):
    """The agent chooses "store" for a lot (D5.4). Only lots at this agent's FPO."""
    try:
        return await storage.book(db.pool, body.get("listing_id"), "AGENT", fpo_id=await _fpo(who["sub"]))
    except ValueError:
        raise ApiError(404, "NOT_FOUND")
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
