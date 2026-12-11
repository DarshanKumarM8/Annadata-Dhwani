"""Phase 5 / D5.2: the sell-or-hold advisor. The maths (rising, flat, falling, thin data), the keypad flow, the explanation guard."""
import re
from pathlib import Path

import pytest
import yaml

from app.api import advice as advice_api
from app.engine import flows
from app.services import advisor
from test_engine import FakeDeps, walk


def series(start, slope, n=30, noise=0.0):
    return [(i, start + slope * i + (noise if i % 2 else -noise)) for i in range(n)]


def run(ser, **kw):
    base = dict(here=ser[-1][1] * 0.95 - 100, others=[], series=ser, shelf_life_days=365, storage_per_month=20, interest_pct_year=12,
                shrink_pct_month=0.3, urgency_level="LOW", basis="DISTRICT_FRESH", data_days=len(ser))
    return advisor.decide(**(base | kw))


def kinds(a):
    return {o["kind"]: o for o in a["options"]}


def test_rising_prices_with_long_shelf_life_say_hold_with_a_range():
    a = run(series(3000, 15, noise=10))
    h = kinds(a)["HOLD"]
    assert a["recommendation"] == "HOLD" and "RISING_TREND" in a["reason_codes"] and "LONG_SHELF_LIFE" in a["reason_codes"]
    assert h["range"][0] < h["expected_net_per_qtl"] < h["range"][1] and h["days"] == 21 and h["storage_cost"] == 14
    assert a["confidence"] == "HIGH" and a["basis"] == "DISTRICT_FRESH"


def test_flat_prices_say_sell():
    a = run(series(3000, 0, noise=30))
    assert a["recommendation"] == "SELL_HERE" and "FLAT_TREND" in a["reason_codes"]


def test_falling_prices_say_sell():
    a = run(series(3600, -15, noise=10))
    assert a["recommendation"] == "SELL_HERE" and "FALLING_TREND" in a["reason_codes"]


def test_thin_data_gives_no_forecast_and_low_confidence():
    a = run(series(3000, 15, n=6))
    assert "HOLD" not in kinds(a) and a["recommendation"] == "SELL_HERE" and "THIN_DATA" in a["reason_codes"] and a["confidence"] == "LOW"
    assert run(series(3000, 15), basis="STATE_7D")["confidence"] == "LOW"
    assert run(series(3000, 15, n=15), data_days=15)["confidence"] == "MEDIUM"


def test_critical_urgency_never_recommends_hold():
    ser = series(3000, 15, noise=10)
    assert run(ser)["recommendation"] == "HOLD"
    a = run(ser, urgency_level="CRITICAL")
    assert a["recommendation"] != "HOLD" and "CRITICAL_URGENCY" in a["reason_codes"]


def test_short_shelf_life_blocks_hold():
    a = run(series(3000, 15, noise=10), shelf_life_days=30)
    assert a["recommendation"] != "HOLD" and "SHORT_SHELF_LIFE" in a["reason_codes"]


def test_a_noisy_range_blocks_hold():
    a = run(series(3000, 2, noise=400))                          # tiny trend, huge swings: the gain is smaller than the uncertainty
    assert a["recommendation"] != "HOLD"


def test_a_better_mandi_wins_only_when_it_beats_selling_here_after_costs():
    ser = series(3000, 0, noise=5)
    far = [{"mandi": "Mysuru", "distance_km": 42, "net_per_qtl": ser[-1][1] * 0.95 - 100 + 120}]
    a = run(ser, others=far)
    assert a["recommendation"] == "SELL_AT" and kinds(a)["SELL_AT"]["mandi"] == "Mysuru" and "BETTER_PRICE_NEARBY" in a["reason_codes"]
    near = [{"mandi": "Mysuru", "distance_km": 42, "net_per_qtl": ser[-1][1] * 0.95 - 100 + 20}]
    assert run(ser, others=near)["recommendation"] == "SELL_HERE"


def test_net_prices_subtract_the_costs():
    assert advisor.net_here(3000, 0.02, 100, 30) == pytest.approx(2810)
    assert advisor.net_at(3200, 0.02, 30, 40, 1.2) == pytest.approx(3200 * 0.98 - 48 - 30)


def test_the_robust_slope_ignores_one_wild_price():
    pts = [(i, 3000 + 10 * i) for i in range(30)]
    pts[15] = (15, 9000)
    m, _ = advisor.theil_sen(pts)
    assert m == pytest.approx(10, abs=0.5)


def test_template_explanation_only_uses_numbers_from_the_result():
    a = run(series(3000, 15, noise=10))
    a |= {"crop": "ragi", "price_date": "2026-12-01", "modal_price_here": 3450}
    text = advisor.template_explanation(a)
    assert advice_api.check_text(text, a) and "forecast" in text and str(kinds(a)["HOLD"]["range"][0]) in text


def test_a_model_text_with_an_invented_number_is_rejected():
    a = run(series(3000, 15, noise=10))
    ok = f"Hold. You could get about ₹{kinds(a)['HOLD']['expected_net_per_qtl']:,} per quintal in {kinds(a)['HOLD']['days']} days."
    assert advice_api.check_text(ok, a)
    assert not advice_api.check_text("Hold. You could get about ₹4,321 per quintal.", a)
    assert not advice_api.check_text("This will earn you 12345 more.", a)


# ------------------------------------------------------------------ keypad

ADVICE = {"options": [{"kind": "SELL_HERE", "net_per_qtl": 3430}, {"kind": "SELL_AT", "mandi": "Mysuru", "distance_km": 42, "net_per_qtl": 3512},
                      {"kind": "HOLD", "days": 21, "expected_net_per_qtl": 3650, "range": [3480, 3790], "storage_cost": 14, "interest_cost": 20,
                       "shrinkage_cost": 6}],
          "recommendation": "HOLD", "confidence": "MEDIUM", "basis": "DISTRICT_7D", "data_days": 34,
          "reason_codes": ["RISING_TREND", "LONG_SHELF_LIFE"]}


class AdviceDeps(FakeDeps):
    def __init__(self, advice=ADVICE, **kw):
        super().__init__(live=["maize"], **kw)
        self.advice, self.asked = advice, []

    async def get_advice(self, fid, crop):
        self.asked.append(crop)
        return self.advice


async def test_main_menu_key_4_asks_for_the_crop_then_reads_the_advice():
    d = AdviceDeps()
    acts, s = await walk(d, ["4", "1"])
    assert acts[1].state == "CROP" and acts[2].state == "ADVICE" and d.asked == ["ragi"]
    c = acts[2].clips
    assert c[:2] == ["advice_intro", "crop_ragi"] and "advice_trend_rising" in c and "advice_rec_hold_pre" in c
    assert c[-3:] == ["advice_conf_medium", "advice_forecast", "advice_options"]
    assert c.count("rupees_per_qtl") >= 5 and "d_3" in c


async def test_advice_keys():
    d = AdviceDeps()
    acts, s = await walk(d, ["4", "1", "9"])
    assert acts[-1].state == "ADVICE" and acts[-1].clips == acts[-2].clips              # 9 repeats
    acts, s = await walk(AdviceDeps(), ["4", "1", "1"])
    assert acts[-1].state == "QTY"                                                      # 1 = list this crop now (ragi is not yet listed)
    acts, s = await walk(AdviceDeps(), ["4", "1", "5"])
    assert acts[-1].state == "ADVICE" and acts[-1].clips[0] == "bad_input"
    acts, s = await walk(AdviceDeps(), ["4", "1", None, None, None])
    assert acts[-1].state == "BYE"


async def test_no_price_data_says_so_and_goes_back():
    acts, s = await walk(AdviceDeps(advice=None), ["4", "1"])
    assert acts[-1].state == "MAIN" and acts[-1].clips[0] == "advice_none"


async def test_listing_after_advice_does_not_stay_in_advice_mode():
    d = AdviceDeps()
    acts, s = await walk(d, ["4", "1", "1", "17", "1", "3600", "1"])
    assert acts[-1].state == "DONE" and d.committed[0]["crop"] == "ragi"


def test_every_advice_clip_is_in_the_contract_and_prompts():
    root = Path(__file__).resolve().parents[2]
    ids = set((root / "contracts" / "clip_ids.txt").read_text(encoding="utf-8").split())
    prompts = yaml.safe_load((Path(__file__).resolve().parents[1] / "prompts.yaml").read_text(encoding="utf-8"))
    variants = [ADVICE, ADVICE | {"recommendation": "SELL_AT", "confidence": "LOW", "reason_codes": ["FALLING_TREND"]},
                ADVICE | {"recommendation": "SELL_HERE", "confidence": "HIGH", "reason_codes": ["FLAT_TREND"]},
                ADVICE | {"recommendation": "SELL_HERE", "reason_codes": ["THIN_DATA"], "options": ADVICE["options"][:1]}]
    seen = set()
    for a in variants:
        for c in flows.advice_clips("ragi", a):
            if re.match(r"(d_\d|qty_|crop_)", c):
                continue
            assert c in ids and c in prompts, c
            if c.startswith("advice_"):
                assert set(prompts[c]) >= {"en", "kn", "hi"}, c
            seen.add(c)
    assert {"advice_trend_unknown", "advice_conf_high", "advice_rec_sell_at"} <= seen
    assert "main_menu_v3" in ids and "advice_none" in ids


# ------------------------------------------------------------------ database + endpoint

from datetime import timedelta  # noqa: E402

from test_reliability import STACK_UP  # noqa: E402

if STACK_UP:
    from test_phase5_schedule import run as run_db  # noqa: E402

CROP = "horse_gram"                       # no seeded prices: the test owns every row it reads


async def _seed(pool):
    from app.services import pricing
    today = pricing.today_ist()
    cp = await pool.fetchrow("SELECT id::text, district_code, ST_Y(geog::geometry) lat, ST_X(geog::geometry) lon FROM collection_points LIMIT 1")
    await pool.execute("DELETE FROM mandi_prices WHERE crop_code = $1", CROP)
    for i in range(30):
        d = today - timedelta(days=29 - i)
        await pool.execute("""INSERT INTO mandi_prices (district_code, crop_code, market, price_date, modal_price, source)
                              VALUES ($1, $2, 'Here APMC', $3, $4, 'test'), ($1, $2, 'ZZ Far Mandi', $3, $5, 'test')""",
                           cp["district_code"], CROP, d, 5000 + 20 * i + (7 if i % 2 else -7), 5100 + 20 * i)
    await pool.execute("DELETE FROM mandis WHERE name = 'ZZ Far Mandi'")
    await pool.execute("INSERT INTO mandis (name, district_code, lat, lon) VALUES ('ZZ Far Mandi', $1, $2, $3)",
                       cp["district_code"], cp["lat"] + 0.36, cp["lon"])             # about 40 km north
    return cp


async def _clean(pool):
    await pool.execute("DELETE FROM mandi_prices WHERE crop_code = $1", CROP)
    await pool.execute("DELETE FROM mandis WHERE name = 'ZZ Far Mandi'")
    await pool.execute("DELETE FROM advice_log WHERE crop_code = $1", CROP)


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_advise_from_real_prices_with_a_nearby_mandi():
    async def body(pool):
        cp = await _seed(pool)
        try:
            a = await advisor.advise(pool, crop=CROP, collection_point_id=cp["id"])
            o = {x["kind"]: x for x in a["options"]}
            assert a["data_days"] == 30 and "RISING_TREND" in a["reason_codes"] and "HOLD" in o
            assert o["SELL_AT"]["mandi"] == "ZZ Far Mandi" and 35 <= o["SELL_AT"]["distance_km"] <= 45
            assert o["HOLD"]["range"][0] < o["HOLD"]["expected_net_per_qtl"] < o["HOLD"]["range"][1]
            assert a["note"].startswith("This is a forecast") and a["basis"] in ("DISTRICT_FRESH", "DISTRICT_7D", "STATE_7D")
            assert await advisor.advise(pool, crop="tur", collection_point_id=cp["id"]) is None            # no prices at all: no advice
        finally:
            await _clean(pool)
    run_db(body)


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack is not running")
def test_advice_endpoints_need_a_login_and_log_the_template_explanation():
    from fastapi.testclient import TestClient
    from app.main import app
    from test_d5 import hdr
    from test_d4 import PASSWORD
    with TestClient(app) as client:
        cp = client.portal.call(_seed, __import__("app.db", fromlist=["pool"]).pool)
        try:
            assert client.get(f"/api/advice?crop={CROP}&collection_point_id={cp['id']}").status_code == 401
            tok = client.post("/api/auth/admin/login", json={"email": "admin@demo.test", "password": PASSWORD}).json()["token"]
            r = client.get(f"/api/advice?crop={CROP}&collection_point_id={cp['id']}", headers=hdr(tok))
            assert r.status_code == 200 and r.json()["recommendation"] in ("HOLD", "SELL_AT", "SELL_HERE")
            e = client.post("/api/advice/explain", headers=hdr(tok), json={"crop": CROP, "collection_point_id": cp["id"]}).json()
            assert e["source"] == "TEMPLATE" and advice_api.check_text(e["explanation"], e["advice"]) and "forecast" in e["explanation"]
            n = client.portal.call(__import__("app.db", fromlist=["pool"]).pool.fetchval, "SELECT count(*) FROM advice_log WHERE crop_code = $1", CROP)
            assert n == 1
            assert client.get("/api/advice?crop=tur&collection_point_id=" + cp["id"], headers=hdr(tok)).json()["error"] == "NO_PRICE_DATA"
            assert client.get("/api/advice", headers=hdr(tok)).status_code == 422
        finally:
            client.portal.call(_clean, __import__("app.db", fromlist=["pool"]).pool)
