"""Helper queue (Phase 4). Owner: Darshan.

Tickets are opened by the IVR (3 failed calls, the help key, an unknown caller). An agent of the farmer's FPO claims one, may call
the farmer through a masked bridge, may enter a listing for the farmer, and resolves it. The agent never sees the farmer's phone.

A proxy listing is PENDING_CONFIRM: it is not counted in the cluster and buyers never see it until the farmer, on a call placed by
the platform, hears the crop, quantity and price and presses 1. The values are fixed when it is created, so what the farmer hears
is exactly what is stored.
"""
import logging
import uuid

import asyncpg

from .. import cache, db
from ..api.auth import ApiError
from ..config import settings
from . import audit, clustering, events

log = logging.getLogger("helper")
RESOLUTIONS = {"HELPED", "LISTING_ENTERED", "NO_ANSWER", "WRONG_NUMBER", "NOT_A_FARMER", "OTHER"}


async def _ping(conn, ticket_id) -> int:
    return await events.emit(conn, "task.created", {"kind": "TRIAGE", "ref_id": str(ticket_id)}, "agent")


async def open_ticket(pool, phone: str, farmer_id, reason: str, code: str) -> str:
    """Open (or reuse) the ticket for this phone; returns the 2-digit code the IVR speaks. Tells the agents when a new one appears."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        tid = await conn.fetchval("""
            INSERT INTO triage_tickets (phone, farmer_id, reason, verbal_code, code_expires_at)
            VALUES ($1, $2::uuid, $3, $4, now() + interval '24 hours') ON CONFLICT DO NOTHING RETURNING id""",
                                  phone, farmer_id, reason, code)
        if tid:
            seqs.append(await _ping(conn, tid))
        if reason == "UNLISTED_CROP":         # an open ticket for something else now also carries the crop question
            await conn.execute("UPDATE triage_tickets SET reason = $2 WHERE phone = $1 AND status = 'OPEN'", phone, reason)
        spoken = await conn.fetchval("""SELECT verbal_code FROM triage_tickets
                                        WHERE phone = $1 AND status IN ('OPEN','ASSIGNED')""", phone)
    await events.publish(seqs)
    return spoken


async def set_place(pool, phone: str, pin: str, point_id: str | None) -> None:
    """Where an unregistered caller says they are. Only an unclaimed ticket changes: an agent already has the other one."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        tid = await conn.fetchval("""UPDATE triage_tickets SET pin = $2, collection_point_id = $3::uuid
                                     WHERE phone = $1 AND farmer_id IS NULL AND status = 'OPEN' RETURNING id""",
                                  phone, pin, point_id)
        if tid:
            seqs.append(await _ping(conn, tid))
    await events.publish(seqs)


# what a browser microphone produces; anything else is refused, so a page or script can never be stored and served back
AUDIO = {"audio/webm": b"\x1a\x45\xdf\xa3", "audio/ogg": b"OggS", "audio/mp4": b"ftyp", "audio/wav": b"RIFF"}
EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/wav": "wav"}
MAX_RECORDING = 300_000


def _kind(data: bytes) -> str | None:
    for mime, magic in AUDIO.items():
        if data[4:8] == magic if mime == "audio/mp4" else data.startswith(magic):
            return mime
    return None


def _file(name: str):
    return settings.media_dir / "r" / name


def drop_recordings(names) -> None:
    for n in names:
        if n:
            _file(n).unlink(missing_ok=True)


async def save_recording(pool, phone: str, data: bytes) -> bool:
    """Attach the caller's spoken crop name to their open ticket. False if there is no ticket or the bytes are not audio."""
    mime = _kind(data) if len(data) <= MAX_RECORDING else None
    if not mime:
        return False
    name = f"{uuid.uuid4().hex}.{EXT[mime]}"
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        t = await conn.fetchrow("""SELECT id, recording FROM triage_tickets
                                   WHERE phone = $1 AND status IN ('OPEN','ASSIGNED') FOR UPDATE""", phone)
        if not t:
            return False
        _file(name).parent.mkdir(parents=True, exist_ok=True)
        _file(name).write_bytes(data)
        await conn.execute("UPDATE triage_tickets SET recording = $2 WHERE id = $1", t["id"], name)
        seqs.append(await _ping(conn, t["id"]))
    drop_recordings([t["recording"]])
    await events.publish(seqs)
    return True


async def recording_for(pool, tid: str, agent_id: str, fpo) -> tuple[bytes, str]:
    """The recording, for the agent who has claimed the ticket."""
    async with pool.acquire() as conn:
        t = await _own(conn, tid, agent_id, fpo, lock=False)
    name = t["recording"]
    if not name or not _file(name).is_file():
        raise ApiError(404, "NO_RECORDING")
    return _file(name).read_bytes(), next(m for m, e in EXT.items() if name.endswith("." + e))


# an unknown caller who chose a collection point belongs to that point's FPO; one who chose nothing, to every FPO
def _mine(fpo_param: str) -> str:
    return f"""(t.farmer_id IS NULL AND (t.collection_point_id IS NULL OR EXISTS (
        SELECT 1 FROM collection_points c WHERE c.id = t.collection_point_id AND c.fpo_id = {fpo_param})))"""


TICKET_SQL = """
SELECT t.id::text, COALESCE(f.village, 'near ' || cp.name, 'Unknown') AS village, t.pin, COALESCE(split_part(f.name, ' ', 1), 'Caller') AS first_name,
       t.reason, t.status, t.created_at, (t.recording IS NOT NULL) AS has_recording, EXTRACT(EPOCH FROM now() - t.created_at)::int AS waiting_s,
       t.agent_id::text AS agent_id, t.code_used, t.needs_review, t.review_note, (t.farmer_id IS NOT NULL) AS has_farmer,
       (t.code_expires_at IS NOT NULL AND t.code_expires_at <= now()) AS code_expired,
       p.id::text AS p_id, p.crop_code AS p_crop, p.qty_qtl AS p_qty, p.ask_price AS p_price, p.status AS p_status
FROM triage_tickets t LEFT JOIN farmers f ON f.id = t.farmer_id
LEFT JOIN collection_points cp ON cp.id = t.collection_point_id
LEFT JOIN LATERAL (SELECT * FROM listings l WHERE l.proxy_ticket_id = t.id ORDER BY l.created_at DESC LIMIT 1) p ON true
"""


def shape(r, me: str) -> dict:
    proxy = None
    if r["p_id"]:
        proxy = {"listing_id": r["p_id"], "crop_code": r["p_crop"], "qty_qtl": float(r["p_qty"]), "ask_price": float(r["p_price"]),
                 "status": r["p_status"]}                      # PENDING_CONFIRM, ACTIVE (farmer agreed), WITHDRAWN (declined), EXPIRED
    return {"id": r["id"], "village": r["village"], "first_name": r["first_name"], "reason": r["reason"], "status": r["status"],
            "created_at": r["created_at"].isoformat(), "waiting_s": r["waiting_s"], "mine": r["agent_id"] == me,
            "claimed": r["agent_id"] is not None, "code_used": r["code_used"], "code_expired": r["code_expired"],
            "pin": r["pin"], "has_recording": r["has_recording"], "needs_review": r["needs_review"], "review_note": r["review_note"], "can_list": r["has_farmer"], "proxy": proxy}


async def tickets_for(conn, fpo, me: str) -> list[dict]:
    rows = await conn.fetch(TICKET_SQL + """ WHERE (t.status IN ('OPEN','ASSIGNED') OR (t.needs_review AND t.status = 'ASSIGNED'))
                                              AND (f.fpo_id = $1 OR """ + _mine("$1") + """) ORDER BY t.created_at""", fpo)
    return [shape(r, me) for r in rows]


async def _own(conn, tid: str, agent_id: str, fpo, lock: bool = True):
    """The ticket if it belongs to this agent's FPO (or is an unknown caller's) and is claimed by this agent."""
    try:
        t = await conn.fetchrow("""SELECT t.*, f.fpo_id AS f_fpo FROM triage_tickets t LEFT JOIN farmers f ON f.id = t.farmer_id
                                   WHERE t.id = $1::uuid""" + (" FOR UPDATE OF t" if lock else ""), tid)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    if not t or (t["farmer_id"] is not None and t["f_fpo"] != fpo):
        raise ApiError(404, "NOT_FOUND")
    if t["farmer_id"] is None and t["collection_point_id"] is not None and fpo != await conn.fetchval(
            "SELECT fpo_id FROM collection_points WHERE id = $1", t["collection_point_id"]):
        raise ApiError(404, "NOT_FOUND")
    if t["agent_id"] is None or str(t["agent_id"]) != agent_id:
        raise ApiError(409, "NOT_CLAIMED")
    return t


async def claim(pool, tid: str, agent_id: str, fpo) -> dict:
    seqs: list[int] = []
    try:
        async with pool.acquire() as conn, conn.transaction():
            r = await conn.fetchrow("""UPDATE triage_tickets t SET status = 'ASSIGNED', agent_id = $2::uuid,
                    claimed_at = COALESCE(t.claimed_at, now())
                WHERE t.id = $1::uuid AND (t.status = 'OPEN' OR (t.status = 'ASSIGNED' AND t.agent_id = $2::uuid))
                  AND (""" + _mine("$3") + """ OR EXISTS (SELECT 1 FROM farmers f WHERE f.id = t.farmer_id AND f.fpo_id = $3))
                RETURNING t.id""", tid, agent_id, fpo)
            if not r:
                exists = await conn.fetchval("SELECT 1 FROM triage_tickets WHERE id = $1::uuid", tid)
                raise ApiError(409 if exists else 404, "ALREADY_CLAIMED" if exists else "NOT_FOUND")
            seqs.append(await _ping(conn, tid))
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    await events.publish(seqs)
    return {"status": "ASSIGNED"}


async def start_bridge(pool, tid: str, agent_id: str, fpo, place) -> dict:
    """Spend the ticket's one-time code, then ring the agent and the farmer. `place(agent_phone, farmer_phone, ticket_id)` returns
    the mode ('exotel' or 'simulated'); if the real call cannot be placed the code is given back, so nothing was shown."""
    async with pool.acquire() as conn:
        t = await _own(conn, tid, agent_id, fpo, lock=False)
    if t["status"] != "ASSIGNED":
        raise ApiError(409, "NOT_CLAIMED")
    if t["code_used"]:
        raise ApiError(409, "CODE_USED")
    if t["code_expires_at"] is not None and t["code_expires_at"] <= await pool.fetchval("SELECT now()"):
        raise ApiError(409, "CODE_EXPIRED")
    r = await pool.fetchrow("""UPDATE triage_tickets SET code_used = true, bridged_at = now()
        WHERE id = $1::uuid AND agent_id = $2::uuid AND status = 'ASSIGNED' AND NOT code_used
          AND (code_expires_at IS NULL OR code_expires_at > now()) RETURNING verbal_code, phone""", tid, agent_id)
    if not r:                                   # lost a race with a second tap
        raise ApiError(409, "CODE_USED")
    agent_phone = await pool.fetchval("SELECT phone FROM agents WHERE id = $1::uuid", agent_id)
    try:
        mode = await place(agent_phone, r["phone"], tid)
    except Exception:
        log.exception("bridge failed")
        mode = None
    if mode is None:
        await pool.execute("UPDATE triage_tickets SET code_used = false, bridged_at = NULL WHERE id = $1::uuid", tid)
        raise ApiError(502, "CALL_FAILED")
    await cache.redis.delete(f"fail:{r['phone']}")      # a person is helping: the failed-call count starts again
    return {"verbal_code": r["verbal_code"], "mode": mode}


async def resolve(pool, tid: str, agent_id: str, fpo, reason: str, note: str = "") -> dict:
    if reason not in RESOLUTIONS:
        raise ApiError(422, "BAD_REASON", allowed=sorted(RESOLUTIONS))
    note = (note or "").strip()[:300]
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        t = await _own(conn, tid, agent_id, fpo)
        if t["status"] == "RESOLVED":
            return {"status": "RESOLVED"}
        await conn.execute("""UPDATE triage_tickets SET status = 'RESOLVED', resolution = $2, resolved_note = $3, resolved_at = now(),
                              recording = NULL WHERE id = $1::uuid""", tid, reason, note or None)
        # a proxy lot still waiting for the farmer's answer is withdrawn: the ticket is closed, nobody should ring about it
        await conn.execute("""UPDATE listings SET status = 'WITHDRAWN' WHERE proxy_ticket_id = $1::uuid AND status = 'PENDING_CONFIRM'""", tid)
        await conn.execute("""UPDATE call_jobs SET status = 'CANCELLED', updated_at = now() WHERE kind = 'PROXY_CONFIRM'
                              AND payload->>'ticket_id' = $1 AND status IN ('QUEUED','DIALING')""", tid)
        seqs.append(await _ping(conn, tid))
    drop_recordings([t["recording"]])            # the farmer's voice is not kept after the ticket closes
    await events.publish(seqs)
    return {"status": "RESOLVED"}


# ---------------------------------------------------------------- proxy listing

async def proxy_listing(pool, tid: str, agent_id: str, fpo, crop_code: str, qty, price) -> dict:
    """Agent enters a listing for the farmer. It is stored as PENDING_CONFIRM and a PROXY_CONFIRM call is queued. Only whole
    quantities and prices are accepted, because those are what the phone can read back."""
    try:
        qty_i, price_i = int(qty), int(price)
        if qty_i != float(qty) or price_i != float(price):
            raise ValueError
    except (TypeError, ValueError):
        raise ApiError(422, "BAD_NUMBER")
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        t = await _own(conn, tid, agent_id, fpo)
        if t["status"] != "ASSIGNED":
            raise ApiError(409, "NOT_CLAIMED")
        if t["farmer_id"] is None:
            raise ApiError(422, "NO_FARMER")
        f = await conn.fetchrow("""SELECT id, phone, collection_point_id, consent_at, status FROM farmers WHERE id = $1""", t["farmer_id"])
        if f["status"] != "ACTIVE":
            raise ApiError(409, "FARMER_BLOCKED")
        if f["consent_at"] is None:
            raise ApiError(409, "NO_CONSENT")                 # the farmer has not agreed to the terms yet (that happens on a call)
        crop = await conn.fetchrow("SELECT code, max_listing_qtl, min_price, max_price FROM crops WHERE code = $1", crop_code)
        if not crop:
            raise ApiError(422, "BAD_CROP")
        if not (1 <= qty_i <= min(int(crop["max_listing_qtl"]), 50)):
            raise ApiError(422, "BAD_QTY", max_qtl=min(int(crop["max_listing_qtl"]), 50))
        if not (float(crop["min_price"]) <= price_i <= float(crop["max_price"])):
            raise ApiError(422, "BAD_PRICE", min_price=float(crop["min_price"]), max_price=float(crop["max_price"]))
        await clustering.lock_key(conn, f["collection_point_id"], crop_code)
        if await conn.fetchval("""SELECT 1 FROM listings WHERE farmer_id = $1 AND crop_code = $2
                                  AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')""", f["id"], crop_code):
            raise ApiError(409, "ALREADY_LISTED")
        cluster_id = await clustering.join_cluster(conn, f["collection_point_id"], crop_code)
        row = await conn.fetchrow("""
            INSERT INTO listings (farmer_id, cluster_id, crop_code, qty_qtl, ask_price, source, status, proxy_agent_id, proxy_ticket_id)
            VALUES ($1, $2, $3, $4, $5, 'AGENT_PROXY', 'PENDING_CONFIRM', $6::uuid, $7::uuid) RETURNING id::text, code""",
                                  f["id"], cluster_id, crop_code, qty_i, price_i, agent_id, tid)
        lid, code = row["id"], row["code"]
        await conn.execute("""INSERT INTO call_jobs (phone, farmer_id, kind, payload, dedupe_key)
                              VALUES ($1, $2, 'PROXY_CONFIRM', jsonb_build_object('listing_id', $3::text, 'ticket_id', $4::text), $5)
                              ON CONFLICT (dedupe_key) DO NOTHING""", f["phone"], f["id"], lid, tid, f"proxy:{lid}")
        await audit.log(conn, {"sub": agent_id}, "proxy_listing.create", "listing", lid, None,
                        {"crop": crop_code, "qty_qtl": qty_i, "ask_price": price_i, "ticket": tid})
        seqs.append(await _ping(conn, tid))
    await events.publish(seqs)
    return {"listing_id": lid, "listing_code": code, "status": "PENDING_CONFIRM", "crop_code": crop_code, "qty_qtl": qty_i,
            "ask_price": price_i, "message": "The farmer will get a call to confirm."}


async def proxy_for_call(pool, listing_id: str) -> dict | None:
    """What the phone reads back, taken from the stored row. None once it is no longer waiting."""
    try:
        r = await pool.fetchrow("""SELECT l.id::text, l.crop_code, l.qty_qtl, l.ask_price, f.id::text AS farmer_id, f.lang, f.district_code
            FROM listings l JOIN farmers f ON f.id = l.farmer_id
            WHERE l.id = $1::uuid AND l.status = 'PENDING_CONFIRM' AND l.expires_at > now()""", listing_id)
    except asyncpg.DataError:
        return None
    if not r:
        return None
    return {"listing_id": r["id"], "crop": r["crop_code"], "qty": int(r["qty_qtl"]), "price": int(r["ask_price"]),
            "farmer_id": r["farmer_id"], "lang": r["lang"], "district_code": r["district_code"]}


async def proxy_confirm(pool, listing_id: str) -> str:
    """Farmer pressed 1. 'CONFIRMED', 'ALREADY' (pressed twice) or 'GONE' (withdrawn or expired meanwhile)."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        l = await conn.fetchrow("""SELECT l.crop_code, f.collection_point_id FROM listings l
                                   JOIN farmers f ON f.id = l.farmer_id WHERE l.id = $1::uuid""", listing_id)
        if not l:
            return "GONE"
        await clustering.lock_key(conn, l["collection_point_id"], l["crop_code"])
        cur = await conn.fetchrow("SELECT status, cluster_id, proxy_ticket_id FROM listings WHERE id = $1::uuid FOR UPDATE", listing_id)
        if cur["status"] == "ACTIVE":
            return "ALREADY"
        if cur["status"] != "PENDING_CONFIRM":
            return "GONE"
        await conn.execute("""UPDATE listings SET status = 'ACTIVE', confirmed_at = now(), expires_at = now() + interval '7 days'
                              WHERE id = $1::uuid""", listing_id)
        # the cluster it was parked in may have moved on (in an auction): join the one that is collecting now
        await clustering.repool(conn, l["collection_point_id"], l["crop_code"], [listing_id], seqs, from_cluster=cur["cluster_id"])
        row = await conn.fetchrow("SELECT crop_code, qty_qtl, ask_price, cluster_id FROM listings WHERE id = $1::uuid", listing_id)
        seqs.append(await events.emit(conn, "listing.created", {
            "cluster_id": str(row["cluster_id"]), "crop_code": row["crop_code"], "qty_qtl": float(row["qty_qtl"]),
            "ask_price": float(row["ask_price"]), "source": "AGENT_PROXY"}))
        await conn.execute("""UPDATE call_jobs SET status = 'DONE', updated_at = now()
                              WHERE kind = 'PROXY_CONFIRM' AND payload->>'listing_id' = $1 AND status IN ('QUEUED')""", listing_id)
        if cur["proxy_ticket_id"]:
            seqs.append(await _ping(conn, cur["proxy_ticket_id"]))
    await events.publish(seqs)
    return "CONFIRMED"


async def flag_ticket(conn, listing_id: str, note: str) -> int | None:
    t = await conn.fetchval("""UPDATE triage_tickets SET needs_review = true, review_note = $2
                               WHERE id = (SELECT proxy_ticket_id FROM listings WHERE id = $1::uuid) RETURNING id""", listing_id, note)
    return await _ping(conn, t) if t else None


async def proxy_reject(pool, listing_id: str) -> str:
    """Farmer pressed 2: the lot is withdrawn, never shown to buyers, and the ticket is flagged for review."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        l = await conn.fetchrow("""SELECT l.cluster_id, l.crop_code, f.collection_point_id FROM listings l
                                   JOIN farmers f ON f.id = l.farmer_id WHERE l.id = $1::uuid""", listing_id)
        if not l:
            return "GONE"
        await clustering.lock_key(conn, l["collection_point_id"], l["crop_code"])
        n = await conn.fetchval("""UPDATE listings SET status = 'WITHDRAWN' WHERE id = $1::uuid AND status = 'PENDING_CONFIRM'
                                   RETURNING 1""", listing_id)
        if not n:
            return "GONE"
        await conn.execute("""UPDATE call_jobs SET status = 'DONE', updated_at = now()
                              WHERE kind = 'PROXY_CONFIRM' AND payload->>'listing_id' = $1 AND status IN ('QUEUED')""", listing_id)
        s = await flag_ticket(conn, listing_id, "FARMER_DECLINED")
        if s:
            seqs.append(s)
    await events.publish(seqs)
    return "REJECTED"
