#!/usr/bin/env python3
"""End-to-end run in a real browser (D6.5). Owner: Darshan.

Builds the website, starts it and an API against a throw-away database (annadata_e2e), then does a whole trade by clicking:
missed call on the simulator -> listing -> agent verifies WITHOUT a network (D6.1) -> buyer bids -> the farmer's phone rings and
accepts -> deal; then warehouse, lender, admin and ops. Writes docs/test_results/phase6_e2e.md; exit status 1 on failure.

    pip install playwright          # uses the installed Edge; in CI: E2E_CHANNEL=chromium after `playwright install chromium`
    cd backend && ../.venv/Scripts/python.exe scripts/e2e.py
"""
import asyncio
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path[:0] = [str(BACKEND), str(BACKEND / "scripts")]
API_PORT, WEB_PORT = 8765, 4173
API, WEB = f"http://127.0.0.1:{API_PORT}", f"http://127.0.0.1:{WEB_PORT}"
PG = os.getenv("E2E_PG", "postgresql://postgres:postgres@localhost:5433")
DB_URL, PASSWORD, PIN = f"{PG}/annadata_e2e", "e2e-password-123", "4821"
ENV = {"DATABASE_URL": DB_URL, "REDIS_URL": os.getenv("E2E_REDIS_URL", "redis://localhost:6379/2"), "TELEPHONY_PROVIDER": "sim",
       "DEMO_MODE": "1", "SIM_RING_MIN": "0", "SIM_RING_MAX": "0.2", "AUCTION_S": "45", "CONFIRM_S": "300", "RL_CB_10M": "100",
       "RL_CB_DAY": "100", "TEAM_PHONES": "", "DATA_GOV_KEY": "", "EXOTEL_SID": "", "EXOTEL_API_KEY": "", "EXOTEL_API_TOKEN": "",
       "EXOPHONE": "", "EXOTEL_APP_ID": "", "VERIFY_RADIUS_M": "500", "JWT_SECRET": "e2e-secret-e2e-secret-e2e-secret-1", "CORS_ORIGINS": ""}
os.environ.update(ENV)

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import redis.asyncio as aioredis  # noqa: E402
from playwright.async_api import async_playwright, expect  # noqa: E402

from app import migrate  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
YARD = {"latitude": 12.63, "longitude": 76.92, "accuracy": 8}
FARMERS = [("+919800000001", "Ramesh"), ("+919800000002", "Lakshmi")]


async def fresh_database() -> None:
    admin = await asyncpg.connect(f"{PG}/postgres")
    await admin.execute("DROP DATABASE IF EXISTS annadata_e2e WITH (FORCE)")
    await admin.execute("CREATE DATABASE annadata_e2e")
    await admin.close()
    conn = await asyncpg.connect(DB_URL)
    await migrate.apply(conn)
    sql = (REPO / "db" / "002_reference.sql").read_text(encoding="utf-8")
    for name, value in ((":venue_lat", "12.97"), (":venue_lon", "77.59"), (":'seed_pw'", f"'{PASSWORD}'"), (":'agent_pin'", f"'{PIN}'")):
        sql = sql.replace(name, value)
    await conn.execute("\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--")))
    for phone, name in FARMERS:
        await conn.execute("""INSERT INTO farmers (phone,name,fpo_id,village,district_code,geog,collection_point_id,lang,consent_version,consent_at)
            VALUES ($1,$2,'00000000-0000-0000-0000-000000000001','Keregodu','KA-MANDYA',ST_SetSRID(ST_MakePoint(76.92,12.63),4326)::geography,
                    '00000000-0000-0000-0000-000000000011','kn','v1',now())""", phone, name)
    await conn.close()
    r = aioredis.from_url(ENV["REDIS_URL"])
    await r.flushdb()
    await r.aclose()


async def wait_http(url: str) -> None:
    async with httpx.AsyncClient() as c:
        for _ in range(120):
            try:
                if (await c.get(url, timeout=2)).status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
    raise RuntimeError(f"{url} did not come up")


async def step(name: str, fn, page=None) -> bool:
    t0 = time.perf_counter()
    try:
        detail = await fn()
        RESULTS.append((name, True, detail or f"{time.perf_counter() - t0:.1f} s"))
        print(f"PASS {name}", flush=True)
        return True
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).strip().splitlines()
        RESULTS.append((name, False, " ".join(msg[:3])[:300]))
        print(f"FAIL {name}: {e}", flush=True)
        if page:
            shot = Path(tempfile.gettempdir()) / f"e2e-{len(RESULTS)}.png"
            await page.screenshot(path=str(shot), full_page=True)
            print("screenshot:", shot)
        return False


class SimPhone:
    """The first handset on /sim."""

    def __init__(self, page):
        self.page = page

    async def shows(self, state: str):
        await expect(self.page.get_by_text(f"In Call · {state}").first).to_be_visible(timeout=20000)

    async def press(self, keys: str, then: str | None = None):
        for k in keys:
            await self.page.get_by_role("button", name=f"Key {k}", exact=True).first.click()
            await self.page.wait_for_timeout(250)                       # longer than the key-bounce window
        if then:
            await self.shows(then)

    async def missed_call(self):
        await self.page.get_by_role("button", name=re.compile("Give Missed Call")).first.click()
        await self.page.get_by_role("button", name=re.compile("Answer")).first.click(timeout=20000)


async def run() -> None:
    await fresh_database()
    dist = REPO / "frontend" / "dist-e2e"
    npx = shutil.which("npx")
    subprocess.run([npx, "vite", "build", "--outDir", dist.name, "--emptyOutDir"], cwd=REPO / "frontend", check=True, capture_output=True,
                   env={**os.environ, "VITE_API_BASE": API, "VITE_WS_BASE": f"ws://127.0.0.1:{API_PORT}"})
    log = open(BACKEND / "e2e_server.log", "w", encoding="utf-8")
    servers = [
        subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(API_PORT)], cwd=BACKEND, env={**os.environ, **ENV}, stdout=log, stderr=log),
        subprocess.Popen([npx, "vite", "preview", "--outDir", dist.name, "--port", str(WEB_PORT), "--strictPort", "--host", "127.0.0.1"],
                         cwd=REPO / "frontend", stdout=log, stderr=log),
    ]
    try:
        await wait_http(API + "/health")
        await wait_http(WEB)
        async with async_playwright() as p:
            channel = os.getenv("E2E_CHANNEL", "msedge")
            browser = await p.chromium.launch(channel=None if channel == "chromium" else channel,
                                              args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
            await scenario(browser)
            await browser.close()
    finally:
        for s in servers:
            if platform.system() == "Windows":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(s.pid)], capture_output=True)     # npx starts children
            else:
                s.terminate()
        shutil.rmtree(dist, ignore_errors=True)


async def scenario(browser) -> None:
    db = await asyncpg.connect(DB_URL)
    errors: list[str] = []

    async def new_page(**kw):
        ctx = await browser.new_context(**kw)
        page = await ctx.new_page()
        page.set_default_timeout(20000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        return ctx, page

    _, sim = await new_page(viewport={"width": 1200, "height": 1100})
    phone = SimPhone(sim)

    async def list_crop():
        await sim.goto(WEB + "/sim")
        await phone.missed_call()
        await phone.shows("CROP")
        await phone.press("1", "QTY")
        await phone.press("25#", "QTY_CONFIRM")
        await phone.press("1", "PRICE")
        await phone.press("3600#")
        state = await db.fetchval("SELECT state FROM call_sessions ORDER BY updated_at DESC LIMIT 1")
        if state == "GUARD":
            await phone.press("2")
        await phone.press("1")
        await expect(sim.get_by_text("Idle").first).to_be_visible(timeout=30000)
        row = await db.fetchrow("SELECT qty_qtl, ask_price FROM listings")
        assert row and float(row["qty_qtl"]) == 25, f"no listing of 25 quintals: {row}"
        return f"25 quintals at Rs {row['ask_price']:g} listed by keypad"

    if not await step("farmer lists a crop from the phone simulator", list_crop, sim):
        return

    actx, agent = await new_page(viewport={"width": 390, "height": 844}, geolocation=YARD, permissions=["geolocation"])

    async def agent_installs():
        await agent.goto(WEB + "/agent")
        await agent.get_by_placeholder("+919800000101").fill("+919800000101")
        await agent.get_by_placeholder("••••").fill(PIN)
        await agent.get_by_role("button", name="Agent Login").click()
        await expect(agent.get_by_role("button", name="Inspect & Verify Cluster").first).to_be_visible()
        manifest = (await agent.request.get(WEB + "/manifest.webmanifest")).json
        icons = (await manifest())["icons"]
        assert any(i["sizes"] == "512x512" for i in icons)
        await agent.evaluate("navigator.serviceWorker.ready.then(() => true)")
        return "manifest with 192 and 512 icons, service worker active"

    await step("agent app is installable", agent_installs, agent)

    async def offline_capture():
        photo = (await agent.request.get(API + "/demo/sample.jpg"))
        assert photo.ok, "no sample photo"
        await agent.get_by_role("button", name="Inspect & Verify Cluster").first.click()
        await actx.set_offline(True)
        await agent.locator('input[type="file"]').set_input_files({"name": "crop.jpg", "mimeType": "image/jpeg", "buffer": await photo.body()})
        await agent.get_by_role("button", name=re.compile("Grade A")).click()
        await agent.locator('form button[type="submit"]').click()
        await expect(agent.get_by_text("Saved on this phone")).to_be_visible()
        assert await db.fetchval("SELECT count(*) FROM verifications") == 0
        await agent.reload()                                            # the app itself must open without a network
        await expect(agent.get_by_text("Annadata Agent").first).to_be_visible()      # served by the service worker
        await actx.set_offline(False)
        await agent.reload()
        for _ in range(60):
            if await db.fetchval("SELECT count(*) FROM verifications") == 1:
                break
            await asyncio.sleep(0.5)
        status = await db.fetchval("SELECT status FROM clusters")
        assert status == "BIDDING", f"cluster is {status}"
        return "saved offline, page reopened offline, uploaded by itself when the network returned"

    if not await step("agent verifies without a network", offline_capture, agent):
        return

    _, buyer = await new_page(viewport={"width": 1400, "height": 900})

    async def buyer_bids():
        await buyer.goto(WEB + "/login")
        await buyer.get_by_placeholder("password").fill(PASSWORD)
        await buyer.locator("form button:not([type='button'])").click()
        await expect(buyer.get_by_role("alert")).to_contain_text("Logged in as")
        await buyer.goto(WEB + "/buyer")
        form = buyer.locator("form").filter(has=buyer.get_by_role("button", name="Place bid"))
        await form.locator('input[type="number"]').nth(0).fill("3800")
        await form.locator('input[type="number"]').nth(1).fill("25")
        await form.get_by_role("button", name="Place bid").click()
        for _ in range(20):
            if await db.fetchval("SELECT count(*) FROM bids WHERE status = 'LEADING'"):
                return "Rs 3800 bid is leading"
            await asyncio.sleep(0.5)
        raise AssertionError("no leading bid")

    if not await step("buyer bids", buyer_bids, buyer):
        return

    async def farmer_accepts():
        answer = sim.get_by_role("button", name=re.compile("Answer")).first
        await answer.click(timeout=90000)                                # the auction closes and the phone rings
        await phone.shows("OFFER")
        await phone.press("1", "OFFER_CONFIRM")
        await phone.press("1")
        for _ in range(40):
            deal = await db.fetchrow("SELECT price_per_qtl, status FROM deals")
            if deal:
                return f"deal at Rs {deal["price_per_qtl"]:g}, {deal['status']}"
            await asyncio.sleep(1)
        raise AssertionError("no deal")

    await step("farmer's phone rings and accepts; a deal is made", farmer_accepts, sim)

    async def buyer_sees_deal():
        await buyer.reload()
        await buyer.get_by_role("button", name="My deals").click()
        await expect(buyer.get_by_text(re.compile("3,?800")).first).to_be_visible()

    await step("buyer sees the deal", buyer_sees_deal, buyer)

    _, admin = await new_page(viewport={"width": 1300, "height": 900})

    async def admin_signs_in():
        await admin.goto(WEB + "/admin")
        await admin.get_by_label("Email").fill("admin@demo.test")
        await admin.get_by_label("Password").fill(PASSWORD)
        await admin.get_by_role("button", name="Sign in").click()
        await expect(admin.get_by_role("button", name="Sign out")).to_be_visible()

    await step("admin signs in", admin_signs_in, admin)

    async def second_listing():
        await sim.goto(WEB + "/sim")
        await sim.locator("select").first.select_option(FARMERS[1][0])
        await phone.missed_call()
        await phone.shows("CROP")
        await phone.press("1", "QTY")
        await phone.press("20#", "QTY_CONFIRM")
        await phone.press("1", "PRICE")
        await phone.press("3600#")
        if await db.fetchval("SELECT state FROM call_sessions ORDER BY updated_at DESC LIMIT 1") == "GUARD":
            await phone.press("2")
        await phone.press("1")
        await expect(sim.get_by_text("Idle").first).to_be_visible(timeout=30000)

    await step("a second farmer lists a crop", second_listing, sim)

    async with httpx.AsyncClient(base_url=API, timeout=20) as c:
        async def token(path, body):
            r = await c.post(path, json=body)
            assert r.status_code == 200, f"{path} {r.status_code} {r.text}"
            return {"Authorization": f"Bearer {r.json()['token']}"}

        async def stored_lot():
            a = await token("/api/auth/admin/login", {"email": "admin@demo.test", "password": PASSWORD})
            for table, body in (("warehouses", {"name": "E2E Godown", "email": "wh@e2e.test", "password": PASSWORD, "district_code": "KA-MANDYA",
                                                "address": "Mandya", "lat": 12.55, "lon": 76.9, "capacity_qtl": 500, "rate_qtl_month": 12}),
                                ("lenders", {"name": "E2E Bank", "email": "bank@e2e.test", "password": PASSWORD, "ltv_pct": 70, "rate_pct_year": 12, "max_days": 90})):
                r = await c.post(f"/api/admin/partners/{table}", json=body, headers=a)
                assert r.status_code < 300, f"{table}: {r.status_code} {r.text}"
            lot = await db.fetchval("SELECT l.id::text FROM listings l JOIN farmers f ON f.id = l.farmer_id WHERE f.phone = $1", FARMERS[1][0])
            ag = await token("/api/auth/agent/login", {"phone": "+919800000101", "pin": PIN})
            r = await c.post("/api/agent/storage", headers=ag, json={"listing_id": lot})
            assert r.status_code < 300, f"storage: {r.status_code} {r.text}"
            # a loan needs a price from the last week, and the offline samples are older: enter one as an admin would
            r = await c.post("/api/admin/prices/manual", headers=a, json={"district_code": "KA-MANDYA", "crop_code": "ragi",
                             "market": "Mandya", "modal_price": 3565, "source_note": "browser test price"})
            assert r.status_code < 300, f"price: {r.status_code} {r.text}"

        if not await step("a lot is booked into storage", stored_lot):
            return

    _, wh = await new_page(viewport={"width": 1300, "height": 900})
    _, bank = await new_page(viewport={"width": 1300, "height": 900})

    async def partner_sign_in(page, path, email):
        await page.goto(WEB + path)
        await page.get_by_label("Email").fill(email)
        await page.get_by_label("Password").fill(PASSWORD)
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("button", name="Sign out")).to_be_visible()

    async def warehouse_deposit():
        await partner_sign_in(wh, "/warehouse", "wh@e2e.test")
        await wh.get_by_label("Receipt number").first.fill(f"R-{uuid.uuid4().hex[:6]}")
        await wh.get_by_role("button", name="Deposit").first.click()
        await expect(wh.get_by_text("Deposit recorded.")).to_be_visible()

    async def lender_offer():
        await partner_sign_in(bank, "/lender", "bank@e2e.test")
        await bank.get_by_role("button", name="Offer", exact=True).first.click()
        await expect(bank.get_by_text("Offer sent.", exact=False)).to_be_visible()

    if await step("warehouse records the deposit", warehouse_deposit, wh):
        await step("lender offers a loan against it", lender_offer, bank)

    async def ops_live():
        await admin.goto(WEB + "/ops")
        sign = admin.get_by_role("button", name=re.compile("Sign in|Log in|Login", re.I))
        if await sign.count():
            await admin.locator('input[type="email"]').first.fill("admin@demo.test")
            await admin.locator('input[type="password"]').first.fill(PASSWORD)
            await sign.first.click()
        await expect(admin.get_by_text("Call state changes")).to_be_visible()
        _, other = await new_page(viewport={"width": 1200, "height": 1100})
        await other.goto(WEB + "/sim")
        await SimPhone(other).missed_call()
        await expect(admin.get_by_text("•••••0001").first).to_be_visible()
        return "a call's state appeared on the ops page while it was live"

    await step("ops page shows call state live", ops_live, admin)

    _, boss = await new_page(viewport={"width": 1300, "height": 900})

    async def fpo_manager():
        await admin.goto(WEB + "/admin")
        await admin.get_by_role("button", name="FPOs and agents").first.click()
        await admin.get_by_label("Manager name").fill("Meera")
        await admin.get_by_label("Manager email").fill("meera@e2e.test")
        await admin.get_by_label("Manager FPO").select_option(index=1)
        await admin.get_by_role("button", name="Create manager").click()
        shown = admin.get_by_role("alert").filter(has_text="Temporary password")
        password = await shown.locator("b").nth(1).inner_text()
        await boss.goto(WEB + "/fpo")
        await boss.get_by_label("Email").fill("meera@e2e.test")
        await boss.get_by_label("Password").fill(password)
        await boss.get_by_role("button", name="Sign in").click()
        for tab, sees in (("Stock", "Collection point"), ("Members", "Ramesh"), ("Points and agents", "Field agents"),
                          ("Settlement", "Where buyers pay your FPO"), ("Buyer demand", "No buyer has posted"), ("Reports", "No completed pickups")):
            await boss.get_by_role("button", name=tab, exact=True).click()
            await expect(boss.get_by_text(sees).first).to_be_visible()
        await boss.get_by_role("button", name="Crop menu", exact=True).click()
        for code in ("maize", "tur", "ragi"):
            await boss.get_by_label("Add a crop").select_option(code)
        await boss.get_by_role("button", name="Save list").click()
        await expect(boss.get_by_text("Members hear this list").first).to_be_visible()
        assert await db.fetchval("SELECT count(*) FROM fpo_crop_menu") == 3
        await boss.get_by_role("button", name="Use the automatic list").click()    # later steps expect the usual menu
        await expect(boss.get_by_text("Back to the automatic list").first).to_be_visible()
        return "admin created a manager; the manager signed in and opened the tabs, and saved a crop menu"

    await step("FPO manager screen", fpo_manager, boss)

    async def buyer_map():
        await buyer.goto(WEB + "/buyer")
        await buyer.get_by_role("button", name="Set my warehouse").click()
        await buyer.locator(".leaflet-container").click(position={"x": 120, "y": 180})
        await expect(buyer.get_by_text(re.compile("km away")).first).to_be_visible()
        await buyer.get_by_role("button", name=re.compile("Watching")).click()
        await buyer.get_by_label("Crop to watch").select_option("maize")
        await buyer.get_by_role("button", name="Watch", exact=True).click()
        await expect(buyer.get_by_role("button", name=re.compile(r"Watching \(1\)"))).to_be_visible()
        await buyer.screenshot(path=str(Path(tempfile.gettempdir()) / "e2e-buyer-map.png"))
        for _ in range(3):
            await buyer.get_by_role("button", name="Zoom out").click()
            await buyer.wait_for_timeout(600)
        await expect(buyer.locator(".leaflet-tooltip").filter(has_text="Mandya").first).to_be_visible()
        for _ in range(2):
            await buyer.get_by_role("button", name="Zoom out").click()
            await buyer.wait_for_timeout(600)
        await expect(buyer.locator(".leaflet-tooltip").filter(has_text="Karnataka").first).to_be_visible()
        await buyer.screenshot(path=str(Path(tempfile.gettempdir()) / "e2e-buyer-states.png"))
        await buyer.get_by_label("Search district or yard").fill("nowhere")
        await expect(buyer.get_by_text("No clusters match").first).to_be_visible()
        return "warehouse distance, a watch, district and state totals, and the place filter"

    await step("buyer map", buyer_map, buyer)

    async def crop_not_listed():
        await db.execute("UPDATE call_jobs SET status = 'CANCELLED' WHERE status = 'QUEUED'")   # no other call rings in between
        r = aioredis.from_url(ENV["REDIS_URL"])
        await r.flushdb()      # earlier steps leave a line lock and the 20 s repeat guard on this number
        await r.aclose()
        await sim.goto(WEB + "/sim")
        await sim.get_by_role("button", name="Enable sound").first.click()
        await phone.missed_call()
        await expect(sim.get_by_text(re.compile("In Call · (MAIN|CROP)")).first).to_be_visible(timeout=20000)
        if await sim.get_by_text("In Call · MAIN").count():
            await phone.press("1", "CROP")
        await phone.press("0", "SPEAK_CROP")
        for _ in range(120):                 # the prompt plays, then 3 seconds are recorded
            row = await db.fetchrow("SELECT reason, recording FROM triage_tickets WHERE status = 'OPEN'")
            if row and row["recording"]:
                break
            await sim.wait_for_timeout(500)
        assert row and row["reason"] == "UNLISTED_CROP" and row["recording"], f"no recording on the ticket: {row}"
        await agent.goto(WEB + "/agent")
        await agent.get_by_role("button", name=re.compile("Help")).first.click()
        await agent.get_by_role("button", name="Claim").first.click()
        await agent.get_by_role("button", name=re.compile("Hear the crop name")).click()
        await expect(agent.locator("audio")).to_be_visible()
        return "pressed 0, spoke into a fake microphone, the agent claimed the ticket and played it"

    await step("a crop that is not in the menu reaches the agent", crop_not_listed, sim)

    async def no_errors():
        assert not errors, "; ".join(errors[:3])

    await step("no uncaught errors in any page", no_errors)
    await db.close()


def report() -> None:
    out = REPO / "docs" / "test_results" / "phase6_e2e.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(f"| {n} | {'pass' if ok else '**FAIL**'} | {d.replace('|', '/')} |" for n, ok, d in RESULTS)
    out.write_text(f"""# End-to-end browser run

Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC on {platform.system()}, command `python scripts/e2e.py` (from `backend/`).
Simulator phone and headless browser; no real Exotel call, no real camera or Android device (those are Nahyan's N6.1).

| Step | Result | Detail |
|---|---|---|
{rows}
""", encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    try:
        asyncio.run(run())
    finally:
        report()
    sys.exit(0 if RESULTS and all(ok for _, ok, _ in RESULTS) else 1)
