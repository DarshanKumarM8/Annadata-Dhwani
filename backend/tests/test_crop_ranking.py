"""D2.2: the crop ranking script (fixtures only: no network, no real data)."""
import asyncio
import sys
from datetime import date
from pathlib import Path

import asyncpg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_crop_ranking as bcr  # noqa: E402
from app.config import settings  # noqa: E402
from test_reliability import STACK_UP  # noqa: E402

CROPS = ["ragi", "maize", "tur"]


def test_weights_are_70_30_and_rank_one_is_first():
    arrivals = {("D", 12, "ragi"): 1000.0, ("D", 12, "maize"): 500.0, ("D", 12, "tur"): 100.0}
    area = {("D", "ragi"): 10.0, ("D", "maize"): 100.0, ("D", "tur"): 50.0}         # maize has by far the most land
    rows = [r for r in bcr.rank_crops(["D"], CROPS, arrivals, area) if r["month"] == 12]
    by = {r["crop_code"]: r for r in rows}
    assert by["ragi"]["score"] == round(0.7 * 1.0 + 0.3 * 0.1, 4) == 0.73
    assert by["maize"]["score"] == round(0.7 * 0.5 + 0.3 * 1.0, 4) == 0.65
    assert by["tur"]["score"] == round(0.7 * 0.1 + 0.3 * 0.5, 4) == 0.22
    assert [r["crop_code"] for r in sorted(rows, key=lambda r: r["rank"])] == ["ragi", "maize", "tur"]


def test_month_changes_the_order():
    arrivals = {("D", 6, "tur"): 900.0, ("D", 6, "ragi"): 100.0, ("D", 12, "ragi"): 900.0, ("D", 12, "tur"): 100.0}
    rows = bcr.rank_crops(["D"], CROPS, arrivals, {})
    first = lambda m: next(r["crop_code"] for r in rows if r["month"] == m and r["rank"] == 1)
    assert first(6) == "tur" and first(12) == "ragi"


def test_month_without_arrivals_uses_the_year_and_no_data_sorts_last_alphabetically():
    arrivals = {("D", 3, "maize"): 50.0}                                              # nothing in the other months
    rows = bcr.rank_crops(["D"], CROPS, arrivals, {})
    jan = [r["crop_code"] for r in sorted((r for r in rows if r["month"] == 1), key=lambda r: r["rank"])]
    assert jan == ["maize", "ragi", "tur"]                                           # year stands in; zero-score crops alphabetical
    assert all(r["score"] == 0 for r in rows if r["month"] == 1 and r["crop_code"] != "maize")
    assert len(bcr.rank_crops(["D"], CROPS, {}, {})) == 36                            # no data at all: still a full menu


def test_size_caps_the_menu_and_districts_are_independent():
    crops = [f"c{i:02d}" for i in range(12)]
    arrivals = {("A", 1, c): float(i + 1) for i, c in enumerate(crops)} | {("B", 1, c): float(12 - i) for i, c in enumerate(crops)}
    rows = bcr.rank_crops(["A", "B"], crops, arrivals, {})
    assert len([r for r in rows if r["district_code"] == "A" and r["month"] == 1]) == 10
    a1 = next(r for r in rows if r["district_code"] == "A" and r["month"] == 1 and r["rank"] == 1)
    b1 = next(r for r in rows if r["district_code"] == "B" and r["month"] == 1 and r["rank"] == 1)
    assert (a1["crop_code"], b1["crop_code"]) == ("c11", "c00")


def test_csv_loading_sums_duplicates_accepts_dates_and_rejects_bad_rows(tmp_path):
    f = tmp_path / "arr.csv"
    f.write_text("district_code,crop_code,date,arrivals_qtl\nD,ragi,2026-11-03,10\nD,ragi,2026-11-20,5\nD,maize,2026-12-01,7\n", encoding="utf-8")
    assert bcr.load_arrivals(f) == {("D", 11, "ragi"): 15.0, ("D", 12, "maize"): 7.0}
    f.write_text("district_code,crop_code,month,arrivals_qtl\nD,ragi,13,10\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        bcr.load_arrivals(f)
    f.write_text("district_code,crop_code,month,arrivals_qtl\nD,ragi,5,abc\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        bcr.load_arrivals(f)
    a = tmp_path / "area.csv"
    a.write_text("district_code,crop_code,area_ha\nD,ragi,120.5\nD,ragi,10\n", encoding="utf-8")
    assert bcr.load_area(a) == {("D", "ragi"): 130.5}
    a.write_text("district_code,crop_code,area_ha\nD,ragi,-1\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        bcr.load_area(a)


def test_source_note_names_the_files_weights_and_date():
    assert bcr.source_note("/x/arrivals_2026.csv", "area.csv", date(2026, 12, 1)) == \
        "arrivals arrivals_2026.csv x0.7 + area area.csv x0.3, built 2026-12-01"


@pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")
def test_apply_replaces_the_ranking_and_keeps_the_note():
    async def go():
        c = await asyncpg.connect(settings.database_url)
        tr = c.transaction()
        await tr.start()                                                              # rolled back: the test DB keeps its seed
        try:
            codes = [r["code"] for r in await c.fetch("SELECT code FROM crops ORDER BY code")]
            rows = bcr.rank_crops(["KA-MANDYA"], codes, {("KA-MANDYA", 12, "jowar"): 99.0}, {})
            n = await bcr.apply_rows(c, rows, "arrivals t.csv x0.7 + area a.csv x0.3, built 2026-12-01")
            got = await c.fetch("""SELECT crop_code, rank, score, source_note FROM crop_calendar
                                   WHERE district_code = 'KA-MANDYA' AND month = 12 ORDER BY rank""")
            return n, got
        finally:
            await tr.rollback()
            await c.close()
    n, got = asyncio.run(go())
    assert n == 12 * 10 and len(got) == 10
    assert got[0]["crop_code"] == "jowar" and got[0]["rank"] == 1 and float(got[0]["score"]) == 0.7
    assert got[0]["source_note"].startswith("arrivals t.csv")
