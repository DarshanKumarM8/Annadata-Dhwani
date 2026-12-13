"""A buyer's watches (Phase 7, the buyer map). Owner: Darshan.

Only the watch is stored. The buyer's screen matches it against the live clusters it already receives, so nothing is sent
by SMS or call and nothing costs money.
"""
import uuid

import asyncpg
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from .. import db
from .auth import ApiError, require

router = APIRouter(prefix="/api")
MAX_WATCHES = 20


def _buyer(who: dict) -> str:
    if who["role"] == "admin":
        raise ApiError(403, "FORBIDDEN")
    return who["sub"]


@router.get("/watches")
async def watches(who: dict = Depends(require("buyer"))):
    rows = await db.pool.fetch("""SELECT w.id::text, w.crop_code, c.name_en AS crop_name, w.district_code, d.name AS district, w.state
        FROM buyer_watches w JOIN crops c ON c.code = w.crop_code LEFT JOIN districts d ON d.code = w.district_code
        WHERE w.buyer_id = $1::uuid ORDER BY w.created_at""", _buyer(who))
    return {"watches": [dict(r) for r in rows]}


@router.post("/watches")
async def watch(body: dict, who: dict = Depends(require("buyer"))):
    buyer = _buyer(who)
    crop, district, state = str(body.get("crop") or ""), body.get("district_code") or None, body.get("state") or None
    if district:
        state = None                                                      # a district already says which state
    async with db.pool.acquire() as conn, conn.transaction():
        await conn.fetchrow("SELECT 1 FROM buyers WHERE id = $1::uuid FOR UPDATE", buyer)
        if state and not await conn.fetchval("SELECT 1 FROM districts WHERE state = $1 LIMIT 1", str(state)):
            raise ApiError(422, "UNKNOWN_STATE")
        if await conn.fetchval("SELECT count(*) FROM buyer_watches WHERE buyer_id = $1::uuid", buyer) >= MAX_WATCHES:
            raise ApiError(409, "TOO_MANY", max=MAX_WATCHES)
        try:
            async with conn.transaction():
                wid = await conn.fetchval("""INSERT INTO buyer_watches (buyer_id, crop_code, district_code, state)
                    VALUES ($1::uuid, $2, $3, $4) RETURNING id::text""", buyer, crop, district, state)
        except asyncpg.UniqueViolationError:
            raise ApiError(409, "ALREADY_WATCHING")
        except asyncpg.ForeignKeyViolationError:
            raise ApiError(422, "UNKNOWN_CROP_OR_DISTRICT")
    return JSONResponse({"id": wid}, status_code=201)


@router.post("/watches/{wid}/remove")
async def unwatch(wid: str, who: dict = Depends(require("buyer"))):
    buyer = _buyer(who)
    try:
        uuid.UUID(wid)
    except ValueError:
        raise ApiError(404, "NOT_FOUND")
    if not await db.pool.fetchval("DELETE FROM buyer_watches WHERE id = $1::uuid AND buyer_id = $2::uuid RETURNING 1", wid, buyer):
        raise ApiError(404, "NOT_FOUND")
    return {"ok": True}
