"""After the deal: pickup with weighing, buyer no-show and strikes, disputes. Owner: Darshan.

Every change is one transaction with its events; events are published after commit. Lock order is the same as bidding:
the (collection point, crop) advisory lock first, then the deal and cluster rows.
"""
from datetime import timedelta
from decimal import Decimal

import asyncpg

from ..api.auth import ApiError
from ..config import settings
from . import clustering, events, storage, urgency, views
from .bidding import FEE_RATE

MAX_STRIKES = 3
OPEN_STATES = ("CONFIRMED", "PAYMENT_REPORTED", "PAID")      # a deal that has not been picked up yet
OVER = Decimal("1.10")                                       # a lot may weigh up to 110 % of what was listed


def _d(x) -> Decimal:
    return Decimal(str(x))


async def _own_deal(conn, deal_id: str, fpo_id, lock: bool = True):
    """The deal, only if its pickup point belongs to this FPO. Locks the cluster first (advisory lock), then the deal."""
    try:
        row = await conn.fetchrow("""SELECT d.cluster_id, c.collection_point_id, c.crop_code FROM deals d
            JOIN clusters c ON c.id = d.cluster_id JOIN collection_points cp ON cp.id = c.collection_point_id
            WHERE d.id = $1::uuid AND cp.fpo_id = $2""", deal_id, fpo_id)
    except asyncpg.DataError:
        raise ApiError(404, "NOT_FOUND")
    if not row:
        raise ApiError(404, "NOT_FOUND")
    if lock:
        await clustering.lock_key(conn, row["collection_point_id"], row["crop_code"])
        await conn.execute("SELECT 1 FROM clusters WHERE id = $1 FOR UPDATE", row["cluster_id"])
    deal = await conn.fetchrow("SELECT * FROM deals WHERE id = $1::uuid FOR UPDATE" if lock else
                               "SELECT * FROM deals WHERE id = $1::uuid", deal_id)
    return deal, row


def _deal_event(deal, extra: dict | None = None) -> dict:
    return {"deal_id": str(deal["id"]), "status": deal["status"], "qty_qtl": float(deal["qty_qtl"]),
            "gross_value": float(deal["gross_value"]), "platform_fee": float(deal["platform_fee"]), **(extra or {})}


async def _emit_deal(conn, deal, seqs: list[int]) -> None:
    seqs.append(await events.emit(conn, "deal.updated", {**_deal_event(deal), "for_buyer": str(deal["buyer_id"])}, "buyer"))
    seqs.append(await events.emit(conn, "deal.updated", _deal_event(deal), "agent"))


async def lots(conn, deal_id: str) -> list[dict]:
    """The deal's lots for the agent: 'Lot n', first name and village only (never the phone)."""
    rows = await conn.fetch("""SELECT dl.listing_id::text AS listing_id, dl.agreed_qtl, dl.actual_qtl, l.ask_price,
                                      split_part(f.name, ' ', 1) AS first_name, f.village
                               FROM deal_lots dl JOIN listings l ON l.id = dl.listing_id JOIN farmers f ON f.id = l.farmer_id
                               WHERE dl.deal_id = $1::uuid ORDER BY l.code""", deal_id)
    return [{"lot_no": i + 1, "listing_id": r["listing_id"], "first_name": r["first_name"], "village": r["village"],
             "agreed_qtl": float(r["agreed_qtl"]), "actual_qtl": _f(r["actual_qtl"]), "ask_price": float(r["ask_price"])}
            for i, r in enumerate(rows)]


def _f(x):
    return None if x is None else float(x)


async def pickup(pool, deal_id: str, fpo_id, weights: list[dict]) -> dict:
    """Record what was actually weighed. Allowed only when the deal is PAID. Repeating it after it succeeded is a no-op."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        deal, k = await _own_deal(conn, deal_id, fpo_id)
        if deal["status"] == "PICKED_UP":
            return {"status": "PICKED_UP", "qty_qtl": float(deal["qty_qtl"]), "gross_value": float(deal["gross_value"]),
                    "platform_fee": float(deal["platform_fee"]), "repeat": True}
        if deal["status"] != "PAID":
            raise ApiError(409, "NOT_PAID", deal_status=deal["status"])
        agreed = {str(r["listing_id"]): r["agreed_qtl"] for r in
                  await conn.fetch("SELECT listing_id, agreed_qtl FROM deal_lots WHERE deal_id = $1", deal["id"])}
        got: dict[str, Decimal] = {}
        for w in weights or []:
            try:
                lid, q = str(w["listing_id"]), _d(w["actual_qtl"])
            except Exception:
                raise ApiError(422, "BAD_WEIGHT")
            if lid not in agreed:
                raise ApiError(422, "UNKNOWN_LOT", listing_id=lid)
            if lid in got:
                raise ApiError(422, "DUPLICATE_LOT", listing_id=lid)
            if q < 0 or q > agreed[lid] * OVER:
                raise ApiError(422, "WEIGHT_OUT_OF_RANGE", listing_id=lid, max=float(agreed[lid] * OVER))
            got[lid] = q
        if set(got) != set(agreed):
            raise ApiError(422, "MISSING_LOT", missing=sorted(set(agreed) - set(got)))
        qty = sum(got.values(), Decimal(0))
        if qty <= 0:
            raise ApiError(422, "NOTHING_WEIGHED")          # nothing came: that is a no-show or a dispute, not a pickup
        left_out, stored = [], []
        for lid, q in got.items():
            await conn.execute("UPDATE deal_lots SET actual_qtl = $3 WHERE deal_id = $1 AND listing_id = $2::uuid",
                               deal["id"], lid, q)
            if q > 0:
                await conn.execute("UPDATE listings SET status = 'SOLD', actual_qtl = $2 WHERE id = $1::uuid", lid, q)
                took = await storage.settle_at_pickup(conn, deal["id"], lid, q)      # stored lots: storage fee and loan come off first
                if took:
                    stored.append(took)
            else:
                left_out.append(lid)                         # did not arrive: back to the pool
                await conn.execute("UPDATE listings SET status = 'ACTIVE', actual_qtl = NULL WHERE id = $1::uuid", lid)
        gross = (qty * deal["price_per_qtl"]).quantize(Decimal("0.01"))
        fee = (gross * FEE_RATE).quantize(Decimal("0.01"))
        deal = await conn.fetchrow("""UPDATE deals SET status = 'PICKED_UP', qty_qtl = $2, gross_value = $3, platform_fee = $4,
                                      picked_up_at = now(), updated_at = now() WHERE id = $1 RETURNING *""",
                                   deal["id"], qty, gross, fee)
        for entry, amount in (("PLATFORM_FEE", fee), ("FPO_VERIFICATION_FEE", _d(settings.fpo_verification_fee))):
            await conn.execute("""INSERT INTO ledger (deal_id, entry, amount) VALUES ($1, $2, $3)
                                  ON CONFLICT (deal_id, entry) DO UPDATE SET amount = EXCLUDED.amount, status = 'DUE'""",
                               deal["id"], entry, amount)
        await clustering.recompute_cluster(conn, k["cluster_id"])
        seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, k["cluster_id"])))
        if left_out:
            await clustering.repool(conn, k["collection_point_id"], k["crop_code"], left_out, seqs, from_cluster=k["cluster_id"])
        await _emit_deal(conn, deal, seqs)
    await events.publish(seqs)
    return {"status": "PICKED_UP", "qty_qtl": float(deal["qty_qtl"]), "gross_value": float(deal["gross_value"]),
            "platform_fee": float(deal["platform_fee"]), "stored_lots": stored, "repeat": False}


async def _cancel(conn, deal, k, reason: str, strike: bool, seqs: list[int]) -> dict:
    """Cancel an open deal: void the ledger, free the lots, put the cluster back to bidding with a fresh window."""
    deal = await conn.fetchrow("""UPDATE deals SET status = 'CANCELLED', cancelled_at = now(), cancel_reason = $2,
                                  updated_at = now() WHERE id = $1 RETURNING *""", deal["id"], reason[:300])
    await conn.execute("UPDATE ledger SET status = 'VOID' WHERE deal_id = $1", deal["id"])
    await conn.execute("UPDATE bids SET status = 'CANCELLED' WHERE id = $1", deal["bid_id"])
    await conn.execute("""UPDATE listings SET status = 'ACTIVE', actual_qtl = NULL WHERE id IN
                          (SELECT listing_id FROM deal_lots WHERE deal_id = $1)""", deal["id"])
    suspended = False
    if strike:
        s = await conn.fetchrow("""UPDATE buyers SET strikes = strikes + 1,
                                   status = CASE WHEN strikes + 1 >= $2 THEN 'SUSPENDED' ELSE status END
                                   WHERE id = $1 RETURNING strikes, status""", deal["buyer_id"], MAX_STRIKES)
        suspended = s["status"] == "SUSPENDED"
    await conn.execute("""UPDATE clusters SET status = 'BIDDING', best_bid_id = NULL, version = version + 1,
                          bidding_ends_at = now() + $2, updated_at = now() WHERE id = $1""",
                       deal["cluster_id"], await urgency.window_for(conn, deal["cluster_id"]))
    await clustering.recompute_cluster(conn, deal["cluster_id"])
    seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, deal["cluster_id"])))
    await _emit_deal(conn, deal, seqs)
    return {"status": "CANCELLED", "buyer_suspended": suspended}


async def no_show(pool, deal_id: str, fpo_id, reason: str) -> dict:
    """The buyer did not collect. Allowed after pickup_by (any time in demo mode). Adds a strike; three suspend the buyer."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        deal, k = await _own_deal(conn, deal_id, fpo_id)
        if deal["status"] == "CANCELLED":
            return {"status": "CANCELLED", "repeat": True}
        if deal["status"] not in OPEN_STATES:
            raise ApiError(409, "NOT_OPEN", deal_status=deal["status"])
        if not settings.demo_mode and await conn.fetchval("SELECT current_date <= $1", deal["pickup_by"]):
            raise ApiError(409, "TOO_EARLY", pickup_by=deal["pickup_by"].isoformat())
        out = await _cancel(conn, deal, k, reason or "buyer did not collect", True, seqs)
    await events.publish(seqs)
    return out


async def dispute(pool, deal_id: str, fpo_id, note: str) -> dict:
    seqs: list[int] = []
    note = (note or "").strip()
    if not note:
        raise ApiError(422, "NOTE_REQUIRED")
    async with pool.acquire() as conn, conn.transaction():
        deal, _ = await _own_deal(conn, deal_id, fpo_id)
        if deal["status"] == "DISPUTED":
            return {"status": "DISPUTED", "repeat": True}
        if deal["status"] not in OPEN_STATES + ("PICKED_UP",):
            raise ApiError(409, "NOT_DISPUTABLE", deal_status=deal["status"])
        deal = await conn.fetchrow("""UPDATE deals SET status = 'DISPUTED', dispute_note = $2, status_before_dispute = status,
                                      updated_at = now() WHERE id = $1 RETURNING *""", deal["id"], note[:500])
        await _emit_deal(conn, deal, seqs)
    await events.publish(seqs)
    return {"status": "DISPUTED"}


async def resolve_dispute(pool, deal_id: str, outcome: str) -> dict:
    """Admin: a disputed deal ends as PICKED_UP (it stands) or CANCELLED (void, no strike)."""
    if outcome not in ("PICKED_UP", "CANCELLED"):
        raise ApiError(422, "BAD_OUTCOME")
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        try:
            k = await conn.fetchrow("""SELECT c.collection_point_id, c.crop_code, c.id AS cluster_id FROM deals d
                                       JOIN clusters c ON c.id = d.cluster_id WHERE d.id = $1::uuid""", deal_id)
        except asyncpg.DataError:
            raise ApiError(404, "NOT_FOUND")
        if not k:
            raise ApiError(404, "NOT_FOUND")
        await clustering.lock_key(conn, k["collection_point_id"], k["crop_code"])
        deal = await conn.fetchrow("SELECT * FROM deals WHERE id = $1::uuid FOR UPDATE", deal_id)
        if deal["status"] != "DISPUTED":
            raise ApiError(409, "NOT_DISPUTED", deal_status=deal["status"])
        if outcome == "CANCELLED":
            out = await _cancel(conn, deal, k, "dispute resolved: cancelled", False, seqs)
        else:
            deal = await conn.fetchrow("""UPDATE deals SET status = 'PICKED_UP', picked_up_at = COALESCE(picked_up_at, now()),
                                          updated_at = now() WHERE id = $1 RETURNING *""", deal["id"])
            await _emit_deal(conn, deal, seqs)
            out = {"status": "PICKED_UP"}
    await events.publish(seqs)
    return out
