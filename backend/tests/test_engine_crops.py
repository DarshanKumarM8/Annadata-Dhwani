"""D2.2: ten crops on the keypad, three per page. 9 = more, 0 = helper, 1-3 = pick."""
from app.engine import flows
from tests.test_engine import CROPS, FakeDeps, walk

TEN = ["ragi", "paddy_common", "maize", "tur", "groundnut", "jowar", "green_gram", "black_gram", "sunflower", "horse_gram"]


class Ten(FakeDeps):
    def __init__(self, menu=TEN, **kw):
        super().__init__(**kw)
        self.menu, self.asked = menu, []
        for c in TEN:
            CROPS.setdefault(c, {"code": c, "max_listing_qtl": 50.0, "min_price": 1000.0, "max_price": 20000.0})

    async def crop_menu(self, district, month, farmer_id=None):
        self.asked.append(farmer_id)
        return self.menu


async def test_first_page_has_intro_three_crops_more_and_helper():
    acts, _ = await walk(Ten(), [])
    assert acts[0].clips == ["crop_menu_intro", "cropkey_ragi_1", "cropkey_paddy_common_2", "cropkey_maize_3", "crop_more_9", "crop_other_0"]


async def test_nine_turns_the_pages_to_the_end():
    acts, s = await walk(Ten(), ["9", "9", "9"])
    assert acts[1].clips == ["cropkey_tur_1", "cropkey_groundnut_2", "cropkey_jowar_3", "crop_more_9", "crop_other_0"]
    assert acts[2].clips == ["cropkey_green_gram_1", "cropkey_black_gram_2", "cropkey_sunflower_3", "crop_more_9", "crop_other_0"]
    assert acts[3].clips == ["cropkey_horse_gram_1", "crop_end", "crop_other_0"]            # page 4 of 4: nothing more, say so
    assert acts[3].state == "CROP" and s["data"]["page"] == 3


async def test_nine_on_the_last_page_is_an_invalid_key():
    acts, _ = await walk(Ten(), ["9", "9", "9", "9"])
    assert acts[-1].clips[0] == "bad_input" and acts[-1].clips[1] == "cropkey_horse_gram_1"


async def test_key_picks_the_crop_on_the_current_page():
    d = Ten()
    acts, s = await walk(d, ["9", "2"])                      # page 2, second crop = groundnut
    assert acts[-1].state == "QTY" and s["data"]["crop"] == "groundnut"
    acts, s = await walk(Ten(), ["9", "9", "9", "1"])        # last page, only crop = horse gram
    assert s["data"]["crop"] == "horse_gram"


async def test_keys_beyond_the_page_are_invalid():
    acts, _ = await walk(Ten(), ["9", "9", "9", "2"])       # last page has one crop
    assert acts[-1].clips[0] == "bad_input" and acts[-1].state == "CROP"
    acts, _ = await walk(Ten(), ["4"])
    assert acts[-1].clips[0] == "bad_input"


async def test_zero_is_crop_not_listed_on_every_page():
    acts, _ = await walk(Ten(), ["9", "9", "0"])
    assert acts[-1].state == "SPEAK_CROP"


async def test_a_retry_stays_on_the_same_page_and_paging_resets_the_retry_count():
    acts, s = await walk(Ten(), ["9", "x", "x"])
    assert acts[-1].clips[1] == "cropkey_tur_1"              # the page being replayed is page 2
    acts, s = await walk(Ten(), ["x", "x", "9", "x", "x"])  # turning the page gives a fresh set of retries
    assert acts[-1].state == "CROP" and acts[-1].clips[0] == "bad_input"
    acts, _ = await walk(Ten(), [None, None, None])
    assert acts[-1].state == "BYE"


async def test_short_menus_are_unchanged_and_nine_is_not_a_key():
    acts, _ = await walk(Ten(menu=["ragi", "maize"]), ["9"])
    assert acts[0].clips == ["crop_menu_intro", "cropkey_ragi_1", "cropkey_maize_2", "crop_other_0"]
    assert acts[-1].clips[0] == "bad_input"
    acts, _ = await walk(Ten(menu=TEN[:3]), [])
    assert acts[0].clips[-2:] == ["cropkey_maize_3", "crop_other_0"]               # exactly one page: no "9 for more"


async def test_the_farmer_id_reaches_the_menu_so_own_crops_can_come_first():
    d = Ten()
    await walk(d, [])
    assert d.asked == ["f1"]


async def test_choosing_again_after_final_restarts_at_page_one():
    d = Ten()
    acts, s = await walk(d, ["9", "1", "17", "1", "3600", "2"])     # picks tur, then 2 at FINAL = start over
    assert acts[-1].state == "CROP" and s["data"]["page"] == 0 and acts[-1].clips[1] == "cropkey_ragi_1"


def test_page_helpers():
    d = {"menu": TEN, "page": 3}
    assert flows.page_crops(d) == ["horse_gram"] and not flows.has_next_page(d)
    assert flows.has_next_page({"menu": TEN, "page": 2}) and not flows.has_next_page({"menu": TEN[:3], "page": 0})
