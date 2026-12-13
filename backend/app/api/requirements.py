"""Buyer requirements API (Phase 7). Owner: Darshan. Logic in services/requirements.py."""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from .. import db
from ..services import requirements as reqs
from .auth import ApiError, require

router = APIRouter(prefix="/api")


@router.get("/requirements/options")
async def options(_: dict = Depends(require("buyer", "agent"))):
    """What the form offers: crops with their price limits, and districts."""
    crops = await db.pool.fetch("SELECT code, name_en, min_price, max_price FROM crops ORDER BY name_en")
    districts = await db.pool.fetch("SELECT code, name, state FROM districts ORDER BY state, name")
    return {"crops": [{"code": c["code"], "name": c["name_en"], "min_price": float(c["min_price"]), "max_price": float(c["max_price"])}
                      for c in crops],
            "districts": [dict(d) for d in districts], "max_days": reqs.MAX_DAYS}


@router.get("/requirements")
async def open_requirements(district: str | None = None, crop: str | None = None, who: dict = Depends(require("buyer"))):
    """Open requirements. A buyer sees which are their own but not who posted the others; an admin sees everyone."""
    admin = who["role"] == "admin"
    return {"requirements": await reqs.open_list(db.pool, None if admin else who["sub"], admin, district, crop)}


@router.post("/requirements")
async def post_requirement(body: dict, who: dict = Depends(require("buyer"))):
    if who["role"] == "admin":
        raise ApiError(403, "FORBIDDEN")
    return JSONResponse(await reqs.create(db.pool, who["sub"], body), status_code=201)


@router.get("/requirements/mine")
async def my_requirements(who: dict = Depends(require("buyer"))):
    return {"requirements": await reqs.mine(db.pool, who["sub"])}


@router.post("/requirements/{rid}/cancel")
async def cancel_requirement(rid: str, who: dict = Depends(require("buyer"))):
    return await reqs.cancel(db.pool, who["sub"], rid)


@router.get("/agent/requirements")
async def agent_requirements(who: dict = Depends(require("agent"))):
    """What buyers want in this agent's district, with each buyer's record, so the FPO can tell members what to bring."""
    district = await db.pool.fetchval("SELECT f.district_code FROM agents a JOIN fpos f ON f.id = a.fpo_id WHERE a.id = $1::uuid", who["sub"])
    return {"district": district, "requirements": await reqs.open_list(db.pool, None, True, district)}
