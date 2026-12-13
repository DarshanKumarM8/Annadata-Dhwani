"""Prompt table for the LISTING flow (contract C8, plan section 5.4). Owner: Darshan.

SPEC gives the input collection rule per state. build() turns a session into the clips for that state.
BID_OFFER (D6): OFFER, OFFER_CONFIRM, DONE_OFFER.
PROXY_CONFIRM (D4.3): PROXY_READBACK, DONE_PROXY.
Store & Borrow (D5.4): STORE_PICK, STORE_CONFIRM; LOAN_OFFER call: LOAN_OFFER, LOAN_CONFIRM, DONE_LOAN.
"""
from .actions import Action
from .audio_shim import digit_clips

TERMINAL = {"DONE", "DONE_OFFER", "DONE_PROXY", "DONE_LOAN", "HELP", "BYE", "NOT_REGISTERED"}
PIN_STATES = {"LANG", "PIN", "POINT_PICK"}     # an unregistered caller finding the nearest collection point
RESUMABLE = {"QTY", "QTY_CONFIRM", "PRICE", "GUARD", "FINAL"}
GUARD_FACTOR = 0.97   # below afpp * 0.97 the guardrail fires
RECORD_PROVIDERS = {"sim"}    # adapters that can record the caller. Exotel needs a recording step in its call flow first
RECORD_S = 3

# state -> (max_digits, finish_on_key, timeout_s)
SPEC: dict[str, tuple[int, str, int]] = {
    "LANG": (1, "", 6),
    "CONSENT": (1, "", 8),
    "MAIN": (1, "", 6),
    "STATUS": (1, "", 6),
    "DEMAND": (1, "", 10),
    "WITHDRAW_PICK": (1, "", 8),
    "WITHDRAW_CONFIRM": (1, "", 8),
    "CROP": (1, "", 6),
    "QTY": (2, "#", 8),
    "QTY_CONFIRM": (1, "", 6),
    "PRICE": (5, "#", 10),
    "GUARD": (1, "", 8),
    "FINAL": (1, "", 8),
    "ADVICE": (1, "", 10),
    "STORE_PICK": (1, "", 8),
    "STORE_CONFIRM": (1, "", 8),
    "LOAN_OFFER": (1, "", 10),
    "LOAN_CONFIRM": (1, "", 8),
    "OFFER": (1, "", 8),
    "OFFER_CONFIRM": (1, "", 8),
    "PROXY_READBACK": (1, "", 10),
    "PIN": (6, "#", 12),
    "SPEAK_CROP": (1, "", 8),
    "REQ_ALERT": (1, "", 10),
    "POINT_PICK": (1, "", 10),
}


PAGE_SIZE = 3          # keys 1-3 pick a crop on the page, 9 turns the page, 0 asks for a helper


def page_crops(d: dict) -> list[str]:
    m, p = d.get("menu", []), d.get("page", 0)
    return m[p * PAGE_SIZE:(p + 1) * PAGE_SIZE]


def has_next_page(d: dict) -> bool:
    return (d.get("page", 0) + 1) * PAGE_SIZE < len(d.get("menu", []))


def _num(n) -> list[str]:
    return digit_clips(int(round(float(n))))


def _qty(n) -> list[str]:
    return [f"qty_{int(n)}"] if 1 <= int(n) <= 50 else []        # only qty_1..qty_50 are recorded


def _status_row(r: dict) -> list[str]:
    head = [f"crop_{r['crop']}", *_qty(r["qty"])]
    if r["state"] == "OFFER":
        return head + ["st_offer_pre", *_num(r["price"]), "rupees_per_qtl", "st_offer_post"]
    if r["state"] == "SOLD":
        return head + ["st_sold", *_num(r["price"]), "rupees_per_qtl"]
    return head + ["st_expired" if r["state"] == "EXPIRED" else "st_waiting"]


def demand_row(r: dict) -> list[str]:
    """One buyer requirement: crop, quantity still wanted, price, how many days the buyer has left."""
    return [f"crop_{r['crop']}", *_num(r["qty"]), "quintals", "demand_price", *_num(r["price"]), "rupees_per_qtl",
            "demand_within", *_num(r["days"]), "days"]


def demand_for_crop(r: dict) -> list[str]:
    """Said when the farmer picks a crop that a buyer is asking for, before the quantity question."""
    return ["demand_crop_pre", *_num(r["qty"]), "quintals", "demand_price", *_num(r["price"]), "rupees_per_qtl",
            "demand_within", *_num(r["days"]), "days"]


def advice_clips(crop: str, a: dict) -> list[str]:
    """Spoken market advice: today's price here, the best other market, the trend, the recommendation with its range, how sure we are."""
    o = {x["kind"]: x for x in a["options"]}
    out = ["advice_intro", f"crop_{crop}", "advice_here_pre", *_num(o["SELL_HERE"]["net_per_qtl"]), "rupees_per_qtl"]
    if "SELL_AT" in o:
        s = o["SELL_AT"]
        out += ["advice_nearby_pre", *_num(s["distance_km"]), "advice_nearby_mid", *_num(s["net_per_qtl"]), "rupees_per_qtl"]
    codes = a["reason_codes"]
    out.append("advice_trend_rising" if "RISING_TREND" in codes else "advice_trend_falling" if "FALLING_TREND" in codes
               else "advice_trend_flat" if "FLAT_TREND" in codes else "advice_trend_unknown")
    rec = a["recommendation"]
    if rec == "HOLD":
        h = o["HOLD"]
        out += ["advice_rec_hold_pre", *_num(h["days"]), "advice_rec_hold_mid", *_num(h["expected_net_per_qtl"]), "rupees_per_qtl",
                "advice_range_pre", *_num(h["range"][0]), "rupees_per_qtl", "advice_range_and", *_num(h["range"][1]), "rupees_per_qtl"]
    else:
        out.append("advice_rec_sell_at" if rec == "SELL_AT" else "advice_rec_sell_here")
    out += [f"advice_conf_{a['confidence'].lower()}", "advice_forecast", "advice_options"]
    return out


def clips_for(state: str, s: dict) -> list[str]:
    d = s["data"]
    floor = d.get("floor")
    if state == "LANG":
        return ["welcome", "kn:lang_option", "hi:lang_option", "en:lang_option"]
    if state == "PIN":
        return ["not_registered", "ask_pin"]
    if state == "POINT_PICK":
        rows = [c for i, p in enumerate(d["points"], start=1)
                for c in ["point_away", *_num(p["km"]), f"point_km_{i}"]]
        return ["point_intro", *rows, "point_none_of_these"]
    if state == "CONSENT":
        return ["consent"]
    if state == "MAIN":
        return ["main_menu_v4"]
    if state == "DEMAND":
        rows = d.get("demand", [])
        if not rows:
            return ["demand_none", "demand_keys"]
        return ["demand_intro", *[c for r in rows for c in demand_row(r)], "demand_keys"]
    if state == "ADVICE":
        return advice_clips(d["crop"], d["advice_result"])
    if state == "STORE_PICK":
        return ["store_pick_intro", *[f"cropkey_{l['crop']}_{i}" for i, l in enumerate(d.get("lots", []), start=1)], "back_key_0"]
    if state == "STORE_CONFIRM":
        return ["store_confirm_intro", *_qty(d["st"]["qty"]), f"crop_{d['st']['crop']}", "store_confirm_keys"]
    if state == "LOAN_OFFER":
        ln = d["loan"]
        return ["loan_offer_pre", *_num(ln["principal"]), "rupees", "loan_offer_rate", *_num(ln["rate_pct_year"]), "loan_offer_post"]
    if state == "LOAN_CONFIRM":
        return ["loan_confirm"]
    if state == "DONE_LOAN":
        return ["loan_done"]
    if state == "STATUS":
        rows = d.get("rows", [])
        if not rows:
            return ["status_none", "status_end"]
        return ["status_intro", *[c for r in rows for c in _status_row(r)], "status_end"]
    if state == "WITHDRAW_PICK":
        return ["withdraw_pick_intro", *[f"cropkey_{l['crop']}_{i}" for i, l in enumerate(d.get("lots", []), start=1)], "back_key_0"]
    if state == "WITHDRAW_CONFIRM":
        return ["withdraw_confirm_intro", *_qty(d["wd"]["qty"]), f"crop_{d['wd']['crop']}", "withdraw_confirm_keys"]
    if state == "REQ_ALERT":
        return ["alert_intro", *demand_row(d["alert"]), "alert_keys"]
    if state == "SPEAK_CROP":
        return ["say_crop"]
    if state == "CROP":
        page = d.get("page", 0)
        out = ["crop_menu_intro"] if page == 0 else []
        out += [f"cropkey_{crop}_{i}" for i, crop in enumerate(page_crops(d), start=1)]
        zero = "helper_key_0" if d.get("advice") else "crop_other_0"      # listing: 0 means "my crop is not here"
        if has_next_page(d):
            return out + ["crop_more_9", zero]
        if page > 0:
            return out + ["crop_end", zero]
        return out + [zero]
    if state == "QTY":
        return ["ask_qty"]
    if state == "QTY_CONFIRM":
        return ["you_entered", f"qty_{d['qty']}", "confirm_1_2"]
    if state == "PRICE":
        if floor:
            return (["mandi_price_was", *_num(floor["modal_price"]), "rupees_per_qtl",
                     "fair_price_is", *_num(floor["afpp"]), "rupees_per_qtl", "ask_price"])
        return ["no_price_today", "ask_price"]
    if state == "GUARD":
        return ["guard_warn", *_num(floor["afpp"]), "rupees_per_qtl", "guard_options"]
    if state == "FINAL":
        return ["final_intro", f"qty_{d['qty']}", f"crop_{d['crop']}", "at_price",
                *_num(d["price"]), "rupees_per_qtl", "final_confirm"]
    if state == "DONE":
        return ["listed_ok", "your_number_is", *digit_clips(d["code"]), "will_call"]
    if state in ("HELP", "NOT_REGISTERED"):
        head = ["not_registered"] if state == "NOT_REGISTERED" and not d.get("asked_pin") else []
        return head + ["helper_will_call", "helper_code_is", *[f"d_{c}" for c in d["verbal_code"]]]
    if state == "OFFER":
        o = d["offer"]
        return ["offer_intro", *_num(o["price"]), "rupees_per_qtl", "for_your", f"qty_{int(o['qty'])}",
                f"crop_{o['crop']}", "your_ask_was", *_num(o["ask"]), "rupees_per_qtl", "offer_options"]
    if state == "OFFER_CONFIRM":
        return ["offer_confirm"]
    if state == "DONE_OFFER":
        return ["offer_done"]
    if state == "PROXY_READBACK":
        p = d["proxy"]
        return ["proxy_intro", f"crop_{p['crop']}", *_qty(p["qty"]), "at_price", *_num(p["price"]), "rupees_per_qtl", "proxy_confirm_keys"]
    if state == "DONE_PROXY":
        return ["proxy_done"]
    if state == "BYE":
        if d.get("alert_stopped"):
            return ["alert_stopped"]
        if d.get("loan_declined"):
            return ["loan_declined"]
        if d.get("loan_gone"):
            return ["loan_gone"]
        if d.get("proxy_declined"):
            return ["proxy_declined"]
        if d.get("proxy_gone"):
            return ["proxy_gone"]
        if d.get("offer_closed"):
            return ["offer_closed"]
        return ["offer_rejected"] if d.get("offer_rejected") else ["bye"]
    raise ValueError(f"no prompt for state {state}")


def build(state: str, s: dict, prefix: list[str] | None = None) -> Action:
    clips = (prefix or []) + clips_for(state, s)
    if state in TERMINAL:
        return Action(clips=clips, lang=s["lang"], state=state, hangup=True)
    maxd, fin, to = SPEC[state]
    return Action(clips=clips, lang=s["lang"], max_digits=maxd, finish_on_key=fin, timeout_s=to, state=state,
                  record_s=RECORD_S if state == "SPEAK_CROP" else 0)
