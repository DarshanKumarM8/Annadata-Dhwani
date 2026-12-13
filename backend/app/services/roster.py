"""Farmer roster: CSV import, deletion on request, agent ID and location checks. Owner: Darshan. (D3.3, D3.3a, D3.4)

Import rules: phone to E.164, each farmer within 5 km of one of their FPO's collection points (the nearest is assigned),
upsert by phone, and if the name of an existing phone changes its language and consent reset (the number may have a new owner).
Preview and apply share one code path: preview runs it inside a transaction that is rolled back.
"""
import csv
import hashlib
import hmac
import io
import re
import uuid

from ..config import settings
from . import audit, clustering, helper
from .phones import normalise_phone

MAX_DISTANCE_M = 5000
MAX_ROWS = 2000
HEADERS = ["phone", "name", "village", "lat", "lon", "fpo_name"]
OPTIONAL = ["farmer_id_no", "farmer_id_type"]
ID_TYPES = {"AGRISTACK", "FRUITS", "OTHER"}
ID_RE = re.compile(r"\d{8,16}")          # format check only: digits and length


def parse_csv(text: str) -> list[dict]:
    text = (text or "").lstrip("\ufeff")
    rdr = csv.DictReader(io.StringIO(text))
    cols = [(c or "").strip().lower() for c in (rdr.fieldnames or [])]
    missing = [h for h in HEADERS if h not in cols]
    if missing:
        raise ValueError("missing column(s): " + ", ".join(missing) + ". Expected: " + ",".join(HEADERS))
    rows = []
    for i, r in enumerate(rdr, start=2):                      # line 1 is the header
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if k}
        if any(row.values()):
            rows.append({"line": i, **row})
    if len(rows) > MAX_ROWS:
        raise ValueError(f"too many rows ({len(rows)}); split the file into parts of at most {MAX_ROWS}")
    return rows


def hash_phone(phone: str) -> str:
    """One-way, keyed: a stolen database cannot be matched against a list of phone numbers without the server secret."""
    return "deleted:" + hmac.new(settings.jwt_secret.encode(), phone.encode(), hashlib.sha256).hexdigest()[:40]


async def _nearest_point(conn, fpo_id, lon: float, lat: float):
    return await conn.fetchrow("""
        SELECT id, name, district_code, ST_Distance(geog, ST_SetSRID(ST_MakePoint($2, $3), 4326)::geography) AS dist
        FROM collection_points WHERE fpo_id = $1 ORDER BY geog <-> ST_SetSRID(ST_MakePoint($2, $3), 4326)::geography LIMIT 1""",
                           fpo_id, lon, lat)


async def _row(conn, row: dict, seen: set, fpos: dict, apply_changes: bool, only_fpo: str | None = None) -> dict:
    """Validate and (inside the caller's transaction) write one row. Returns {line, ok, action|errors, ...}."""
    errors = []
    phone = normalise_phone(row.get("phone", ""))
    if not phone:
        errors.append("phone is not a valid Indian mobile number")
    elif phone in seen:
        errors.append("phone appears twice in this file")
    name = " ".join(row.get("name", "").split())
    if not 2 <= len(name) <= 80:
        errors.append("name must be 2 to 80 characters")
    village = " ".join(row.get("village", "").split())
    if not village:
        errors.append("village is empty")
    try:
        lat, lon = float(row.get("lat", "")), float(row.get("lon", ""))
        if not (6 <= lat <= 38 and 68 <= lon <= 98):
            raise ValueError
    except ValueError:
        lat = lon = None
        errors.append("lat/lon must be numbers inside India")
    fpo = fpos.get(row.get("fpo_name", "").strip().lower())
    if not fpo:
        errors.append(f"unknown FPO '{row.get('fpo_name', '')}'")
    id_no = re.sub(r"[\s-]", "", row.get("farmer_id_no", ""))
    id_type = (row.get("farmer_id_type", "") or ("OTHER" if id_no else "")).upper()
    if id_no and not ID_RE.fullmatch(id_no):
        errors.append("farmer_id_no must be 8 to 16 digits")
    if id_type and id_type not in ID_TYPES:
        errors.append("farmer_id_type must be AGRISTACK, FRUITS or OTHER")
    cp = None
    if not errors:
        cp = await _nearest_point(conn, fpo["id"], lon, lat)
        if not cp:
            errors.append(f"{fpo['name']} has no collection point yet")
        elif cp["dist"] > MAX_DISTANCE_M:
            errors.append(f"village is {cp['dist'] / 1000:.1f} km from the nearest collection point ({cp['name']}); the limit is 5 km")
    if errors:
        return {"line": row["line"], "ok": False, "errors": errors}
    seen.add(phone)

    old = await conn.fetchrow("""SELECT id, name, fpo_id, collection_point_id, location_source, status, farmer_id_no FROM farmers WHERE phone = $1""", phone)
    if id_no:
        other = await conn.fetchval("SELECT 1 FROM farmers WHERE farmer_id_no = $1 AND phone <> $2", id_no, phone)
        if other:
            return {"line": row["line"], "ok": False, "errors": ["this farmer ID number belongs to another farmer"]}
    if not old:
        await conn.execute("""
            INSERT INTO farmers (phone, name, fpo_id, village, district_code, geog, collection_point_id, farmer_id_no, farmer_id_type)
            VALUES ($1, $2, $3, $4, $5, ST_SetSRID(ST_MakePoint($6, $7), 4326)::geography, $8, $9, $10)""",
                           phone, name, fpo["id"], village, cp["district_code"], lon, lat, cp["id"], id_no or None, id_type or None)
        return {"line": row["line"], "ok": True, "action": "created", "phone": phone, "distance_m": round(cp["dist"])}

    if old["status"] == "BLOCKED" and old["name"] == "Deleted farmer":
        return {"line": row["line"], "ok": False, "errors": ["this number was deleted on the farmer's request; ask the farmer to register again by phone"]}
    if only_fpo and str(old["fpo_id"]) != only_fpo:           # an FPO manager cannot take over another FPO's member
        return {"line": row["line"], "ok": False, "errors": ["this number is registered with another FPO; ask the platform admin"]}
    reset = old["name"].strip().lower() != name.lower()
    if str(old["collection_point_id"]) != str(cp["id"]) and await conn.fetchval(
            "SELECT 1 FROM listings WHERE farmer_id = $1 AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')", old["id"]):
        return {"line": row["line"], "ok": False, "errors": ["this farmer has a live lot at another collection point; import again after it ends"]}
    keep_gps = old["location_source"] == "AGENT_GPS"             # an agent's GPS reading beats the village centre
    await conn.execute("""
        UPDATE farmers SET name = $2, fpo_id = $3, village = $4, district_code = $5,
               geog = CASE WHEN $11 THEN geog ELSE ST_SetSRID(ST_MakePoint($6, $7), 4326)::geography END,
               collection_point_id = $8,
               farmer_id_no = COALESCE($9, farmer_id_no), farmer_id_type = COALESCE($10, farmer_id_type),
               lang = CASE WHEN $12 THEN NULL ELSE lang END,
               consent_version = CASE WHEN $12 THEN NULL ELSE consent_version END,
               consent_at = CASE WHEN $12 THEN NULL ELSE consent_at END
        WHERE id = $1""", old["id"], name, fpo["id"], village, cp["district_code"], lon, lat, cp["id"],
                       id_no or None, id_type or None, keep_gps, reset)
    return {"line": row["line"], "ok": True, "action": "updated", "phone": phone, "distance_m": round(cp["dist"]),
            "reset_consent": reset}


async def import_csv(pool, who: dict, text: str, apply_changes: bool, only_fpo: str | None = None) -> dict:
    rows = parse_csv(text)
    out, seen = [], set()
    async with pool.acquire() as conn:
        tr = conn.transaction()
        await tr.start()
        try:
            fpos = {r["name"].strip().lower(): r for r in await conn.fetch(
                "SELECT id, name FROM fpos WHERE ($1::uuid IS NULL OR id = $1::uuid)", only_fpo)}
            for row in rows:
                sp = conn.transaction()                       # one bad row must not undo the good ones
                await sp.start()
                try:
                    res = await _row(conn, row, seen, fpos, apply_changes, only_fpo)
                except Exception as e:                        # unexpected: report the row, keep going
                    await sp.rollback()
                    out.append({"line": row["line"], "ok": False, "errors": [f"could not be saved ({type(e).__name__})"]})
                    continue
                if res["ok"]:
                    await sp.commit()
                else:
                    await sp.rollback()
                out.append(res)
            good = [r for r in out if r["ok"]]
            summary = {"total": len(out), "ok": len(good), "created": sum(r["action"] == "created" for r in good),
                       "updated": sum(r["action"] == "updated" for r in good), "rejected": len(out) - len(good)}
            if apply_changes:
                await audit.log(conn, who, "farmers.import", "farmers", None, None, summary)
                await tr.commit()
            else:
                await tr.rollback()
        except BaseException:
            await tr.rollback()
            raise
    return {"applied": apply_changes, **summary, "rows": [r for r in out if not r["ok"]] + [r for r in out if r["ok"]][:50]}


async def delete_farmer(pool, who: dict, farmer_id: str) -> dict:
    """Erase a farmer on request: anonymise, block, withdraw live lots. Trade records stay, without personal data."""
    from ..api.auth import ApiError
    async with pool.acquire() as conn, conn.transaction():
        f = await conn.fetchrow("""SELECT id, phone, name, collection_point_id, status FROM farmers WHERE id = $1::uuid FOR UPDATE""", farmer_id)
        if not f:
            raise ApiError(404, "NOT_FOUND")
        if f["name"] == "Deleted farmer":
            return {"status": "DELETED", "repeat": True}
    lots = [r["id"] for r in await pool.fetch("""SELECT id FROM listings WHERE farmer_id = $1::uuid
                                                  AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')""", farmer_id)]
    for lot in lots:                                            # each withdrawal follows the trade rules (not while a deal is open)
        res = await clustering.withdraw_listing(pool, farmer_id, str(lot))
        if res == "LOCKED":
            raise ApiError(409, "LIVE_TRADE", message="A lot of this farmer is in an auction or deal. Finish or cancel it first.")
    async with pool.acquire() as conn, conn.transaction():
        f = await conn.fetchrow("SELECT phone, status, collection_point_id FROM farmers WHERE id = $1::uuid FOR UPDATE", farmer_id)
        gone = hash_phone(f["phone"])
        await conn.execute("""
            UPDATE farmers SET name = 'Deleted farmer', phone = $2, village = 'Deleted', status = 'BLOCKED', lang = NULL,
                   consent_version = NULL, consent_at = NULL, farmer_id_no = NULL, farmer_id_type = NULL,
                   id_verification = 'UNVERIFIED', id_verified_by = NULL, id_verified_at = NULL,
                   location_source = 'ROSTER_VILLAGE', location_accuracy_m = NULL, deleted_at = now(),
                   geog = (SELECT geog FROM collection_points WHERE id = $3)
            WHERE id = $1::uuid""", farmer_id, gone, f["collection_point_id"])
        await conn.execute("UPDATE call_sessions SET phone = $2, data = '{}'::jsonb WHERE phone = $1", f["phone"], gone)
        await conn.execute("UPDATE call_jobs SET phone = $2, status = CASE WHEN status = 'QUEUED' THEN 'CANCELLED' ELSE status END WHERE phone = $1",
                           f["phone"], gone)
        voices = await conn.fetch("SELECT recording FROM triage_tickets WHERE phone = $1 AND recording IS NOT NULL", f["phone"])
        await conn.execute("UPDATE triage_tickets SET phone = $2, status = 'RESOLVED', recording = NULL WHERE phone = $1", f["phone"], gone)
        await conn.execute("""INSERT INTO consent_log (farmer_id, version, lang, session_id, digit)
                              VALUES ($1::uuid, 'DELETION', '-', $2::uuid, 'D')""", farmer_id, uuid.uuid4())
        await audit.log(conn, who, "farmer.delete", "farmer", farmer_id, {"was_blocked": f["status"] == "BLOCKED"},
                        {"status": "DELETED", "lots_withdrawn": len(lots)})
    helper.drop_recordings(v["recording"] for v in voices)
    return {"status": "DELETED", "lots_withdrawn": len(lots)}


# ---------------------------------------------------------------- agent: ID card seen, exact farm location

async def agent_mark_id_seen(pool, agent_id: str, farmer_id: str, last4: str) -> dict:
    from ..api.auth import ApiError
    from .. import cache
    f = await pool.fetchrow("""SELECT f.id, f.farmer_id_no FROM farmers f JOIN agents a ON a.fpo_id = f.fpo_id
                               WHERE f.id = $1::uuid AND a.id = $2::uuid AND f.status = 'ACTIVE'""", farmer_id, agent_id)
    if not f:
        raise ApiError(404, "NOT_FOUND")
    if not f["farmer_id_no"]:
        raise ApiError(409, "NO_ID_ON_FILE", message="No ID number is on file for this farmer.")
    key = f"rl:idcheck:{farmer_id}"
    if int(await cache.redis.get(key) or 0) >= 5:
        raise ApiError(429, "LOCKED", message="Too many wrong attempts. Try again in an hour.")
    last4 = (last4 or "").strip()
    if not (len(last4) == 4 and last4.isdigit() and hmac.compare_digest(last4, f["farmer_id_no"][-4:])):
        if await cache.redis.incr(key) == 1:
            await cache.redis.expire(key, 3600)
        raise ApiError(422, "ID_MISMATCH", message="Those digits do not match the number on file.")
    await cache.redis.delete(key)
    await pool.execute("""UPDATE farmers SET id_verification = CASE WHEN id_verification = 'VERIFIED_ONLINE' THEN id_verification ELSE 'SEEN_BY_AGENT' END,
                          id_verified_by = $2::uuid, id_verified_at = now() WHERE id = $1::uuid""", farmer_id, agent_id)
    return {"id_verification": await pool.fetchval("SELECT id_verification FROM farmers WHERE id = $1::uuid", farmer_id)}


async def agent_record_location(pool, agent_id: str, farmer_id: str, lat: float, lon: float, accuracy_m: float) -> dict:
    from ..api.auth import ApiError
    f = await pool.fetchrow("""SELECT f.id, f.collection_point_id FROM farmers f JOIN agents a ON a.fpo_id = f.fpo_id
                               WHERE f.id = $1::uuid AND a.id = $2::uuid AND f.status = 'ACTIVE'""", farmer_id, agent_id)
    if not f:
        raise ApiError(404, "NOT_FOUND")
    if not (6 <= lat <= 38 and 68 <= lon <= 98):
        raise ApiError(422, "BAD_LOCATION")
    if accuracy_m is None or not 0 <= accuracy_m <= 50:
        raise ApiError(422, "LOW_ACCURACY", message="The GPS reading is not accurate enough (needs 50 m or better). Move to open sky and retry.")
    dist = await pool.fetchval("""SELECT ST_Distance(geog, ST_SetSRID(ST_MakePoint($2, $3), 4326)::geography)
                                  FROM collection_points WHERE id = $1""", f["collection_point_id"], lon, lat)
    if dist > MAX_DISTANCE_M:
        raise ApiError(422, "TOO_FAR", message=f"This is {dist / 1000:.1f} km from the collection point; the limit is 5 km.")
    await pool.execute("""UPDATE farmers SET geog = ST_SetSRID(ST_MakePoint($2, $3), 4326)::geography, location_source = 'AGENT_GPS',
                          location_accuracy_m = $4 WHERE id = $1::uuid""", farmer_id, lon, lat, accuracy_m)
    return {"location_source": "AGENT_GPS", "distance_m": round(dist)}
