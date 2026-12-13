"""Postgres/Valkey implementation of the engine's dependencies. Owner: Darshan."""
import json
import logging
import random
import time

from .. import cache
from ..config import settings
from ..services import clustering, helper, requirements

log = logging.getLogger("deps")
CONSENT_VERSION = "v1"
POINT_RADIUS_KM = 100  # further than this is not somewhere a farmer takes grain
MENU_MAX = 10          # crops offered on the keypad: 3 per page, up to 4 pages

try:  # P4's module; absent until A3 merges
    from ..services import pricing as _pricing  # type: ignore
except Exception:
    _pricing = None


class PgDeps:
    provider = settings.provider
    call_cap_s = settings.call_cap_s

    def __init__(self, pool):
        self.pool = pool

    def now(self) -> float:
        return time.time()

    async def get_farmer(self, phone: str) -> dict | None:
        r = await self.pool.fetchrow("""SELECT id, lang, district_code, (consent_at IS NOT NULL) AS consented
                                        FROM farmers WHERE phone = $1 AND status = 'ACTIVE'""", phone)
        return dict(r) | {"id": str(r["id"])} if r else None

    async def set_lang(self, farmer_id, lang: str) -> None:
        await self.pool.execute("UPDATE farmers SET lang = $2 WHERE id = $1::uuid", farmer_id, lang)

    async def record_consent(self, farmer_id, session_id, lang: str, digit: str) -> None:
        async with self.pool.acquire() as c, c.transaction():
            await c.execute("""INSERT INTO consent_log (farmer_id, version, lang, session_id, digit)
                               VALUES ($1::uuid, $2, $3, $4::uuid, $5)""",
                            farmer_id, CONSENT_VERSION, lang, session_id, digit)
            if digit == "1":
                await c.execute("UPDATE farmers SET consent_version = $2, consent_at = now() WHERE id = $1::uuid",
                                farmer_id, CONSENT_VERSION)

    async def crop_menu(self, district: str, month: int, farmer_id=None) -> list[str]:
        """Up to MENU_MAX crops: the farmer's own recent crops first (so a repeat seller presses one key), then this district's
        ranking for the month. Never empty and never fewer than three while the crops table has them, so a call cannot dead-end."""
        menu: list[str] = []
        if farmer_id:
            mine = await self.pool.fetch("""SELECT crop_code FROM listings WHERE farmer_id = $1::uuid
                                            GROUP BY crop_code ORDER BY MAX(created_at) DESC LIMIT 3""", farmer_id)
            menu = [r["crop_code"] for r in mine]
        if farmer_id:                      # the farmer's FPO may have set its own list: that replaces the district ranking
            rows = await self.pool.fetch("""SELECT month, crop_code FROM fpo_crop_menu WHERE month IN ($2, 0)
                AND fpo_id = (SELECT fpo_id FROM farmers WHERE id = $1::uuid) ORDER BY rank""", farmer_id, month)
            own = [r["crop_code"] for r in rows if r["month"] == month] or [r["crop_code"] for r in rows if r["month"] == 0]
            if own:
                return (menu + [c for c in own if c not in menu])[:MENU_MAX]
        ranked = await self.pool.fetch("""SELECT crop_code FROM crop_calendar
                                          WHERE district_code = $1 AND month = $2 ORDER BY rank, crop_code""", district, month)
        menu += [r["crop_code"] for r in ranked if r["crop_code"] not in menu]
        if len(menu) < 3:
            menu += [r["code"] for r in await self.pool.fetch("SELECT code FROM crops ORDER BY code") if r["code"] not in menu]
        return menu[:MENU_MAX]

    async def get_crop(self, code: str) -> dict:
        r = await self.pool.fetchrow(
            "SELECT code, max_listing_qtl, min_price, max_price FROM crops WHERE code = $1", code)
        return {"code": r["code"], "max_listing_qtl": float(r["max_listing_qtl"]),
                "min_price": float(r["min_price"]), "max_price": float(r["max_price"])}

    async def has_live_listing(self, farmer_id, crop: str) -> bool:
        return bool(await self.pool.fetchval("""SELECT 1 FROM listings WHERE farmer_id = $1::uuid AND crop_code = $2
                       AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')""", farmer_id, crop))

    async def has_any_live_listing(self, farmer_id) -> bool:
        return bool(await self.pool.fetchval("""SELECT 1 FROM listings WHERE farmer_id = $1::uuid
                       AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED') LIMIT 1""", farmer_id))

    async def demand(self, district: str | None, crop: str | None = None) -> list[dict]:
        """Open buyer requirements for this district (and crop), for the phone to read out."""
        return await requirements.for_farmer(self.pool, district, crop)

    async def my_listings(self, farmer_id) -> list[dict]:
        return await clustering.farmer_listings(self.pool, farmer_id)

    async def live_lots(self, farmer_id) -> list[dict]:
        return await clustering.live_lots(self.pool, farmer_id)

    async def withdraw(self, farmer_id, listing_id) -> str:
        return await clustering.withdraw_listing(self.pool, farmer_id, listing_id)

    async def get_advice(self, farmer_id, crop: str) -> dict | None:
        """Sell-or-hold result for the keypad. Never raises: None means "no advice" and the farmer is told so."""
        try:
            from ..services import advisor
            return await advisor.advise(self.pool, crop=crop, farmer_id=farmer_id)
        except Exception:
            log.exception("advice failed")
            return None

    async def get_floor(self, district: str, crop: str) -> dict | None:
        """P4's services/pricing.get_floor when merged; until then read the cached floor:* key. Never raises."""
        try:
            if _pricing:
                return await _pricing.get_floor(self.pool, cache.redis, district, crop)
            raw = await cache.redis.get(f"floor:{district}:{crop}")
            return json.loads(raw) if raw else None
        except Exception:
            log.exception("get_floor failed")
            return None

    async def get_offer(self, bid_id: str, listing_id: str) -> dict | None:
        """The offer to read out, or None if the round is settled or this lot already answered."""
        r = await self.pool.fetchrow("""
            SELECT b.price_per_qtl, l.qty_qtl, l.crop_code, l.ask_price, f.id AS farmer_id, f.lang, f.district_code
            FROM bid_responses r JOIN bids b ON b.id = r.bid_id JOIN listings l ON l.id = r.listing_id
            JOIN farmers f ON f.id = l.farmer_id
            WHERE r.bid_id = $1::uuid AND r.listing_id = $2::uuid AND r.response = 'PENDING' AND b.status = 'CONFIRMING'""",
                                     bid_id, listing_id)
        if not r:
            return None
        return {"price": float(r["price_per_qtl"]), "qty": float(r["qty_qtl"]), "crop": r["crop_code"],
                "ask": float(r["ask_price"]), "farmer_id": str(r["farmer_id"]), "lang": r["lang"],
                "district_code": r["district_code"]}

    async def record_offer_response(self, bid_id: str, listing_id: str, response: str) -> bool:
        """True if the answer is on record (stored now, or the same answer was already stored: a repeated key).
        False if the round had already settled, so this late answer counts for nothing."""
        from ..services import bidding
        if await bidding.record_response(self.pool, bid_id, listing_id, response):
            return True
        now = await self.pool.fetchval("SELECT response FROM bid_responses WHERE bid_id = $1::uuid AND listing_id = $2::uuid",
                                       bid_id, listing_id)
        return now == response

    async def commit_listing(self, s: dict) -> int:
        return await clustering.commit_listing(self.pool, s)

    async def open_ticket(self, phone: str, farmer_id, reason: str) -> str:
        """Open (or reuse) the helper ticket; returns the 2-digit code the IVR speaks. D3 adds expiry/use rules."""
        return await helper.open_ticket(self.pool, phone, farmer_id, reason, f"{random.randint(10, 99)}")

    async def pins_loaded(self) -> bool:
        return bool(await self.pool.fetchval("SELECT EXISTS (SELECT 1 FROM pincodes)"))

    async def points_near_pin(self, pin: str) -> list[dict] | None:
        """Up to three collection points within POINT_RADIUS_KM of the PIN code, nearest first. None: unknown PIN."""
        at = await self.pool.fetchrow("SELECT lat, lon FROM pincodes WHERE pin = $1", pin)
        if not at:
            return None
        rows = await self.pool.fetch("""
            SELECT id::text, ST_Distance(geog, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography) AS m FROM collection_points
            WHERE ST_DWithin(geog, ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography, $3) ORDER BY m, id LIMIT 3""",
                                     at["lon"], at["lat"], POINT_RADIUS_KM * 1000)
        return [{"id": r["id"], "km": max(1, round(r["m"] / 1000))} for r in rows]

    async def set_ticket_place(self, phone: str, pin: str, point_id: str | None) -> None:
        await helper.set_place(self.pool, phone, pin, point_id)

    async def get_alert(self, requirement_id: str, phone: str) -> dict | None:
        return await requirements.alert_for(self.pool, requirement_id, phone)

    async def stop_alerts(self, farmer_id) -> None:
        await self.pool.execute("UPDATE farmers SET alerts_off = true WHERE id = $1::uuid", farmer_id)

    async def get_proxy(self, listing_id: str) -> dict | None:
        return await helper.proxy_for_call(self.pool, listing_id)

    async def proxy_confirm(self, listing_id: str) -> str:
        return await helper.proxy_confirm(self.pool, listing_id)

    async def proxy_reject(self, listing_id: str) -> str:
        return await helper.proxy_reject(self.pool, listing_id)

    async def book_storage(self, farmer_id, listing_id) -> str:
        """'BOOKED', 'NO_SPACE', 'ALREADY_STORED' or 'NOT_STORABLE'."""
        from ..services import storage
        try:
            await storage.book(self.pool, listing_id, "FARMER", farmer_id=farmer_id)
        except storage.ApiError as e:
            return e.body["error"]
        return "BOOKED"

    async def get_loan(self, loan_id: str) -> dict | None:
        from ..services import storage
        return await storage.loan_for_call(self.pool, loan_id)

    async def loan_answer(self, loan_id: str, accept: bool) -> str:
        from ..services import storage
        return await storage.answer(self.pool, loan_id, accept)

    async def record_failure(self, phone: str) -> int:
        """Count a failed call (24 h window) and return the running total."""
        k = f"fail:{phone}"
        n = await cache.redis.incr(k)
        if n == 1:
            await cache.redis.expire(k, 86400)
        return int(n)
