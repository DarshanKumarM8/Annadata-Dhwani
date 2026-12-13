"""Admin console API (role admin). Owner: Darshan. Every change writes an audit row in the same transaction.

Sections: buyers, farmers (+ CSV import, block, delete on request), FPOs and collection points, agents, crops and rules,
prices, deals and ledger, system, audit. Phone numbers are visible here in full and nowhere else.
"""
import asyncio
import csv
import io
import secrets
import time
from datetime import date

import asyncpg
import bcrypt
from fastapi import APIRouter, Depends
from fastapi.responses import Response

from .. import cache, db
from ..config import settings
from ..services import audit, errlog, pricing, realcalls, roster
from ..services.phones import normalise_phone
from .auth import ApiError, require

router = APIRouter(prefix="/api/admin")
admin = Depends(require("admin"))


def _v(v):
    if isinstance(v, (str, int, float, bool, dict, list)) or v is None:
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "as_tuple"):          # Decimal
        return float(v)
    return str(v)                       # uuid and anything else


def _j(r) -> dict:
    return {k: _v(v) for k, v in dict(r).items()}


async def _one(conn, sql: str, *a):
    r = await conn.fetchrow(sql, *a)
    if not r:
        raise ApiError(404, "NOT_FOUND")
    return _j(r)


# ---------------------------------------------------------------- buyers

@router.get("/buyers")
async def buyers(status: str | None = None, _: dict = admin):
    rows = await db.pool.fetch("""SELECT id, org_name, email, phone, license_no, status, strikes, status_note, created_at FROM buyers
                                  WHERE ($1::text IS NULL OR status = $1)
                                  ORDER BY (status = 'PENDING') DESC, created_at DESC""", status)
    return {"buyers": [_j(r) for r in rows]}


async def _buyer_change(bid: str, who: dict, action: str, allowed_from: tuple, to: str, reset_strikes: bool, note: str | None):
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            b = await conn.fetchrow("SELECT status, strikes FROM buyers WHERE id = $1::uuid FOR UPDATE", bid)
            if not b:
                raise ApiError(404, "NOT_FOUND")
            if b["status"] not in allowed_from:
                raise ApiError(409, "BAD_STATE", current=b["status"])
            await conn.execute("""UPDATE buyers SET status = $2, strikes = CASE WHEN $3 THEN 0 ELSE strikes END,
                                  status_note = COALESCE($4, status_note) WHERE id = $1::uuid""", bid, to, reset_strikes, note)
            await audit.log(conn, who, action, "buyer", bid, {"status": b["status"], "strikes": b["strikes"]},
                            {"status": to, "strikes": 0 if reset_strikes else b["strikes"], "note": note})
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    return {"status": to}


@router.post("/buyers/{bid}/approve")
async def buyer_approve(bid: str, body: dict | None = None, who: dict = admin):
    return await _buyer_change(bid, who, "buyer.approve", ("PENDING",), "APPROVED", False, (body or {}).get("note"))


@router.post("/buyers/{bid}/suspend")
async def buyer_suspend(bid: str, body: dict | None = None, who: dict = admin):
    return await _buyer_change(bid, who, "buyer.suspend", ("PENDING", "APPROVED"), "SUSPENDED", False, (body or {}).get("note"))


@router.post("/buyers/{bid}/reinstate")
async def buyer_reinstate(bid: str, body: dict | None = None, who: dict = admin):
    """Back to APPROVED with the strikes reset to zero."""
    return await _buyer_change(bid, who, "buyer.reinstate", ("SUSPENDED",), "APPROVED", True, (body or {}).get("note"))


# ---------------------------------------------------------------- farmers

@router.get("/farmers")
async def farmers(q: str = "", status: str | None = None, limit: int = 100, _: dict = admin):
    like = f"%{q.strip()}%"
    rows = await db.pool.fetch("""
        SELECT f.id, f.name, f.phone, f.village, f.status, f.lang, (f.consent_at IS NOT NULL) AS consented, f.consent_at,
               f.id_verification, f.location_source, (f.farmer_id_no IS NOT NULL) AS has_id, fp.name AS fpo_name, f.created_at
        FROM farmers f JOIN fpos fp ON fp.id = f.fpo_id
        WHERE ($1 = '%%' OR f.name ILIKE $1 OR f.village ILIKE $1 OR f.phone LIKE $1)
          AND ($2::text IS NULL OR f.status = $2) AND f.deleted_at IS NULL
        ORDER BY f.created_at DESC LIMIT $3""", like, status, max(1, min(limit, 500)))
    return {"farmers": [_j(r) for r in rows]}


async def _farmer_status(fid: str, who: dict, to: str, action: str):
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            f = await conn.fetchrow("SELECT status, deleted_at FROM farmers WHERE id = $1::uuid FOR UPDATE", fid)
            if not f or f["deleted_at"]:
                raise ApiError(404, "NOT_FOUND")
            await conn.execute("UPDATE farmers SET status = $2 WHERE id = $1::uuid", fid, to)
            await audit.log(conn, who, action, "farmer", fid, {"status": f["status"]}, {"status": to})
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    return {"status": to}


@router.post("/farmers/{fid}/block")
async def farmer_block(fid: str, who: dict = admin):
    return await _farmer_status(fid, who, "BLOCKED", "farmer.block")


@router.post("/farmers/{fid}/unblock")
async def farmer_unblock(fid: str, who: dict = admin):
    return await _farmer_status(fid, who, "ACTIVE", "farmer.unblock")


@router.post("/farmers/{fid}/delete")
async def farmer_delete(fid: str, who: dict = admin):
    """Deletion on the farmer's request (D3.4): anonymise, block, withdraw live lots, keep the trade records."""
    try:
        return await roster.delete_farmer(db.pool, who, fid)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")


@router.post("/farmers/import")
async def farmers_import(body: dict, who: dict = admin):
    """Body: {"csv": "<file text>", "apply": false}. Preview (apply=false) writes nothing and reports each bad row."""
    try:
        return await roster.import_csv(db.pool, who, str(body.get("csv", "")), bool(body.get("apply", False)))
    except ValueError as e:
        raise ApiError(422, "BAD_FILE", message=str(e))


# ---------------------------------------------------------------- FPOs and collection points

@router.get("/fpos")
async def fpos(_: dict = admin):
    f = await db.pool.fetch("SELECT id, name, district_code, payee_details FROM fpos ORDER BY name")
    c = await db.pool.fetch("""SELECT id, fpo_id, name, district_code, ST_Y(geog::geometry) AS lat, ST_X(geog::geometry) AS lon
                               FROM collection_points ORDER BY name""")
    d = await db.pool.fetch("SELECT code, name FROM districts ORDER BY name")
    return {"fpos": [{**_j(x), "points": [_j(p) for p in c if p["fpo_id"] == x["id"]]} for x in f], "districts": [_j(x) for x in d]}


@router.post("/fpos")
async def fpo_create(body: dict, who: dict = admin):
    name, district = " ".join(str(body.get("name", "")).split()), str(body.get("district_code", ""))
    if len(name) < 2:
        raise ApiError(422, "INVALID", message="Enter the FPO name.")
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            row = await _one(conn, "INSERT INTO fpos (name, district_code, payee_details) VALUES ($1, $2, $3) RETURNING id, name, district_code, payee_details",
                             name, district, (body.get("payee_details") or None))
            await audit.log(conn, who, "fpo.create", "fpo", row["id"], None, row)
    except asyncpg.ForeignKeyViolationError:
        raise ApiError(422, "INVALID", message="Unknown district.")
    return row


@router.put("/fpos/{fid}")
async def fpo_update(fid: str, body: dict, who: dict = admin):
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            before = await _one(conn, "SELECT id, name, district_code, payee_details FROM fpos WHERE id = $1::uuid FOR UPDATE", fid)
            row = await _one(conn, """UPDATE fpos SET name = COALESCE($2, name), payee_details = COALESCE($3, payee_details)
                                      WHERE id = $1::uuid RETURNING id, name, district_code, payee_details""",
                             fid, (" ".join(str(body["name"]).split()) if body.get("name") else None), body.get("payee_details"))
            await audit.log(conn, who, "fpo.update", "fpo", fid, before, row)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    return row


def _point(body: dict):
    try:
        lat, lon = float(body["lat"]), float(body["lon"])
    except (KeyError, TypeError, ValueError):
        raise ApiError(422, "INVALID", message="Pick the location on the map.")
    if not (6 <= lat <= 38 and 68 <= lon <= 98):
        raise ApiError(422, "INVALID", message="That location is outside India.")
    return lat, lon


@router.post("/collection-points")
async def point_create(body: dict, who: dict = admin):
    lat, lon = _point(body)
    name = " ".join(str(body.get("name", "")).split())
    if len(name) < 2:
        raise ApiError(422, "INVALID", message="Enter the collection point name.")
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            d = await conn.fetchval("SELECT district_code FROM fpos WHERE id = $1::uuid", str(body.get("fpo_id", "")))
            if not d:
                raise ApiError(422, "INVALID", message="Unknown FPO.")
            row = await _one(conn, """INSERT INTO collection_points (fpo_id, name, district_code, geog)
                VALUES ($1::uuid, $2, $3, ST_SetSRID(ST_MakePoint($5::float8, $4::float8), 4326)::geography)
                RETURNING id, fpo_id, name, district_code, $4::float8 AS lat, $5::float8 AS lon""", str(body["fpo_id"]), name, d, lat, lon)
            await audit.log(conn, who, "collection_point.create", "collection_point", row["id"], None, row)
    except asyncpg.DataError:
        raise ApiError(422, "INVALID", message="Unknown FPO.")
    return row


@router.put("/collection-points/{pid}")
async def point_update(pid: str, body: dict, who: dict = admin):
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            before = await _one(conn, """SELECT id, fpo_id, name, district_code, ST_Y(geog::geometry) AS lat, ST_X(geog::geometry) AS lon
                                         FROM collection_points WHERE id = $1::uuid FOR UPDATE""", pid)
            lat, lon = (_point(body) if "lat" in body or "lon" in body else (before["lat"], before["lon"]))
            name = " ".join(str(body.get("name", before["name"])).split())
            row = await _one(conn, """UPDATE collection_points SET name = $2, geog = ST_SetSRID(ST_MakePoint($4::float8, $3::float8), 4326)::geography
                                      WHERE id = $1::uuid RETURNING id, fpo_id, name, district_code, $3::float8 AS lat, $4::float8 AS lon""",
                             pid, name, lat, lon)
            await audit.log(conn, who, "collection_point.update", "collection_point", pid, before, row)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    return row


# ---------------------------------------------------------------- agents

def _pin() -> str:
    return f"{secrets.randbelow(10000):04d}"


async def _hash(secret: str) -> str:
    return await asyncio.to_thread(lambda: bcrypt.hashpw(secret.encode(), bcrypt.gensalt(rounds=10)).decode())


@router.get("/agents")
async def agents(_: dict = admin):
    rows = await db.pool.fetch("""SELECT a.id, a.name, a.phone, a.active, a.fpo_id, f.name AS fpo_name FROM agents a JOIN fpos f ON f.id = a.fpo_id
                                  ORDER BY f.name, a.name""")
    return {"agents": [_j(r) for r in rows]}


@router.post("/agents")
async def agent_create(body: dict, who: dict = admin):
    """Creates an agent with a temporary PIN, shown once in this response (the database keeps only its hash)."""
    phone, name = normalise_phone(str(body.get("phone", ""))), " ".join(str(body.get("name", "")).split())
    if not phone or len(name) < 2:
        raise ApiError(422, "INVALID", message="Enter the agent's name and a valid mobile number.")
    pin = _pin()
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            row = await _one(conn, """INSERT INTO agents (fpo_id, name, phone, pin_hash) VALUES ($1::uuid, $2, $3, $4)
                                      RETURNING id, fpo_id, name, phone, active""", str(body.get("fpo_id", "")), name, phone, await _hash(pin))
            await audit.log(conn, who, "agent.create", "agent", row["id"], None, row)
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "PHONE_TAKEN", message="An agent with this number already exists.")
    except (asyncpg.ForeignKeyViolationError, asyncpg.DataError):
        raise ApiError(422, "INVALID", message="Unknown FPO.")
    return {**row, "temporary_pin": pin}


@router.post("/agents/{aid}/reset-pin")
async def agent_reset_pin(aid: str, who: dict = admin):
    pin = _pin()
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            row = await _one(conn, "UPDATE agents SET pin_hash = $2 WHERE id = $1::uuid RETURNING id, phone", aid, await _hash(pin))
            await audit.log(conn, who, "agent.reset_pin", "agent", aid)
        await cache.redis.delete(f"rl:login:{row['phone']}")          # a locked-out agent can sign in with the new PIN
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    return {"temporary_pin": pin}


async def _agent_active(aid: str, who: dict, active: bool):
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            await _one(conn, "UPDATE agents SET active = $2 WHERE id = $1::uuid RETURNING id", aid, active)
            await audit.log(conn, who, "agent.activate" if active else "agent.deactivate", "agent", aid, {"active": not active}, {"active": active})
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    return {"active": active}


@router.post("/agents/{aid}/deactivate")
async def agent_deactivate(aid: str, who: dict = admin):
    return await _agent_active(aid, who, False)


@router.post("/agents/{aid}/activate")
async def agent_activate(aid: str, who: dict = admin):
    return await _agent_active(aid, who, True)


# ---------------------------------------------------------------- FPO managers

def _password() -> str:
    return secrets.token_urlsafe(9)


@router.get("/fpo-managers")
async def fpo_managers(_: dict = admin):
    rows = await db.pool.fetch("""SELECT m.id, m.name, m.email, m.active, m.fpo_id, f.name AS fpo_name FROM fpo_managers m
                                  JOIN fpos f ON f.id = m.fpo_id ORDER BY f.name, m.name""")
    return {"managers": [_j(r) for r in rows]}


@router.post("/fpo-managers")
async def fpo_manager_create(body: dict, who: dict = admin):
    """Creates the FPO's manager with a temporary password, shown once (the database keeps only its hash)."""
    email = str(body.get("email", "")).strip().lower()
    name = " ".join(str(body.get("name", "")).split())
    if "@" not in email or len(name) < 2:
        raise ApiError(422, "INVALID", message="Enter the manager's name and email.")
    password = _password()
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            row = await _one(conn, """INSERT INTO fpo_managers (fpo_id, name, email, password_hash) VALUES ($1::uuid, $2, $3, $4)
                                      RETURNING id, fpo_id, name, email, active""", str(body.get("fpo_id", "")), name, email,
                             await _hash(password))
            await audit.log(conn, who, "fpo_manager.create", "fpo_manager", row["id"], None, row)
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "EMAIL_TAKEN", message="A manager with this email already exists.")
    except (asyncpg.ForeignKeyViolationError, asyncpg.DataError):
        raise ApiError(422, "INVALID", message="Unknown FPO.")
    return {**row, "temporary_password": password}


@router.post("/fpo-managers/{mid}/{action}")
async def fpo_manager_action(mid: str, action: str, who: dict = admin):
    if action not in ("reset-password", "activate", "deactivate"):
        raise ApiError(404, "NOT_FOUND")
    password = _password() if action == "reset-password" else None
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            if password:
                row = await _one(conn, "UPDATE fpo_managers SET password_hash = $2 WHERE id = $1::uuid RETURNING email",
                                 mid, await _hash(password))
            else:
                row = await _one(conn, "UPDATE fpo_managers SET active = $2 WHERE id = $1::uuid RETURNING email",
                                 mid, action == "activate")
            await audit.log(conn, who, f"fpo_manager.{action}", "fpo_manager", mid)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    if password:
        await cache.redis.delete(f"rl:login:fpo:{row['email']}")
        return {"temporary_password": password}
    return {"active": action == "activate"}


# ---------------------------------------------------------------- crops, rules, calendar

@router.get("/crops")
async def crops(_: dict = admin):
    rows = await db.pool.fetch("SELECT code, name_en, agmark_name, msp, max_listing_qtl, min_price, max_price FROM crops ORDER BY name_en")
    return {"crops": [_j(r) for r in rows]}


@router.put("/crops/{code}")
async def crop_update(code: str, body: dict, who: dict = admin):
    async with db.pool.acquire() as conn, conn.transaction():
        before = await _one(conn, "SELECT code, msp, max_listing_qtl, min_price, max_price, agmark_name FROM crops WHERE code = $1 FOR UPDATE", code)
        merged = dict(before)
        try:
            for k in ("max_listing_qtl", "min_price", "max_price"):
                if body.get(k) not in (None, ""):
                    merged[k] = float(body[k])
            if "msp" in body:
                merged["msp"] = float(body["msp"]) if body["msp"] not in (None, "") else None
        except (TypeError, ValueError):
            raise ApiError(422, "INVALID", message="Prices and quantities must be numbers.")
        if not 0 < merged["min_price"] < merged["max_price"]:
            raise ApiError(422, "INVALID", message="The lowest price must be above zero and below the highest price.")
        if not 0 < merged["max_listing_qtl"] <= 50:
            raise ApiError(422, "INVALID", message="The largest lot must be between 1 and 50 quintals (the recorded number prompts stop at 50).")
        if merged["msp"] is not None and merged["msp"] <= 0:
            raise ApiError(422, "INVALID", message="MSP must be above zero, or left empty.")
        merged["agmark_name"] = " ".join(str(body["agmark_name"]).split()) if body.get("agmark_name") else before["agmark_name"]
        await conn.execute("""UPDATE crops SET msp = $2, max_listing_qtl = $3, min_price = $4, max_price = $5, agmark_name = $6 WHERE code = $1""",
                           code, merged["msp"], merged["max_listing_qtl"], merged["min_price"], merged["max_price"], merged["agmark_name"])
        await audit.log(conn, who, "crop.update", "crop", code, before, merged)
    return merged


@router.get("/deduction-rules")
async def deduction_rules(_: dict = admin):
    rows = await db.pool.fetch("""SELECT r.district_code, d.name AS district, r.transport_per_qtl, r.handling_per_qtl, r.pct_deduction, r.source_note
                                  FROM deduction_rules r JOIN districts d ON d.code = r.district_code ORDER BY d.name""")
    return {"rules": [_j(r) for r in rows]}


@router.put("/deduction-rules/{district}")
async def deduction_update(district: str, body: dict, who: dict = admin):
    try:
        t, h, p = float(body["transport_per_qtl"]), float(body["handling_per_qtl"]), float(body["pct_deduction"])
    except (KeyError, TypeError, ValueError):
        raise ApiError(422, "INVALID", message="Enter transport, handling and the percentage.")
    note = " ".join(str(body.get("source_note", "")).split())
    if t < 0 or h < 0 or not 0 <= p < 0.5 or len(note) < 3:
        raise ApiError(422, "INVALID", message="Amounts cannot be negative, the percentage must be a fraction below 0.5 (0.02 = 2 %), and a source note is required.")
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            before = await conn.fetchrow("SELECT * FROM deduction_rules WHERE district_code = $1 FOR UPDATE", district)
            await conn.execute("""INSERT INTO deduction_rules (district_code, transport_per_qtl, handling_per_qtl, pct_deduction, source_note)
                                  VALUES ($1, $2, $3, $4, $5) ON CONFLICT (district_code) DO UPDATE SET transport_per_qtl = $2,
                                  handling_per_qtl = $3, pct_deduction = $4, source_note = $5""", district, t, h, p, note)
            after = {"district_code": district, "transport_per_qtl": t, "handling_per_qtl": h, "pct_deduction": p, "source_note": note}
            await audit.log(conn, who, "deduction_rule.update", "deduction_rule", district, _j(before) if before else None, after)
    except asyncpg.ForeignKeyViolationError:
        raise ApiError(422, "INVALID", message="Unknown district.")
    return after


@router.get("/crop-calendar")
async def crop_calendar(district: str, month: int, _: dict = admin):
    rows = await db.pool.fetch("""SELECT crop_code, rank, score, source_note FROM crop_calendar WHERE district_code = $1 AND month = $2 ORDER BY rank""",
                               district, month)
    return {"district_code": district, "month": month, "crops": [_j(r) for r in rows]}


@router.put("/crop-calendar")
async def crop_calendar_set(body: dict, who: dict = admin):
    """Body: {district_code, month, crops: [crop codes, first = rank 1]}. At most 10 crops, each known."""
    district, month, codes = str(body.get("district_code", "")), body.get("month"), body.get("crops")
    if not isinstance(month, int) or not 1 <= month <= 12 or not isinstance(codes, list) or not 1 <= len(codes) <= 10 or len(set(codes)) != len(codes):
        raise ApiError(422, "INVALID", message="Give a month (1-12) and 1 to 10 different crops.")
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            before = [r["crop_code"] for r in await conn.fetch("SELECT crop_code FROM crop_calendar WHERE district_code = $1 AND month = $2 ORDER BY rank", district, month)]
            await conn.execute("DELETE FROM crop_calendar WHERE district_code = $1 AND month = $2", district, month)
            await conn.executemany("INSERT INTO crop_calendar (district_code, month, crop_code, rank, source_note) VALUES ($1, $2, $3, $4, 'set by admin')",
                                   [(district, month, c, i) for i, c in enumerate(codes, start=1)])
            await audit.log(conn, who, "crop_calendar.set", "crop_calendar", f"{district}:{month}", before, codes)
    except asyncpg.ForeignKeyViolationError:
        raise ApiError(422, "INVALID", message="Unknown district or crop.")
    return {"district_code": district, "month": month, "crops": codes}


# ---------------------------------------------------------------- prices

@router.get("/prices/status")
async def prices_status(_: dict = admin):
    rows = await db.pool.fetch("""
        SELECT d.code AS district_code, d.name AS district, c.code AS crop_code, c.name_en AS crop,
               max(m.price_date) AS last_price_date, max(m.fetched_at) AS last_fetched,
               count(m.id) FILTER (WHERE m.price_date > current_date - 7) AS prices_7d,
               (SELECT p.basis FROM price_floors p WHERE p.district_code = d.code AND p.crop_code = c.code ORDER BY p.as_of DESC LIMIT 1) AS floor_basis,
               (SELECT p.afpp FROM price_floors p WHERE p.district_code = d.code AND p.crop_code = c.code ORDER BY p.as_of DESC LIMIT 1) AS afpp,
               (current_date - max(m.price_date)) AS age_days,
               count(DISTINCT m.price_date) FILTER (WHERE m.price_date > current_date - 90) AS days_of_data
        FROM districts d CROSS JOIN crops c LEFT JOIN mandi_prices m ON m.district_code = d.code AND m.crop_code = c.code
        GROUP BY d.code, d.name, c.code, c.name_en ORDER BY d.name, c.name_en""")
    runs = await db.pool.fetch("""SELECT run_date, slot, ok, attempts, floors, error, finished_at FROM price_runs
                                  ORDER BY run_date DESC, slot DESC LIMIT 8""")
    return {"prices": [_j(r) | {"stale": r["age_days"] is None or r["age_days"] > 2} for r in rows], "runs": [_j(r) for r in runs]}


@router.post("/prices/refresh")
async def prices_refresh(who: dict = admin):
    n = await pricing.refresh(db.pool, cache.redis)
    async with db.pool.acquire() as conn:
        await audit.log(conn, who, "prices.refresh", "prices", None, None, {"floors_written": n})
    return {"floors_written": n}


@router.post("/prices/manual")
async def prices_manual(body: dict, who: dict = admin):
    """Enter a mandi price by hand (when the feed is down). A source note is required; the floor for the day is recomputed at once."""
    try:
        district, crop, market = str(body["district_code"]), str(body["crop_code"]), " ".join(str(body.get("market", "")).split())
        modal = float(body["modal_price"])
        pdate = date.fromisoformat(str(body.get("price_date") or pricing.today_ist()))
    except (KeyError, TypeError, ValueError):
        raise ApiError(422, "INVALID", message="Give district, crop, market, date and modal price.")
    note = " ".join(str(body.get("source_note", "")).split())
    if len(note) < 5 or len(market) < 2:
        raise ApiError(422, "INVALID", message="Write the market and where the price came from (who told you, which board).")
    if pdate > pricing.today_ist() or (pricing.today_ist() - pdate).days > 7:
        raise ApiError(422, "INVALID", message="The price date must be within the last 7 days.")
    async with db.pool.acquire() as conn, conn.transaction():
        c = await conn.fetchrow("SELECT min_price, max_price FROM crops WHERE code = $1", crop)
        rule = await conn.fetchrow("SELECT * FROM deduction_rules WHERE district_code = $1", district)
        if not c or not rule:
            raise ApiError(422, "INVALID", message="Unknown crop, or the district has no deduction rule yet.")
        if not float(c["min_price"]) <= modal <= float(c["max_price"]):
            raise ApiError(422, "INVALID", message=f"The price is outside the allowed range {float(c['min_price']):.0f} to {float(c['max_price']):.0f}.")
        await conn.execute("""INSERT INTO mandi_prices (district_code, crop_code, market, price_date, min_price, max_price, modal_price, source, source_note)
                              VALUES ($1, $2, $3, $4, $5, $6, $7, 'manual', $8)
                              ON CONFLICT (district_code, crop_code, market, price_date) DO UPDATE SET modal_price = EXCLUDED.modal_price,
                              min_price = EXCLUDED.min_price, max_price = EXCLUDED.max_price, source = 'manual', source_note = EXCLUDED.source_note, fetched_at = now()""",
                           district, crop, market, pdate, body.get("min_price"), body.get("max_price"), modal, note)
        afpp = pricing.compute_afpp(modal, float(rule["pct_deduction"]), float(rule["transport_per_qtl"]), float(rule["handling_per_qtl"]))
        await conn.execute("""INSERT INTO price_floors (district_code, crop_code, as_of, price_date, modal_price, afpp, basis)
                              VALUES ($1, $2, $3, $4, $5, $6, 'DISTRICT_FRESH')
                              ON CONFLICT (district_code, crop_code, as_of) DO UPDATE SET price_date = $4, modal_price = $5, afpp = $6, basis = 'DISTRICT_FRESH'""",
                           district, crop, pricing.today_ist(), pdate, modal, afpp)
        await audit.log(conn, who, "price.manual", "price", f"{district}:{crop}", None,
                        {"market": market, "price_date": pdate, "modal_price": modal, "afpp": afpp, "source_note": note})
    await cache.redis.delete(f"floor:{district}:{crop}")
    return {"afpp": afpp, "modal_price": modal}


# ---------------------------------------------------------------- deals and ledger

_DEALS = """SELECT d.id, c.code AS cluster_code, d.cluster_id, c.crop_code, b.org_name AS buyer, d.qty_qtl, d.price_per_qtl, d.gross_value,
                   d.platform_fee, d.status, d.pickup_by, d.created_at, d.paid_at, d.cancel_reason, d.dispute_note,
                   COALESCE((SELECT sum(l.amount) FROM ledger l WHERE l.deal_id = d.id AND l.status = 'DUE'), 0) AS ledger_due,
                   COALESCE((SELECT sum(l.amount) FROM ledger l WHERE l.deal_id = d.id AND l.status = 'PAID'), 0) AS ledger_paid
            FROM deals d JOIN clusters c ON c.id = d.cluster_id JOIN buyers b ON b.id = d.buyer_id
            WHERE ($1::text IS NULL OR d.status = $1) AND ($2::date IS NULL OR d.created_at >= $2) AND ($3::date IS NULL OR d.created_at < $3 + 1)
            ORDER BY (d.status = 'DISPUTED') DESC, d.created_at DESC LIMIT 500"""


def _d(s):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        raise ApiError(422, "INVALID", message="Dates look like 2026-12-31.")


@router.get("/deals")
async def deals(status: str | None = None, since: str | None = None, until: str | None = None, _: dict = admin):
    rows = await db.pool.fetch(_DEALS, status or None, _d(since), _d(until))
    totals = await db.pool.fetch("""SELECT entry, status, sum(amount) AS total, count(*) AS n FROM ledger GROUP BY entry, status ORDER BY entry, status""")
    return {"deals": [_j(r) for r in rows], "ledger": [_j(r) for r in totals]}


@router.get("/deals.csv")
async def deals_csv(status: str | None = None, since: str | None = None, until: str | None = None, who: dict = admin):
    rows = await db.pool.fetch(_DEALS, status or None, _d(since), _d(until))
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["deal_id", "cluster", "crop", "buyer", "qty_qtl", "price_per_qtl", "gross_value", "platform_fee", "status", "pickup_by",
                "created_at", "paid_at", "ledger_due", "ledger_paid"])
    for r in rows:
        w.writerow([r["id"], r["cluster_code"], r["crop_code"], r["buyer"], r["qty_qtl"], r["price_per_qtl"], r["gross_value"], r["platform_fee"],
                    r["status"], r["pickup_by"], r["created_at"].isoformat(), r["paid_at"].isoformat() if r["paid_at"] else "", r["ledger_due"], r["ledger_paid"]])
    async with db.pool.acquire() as conn:
        await audit.log(conn, who, "deals.export", "deals", None, None, {"rows": len(rows)})
    return Response(out.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="deals.csv"'})


# ---------------------------------------------------------------- system, audit

@router.get("/system")
async def system(_: dict = admin):
    out: dict = {"provider": settings.provider, "demo_mode": settings.demo_mode, "call_window": settings.call_window,
                 "farmer_registry_enabled": settings.farmer_registry_enabled}
    try:
        out["db"] = "up" if await db.pool.fetchval("SELECT 1") == 1 else "down"
    except Exception:
        out["db"] = "down"
    try:
        out["redis"] = "up" if await cache.redis.ping() else "down"
        used = int(await cache.redis.get(f"budget:calls:{time.strftime('%Y%m%d')}") or 0)
    except Exception:
        out["redis"], used = "down", 0
    out["calls_today"], out["call_budget"] = used, settings.daily_call_budget
    q = await db.pool.fetch("SELECT status, count(*) AS n FROM call_jobs WHERE status IN ('QUEUED','DIALING','IN_CALL','FAILED') GROUP BY status")
    out["queue"] = {r["status"]: r["n"] for r in q}
    nxt = await db.pool.fetchval("SELECT min(run_at) FROM call_jobs WHERE status = 'QUEUED'")
    out["next_job_at"] = nxt.isoformat() if nxt else None
    out["pending_buyers"] = await db.pool.fetchval("SELECT count(*) FROM buyers WHERE status = 'PENDING'")
    out["open_disputes"] = await db.pool.fetchval("SELECT count(*) FROM deals WHERE status = 'DISPUTED'")
    out["recent_errors"] = errlog.recent(20)
    out["real_calls"] = await realcalls.status()
    return out


@router.post("/real-calls")
async def real_calls(body: dict, who: dict = admin):
    """Turn real (paid) phone calls on or off. Off: calls are not placed and cost nothing; the simulator still works."""
    on = body.get("enabled")
    if not isinstance(on, bool):
        raise ApiError(422, "BAD_VALUE")
    before = await realcalls.enabled()
    await realcalls.set_enabled(on, who["sub"])
    async with db.pool.acquire() as conn:
        await audit.log(conn, who, "real_calls.set", "system", "real_calls", {"enabled": before}, {"enabled": on})
    return await realcalls.status()


@router.get("/audit")
async def audit_list(limit: int = 100, target_type: str | None = None, _: dict = admin):
    rows = await db.pool.fetch("""SELECT id, at, actor_label, action, target_type, target_id, before, after FROM audit_log
                                  WHERE ($1::text IS NULL OR target_type = $1) ORDER BY id DESC LIMIT $2""", target_type, max(1, min(limit, 500)))
    return {"entries": [_j(r) for r in rows]}


# ---------------------------------------------------------------- warehouses and lenders (Store & Borrow)

PARTNERS = {
    "warehouses": {"text": ("name", "operator", "district_code", "contact"), "num": ("lat", "lon", "capacity_qtl", "rate_qtl_month"),
                   "bool": ("accredited", "sample"), "required": ("name", "district_code", "lat", "lon", "capacity_qtl", "rate_qtl_month")},
    "lenders": {"text": ("name",), "num": ("ltv_pct", "rate_pct_year", "max_days"), "bool": ("sample",),
                "required": ("name", "ltv_pct", "rate_pct_year", "max_days")},
}


@router.get("/partners")
async def partners(_: dict = admin):
    out = {}
    for t in PARTNERS:
        rows = await db.pool.fetch(f"SELECT * FROM {t} ORDER BY created_at")
        out[t] = [{k: v for k, v in _j(r).items() if k != "password_hash"} for r in rows]
    return out


@router.post("/partners/{table}")
async def add_partner(table: str, body: dict, who: dict = admin):
    spec = PARTNERS.get(table)
    if not spec:
        raise ApiError(404, "NOT_FOUND")
    email, password = str(body.get("email", "")).strip().lower(), str(body.get("password", ""))
    if "@" not in email or len(password) < 10:
        raise ApiError(422, "BAD_LOGIN", min_password=10)
    missing = [k for k in spec["required"] if str(body.get(k, "")).strip() == ""]
    if missing:
        raise ApiError(422, "MISSING_PARAMS", missing=missing)
    cols = {k: str(body[k]).strip() for k in spec["text"] if body.get(k) not in (None, "")}
    try:
        cols |= {k: (int(body[k]) if k == "max_days" else float(body[k])) for k in spec["num"] if body.get(k) not in (None, "")}
    except (TypeError, ValueError):
        raise ApiError(422, "BAD_NUMBER")
    cols |= {k: bool(body[k]) for k in spec["bool"] if k in body}
    cols["email"] = email
    cols["password_hash"] = (await asyncio.to_thread(bcrypt.hashpw, password.encode(), bcrypt.gensalt())).decode()
    names = list(cols)                  # column names come from PARTNERS, never from the request
    sql = f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(f'${i + 1}' for i in range(len(names)))}) RETURNING id::text"
    try:
        async with db.pool.acquire() as conn, conn.transaction():
            pid = await conn.fetchval(sql, *cols.values())
            await audit.log(conn, who, "partner.create", table[:-1], pid, None, {k: v for k, v in cols.items() if k != "password_hash"})
    except asyncpg.UniqueViolationError:
        raise ApiError(409, "EMAIL_USED")
    except (asyncpg.CheckViolationError, asyncpg.ForeignKeyViolationError, asyncpg.DataError):
        raise ApiError(422, "BAD_VALUE")
    return {"id": pid}
