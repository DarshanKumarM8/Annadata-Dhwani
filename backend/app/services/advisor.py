"""Sell-or-hold advisor (D5.2). Owner: Darshan.

All numbers are plain code. A language model may later put the result into words (api/advice.py), but it is never asked for a number and
its text is rejected if it contains one that is not in the result.

advise(...) returns {"options": [...], "recommendation", "confidence", "basis", "data_days", "reason_codes", "range_note"}.
"""
import math
from datetime import timedelta
from statistics import median

from .. import db
from . import pricing

HOLD_DAYS = 21
MIN_TREND_DAYS = 10            # fewer days of data: no forecast, so no HOLD option
FLAT_PCT_PER_DAY = 0.001       # slope under 0.1 % of price per day counts as flat
MIN_BETTER_RS = 50             # another mandi must beat selling here by this much per quintal (after costs)


# ------------------------------------------------------------------ pure maths

def theil_sen(points: list[tuple[float, float]]) -> tuple[float, float]:
    """Robust line through (day, price): median of pairwise slopes, intercept from the medians. One wild price cannot move it."""
    slopes = [(p2 - p1) / (d2 - d1) for i, (d1, p1) in enumerate(points) for (d2, p2) in points[i + 1:] if d2 != d1]
    if not slopes:
        return 0.0, points[0][1] if points else 0.0
    m = median(slopes)
    b = median([p - m * d for d, p in points])
    return m, b


def percentile(vals: list[float], q: float) -> float:
    s = sorted(vals)
    if not s:
        return 0.0
    k = (len(s) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def forecast(series: list[tuple[float, float]], days: int) -> dict:
    """series: (day number, daily modal price), the last point is today. Expected price in `days` days with a 10th-90th percentile range
    (the spread of the residuals, scaled by the square root of the horizon)."""
    m, b = theil_sen(series)
    today = max(d for d, _ in series)
    resid = [p - (m * d + b) for d, p in series]
    spread = (percentile(resid, 0.9) - percentile(resid, 0.1)) / 2 * math.sqrt(max(days, 1))
    mid = m * (today + days) + b
    return {"slope": m, "expected": mid, "low": mid - spread, "high": mid + spread, "half_width": spread}


def net_here(modal: float, pct: float, transport: float, handling: float) -> float:
    return modal * (1 - pct) - transport - handling


def net_at(modal: float, pct: float, handling: float, km: float, per_km: float) -> float:
    return modal * (1 - pct) - km * per_km - handling


def decide(*, here: float, others: list[dict], series: list[tuple[float, float]], shelf_life_days: int, storage_per_month: float,
           interest_pct_year: float, shrink_pct_month: float, urgency_level: str, basis: str, data_days: int,
           hold_days: int = HOLD_DAYS) -> dict:
    """Pure decision. `here` = net per quintal if sold at the local yard today; `others` = [{mandi, distance_km, net_per_qtl}]."""
    options = [{"kind": "SELL_HERE", "net_per_qtl": round(here)}]
    best_other = max(others, key=lambda o: o["net_per_qtl"], default=None)
    if best_other:
        options.append({"kind": "SELL_AT", "mandi": best_other["mandi"], "distance_km": round(best_other["distance_km"]),
                        "net_per_qtl": round(best_other["net_per_qtl"])})
    codes: list[str] = []
    today_price = series[-1][1] if series else here
    hold = None
    if data_days >= MIN_TREND_DAYS and len(series) >= MIN_TREND_DAYS:
        f = forecast(series, hold_days)
        storage = storage_per_month * hold_days / 30
        interest = today_price * interest_pct_year / 100 * hold_days / 365
        shrink = today_price * shrink_pct_month / 100 * hold_days / 30
        costs = storage + interest + shrink
        exp_net = here + (f["expected"] - today_price) - costs               # same deductions as selling here, plus the cost of waiting
        hold = {"kind": "HOLD", "days": hold_days, "expected_net_per_qtl": round(exp_net),
                "range": [round(f["low"] - today_price + here - costs), round(f["high"] - today_price + here - costs)],
                "storage_cost": round(storage), "interest_cost": round(interest), "shrinkage_cost": round(shrink)}
        options.append(hold)
        rel = f["slope"] / today_price if today_price else 0
        codes.append("RISING_TREND" if rel > FLAT_PCT_PER_DAY else "FALLING_TREND" if rel < -FLAT_PCT_PER_DAY else "FLAT_TREND")
        gain = exp_net - here
        covers = shelf_life_days >= hold_days * 2          # the grain must keep well beyond the holding period
        worth = gain > f["half_width"]                    # the gain must beat the uncertainty
    else:
        codes.append("THIN_DATA")
        gain, covers, worth = 0.0, False, False
    codes.append("LONG_SHELF_LIFE" if shelf_life_days >= 180 else "SHORT_SHELF_LIFE")

    rec = "SELL_HERE"
    if best_other and best_other["net_per_qtl"] - here >= MIN_BETTER_RS:
        rec = "SELL_AT"
        codes.append("BETTER_PRICE_NEARBY")
    if hold and worth and covers and urgency_level != "CRITICAL" and gain > (best_other["net_per_qtl"] - here if best_other else 0):
        rec = "HOLD"
    if urgency_level in ("HIGH", "CRITICAL"):
        codes.append("CRITICAL_URGENCY" if urgency_level == "CRITICAL" else "HIGH_URGENCY")
    conf = "LOW" if (data_days < 10 or basis == "STATE_7D") else "HIGH" if (data_days >= 25 and basis == "DISTRICT_FRESH") else "MEDIUM"
    return {"options": options, "recommendation": rec, "confidence": conf, "basis": basis, "data_days": data_days,
            "reason_codes": codes}


# ------------------------------------------------------------------ database side

def _km(lat1, lon1, lat2, lon2) -> float:
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


async def advise(pool, *, crop: str, collection_point_id=None, farmer_id=None, urgency_level: str | None = None,
                 max_km: float = 150) -> dict | None:
    """Advice for a crop sold from this pickup point (or the farmer's). None when there is no price at all for the district."""
    async with pool.acquire() as conn:
        if collection_point_id is None and farmer_id is not None:
            collection_point_id = await conn.fetchval("SELECT collection_point_id FROM farmers WHERE id = $1::uuid", str(farmer_id))
        cp = await conn.fetchrow("""SELECT district_code, ST_Y(geog::geometry) AS lat, ST_X(geog::geometry) AS lon
                                    FROM collection_points WHERE id = $1::uuid""", str(collection_point_id))
        if not cp:
            return None
        dc = cp["district_code"]
        rule = await conn.fetchrow("SELECT * FROM deduction_rules WHERE district_code = $1", dc)
        cr = await conn.fetchrow("SELECT shelf_life_days, storage_cost_qtl_month, shrinkage_pct_month FROM crops WHERE code = $1", crop)
        if not rule or not cr:
            return None
        today = pricing.today_ist()
        rows = await conn.fetch("""SELECT price_date, market, modal_price FROM mandi_prices
                                   WHERE district_code = $1 AND crop_code = $2 AND price_date >= $3 ORDER BY price_date""",
                                dc, crop, today - timedelta(days=90))
        if not rows or not pricing.is_current(rows[-1]["price_date"]):
            return None                       # no advice from old prices: the newest one must be from the last week
        basis = await conn.fetchval("""SELECT basis FROM price_floors WHERE district_code = $1 AND crop_code = $2
                                       ORDER BY as_of DESC LIMIT 1""", dc, crop) or "DISTRICT_7D"
        mandis = await conn.fetch("SELECT name, district_code, lat, lon FROM mandis WHERE lat IS NOT NULL")
        lvl = urgency_level or "LOW"
    by_day: dict = {}
    for r in rows:
        by_day.setdefault(r["price_date"], []).append(float(r["modal_price"]))
    days = sorted(by_day)
    series = [((d - days[0]).days, median(pricing.filter_outliers(by_day[d]) or by_day[d])) for d in days if (today - d).days <= 30]
    data_days = len(days)
    pct, transport, handling = float(rule["pct_deduction"]), float(rule["transport_per_qtl"]), float(rule["handling_per_qtl"])
    newest = days[-1]
    here_modal = median(pricing.filter_outliers(by_day[newest]) or by_day[newest])
    others = []
    latest_by_market: dict = {}
    for r in rows:
        if (today - r["price_date"]).days <= 3:
            latest_by_market[r["market"].strip().lower()] = float(r["modal_price"])
    for m in mandis:
        p = latest_by_market.get(m["name"].strip().lower())
        km = _km(cp["lat"], cp["lon"], m["lat"], m["lon"])
        if p is not None and 1 <= km <= max_km:
            others.append({"mandi": m["name"], "distance_km": km,
                           "net_per_qtl": net_at(p, pct, handling, km, float(rule["transport_per_qtl_km"]))})
    out = decide(here=net_here(here_modal, pct, transport, handling), others=others, series=series or [(0, here_modal)],
                 shelf_life_days=cr["shelf_life_days"], storage_per_month=float(cr["storage_cost_qtl_month"]),
                 interest_pct_year=float(rule["interest_pct_year"]), shrink_pct_month=float(cr["shrinkage_pct_month"]),
                 urgency_level=lvl, basis=basis, data_days=data_days)
    out.update(crop=crop, price_date=newest.isoformat(), modal_price_here=round(here_modal),
               note="This is a forecast, not a promise. You decide.")
    return out


# ------------------------------------------------------------------ words

HEAD = {"SELL_HERE": "Sell at your local yard now", "SELL_AT": "Selling at a nearby mandi pays more",
        "HOLD": "Holding for a few weeks looks better"}


def template_explanation(a: dict) -> str:
    """Fixed wording, used when no language model is available. Every number comes from the result."""
    o = {x["kind"]: x for x in a["options"]}
    parts = [f"{HEAD[a['recommendation']]}. Selling here today nets about ₹{o['SELL_HERE']['net_per_qtl']} per quintal."]
    if "SELL_AT" in o:
        s = o["SELL_AT"]
        parts.append(f"{s['mandi']} ({s['distance_km']} km away) nets about ₹{s['net_per_qtl']} after transport.")
    if "HOLD" in o:
        h = o["HOLD"]
        parts.append(f"Holding {h['days']} days could net about ₹{h['expected_net_per_qtl']}, somewhere between ₹{h['range'][0]} and "
                     f"₹{h['range'][1]}, after ₹{h['storage_cost']} storage, ₹{h['interest_cost']} interest and ₹{h['shrinkage_cost']} shrinkage.")
    else:
        parts.append(f"There are only {a['data_days']} days of price data, so no forecast is made.")
    parts.append(f"Confidence: {a['confidence'].lower()} (based on {a['data_days']} days of data). This is a forecast, not a promise. You decide.")
    return " ".join(parts)
