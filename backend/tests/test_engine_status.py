"""D2.1: hear status and withdraw by keypad. Every key, timeout and invalid key in STATUS, WITHDRAW_PICK and WITHDRAW_CONFIRM."""
import re
from pathlib import Path

import yaml

from app.engine import flows
from tests.test_engine import FakeDeps, call, walk

ROWS = [{"id": "L1", "crop": "ragi", "qty": 17, "state": "WAITING", "price": None, "live": True},
        {"id": "L2", "crop": "maize", "qty": 10, "state": "OFFER", "price": 2450, "live": True},
        {"id": "L3", "crop": "ragi", "qty": 5, "state": "SOLD", "price": 3600, "live": False},
        {"id": "L4", "crop": "maize", "qty": 8, "state": "EXPIRED", "price": None, "live": False}]
LOTS = [{"id": "L1", "crop": "ragi", "qty": 17}, {"id": "L2", "crop": "maize", "qty": 10}]


class D(FakeDeps):
    def __init__(self, rows=ROWS, lots=LOTS, result="WITHDRAWN", **kw):
        super().__init__(live=["ragi"], **kw)
        self.rows, self.lots, self.result, self.withdrawn = rows, list(lots), result, []

    async def my_listings(self, fid): return self.rows
    async def live_lots(self, fid): return self.lots

    async def withdraw(self, fid, lid):
        if self.result == "BOOM":
            raise RuntimeError("db down")
        self.withdrawn.append(lid)
        if self.result == "WITHDRAWN":
            self.lots = [l for l in self.lots if l["id"] != lid]
            self.live = set(l["crop"] for l in self.lots)
        return self.result


async def test_main_menu_has_the_new_keys():
    acts, _ = await walk(D(), [])
    assert acts[0].state == "MAIN" and acts[0].clips == ["main_menu_v4"] and acts[0].max_digits == 1


async def test_status_reads_every_state():
    acts, _ = await walk(D(), ["2"])
    a = acts[-1]
    assert a.state == "STATUS" and a.timeout_s == 6
    assert a.clips[0] == "status_intro" and a.clips[-1] == "status_end"
    c = a.clips
    assert c[1:4] == ["crop_ragi", "qty_17", "st_waiting"]
    i = c.index("st_offer_pre")
    assert c[i - 2:i] == ["crop_maize", "qty_10"] and c[i + 1:].count("rupees_per_qtl") >= 1 and "st_offer_post" in c
    assert "st_sold" in c and "st_expired" in c


async def test_status_with_nothing_listed():
    acts, _ = await walk(D(rows=[]), ["2"])
    assert acts[-1].clips == ["status_none", "status_end"]


async def test_status_keys():
    d = D()
    acts, _ = await walk(d, ["2", "1"])                       # 1 -> back to the main menu
    assert acts[-1].state == "MAIN"
    acts, _ = await walk(D(), ["2", "8"])                     # 8 repeats without using a retry
    assert acts[-1].state == "STATUS" and acts[-1].clips[0] == "status_intro"
    acts, _ = await walk(D(), ["2", "5"])                     # any other key: replay with the "bad key" prompt
    assert acts[-1].state == "STATUS" and acts[-1].clips[0] == "bad_input"
    acts, _ = await walk(D(), ["2", "7", "7", "7"])           # three bad keys end the call (BYE) ...
    assert acts[-1].state == "BYE" and acts[-1].hangup


async def test_status_silence_ends_normally_without_a_failed_call():
    d = D()
    acts, s = await walk(d, ["2", None, None, None])
    assert acts[-1].state == "BYE" and acts[-1].hangup
    assert d.failures == 0 and not s["data"].get("failed_input")


async def test_status_ending_does_not_become_a_help_ticket():
    d = D()
    d.failures = 5                                            # many earlier failed calls today
    acts, _ = await walk(d, ["2", None, None, None])
    assert acts[-1].state == "BYE"


async def test_withdraw_pick_lists_the_lots_with_crop_keys():
    acts, _ = await walk(D(), ["3"])
    a = acts[-1]
    assert a.state == "WITHDRAW_PICK" and a.clips == ["withdraw_pick_intro", "cropkey_ragi_1", "cropkey_maize_2", "back_key_0"]


async def test_withdraw_with_no_live_lot_goes_back_with_a_message():
    acts, _ = await walk(D(lots=[]), ["3"])
    assert acts[-1].clips[0] == "nothing_to_withdraw"


async def test_withdraw_zero_goes_back():
    acts, _ = await walk(D(), ["3", "0"])
    assert acts[-1].state == "MAIN"


async def test_withdraw_happy_path_and_other_lot_remains():
    d = D()
    acts, _ = await walk(d, ["3", "2", "1"])
    assert acts[2].state == "WITHDRAW_CONFIRM" and acts[2].clips == ["withdraw_confirm_intro", "qty_10", "crop_maize", "withdraw_confirm_keys"]
    assert d.withdrawn == ["L2"]
    assert acts[-1].state == "MAIN" and acts[-1].clips[0] == "withdrawn"     # ragi is still live


async def test_withdrawing_the_last_lot_goes_to_the_crop_menu():
    d = D(lots=LOTS[:1])
    acts, _ = await walk(d, ["3", "1", "1"])
    assert d.withdrawn == ["L1"] and acts[-1].state == "CROP" and acts[-1].clips[0] == "withdrawn"


async def test_withdraw_refused_when_locked_explains():
    d = D(result="LOCKED")
    acts, _ = await walk(d, ["3", "1", "1"])
    assert acts[-1].state == "MAIN" and acts[-1].clips[0] == "withdraw_locked" and d.withdrawn == ["L1"]


async def test_withdraw_gone():
    acts, _ = await walk(D(result="GONE"), ["3", "1", "1"])
    assert acts[-1].clips[0] == "withdraw_gone"


async def test_withdraw_error_ends_the_call_without_saying_withdrawn():
    acts, _ = await walk(D(result="BOOM"), ["3", "1", "1"])
    assert acts[-1].state == "BYE" and "withdrawn" not in acts[-1].clips


async def test_withdraw_keep_does_not_withdraw():
    d = D()
    acts, _ = await walk(d, ["3", "1", "2"])
    assert d.withdrawn == [] and acts[-1].state == "MAIN"


async def test_withdraw_invalid_keys_and_timeouts():
    for state_keys, state in ((["3", "9"], "WITHDRAW_PICK"), (["3", "3"], "WITHDRAW_PICK"),      # only two lots
                              (["3", "1", "7"], "WITHDRAW_CONFIRM"), (["3", "1", "0"], "WITHDRAW_CONFIRM")):
        acts, _ = await walk(D(), state_keys)
        assert acts[-1].state == state and acts[-1].clips[0] == "bad_input"
    d = D()
    acts, s = await walk(d, ["3", None, None, None])                  # silence three times: BYE, nothing withdrawn
    assert acts[-1].state == "BYE" and d.withdrawn == []
    acts, s = await walk(D(), ["3", "1", None, None, None])
    assert acts[-1].state == "BYE"


async def test_main_menu_invalid_key():
    acts, _ = await walk(D(), ["7"])
    assert acts[-1].state == "MAIN" and acts[-1].clips[0] == "bad_input"


def test_every_clip_the_flows_can_play_is_in_the_contract_and_prompts():
    root = Path(__file__).resolve().parents[2]
    ids = set((root / "contracts" / "clip_ids.txt").read_text(encoding="utf-8").split())
    prompts = yaml.safe_load((Path(__file__).resolve().parents[1] / "prompts.yaml").read_text(encoding="utf-8"))
    s = {"lang": "en", "data": {"rows": ROWS, "lots": LOTS, "wd": LOTS[0], "menu": ["ragi"], "qty": 5, "crop": "ragi",
                                "offer": {"price": 2450, "qty": 10, "crop": "maize", "ask": 3000}, "code": 1234, "verbal_code": "07"}}
    s["data"]["demand"] = [{"crop": "ragi", "qty": 20, "price": 3200, "days": 9}]
    for st in ("MAIN", "STATUS", "WITHDRAW_PICK", "WITHDRAW_CONFIRM", "DEMAND"):
        for clip in flows.clips_for(st, s):
            if re.match(r"(d_\d|qty_|cropkey_|crop_)", clip):          # numbers and crop names are generated per value
                continue
            assert clip in ids, f"{clip} missing from contracts/clip_ids.txt"
            assert clip in prompts, f"{clip} missing from prompts.yaml"
    for clip in ("withdrawn", "withdraw_locked", "withdraw_gone", "nothing_to_withdraw", "st_offer_post", "st_sold", "st_expired", "st_waiting"):
        assert clip in ids and clip in prompts
