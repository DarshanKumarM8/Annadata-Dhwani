"""Clustering. Owner: Darshan.

Cluster key is (collection_point_id, crop_code). Every join for one key is serialised by a transaction-scoped advisory
lock, and a partial unique index (clusters_one_joinable) is the backstop, so 50 simultaneous commits make ONE cluster
with the right total. A cluster turns READY at READY_QTL quintals and an agent VERIFY task is announced in the same
transaction as the change; events are published after commit.
"""
import uuid

from ..engine.engine import ListingExists
from . import events, views

READY_QTL = 20


async def recompute_cluster(conn, cluster_id) -> None:
    """The ONLY writer of cluster totals."""
    await conn.execute("""
        UPDATE clusters c SET
          total_qtl = COALESCE(a.q, 0), listing_count = COALESCE(a.n, 0),
          min_ask = a.mn, wavg_ask = a.wavg, version = c.version + 1, updated_at = now()
        FROM (SELECT SUM(qty_qtl) q, COUNT(*) n, MIN(ask_price) mn,
                     ROUND(SUM(qty_qtl * ask_price) / NULLIF(SUM(qty_qtl), 0), 2) wavg
              FROM listings WHERE cluster_id = $1 AND status IN ('ACTIVE','ACCEPTED','SOLD')) a
        WHERE c.id = $1""", cluster_id)


async def _become_ready(conn, cluster_id) -> bool:
    """OPEN -> READY once the total reaches READY_QTL. Returns True if this call made the change."""
    n = await conn.fetchval("""UPDATE clusters SET status = 'READY', version = version + 1, updated_at = now()
                               WHERE id = $1 AND status = 'OPEN' AND total_qtl >= $2 RETURNING 1""",
                            cluster_id, READY_QTL)
    return bool(n)


async def lock_key(conn, collection_point_id, crop: str) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"{collection_point_id}:{crop}")


async def join_cluster(conn, collection_point_id, crop: str):
    """Find the joinable (OPEN/READY) cluster for the key or create one. Caller holds lock_key()."""
    cid = await conn.fetchval("""SELECT id FROM clusters WHERE collection_point_id = $1 AND crop_code = $2
                                 AND status IN ('OPEN','READY')""", collection_point_id, crop)
    if not cid:
        cid = await conn.fetchval("INSERT INTO clusters (collection_point_id, crop_code) VALUES ($1, $2) RETURNING id",
                                  collection_point_id, crop)
    return cid


async def commit_listing(pool, s: dict) -> int:
    """Create (or return) the listing for this call session. Idempotent on session id. Returns the listing code."""
    d = s["data"]
    sid = uuid.UUID(s["id"])
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        f = await conn.fetchrow("SELECT collection_point_id FROM farmers WHERE id = $1", s["farmer_id"])
        await lock_key(conn, f["collection_point_id"], d["crop"])
        # listings.session_id references call_sessions: write a minimal row (the checkpoint keeps it current)
        await conn.execute("""
            INSERT INTO call_sessions (id, phone, farmer_id, kind, provider, provider_call_id, state, data, version)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (id) DO UPDATE SET state = EXCLUDED.state, data = EXCLUDED.data, updated_at = now()""",
            sid,
            s["phone"], s["farmer_id"], s["kind"], s["provider"], s["call_id"], s["state"], d, s["version"])
        done = await conn.fetchrow("SELECT code FROM listings WHERE session_id = $1", sid)
        if done:
            return done["code"]
        if await conn.fetchval("""SELECT 1 FROM listings WHERE farmer_id = $1 AND crop_code = $2
                                  AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED')""", s["farmer_id"], d["crop"]):
            raise ListingExists()
        cluster_id = await join_cluster(conn, f["collection_point_id"], d["crop"])
        floor = d.get("floor")
        row = await conn.fetchrow("""
            INSERT INTO listings (farmer_id, cluster_id, crop_code, qty_qtl, ask_price, afpp_at_listing,
                                  guardrail, source, session_id)
            VALUES ($1, $2, $3, $4, $5, $6, $7, 'IVR', $8) RETURNING code, qty_qtl, ask_price""",
            s["farmer_id"], cluster_id, d["crop"], d["qty"], d["price"],
            floor["afpp"] if floor else None, d.get("guardrail", "NONE"), sid)
        await recompute_cluster(conn, cluster_id)
        became_ready = await _become_ready(conn, cluster_id)
        # events, in the same transaction as the change
        seqs.append(await events.emit(conn, "listing.created", {
            "cluster_id": str(cluster_id), "crop_code": d["crop"], "qty_qtl": float(row["qty_qtl"]),
            "ask_price": float(row["ask_price"]), "source": "IVR"}))
        seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, cluster_id)))
        if became_ready:
            seqs.append(await events.emit(conn, "task.created", {"kind": "VERIFY", "ref_id": str(cluster_id)},
                                          "agent"))
        code = row["code"]
    await events.publish(seqs)                      # after commit
    return code


async def repool(conn, collection_point_id, crop: str, listing_ids: list, seqs: list[int], from_cluster=None) -> uuid.UUID | None:
    """Move these listings into the joinable (OPEN/READY) cluster for the pickup point and crop, creating it if needed.
    Caller holds lock_key() for the same key. Recomputes both clusters, may make the target READY, and adds the events."""
    if not listing_ids:
        return None
    target = await join_cluster(conn, collection_point_id, crop)
    await conn.execute("UPDATE listings SET cluster_id = $2 WHERE id = ANY($1::uuid[])", listing_ids, target)
    if from_cluster is not None and str(from_cluster) != str(target):
        await recompute_cluster(conn, from_cluster)
        seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, from_cluster)))
    await recompute_cluster(conn, target)
    became = await _become_ready(conn, target)
    seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, target)))
    if became:
        seqs.append(await events.emit(conn, "task.created", {"kind": "VERIFY", "ref_id": str(target)}, "agent"))
    return target


async def repool_cluster_listings(conn, cluster_id, seqs: list[int]) -> None:
    """After a cluster ends as NO_BID: its still-active lots move to the current joinable cluster so they can pool with new
    lots. The old cluster stays as history. Caller holds the cluster row lock and lock_key()."""
    c = await conn.fetchrow("SELECT collection_point_id, crop_code FROM clusters WHERE id = $1", cluster_id)
    ids = [r["id"] for r in await conn.fetch("SELECT id FROM listings WHERE cluster_id = $1 AND status = 'ACTIVE'", cluster_id)]
    await repool(conn, c["collection_point_id"], c["crop_code"], ids, seqs, from_cluster=cluster_id)


async def expire_listings(pool) -> dict:
    """Sweeper pass. ACTIVE lots past expires_at become EXPIRED (not while their cluster is in an auction), and proxy lots
    nobody confirmed within 48 hours expire too. Frees the farmer to list the crop again."""
    seqs: list[int] = []
    n_active = n_pending = 0
    async with pool.acquire() as conn, conn.transaction():
        rows = await conn.fetch("""UPDATE listings l SET status = 'EXPIRED' FROM clusters c
            WHERE c.id = l.cluster_id AND l.status = 'ACTIVE' AND l.expires_at <= now()
              AND c.status IN ('OPEN','READY','NO_BID','FAILED')
              AND NOT EXISTS (SELECT 1 FROM storage_lots s WHERE s.listing_id = l.id AND s.status = 'DEPOSITED')
            RETURNING l.cluster_id""")
        n_active = len(rows)
        rows2 = await conn.fetch("""UPDATE listings SET status = 'EXPIRED'
            WHERE status = 'PENDING_CONFIRM' AND created_at <= now() - interval '48 hours' RETURNING id, cluster_id""")
        n_pending = len(rows2)
        for r in rows2:                      # stop ringing the farmer, and tell the agent nobody confirmed it
            await conn.execute("""UPDATE call_jobs SET status = 'CANCELLED', updated_at = now() WHERE kind = 'PROXY_CONFIRM'
                                  AND payload->>'listing_id' = $1 AND status IN ('QUEUED','DIALING')""", str(r["id"]))
            from . import helper
            seq = await helper.flag_ticket(conn, str(r["id"]), "NOT_CONFIRMED_IN_48H")
            if seq:
                seqs.append(seq)
        for cid in {r["cluster_id"] for r in rows} | {r["cluster_id"] for r in rows2}:
            await recompute_cluster(conn, cid)
            seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, cid)))
    await events.publish(seqs)
    return {"expired": n_active, "expired_unconfirmed": n_pending}


WITHDRAWABLE_CLUSTER = ("OPEN", "READY", "NO_BID", "FAILED")


async def farmer_listings(pool, farmer_id) -> list[dict]:
    """What the farmer hears at "hear status": live lots plus lots that ended in the last 7 days, newest first.
    state: WAITING (no offer yet), OFFER (a buyer's price waits for the farmer's answer), SOLD, EXPIRED. Withdrawn lots are not read out."""
    rows = await pool.fetch("""
        SELECT l.id, l.crop_code, l.qty_qtl, l.ask_price, l.status, c.status AS cluster_status,
               (SELECT b.price_per_qtl FROM bid_responses r JOIN bids b ON b.id = r.bid_id
                 WHERE r.listing_id = l.id AND r.response = 'PENDING' AND b.status = 'CONFIRMING'
                 ORDER BY b.created_at DESC LIMIT 1) AS offer_price,
               (SELECT d.price_per_qtl FROM deal_lots dl JOIN deals d ON d.id = dl.deal_id
                 WHERE dl.listing_id = l.id AND d.status <> 'CANCELLED' ORDER BY d.created_at DESC LIMIT 1) AS sold_price
        FROM listings l JOIN clusters c ON c.id = l.cluster_id
        WHERE l.farmer_id = $1::uuid AND l.status <> 'WITHDRAWN'
          AND (l.status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED') OR l.created_at > now() - interval '7 days')
        ORDER BY l.created_at DESC LIMIT 5""", farmer_id)
    out = []
    for r in rows:
        if r["status"] in ("ACCEPTED", "SOLD"):                  # a deal exists: the buyer's price is what the farmer gets
            state, price = "SOLD", r["sold_price"] or r["ask_price"]
        elif r["status"] == "EXPIRED":
            state, price = "EXPIRED", None
        elif r["offer_price"] is not None and r["cluster_status"] == "CONFIRMING":
            state, price = "OFFER", r["offer_price"]
        else:
            state, price = "WAITING", None
        out.append({"id": str(r["id"]), "crop": r["crop_code"], "qty": int(round(float(r["qty_qtl"]))), "state": state,
                    "price": int(round(float(price))) if price is not None else None, "live": r["status"] in ("PENDING_CONFIRM", "ACTIVE", "ACCEPTED")})
    return out


async def live_lots(pool, farmer_id) -> list[dict]:
    """The farmer's live lots (at most the 3 the keypad can pick), oldest first."""
    rows = await pool.fetch("""SELECT id, crop_code, qty_qtl FROM listings WHERE farmer_id = $1::uuid
                               AND status IN ('PENDING_CONFIRM','ACTIVE','ACCEPTED') ORDER BY created_at LIMIT 3""", farmer_id)
    return [{"id": str(r["id"]), "crop": r["crop_code"], "qty": int(round(float(r["qty_qtl"])))} for r in rows]


async def withdraw_listing(pool, farmer_id, listing_id) -> str:
    """Withdraw one lot for its farmer. Returns 'WITHDRAWN', 'LOCKED' (the cluster is in an auction or has a deal, or the farmer already
    accepted an offer, so the lot is committed) or 'GONE' (not theirs, or not live any more). Same lock order as bidding: key lock, cluster row."""
    seqs: list[int] = []
    async with pool.acquire() as conn, conn.transaction():
        l = await conn.fetchrow("""SELECT l.cluster_id, c.collection_point_id, c.crop_code FROM listings l JOIN clusters c ON c.id = l.cluster_id
                                   WHERE l.id = $1::uuid AND l.farmer_id = $2::uuid""", listing_id, farmer_id)
        if not l:
            return "GONE"
        await lock_key(conn, l["collection_point_id"], l["crop_code"])
        c = await conn.fetchrow("SELECT id, status FROM clusters WHERE id = $1 FOR UPDATE", l["cluster_id"])
        cur = await conn.fetchval("SELECT status FROM listings WHERE id = $1::uuid FOR UPDATE", listing_id)
        if cur not in ("PENDING_CONFIRM", "ACTIVE", "ACCEPTED"):
            return "GONE"
        if cur == "ACCEPTED" or c["status"] not in WITHDRAWABLE_CLUSTER:
            return "LOCKED"
        if await conn.fetchval("""SELECT 1 FROM loans ln JOIN storage_lots s ON s.id = ln.storage_lot_id
                                  WHERE s.listing_id = $1::uuid AND ln.status IN ('ACCEPTED','DISBURSED')""", listing_id):
            return "LOCKED"                      # a lender has money against this grain
        await conn.execute("""UPDATE loans SET status = 'CLOSED' WHERE status IN ('REQUESTED','OFFERED') AND storage_lot_id IN
                              (SELECT id FROM storage_lots WHERE listing_id = $1::uuid)""", listing_id)
        await conn.execute("""UPDATE storage_lots SET status = 'RELEASED', closed_at = now()
                              WHERE listing_id = $1::uuid AND status IN ('BOOKED','DEPOSITED')""", listing_id)
        await conn.execute("UPDATE listings SET status = 'WITHDRAWN' WHERE id = $1::uuid", listing_id)
        await recompute_cluster(conn, c["id"])
        await conn.execute("""UPDATE clusters SET status = 'OPEN', version = version + 1 WHERE id = $1 AND status = 'READY' AND total_qtl < $2""",
                           c["id"], READY_QTL)
        seqs.append(await events.emit(conn, "cluster.updated", await views.cluster_view(conn, c["id"])))
    await events.publish(seqs)
    return "WITHDRAWN"
