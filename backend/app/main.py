"""FastAPI entry point. Run from backend/:  uvicorn app.main:app --port 8000. Owner: Darshan."""
import asyncio
import logging
import os
import re
import time
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from . import cache, db, migrate
from .config import ROOT, production_problems, settings
from .engine.deps import PgDeps
from .api import admin, advice, agent, agent_ui, auth, buyer, clusters, fpo, ops, partner, requirements, watches, ws
from .engine import guard
from .services import bidding, errlog, jobs, obs, scheduler, sweeper
from .telephony import exotel, sim

obs.setup_logging(os.getenv("LOG_FORMAT", "text" if settings.demo_mode else "json") == "json")
errlog.install()

SAMPLE = ROOT / "contracts" / "fixtures" / "sample.wav"


async def _ensure_prices() -> None:
    """A fresh database has no mandi prices, so every reference-price box would be empty: load them once at start."""
    from .services import pricing
    try:
        if not await db.pool.fetchval("SELECT count(*) FROM mandi_prices"):
            logging.getLogger("startup").info("no mandi prices yet: loaded %s price floors", await pricing.refresh(db.pool, cache.redis))
    except Exception:
        logging.getLogger("startup").warning("price load at start failed", exc_info=True)


async def _warm_prompts() -> None:
    """Mix the prompts every call starts with, so the first caller of the day does not wait for audio to be built."""
    from .engine.audio_shim import mix_url
    sets = [["welcome", "kn:lang_option", "hi:lang_option", "en:lang_option"], ["consent"], ["main_menu_v4"], ["ask_qty"],
            ["crop_menu_intro", "cropkey_ragi_1", "cropkey_paddy_common_2", "cropkey_maize_3", "crop_other_0"]]
    try:
        for lang in ("kn", "hi", "en"):
            for clips in sets:
                await asyncio.to_thread(mix_url, clips, lang)
    except Exception:
        logging.getLogger("startup").warning("prompt pre-load stopped early", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    problems = production_problems()
    if problems:
        # refuse to run a production server on example secrets; uvicorn reports this and exits
        raise RuntimeError("Production start refused (DEMO_MODE=0): " + "; ".join(problems)
                           + ". Set real values in .env, or DEMO_MODE=1 for a demo.")
    pool = await db.connect()
    async with pool.acquire() as conn:
        await migrate.apply(conn)                  # schema changes land before anything reads the tables
    await cache.connect()
    await guard.clear_locks()
    app.state.deps = PgDeps(pool)
    if settings.provider == "exotel" and not settings.public_base_url.startswith("https://"):
        logging.getLogger("startup").warning("PUBLIC_BASE_URL=%s is not an https address: Exotel cannot fetch the prompts", settings.public_base_url)
    warm = asyncio.create_task(_warm_prompts())
    prices = asyncio.create_task(_ensure_prices())
    sweep = asyncio.create_task(sweeper.run())
    hub = asyncio.create_task(ws.hub.run())
    auctions = asyncio.create_task(bidding.run())
    worker = asyncio.create_task(jobs.run())
    sched = asyncio.create_task(scheduler.run())
    yield
    warm.cancel()
    prices.cancel()
    sweep.cancel()
    hub.cancel()
    auctions.cancel()
    worker.cancel()
    sched.cancel()
    await cache.close()
    await db.close()


app = FastAPI(title="Annadata Dhwani", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins(), allow_methods=["*"], allow_headers=["*"])
app.add_middleware(obs.Observe)
app.include_router(requirements.router)
app.include_router(fpo.router)
app.include_router(watches.router)
app.include_router(sim.router)
app.include_router(exotel.router)
app.include_router(ops.router)
app.include_router(admin.router)
app.include_router(advice.router)
app.include_router(partner.router)
app.include_router(auth.router)
app.include_router(clusters.router)
app.include_router(buyer.router)
app.include_router(agent.router)
app.include_router(agent_ui.router)
app.include_router(ws.router)


@app.exception_handler(auth.ApiError)
async def api_error(_: Request, e: auth.ApiError):
    return JSONResponse(e.body, status_code=e.status)


@app.exception_handler(HTTPException)
async def http_error(_: Request, e: HTTPException):
    # contract error shape is {"error": CODE, ...}, not FastAPI's {"detail": ...}
    return JSONResponse(e.detail if isinstance(e.detail, dict) else {"error": str(e.detail)},
                        status_code=e.status_code)


@app.api_route("/audio/mix/{name}", methods=["GET", "HEAD"])   # Exotel sends HEAD before it plays a URL
async def audio_mix(name: str):
    """Mixed prompt WAVs. Falls back to the sample beep while services/audio.py (H4) is not merged."""
    f = settings.audio_dir / "mix" / name
    if f.is_file() and f.resolve().parent == (settings.audio_dir / "mix").resolve():
        return FileResponse(f, media_type="audio/wav")
    return FileResponse(SAMPLE, media_type="audio/wav")


@app.get("/demo/sample.jpg", include_in_schema=False)
async def demo_sample_photo():
    """A real grain-sample photo for the demo board's "Agent verifies sample" button (there is no camera on that page)."""
    if not settings.demo_mode:
        raise HTTPException(404, {"error": "NOT_FOUND"})
    return FileResponse(Path(__file__).parent / "static" / "sample_grain.jpg", media_type="image/jpeg")


@app.get("/demo", include_in_schema=False)
async def demo_board():
    """One-page live board for judges: clusters, bids, deals and the event feed. Stopgap until the real UIs merge."""
    if not settings.demo_mode:
        raise HTTPException(404, {"error": "NOT_FOUND"})
    return FileResponse(Path(__file__).parent / "static" / "demo.html", media_type="text/html")


@app.api_route("/media/v/{name}", methods=["GET", "HEAD"])
async def media(name: str):
    f = settings.media_dir / "v" / name
    if f.is_file() and f.resolve().parent == (settings.media_dir / "v").resolve():
        return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"})   # unique file name per photo
    return FileResponse(ROOT / "contracts" / "fixtures" / "sample.svg", media_type="image/svg+xml")


@app.get("/health")
async def health():
    out = {"db": "down", "redis": "down", "provider": settings.provider}
    mix = settings.audio_dir / "mix"
    out["tts_clips"] = len(list(mix.glob("*.wav"))) if mix.is_dir() else 0
    try:
        await db.pool.fetchval("SELECT 1")
        out["db"] = "ok"
        await cache.redis.ping()
        out["redis"] = "ok"
        age = await db.pool.fetchval("SELECT current_date - max(price_date) FROM mandi_prices")
        out["price_age_days"] = age
        out["queue_depth"] = await db.pool.fetchval("SELECT count(*) FROM call_jobs WHERE status = 'QUEUED'")
        out["budget"] = {"calls_today": int(await cache.redis.get(f"budget:calls:{time.strftime('%Y%m%d')}") or 0),
                         "limit": settings.daily_call_budget}
        err = next((e for e in errlog.recent(50) if e["logger"].startswith("exotel")), None)
        out["last_exotel_error"] = err and {"at": err["at"], "message": re.sub(r"\d{6,}", "***", err["message"])[:120]}
        if age is None or age > scheduler.STALE_DAYS:
            out["alarms"] = ["PRICES_STALE"]               # the daily price runs are failing: farmers get old reference prices
    except Exception:
        return JSONResponse(out, status_code=503)
    return out
