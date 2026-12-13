"""Buyer requirements (Phase 7, problem 7): what a buyer needs, posted before farmers harvest or travel. Owner: Darshan.

A buyer posts "20 quintals of ragi, grade B or better, by 10 January, Rs 3,800 a quintal, Mandya". Then:
  - farmers hear it on the phone (the main menu, and when they pick that crop), agents and FPOs see it on their screens;
  - when a matching cluster is verified and opens for bidding, the platform bids for the buyer at their stated price
    (a "standing bid"). Anyone may still bid higher: the normal auction decides, and the farmers still accept or refuse;
  - the requirement counts what it has bought (deals from its bids) and closes when it is filled or past its date.
A buyer with a no-show strike cannot post: a requirement promises demand to farmers, so only reliable buyers may make one.
"""
import logging
import uuid
from datetime import date, timedelta
from decimal import Decimal

from ..api.auth import ApiError
from . import bidding

log = logging.getLogger("requirements")
MAX_OPEN = 20
MAX_DAYS = 180
MAX_ALERTS = 20          # farmers called about one requirement; one alert call per farmer per week, one attempt

# qty bought = deals from its bids; qty promised = its bids still LEADING or CONFIRMING (not yet a deal)
_COUNTS = """
  COALESCE((SELECT sum(d.qty_qtl) FROM deals d JOIN bids b ON b.id = d.bid_id
            WHERE b.requirement_id = r.id AND d.status <> 'CANCELLED'), 0) AS bought_qtl,
  COALESCE((SELECT sum(b.min_qty_qtl) FROM bids b WHERE b.requirement_id = r.id AND b.status IN ('LEADING','CONFIRMING')), 0)
    AS pending_qtl"""


def _view(r, show_buyer: bool) -> dict:
    bought, pending = float(r["bought_qtl"]), float(r["pending_qtl"])
    out = {"id": str(r["id"]), "code": f"R-{r['code']}", "crop": r["crop_code"], "crop_name": r["crop_name"],
           "qty_qtl": float(r["qty_qtl"]), "bought_qtl": bought, "pending_qtl": pending,
           "remaining_qtl": max(0.0, float(r["qty_qtl"]) - bought - pending), "min_grade": r["min_grade"],
           "price_per_qtl": float(r["price_per_qtl"]), "need_by": r["need_by"].isoformat(),
           "days_left": (r["need_by"] - date.today()).days, "districts": list(r["districts"]),
           "district_names": list(r["district_names"] or []), "note": r["note"], "status": r["status"],
           "created_at": r["created_at"].isoformat()}
    if show_buyer:
        out["buyer"] = {"org_name": r["org_name"], "strikes": r["strikes"], "completed_pickups": r["pickups"]}
    return out


_SELECT = f"""
  SELECT r.*, c.name_en AS crop_name, b.org_name, b.strikes,
         (SELECT array_agg(d.name ORDER BY d.name) FROM districts d WHERE d.code = ANY(r.districts)) AS district_names,
         (SELECT count(*) FROM deals d WHERE d.buyer_id = r.buyer_id AND d.status = 'PICKED_UP') AS pickups, {_COUNTS}
  FROM buyer_requirements r JOIN crops c ON c.code = r.crop_code JOIN buyers b ON b.id = r.buyer_id"""


async def create(pool, buyer_id: str, body: dict) -> dict:
    try:
        crop = str(body.get("crop") or "")
        qty, price = Decimal(str(body.get("qty_qtl"))), Decimal(str(body.get("price_per_qtl")))
        need_by = date.fromisoformat(str(body.get("need_by")))
    except Exception:
        raise ApiError(422, "BAD_VALUE")
    grade = str(body.get("min_grade") or "C")
    districts = sorted({str(x) for x in (body.get("districts") or [])})
    note = (str(body.get("note") or "").strip() or None)
    if grade not in ("A", "B", "C") or not 0 < qty <= 10000 or (note and len(note) > 300):
        raise ApiError(422, "BAD_VALUE")
    if not date.today() < need_by <= date.today() + timedelta(days=MAX_DAYS):
        raise ApiError(422, "BAD_DATE", max_days=MAX_DAYS)
    async with pool.acquire() as conn, conn.transaction():
        b = await conn.fetchrow("SELECT status, strikes FROM buyers WHERE id = $1::uuid FOR UPDATE", buyer_id)
        if not b or b["status"] != "APPROVED":
            raise ApiError(403, "BUYER_NOT_APPROVED")
        if b["strikes"] > 0:
            raise ApiError(403, "HAS_STRIKES")
        c = await conn.fetchrow("SELECT min_price, max_price FROM crops WHERE code = $1", crop)
        if not c:
            raise ApiError(422, "UNKNOWN_CROP")
        if not c["min_price"] <= price <= c["max_price"]:
            raise ApiError(422, "PRICE_OUT_OF_RANGE", min=float(c["min_price"]), max=float(c["max_price"]))
        if districts and await conn.fetchval("SELECT count(*) FROM districts WHERE code = ANY($1::text[])", districts) != len(districts):
            raise ApiError(422, "UNKNOWN_DISTRICT")
        if await conn.fetchval("SELECT count(*) FROM buyer_requirements WHERE buyer_id = $1::uuid AND status = 'OPEN'", buyer_id) >= MAX_OPEN:
            raise ApiError(409, "TOO_MANY_OPEN", max=MAX_OPEN)
        rid = await conn.fetchval("""INSERT INTO buyer_requirements (buyer_id, crop_code, qty_qtl, min_grade, price_per_qtl, need_by,
                                     districts, note) VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8) RETURNING id""",
                                  buyer_id, crop, qty, grade, price, need_by, districts, note)
    await match_all(pool)                                 # a cluster already open for bidding may match at once
    await alert_farmers(pool, str(rid))
    return await get(pool, str(rid), show_buyer=False)


async def get(pool, rid: str, show_buyer: bool) -> dict:
    return _view(await pool.fetchrow(_SELECT + " WHERE r.id = $1::uuid", rid), show_buyer)


async def mine(pool, buyer_id: str) -> list[dict]:
    rows = await pool.fetch(_SELECT + " WHERE r.buyer_id = $1::uuid ORDER BY (r.status = 'OPEN') DESC, r.need_by", buyer_id)
    return [_view(r, False) for r in rows]


async def open_list(pool, viewer_buyer: str | None = None, show_buyer: bool = False, district: str | None = None,
                    crop: str | None = None) -> list[dict]:
    """Open requirements. Buyers do not see who the other buyers are; agents, FPOs and admins do (with their record)."""
    rows = await pool.fetch(_SELECT + """ WHERE r.status = 'OPEN' AND r.need_by >= current_date
        AND ($1::text IS NULL OR cardinality(r.districts) = 0 OR $1 = ANY(r.districts)) AND ($2::text IS NULL OR r.crop_code = $2)
        ORDER BY r.need_by, r.created_at""", district, crop)
    out = []
    for r in rows:
        v = _view(r, show_buyer)
        v["mine"] = viewer_buyer is not None and str(r["buyer_id"]) == viewer_buyer
        out.append(v)
    return out


async def cancel(pool, buyer_id: str, rid: str) -> dict:
    try:
        uuid.UUID(rid)
    except ValueError:
        raise ApiError(404, "NOT_FOUND")
    r = await pool.fetchrow("""UPDATE buyer_requirements SET status = 'CANCELLED', updated_at = now()
                               WHERE id = $1::uuid AND buyer_id = $2::uuid AND status = 'OPEN' RETURNING id""", rid, buyer_id)
    if not r:
        raise ApiError(404, "NOT_FOUND")
    return await get(pool, rid, show_buyer=False)          # bids already placed stay: the auction runs as normal


async def for_farmer(pool, district: str | None, crop: str | None = None, limit: int = 3) -> list[dict]:
    """What the phone reads out: open demand for this district (or anywhere), soonest first, with quantity still wanted."""
    rows = [r for r in await open_list(pool, district=district, crop=crop) if r["remaining_qtl"] >= 1]
    return [{"crop": r["crop"], "qty": int(r["remaining_qtl"]), "price": int(r["price_per_qtl"]), "days": max(1, r["days_left"])}
            for r in rows[:limit]]


# ---------------------------------------------------------------- alert calls

async def alert_farmers(pool, rid: str) -> int:
    """Queue one call each to farmers who listed this crop before, are in the asked districts and have none listed now."""
    r = await pool.execute("""
        INSERT INTO call_jobs (phone, farmer_id, kind, payload, dedupe_key, max_attempts)
        SELECT f.phone, f.id, 'REQ_ALERT', jsonb_build_object('requirement_id', $1::text), 'req:' || $1::text || ':' || f.id, 1
        FROM farmers f JOIN buyer_requirements r ON r.id = $1::uuid
        WHERE f.status = 'ACTIVE' AND f.consent_at IS NOT NULL AND NOT f.alerts_off
          AND (cardinality(r.districts) = 0 OR f.district_code = ANY(r.districts))
          AND EXISTS (SELECT 1 FROM listings l WHERE l.farmer_id = f.id AND l.crop_code = r.crop_code)
          AND NOT EXISTS (SELECT 1 FROM listings l WHERE l.farmer_id = f.id AND l.crop_code = r.crop_code
                          AND l.status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED'))
          AND NOT EXISTS (SELECT 1 FROM call_jobs j WHERE j.farmer_id = f.id AND j.kind = 'REQ_ALERT'
                          AND j.created_at > now() - interval '7 days')
        ORDER BY f.id LIMIT $2
        ON CONFLICT (dedupe_key) DO NOTHING""", rid, MAX_ALERTS)
    return int(r.split()[-1])


async def alert_for(pool, rid: str, phone: str) -> dict | None:
    """What the alert call says, or None once the requirement needs nothing more."""
    f = await pool.fetchrow("""SELECT id::text, lang, district_code FROM farmers
                               WHERE phone = $1 AND status = 'ACTIVE' AND NOT alerts_off""", phone)
    r = await pool.fetchrow(_SELECT + " WHERE r.id = $1::uuid AND r.status = 'OPEN' AND r.need_by >= current_date", rid)
    if not f or not r:
        return None
    v = _view(r, False)
    if v["remaining_qtl"] < 1:
        return None
    return {"farmer_id": f["id"], "lang": f["lang"], "district_code": f["district_code"], "crop": v["crop"],
            "qty": int(v["remaining_qtl"]), "price": int(v["price_per_qtl"]), "days": max(1, v["days_left"])}


# ---------------------------------------------------------------- standing bids

async def match_cluster(pool, cid: str) -> str | None:
    """A cluster is open for bidding: bid for the best-paying requirement that fits it. Returns the bid id or None."""
    c = await pool.fetchrow("""SELECT c.id, c.crop_code, c.grade, c.total_qtl, c.min_ask, c.bidding_ends_at, cp.district_code
                               FROM clusters c JOIN collection_points cp ON cp.id = c.collection_point_id
                               WHERE c.id = $1::uuid AND c.status = 'BIDDING' AND c.bidding_ends_at > now()""", cid)
    if not c or not c["grade"]:
        return None
    reqs = await pool.fetch(f"""SELECT r.id, r.buyer_id, r.qty_qtl, r.price_per_qtl, {_COUNTS} FROM buyer_requirements r
        WHERE r.status = 'OPEN' AND r.need_by >= current_date AND r.crop_code = $1 AND r.min_grade >= $2
          AND (cardinality(r.districts) = 0 OR $3 = ANY(r.districts)) AND r.price_per_qtl >= COALESCE($4, 0)
          AND NOT EXISTS (SELECT 1 FROM bids x WHERE x.cluster_id = $5 AND x.buyer_id = r.buyer_id AND x.status IN ('LEADING','CONFIRMING'))
        ORDER BY r.price_per_qtl DESC, r.created_at""", c["crop_code"], c["grade"], c["district_code"], c["min_ask"], c["id"])
    for r in reqs:
        left = r["qty_qtl"] - r["bought_qtl"] - r["pending_qtl"]
        if left < 1:
            continue
        min_qty = min(left, c["total_qtl"])
        key = f"req:{r['id']}:{int(c['bidding_ends_at'].timestamp())}"   # once per requirement per bidding round
        try:
            bid, created = await bidding.place_bid(pool, str(r["buyer_id"]), str(c["id"]), r["price_per_qtl"], min_qty, key)
        except ApiError as e:
            log.info("requirement %s did not bid on %s: %s", r["id"], cid, e.body.get("error"))
            continue                                       # outbid already, or the buyer was suspended: try the next one
        if created:
            await pool.execute("UPDATE bids SET requirement_id = $1 WHERE id = $2::uuid", r["id"], bid["id"])
        return bid["id"]
    return None


async def match_all(pool) -> int:
    n = 0
    for r in await pool.fetch("SELECT id::text FROM clusters WHERE status = 'BIDDING' AND bidding_ends_at > now()"):
        n += bool(await match_cluster(pool, r["id"]))
    return n


async def tick(pool) -> None:
    """Scheduler pass: close filled and past-date requirements, then place standing bids on newly opened clusters."""
    await pool.execute(f"""UPDATE buyer_requirements r SET status = 'FILLED', updated_at = now() FROM (
        SELECT r.id, r.qty_qtl, {_COUNTS} FROM buyer_requirements r WHERE r.status = 'OPEN') x
        WHERE r.id = x.id AND x.bought_qtl >= x.qty_qtl""")
    await pool.execute("UPDATE buyer_requirements SET status = 'EXPIRED', updated_at = now() WHERE status = 'OPEN' AND need_by < current_date")
    if await pool.fetchval("SELECT EXISTS (SELECT 1 FROM buyer_requirements WHERE status = 'OPEN')"):
        await match_all(pool)
