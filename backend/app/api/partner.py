"""Warehouse and lender portals (D5.4). Owner: Darshan. Neither ever sees a farmer's name or phone."""
from fastapi import APIRouter, Depends

from .. import db
from ..services import storage
from .auth import ApiError, require

router = APIRouter(prefix="/api")
warehouse = Depends(require("warehouse"))
lender = Depends(require("lender"))


async def _guard(coro):
    try:
        return await coro
    except ValueError:                      # a malformed id
        raise ApiError(404, "NOT_FOUND")


async def _me(table: str, who: dict) -> dict:
    r = await db.pool.fetchrow(f"SELECT name, sample FROM {table} WHERE id = $1::uuid AND active", who["sub"])
    if not r:
        raise ApiError(403, "FORBIDDEN")    # the account was switched off after sign-in
    return dict(r)


@router.get("/warehouse/lots")
async def warehouse_lots(who: dict = warehouse):
    return {"warehouse": await _me("warehouses", who), "lots": await storage.warehouse_lots(db.pool, who["sub"])}


@router.post("/warehouse/lots/{lot_id}/deposit")
async def deposit(lot_id: str, body: dict, who: dict = warehouse):
    await _me("warehouses", who)
    return await _guard(storage.deposit(db.pool, who["sub"], lot_id, body.get("qty_qtl"), body.get("grade"), body.get("receipt_no")))


@router.post("/warehouse/lots/{lot_id}/release")
async def release(lot_id: str, who: dict = warehouse):
    await _me("warehouses", who)
    return await _guard(storage.release(db.pool, who["sub"], lot_id))


@router.get("/lender/lots")
async def lender_lots(who: dict = lender):
    me = await _me("lenders", who)
    terms = await db.pool.fetchrow("SELECT ltv_pct, rate_pct_year, max_days FROM lenders WHERE id = $1::uuid", who["sub"])
    return {"lender": me | {k: float(v) for k, v in terms.items()}, "lots": await storage.lender_lots(db.pool, who["sub"])}


@router.post("/lender/lots/{lot_id}/offer")
async def offer(lot_id: str, body: dict, who: dict = lender):
    await _me("lenders", who)
    return await _guard(storage.offer(db.pool, who["sub"], lot_id, body.get("amount")))


@router.post("/lender/loans/{loan_id}/{step}")
async def step(loan_id: str, step: str, who: dict = lender):
    await _me("lenders", who)
    if step not in ("disburse", "repaid"):
        raise ApiError(404, "NOT_FOUND")
    return await _guard(storage.lender_step(db.pool, who["sub"], loan_id, step))
