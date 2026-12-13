"""Call engine: one transition function for every adapter. Owner: Darshan.

handle_event(deps, session, event) -> (Action, session)

The session is a plain dict (JSON-serialisable, stored in Valkey by engine/session.py). `deps` supplies
everything that touches the outside world, so the state machine can be tested without a database.
Rules implemented here (plan section 5.4): retries max 2 then BYE, '#'/timeout ends multi-digit entry,
only an explicit 1 in FINAL commits, 240 s call cap, resume after QTY.
"""
import logging
import uuid
from datetime import date

from . import flows
from .actions import Action, Event
from .flows import GUARD_FACTOR, PIN_STATES, RECORD_PROVIDERS, RESUMABLE, TERMINAL

log = logging.getLogger("engine")
MAX_RETRIES = 2
REPEAT_KEY = "8"
# QTY is not here on purpose: a lone 8 is a valid quantity there. At PRICE a lone 8 can never be a price (minimum is in the thousands).
REPEATABLE = {"REQ_ALERT", "ADVICE", "DEMAND", "STATUS", "QTY_CONFIRM", "PRICE", "GUARD", "FINAL", "PROXY_READBACK"}
FAIL_TICKET_THRESHOLD = 3


class ListingExists(Exception):
    """The farmer already has a live listing for this crop."""


# ---------------------------------------------------------------- helpers

def new_session(phone: str, provider: str, call_id: str, now: float) -> dict:
    return {"id": str(uuid.uuid4()), "phone": phone, "farmer_id": None, "kind": "LISTING",
            "provider": provider, "call_id": call_id, "state": "", "data": {}, "version": 0,
            "retries": 0, "lang": "kn", "started_at": now, "district_code": None}


async def _enter(deps, s: dict, state: str, prefix: list[str] | None = None) -> Action:
    """Move to `state`, prepare its data, and return the prompt."""
    s["state"], s["retries"] = state, 0
    d = s["data"]
    if state == "CROP":
        d.pop("advice", None)
        d["menu"] = await deps.crop_menu(s["district_code"], date.today().month, s["farmer_id"])
        d["page"] = 0
    elif state == "STATUS":
        d["rows"] = await deps.my_listings(s["farmer_id"])
    elif state == "DEMAND":
        d["demand"] = await deps.demand(s["district_code"])
    elif state == "WITHDRAW_PICK":
        d["lots"] = await deps.live_lots(s["farmer_id"])
    elif state == "PRICE":
        d["floor"] = await deps.get_floor(s["district_code"], d["crop"])
    elif state == "SPEAK_CROP":      # the ticket first: hanging up during the recording still reaches a helper
        await deps.open_ticket(s["phone"], s["farmer_id"], "UNLISTED_CROP")
    elif state in ("HELP", "NOT_REGISTERED"):
        reason = "UNKNOWN_CALLER" if state == "NOT_REGISTERED" else d.get("help_reason", "HELP_KEY")
        d["verbal_code"] = await deps.open_ticket(s["phone"], s["farmer_id"], reason)
    return flows.build(state, s, prefix)


async def _home(deps, s: dict, prefix: list[str] | None = None) -> Action:
    live = await deps.has_any_live_listing(s["farmer_id"])
    return await _enter(deps, s, "MAIN" if live else "CROP", prefix)


# ---------------------------------------------------------------- start

async def _start_offer(deps, ev: Event) -> tuple[Action, dict | None]:
    """Outbound BID_OFFER call: read the offer to the farmer whose lot is in the winning bid."""
    p = ev.job["payload"]
    offer = await deps.get_offer(p["bid_id"], p["listing_id"])
    if not offer:                                  # round already settled, or already answered
        return Action(hangup_now=True), None
    s = new_session(ev.phone, ev.provider or deps.provider, ev.call_id, deps.now())
    s.update(kind="BID_OFFER", farmer_id=offer["farmer_id"], district_code=offer["district_code"],
             lang=offer["lang"] or "kn")
    s["data"] = {"bid_id": p["bid_id"], "listing_id": p["listing_id"], "job_id": ev.job.get("id"),
                 "offer": {k: offer[k] for k in ("price", "qty", "crop", "ask")}}
    return await _enter(deps, s, "OFFER"), s


async def _start_proxy(deps, ev: Event) -> tuple[Action, dict | None]:
    """Outbound PROXY_CONFIRM call: read back the listing an agent entered for this farmer; only a 1 makes it live."""
    p = ev.job["payload"]
    pr = await deps.get_proxy(p["listing_id"])
    if not pr:                                     # withdrawn, expired, or already answered
        return Action(hangup_now=True), None
    s = new_session(ev.phone, ev.provider or deps.provider, ev.call_id, deps.now())
    s.update(kind="PROXY_CONFIRM", farmer_id=pr["farmer_id"], district_code=pr["district_code"], lang=pr["lang"] or "kn")
    s["data"] = {"listing_id": p["listing_id"], "job_id": ev.job.get("id"),
                 "proxy": {k: pr[k] for k in ("crop", "qty", "price")}}
    return await _enter(deps, s, "PROXY_READBACK"), s


async def _start_loan(deps, ev: Event) -> tuple[Action, dict | None]:
    """Outbound LOAN_OFFER call: a lender offers money against the farmer's stored grain."""
    loan_id = ev.job["payload"]["loan_id"]
    ln = await deps.get_loan(loan_id)
    if not ln:                                     # already answered or closed
        return Action(hangup_now=True), None
    s = new_session(ev.phone, ev.provider or deps.provider, ev.call_id, deps.now())
    s.update(kind="LOAN_OFFER", farmer_id=ln["farmer_id"], district_code=ln["district_code"], lang=ln["lang"] or "kn")
    s["data"] = {"loan_id": loan_id, "job_id": ev.job.get("id"), "loan": {k: ln[k] for k in ("principal", "rate_pct_year")}}
    return await _enter(deps, s, "LOAN_OFFER"), s


async def _start_alert(deps, ev: Event) -> tuple[Action, dict | None]:
    """Outbound REQ_ALERT call: a buyer is asking for a crop this farmer has sold before."""
    a = await deps.get_alert(ev.job["payload"]["requirement_id"], ev.phone)
    if not a:                                      # filled, cancelled or past its date
        return Action(hangup_now=True), None
    s = new_session(ev.phone, ev.provider or deps.provider, ev.call_id, deps.now())
    s.update(kind="REQ_ALERT", farmer_id=a["farmer_id"], district_code=a["district_code"], lang=a["lang"] or "kn")
    s["data"] = {"job_id": ev.job.get("id"), "alert": {k: a[k] for k in ("crop", "qty", "price", "days")}}
    return await _enter(deps, s, "REQ_ALERT"), s


async def _start(deps, s: dict | None, ev: Event) -> tuple[Action, dict | None]:
    now = deps.now()
    if ev.job and ev.job.get("kind") == "BID_OFFER":
        return await _start_offer(deps, ev)
    if ev.job and ev.job.get("kind") == "PROXY_CONFIRM":
        return await _start_proxy(deps, ev)
    if ev.job and ev.job.get("kind") == "LOAN_OFFER":
        return await _start_loan(deps, ev)
    if ev.job and ev.job.get("kind") == "REQ_ALERT":
        return await _start_alert(deps, ev)
    if s and s["state"] not in TERMINAL and s["state"] in RESUMABLE:
        s.update(call_id=ev.call_id, started_at=now, retries=0)
        return flows.build(s["state"], s, ["welcome_back"]), s

    f = await deps.get_farmer(ev.phone)
    s = new_session(ev.phone, ev.provider or deps.provider, ev.call_id, now)
    if not f:
        s["kind"] = "UNKNOWN_CALLER"
        if not await deps.pins_loaded():
            return await _enter(deps, s, "NOT_REGISTERED"), s
        await deps.open_ticket(s["phone"], None, "UNKNOWN_CALLER")    # first, so a dropped call still reaches a helper
        return await _enter(deps, s, "LANG"), s
    s.update(farmer_id=f["id"], district_code=f["district_code"], lang=f["lang"] or "kn")
    s["data"]["consented"] = bool(f["consented"])
    if not f["lang"]:
        return await _enter(deps, s, "LANG"), s
    if not f["consented"]:
        return await _enter(deps, s, "CONSENT"), s
    return await _home(deps, s), s


# ---------------------------------------------------------------- input handling

async def _retry(deps, s: dict, invalid: bool) -> Action:
    s["retries"] += 1
    if s["retries"] > MAX_RETRIES:
        if s["kind"] == "UNKNOWN_CALLER" and s["state"] in PIN_STATES:    # could not type it: the helper still calls
            return await _enter(deps, s, "NOT_REGISTERED")
        if s["state"] == "STATUS":               # the farmer just listened and hung up on the menu: a normal end, not a failed call
            return await _enter(deps, s, "BYE")
        s["data"]["failed_input"] = True
        if s["kind"] in ("BID_OFFER", "PROXY_CONFIRM", "LOAN_OFFER", "REQ_ALERT"):    # nothing recorded: the job queue calls again
            return await _enter(deps, s, "BYE")
        if await deps.record_failure(s["phone"]) >= FAIL_TICKET_THRESHOLD:   # 3 failed calls in 24 h: get a human
            s["data"]["help_reason"] = "IVR_FAIL_3"
            return await _enter(deps, s, "HELP")
        return await _enter(deps, s, "BYE")
    return flows.build(s["state"], s, ["bad_input"] if invalid else None)


async def _answer(deps, s: dict, response: str) -> str:
    """Record the farmer's ACCEPT/REJECT (first answer wins). 'ok', 'closed' (the round had already settled: the answer counts
    for nothing and the farmer must be told so) or 'error' (could not be stored)."""
    d = s["data"]
    try:
        stored = await deps.record_offer_response(d["bid_id"], d["listing_id"], response)
    except Exception:
        log.exception("record_offer_response failed")
        return "error"
    return "closed" if stored is False else "ok"


async def _store_pick(deps, s: dict) -> Action:
    act = await _enter(deps, s, "WITHDRAW_PICK")          # loads the farmer's live lots the same way
    if not s["data"]["lots"]:
        return await _home(deps, s, ["store_nothing"])
    return await _enter(deps, s, "STORE_PICK")


async def _loan(deps, s: dict, accept: bool) -> Action:
    try:
        result = await deps.loan_answer(s["data"]["loan_id"], accept)
    except Exception:
        log.exception("loan answer failed")
        return await _enter(deps, s, "BYE")               # nothing stored: the job queue calls again
    if accept and result in ("ACCEPTED", "ALREADY"):
        return await _enter(deps, s, "DONE_LOAN")
    s["data"]["loan_declined" if result in ("DECLINED", "ALREADY") else "loan_gone"] = True
    return await _enter(deps, s, "BYE")


async def _apply(deps, s: dict, digits: str) -> Action | None:
    """Return the next Action, or None when the input is invalid for this state."""
    st, d = s["state"], s["data"]
    one = digits if len(digits) == 1 else ""

    if st == "LANG":
        if one not in ("1", "2", "3"):
            return None
        s["lang"] = {"1": "kn", "2": "hi", "3": "en"}[one]
        if s["kind"] == "UNKNOWN_CALLER":
            d["asked_pin"] = True
            return await _enter(deps, s, "PIN")
        await deps.set_lang(s["farmer_id"], s["lang"])
        return await (_enter(deps, s, "CONSENT") if not d.get("consented") else _home(deps, s))

    if st == "PIN":
        if digits == "0":
            d.pop("asked_pin", None)
            return await _enter(deps, s, "NOT_REGISTERED", ["pin_skipped"])
        points = await deps.points_near_pin(digits) if len(digits) == 6 and digits.isdigit() else None
        if points is None:                   # not a PIN code we know
            return None
        await deps.set_ticket_place(s["phone"], digits, None)
        if not points:
            return await _enter(deps, s, "NOT_REGISTERED", ["point_none"])
        d["pin"], d["points"] = digits, points
        return await _enter(deps, s, "POINT_PICK")

    if st == "POINT_PICK":
        if one == "0":
            return await _enter(deps, s, "NOT_REGISTERED")
        points = d.get("points", [])
        if not (one.isdigit() and 1 <= int(one) <= len(points)):
            return None
        await deps.set_ticket_place(s["phone"], d["pin"], points[int(one) - 1]["id"])
        return await _enter(deps, s, "NOT_REGISTERED", ["point_chosen"])

    if st == "CONSENT":
        if one not in ("1", "2"):
            return None
        await deps.record_consent(s["farmer_id"], s["id"], s["lang"], one)
        if one == "2":
            return await _enter(deps, s, "BYE")
        d["consented"] = True
        return await _home(deps, s)

    if st == "MAIN":
        if one == "1":
            return await _enter(deps, s, "CROP")
        if one == "2":
            return await _enter(deps, s, "STATUS")
        if one == "3":
            act = await _enter(deps, s, "WITHDRAW_PICK")
            if not s["data"]["lots"]:            # nothing live to withdraw: say so and go back
                return await _home(deps, s, ["nothing_to_withdraw"])
            return act
        if one == "4":                       # market advice: pick the crop first
            act = await _enter(deps, s, "CROP")
            s["data"]["advice"] = True
            return act
        if one == "5":                       # store the grain and borrow against it
            return await _store_pick(deps, s)
        if one == "6":                       # what buyers near me want
            return await _enter(deps, s, "DEMAND")
        if one == "0":
            return await _enter(deps, s, "HELP")
        return None

    if st == "REQ_ALERT":
        if one == "0":
            await deps.stop_alerts(s["farmer_id"])
            d["alert_stopped"] = True
            return await _enter(deps, s, "BYE")
        if one == "2":
            return await _enter(deps, s, "BYE")
        if one != "1":
            return None
        crop = d["alert"]["crop"]
        if await deps.has_live_listing(s["farmer_id"], crop):
            return await _enter(deps, s, "MAIN", ["already_listed"])
        d["crop"], d["crop_info"] = crop, await deps.get_crop(crop)
        return await _enter(deps, s, "QTY")

    if st == "DEMAND":
        if one == "1":
            return await _enter(deps, s, "CROP")
        if one == "9":
            return flows.build("DEMAND", s)
        if one == "0":
            return await _home(deps, s)
        return None

    if st == "STORE_PICK":
        if one == "0":
            return await _home(deps, s)
        lots = d.get("lots", [])
        if not (one.isdigit() and 1 <= int(one) <= len(lots)):
            return None
        d["st"] = lots[int(one) - 1]
        return await _enter(deps, s, "STORE_CONFIRM")

    if st == "STORE_CONFIRM":
        if one == "2":
            return await _home(deps, s)
        if one != "1":
            return None
        try:
            result = await deps.book_storage(s["farmer_id"], d["st"]["id"])
        except Exception:
            log.exception("storage booking failed")
            return await _enter(deps, s, "BYE")
        d.pop("st", None)
        return await _home(deps, s, [{"BOOKED": "store_booked", "NO_SPACE": "store_no_space",
                                      "ALREADY_STORED": "store_already"}.get(result, "store_unavailable")])

    if st == "LOAN_OFFER":
        if one == "1":
            return await _enter(deps, s, "LOAN_CONFIRM")
        if one == "9":
            return await _enter(deps, s, "LOAN_OFFER")
        if one == "2":
            return await _loan(deps, s, False)
        return None

    if st == "LOAN_CONFIRM":               # only an explicit 1 here takes the loan
        if one == "1":
            return await _loan(deps, s, True)
        if one == "2":
            return await _enter(deps, s, "LOAN_OFFER")
        return None

    if st == "ADVICE":
        if one == "9":
            return flows.build("ADVICE", s)
        if one == "2":
            return await _store_pick(deps, s)
        if one == "1":
            if await deps.has_live_listing(s["farmer_id"], d["crop"]):
                return await _enter(deps, s, "MAIN", ["already_listed"])
            d["crop_info"] = await deps.get_crop(d["crop"])
            d.pop("advice_result", None)
            return await _enter(deps, s, "QTY")
        return None

    if st == "STATUS":
        if one == "1":
            return await _home(deps, s)
        return None

    if st == "WITHDRAW_PICK":
        if one == "0":
            return await _home(deps, s)
        lots = d.get("lots", [])
        if not (one.isdigit() and 1 <= int(one) <= len(lots)):
            return None
        d["wd"] = lots[int(one) - 1]
        return await _enter(deps, s, "WITHDRAW_CONFIRM")

    if st == "WITHDRAW_CONFIRM":
        if one == "2":
            return await _home(deps, s)
        if one != "1":
            return None
        try:
            result = await deps.withdraw(s["farmer_id"], d["wd"]["id"])
        except Exception:
            log.exception("withdraw failed")
            return await _enter(deps, s, "BYE")
        d.pop("wd", None)
        return await _home(deps, s, [{"WITHDRAWN": "withdrawn", "LOCKED": "withdraw_locked"}.get(result, "withdraw_gone")])

    if st == "CROP":
        if one == "0":
            if d.get("advice"):
                return await _enter(deps, s, "HELP")
            d["help_reason"] = "UNLISTED_CROP"
            if s["provider"] in RECORD_PROVIDERS:
                return await _enter(deps, s, "SPEAK_CROP")
            return await _enter(deps, s, "HELP", ["crop_noted"])
        menu, page = d.get("menu", []), d.get("page", 0)
        if one == "9" and flows.has_next_page(d):          # "press 9 for more crops"
            d["page"], s["retries"] = page + 1, 0
            return flows.build("CROP", s)
        shown = flows.page_crops(d)
        if not (one.isdigit() and 1 <= int(one) <= len(shown)):
            return None
        crop = shown[int(one) - 1]
        if d.get("advice"):                  # asked for advice, not to list
            d.pop("advice", None)
            d["advice_result"] = await deps.get_advice(s["farmer_id"], crop)
            d["crop"] = crop
            if not d["advice_result"]:
                return await _home(deps, s, ["advice_none"])
            return await _enter(deps, s, "ADVICE")
        if await deps.has_live_listing(s["farmer_id"], crop):
            return await _enter(deps, s, "MAIN", ["already_listed"])
        d["crop"] = crop
        d["crop_info"] = await deps.get_crop(crop)
        wanted = await deps.demand(s["district_code"], crop)        # a buyer is asking for this crop: say so first
        return await _enter(deps, s, "QTY", flows.demand_for_crop(wanted[0]) if wanted else None)

    if st == "QTY":
        if not digits.isdigit():
            return None
        n = int(digits)
        cap = min(int(d["crop_info"]["max_listing_qtl"]), 50)   # qty_1..qty_50 are the recorded clips
        if not 1 <= n <= cap:
            return None
        d["qty"] = n
        return await _enter(deps, s, "QTY_CONFIRM")

    if st == "QTY_CONFIRM":
        if one == "1":
            return await _enter(deps, s, "PRICE")
        if one == "2":
            d.pop("qty", None)
            return await _enter(deps, s, "QTY")
        return None

    if st == "PRICE":
        if not digits.isdigit():
            return None
        p, ci = int(digits), d["crop_info"]
        if not float(ci["min_price"]) <= p <= float(ci["max_price"]):
            return None
        d["price"] = p
        floor = d.get("floor")
        if not floor:
            d["guardrail"] = "NO_PRICE_DATA"
            return await _enter(deps, s, "FINAL")
        if p < floor["afpp"] * GUARD_FACTOR:
            return await _enter(deps, s, "GUARD")
        d["guardrail"] = "NONE"
        return await _enter(deps, s, "FINAL")

    if st == "GUARD":                # contract C8, and what the reviewed Kannada/Hindi prompts say: 1 raise, 2 keep, 3 retype
        if one == "1":
            d["price"], d["guardrail"] = int(d["floor"]["afpp"]), "RAISED"
            return await _enter(deps, s, "FINAL")
        if one == "2":
            d["guardrail"] = "KEPT_BELOW"
            return await _enter(deps, s, "FINAL")
        if one == "3":
            return await _enter(deps, s, "PRICE")
        return None

    if st == "OFFER":
        if one == "1":
            return await _enter(deps, s, "OFFER_CONFIRM")
        if one == "9":
            return await _enter(deps, s, "OFFER")
        if one == "2":
            outcome = await _answer(deps, s, "REJECT")
            if outcome == "ok":
                d["offer_rejected"] = True
            elif outcome == "closed":
                d["offer_closed"] = True
            return await _enter(deps, s, "BYE")
        return None

    if st == "OFFER_CONFIRM":              # only an explicit 1 here binds the farmer
        if one == "1":
            outcome = await _answer(deps, s, "ACCEPT")
            if outcome == "ok":
                return await _enter(deps, s, "DONE_OFFER")
            if outcome == "closed":                              # too late: never say "Accepted" for an answer that was not stored
                d["offer_closed"] = True
            return await _enter(deps, s, "BYE")
        if one == "2":
            return await _enter(deps, s, "OFFER")
        return None

    if st == "PROXY_READBACK":             # only an explicit 1 or 2 counts; anything else repeats the question
        if one not in ("1", "2"):
            return None
        try:
            result = await (deps.proxy_confirm(d["listing_id"]) if one == "1" else deps.proxy_reject(d["listing_id"]))
        except Exception:
            log.exception("proxy answer failed")
            return await _enter(deps, s, "BYE")              # nothing stored: the job queue calls again
        if result in ("CONFIRMED", "ALREADY"):
            return await _enter(deps, s, "DONE_PROXY")
        if result == "REJECTED":
            d["proxy_declined"] = True
        else:
            d["proxy_gone"] = True                           # expired or withdrawn while we were talking
        return await _enter(deps, s, "BYE")

    if st == "FINAL":
        if one == "2":
            for k in ("crop", "crop_info", "qty", "price", "guardrail"):
                d.pop(k, None)
            return await _enter(deps, s, "CROP")
        if one != "1":
            return None
        try:                                   # the only place a listing is created
            d["code"] = await deps.commit_listing(s)
        except ListingExists:
            return await _enter(deps, s, "MAIN", ["already_listed"])
        except Exception:
            log.exception("commit_listing failed")
            return await _enter(deps, s, "BYE")
        return await _enter(deps, s, "DONE")

    return None


# ---------------------------------------------------------------- entry point

async def handle_event(deps, s: dict | None, ev: Event) -> tuple[Action, dict | None]:
    if ev.kind == "start":
        return await _start(deps, s, ev)
    if s is None or ev.kind == "hangup" or s["state"] in TERMINAL:
        return Action(hangup_now=True), s
    if deps.now() - s["started_at"] > deps.call_cap_s:       # session stays, so the next call resumes
        return Action(clips=["bye"], lang=s["lang"], state=s["state"], hangup=True), s

    if s["state"] == "SPEAK_CROP":        # recorded, silent or a key pressed: the helper calls in every case
        return await _enter(deps, s, "HELP", ["crop_noted"]), s
    if ev.kind == "timeout" or not ev.digits:
        return await _retry(deps, s, invalid=False), s
    if ev.digits == REPEAT_KEY and s["state"] in REPEATABLE:        # "press 8 to repeat": replay, no retry used
        return flows.build(s["state"], s), s
    action = await _apply(deps, s, ev.digits)
    if action is None:
        return await _retry(deps, s, invalid=True), s
    return action, s
