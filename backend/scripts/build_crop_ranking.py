#!/usr/bin/env python3
"""Rank the crops each district sees on the keypad menu. Owner: Darshan. Re-run monthly.

score = 0.7 x (this month's mandi arrivals, as a share of the district's biggest crop that month)
      + 0.3 x (area under the crop in the district, as a share of the district's biggest crop)
The crops table decides which crops can be ranked (and have audio). Rank 1 is read first; the menu shows ten, three per page.
Crops with no data score 0 and sort last (alphabetical), so the menu never shrinks. If a district has no arrivals at all
for a month, the whole year's arrivals stand in for that month.

Inputs are two CSV files (header row required):
  arrivals.csv   district_code,crop_code,month,arrivals_qtl      (month 1-12; or a `date` column YYYY-MM-DD instead of `month`)
  area.csv       district_code,crop_code,area_ha

  python backend/scripts/build_crop_ranking.py --arrivals arrivals.csv --area area.csv            # shows the ranking, writes nothing
  python backend/scripts/build_crop_ranking.py --arrivals arrivals.csv --area area.csv --apply    # writes crop_calendar

Monthly re-run (example crontab on the server, 03:00 on the 1st):
  0 3 1 * *  cd /srv/annadata && docker compose exec -T backend python scripts/build_crop_ranking.py --arrivals /data/arrivals.csv --area /data/area.csv --apply
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

W_ARRIVALS, W_AREA = 0.7, 0.3
MENU_SIZE = 10


def _read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip().lower(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]


def load_arrivals(path: Path) -> dict[tuple[str, int, str], float]:
    out: dict[tuple[str, int, str], float] = defaultdict(float)
    for i, r in enumerate(_read(path), start=2):
        try:
            month = int(r["month"]) if r.get("month") else date.fromisoformat(r["date"]).month
            qty = float(r["arrivals_qtl"])
        except (KeyError, ValueError) as e:
            raise SystemExit(f"{path}: line {i}: cannot read this row ({e!r}). Need district_code,crop_code,month|date,arrivals_qtl")
        if not 1 <= month <= 12 or qty < 0:
            raise SystemExit(f"{path}: line {i}: month must be 1-12 and arrivals not negative")
        out[(r["district_code"], month, r["crop_code"])] += qty
    return dict(out)


def load_area(path: Path) -> dict[tuple[str, str], float]:
    out: dict[tuple[str, str], float] = defaultdict(float)
    for i, r in enumerate(_read(path), start=2):
        try:
            ha = float(r["area_ha"])
        except (KeyError, ValueError) as e:
            raise SystemExit(f"{path}: line {i}: cannot read this row ({e!r}). Need district_code,crop_code,area_ha")
        if ha < 0:
            raise SystemExit(f"{path}: line {i}: area cannot be negative")
        out[(r["district_code"], r["crop_code"])] += ha
    return dict(out)


def _share(values: dict[str, float]) -> dict[str, float]:
    top = max(values.values(), default=0.0)
    return {k: (v / top if top > 0 else 0.0) for k, v in values.items()}


def rank_crops(districts: list[str], crops: list[str], arrivals: dict, area: dict, *, size: int = MENU_SIZE) -> list[dict]:
    """One dict per (district, month, crop) for the top `size` crops: {district_code, month, crop_code, rank, score}."""
    rows: list[dict] = []
    for dist in districts:
        area_share = _share({c: area.get((dist, c), 0.0) for c in crops})
        yearly = {c: sum(arrivals.get((dist, m, c), 0.0) for m in range(1, 13)) for c in crops}
        for month in range(1, 13):
            month_qty = {c: arrivals.get((dist, month, c), 0.0) for c in crops}
            share = _share(month_qty if any(month_qty.values()) else yearly)
            scored = sorted(((round(W_ARRIVALS * share[c] + W_AREA * area_share[c], 4), c) for c in crops),
                            key=lambda t: (-t[0], t[1]))
            for rank, (score, crop) in enumerate(scored[:size], start=1):
                rows.append({"district_code": dist, "month": month, "crop_code": crop, "rank": rank, "score": score})
    return rows


def source_note(arrivals_file: str, area_file: str, today: date | None = None) -> str:
    return (f"arrivals {Path(arrivals_file).name} x{W_ARRIVALS} + area {Path(area_file).name} x{W_AREA}, "
            f"built {(today or date.today()).isoformat()}")


async def apply_rows(conn, rows: list[dict], note: str) -> int:
    """Replace the ranking for every (district, month) present in `rows`. Run inside a transaction."""
    for dist, month in sorted({(r["district_code"], r["month"]) for r in rows}):
        await conn.execute("DELETE FROM crop_calendar WHERE district_code = $1 AND month = $2", dist, month)
    await conn.executemany("""INSERT INTO crop_calendar (district_code, month, crop_code, rank, score, source_note, updated_at)
                              VALUES ($1, $2, $3, $4, $5, $6, now())""",
                           [(r["district_code"], r["month"], r["crop_code"], r["rank"], r["score"], note) for r in rows])
    return len(rows)


async def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--arrivals", required=True, type=Path)
    ap.add_argument("--area", required=True, type=Path)
    ap.add_argument("--district", action="append", help="only these district codes (default: every district in the database)")
    ap.add_argument("--month", type=int, help="show only this month in the printout")
    ap.add_argument("--apply", action="store_true", help="write crop_calendar (default: only print)")
    args = ap.parse_args(argv)

    import asyncpg
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.config import settings
    conn = await asyncpg.connect(os.getenv("DATABASE_URL") or settings.database_url)
    try:
        crops = [r["code"] for r in await conn.fetch("SELECT code FROM crops ORDER BY code")]
        districts = args.district or [r["code"] for r in await conn.fetch("SELECT code FROM districts ORDER BY code")]
        arrivals, area = load_arrivals(args.arrivals), load_area(args.area)
        unknown = sorted({c for (_, _, c) in arrivals} | {c for (_, c) in area}) if arrivals or area else []
        unknown = [c for c in unknown if c not in crops]
        if unknown:
            print(f"note: ignoring crops that are not in the crops table (add them and their audio first): {', '.join(unknown)}")
        rows = rank_crops(districts, crops, arrivals, area)
        for r in rows:
            if args.month in (None, r["month"]):
                print(f"{r['district_code']:<12} month {r['month']:>2}  #{r['rank']:<2} {r['crop_code']:<14} score {r['score']}")
        if args.apply:
            async with conn.transaction():
                n = await apply_rows(conn, rows, source_note(str(args.arrivals), str(args.area)))
            print(f"crop_calendar updated: {n} rows for {len(districts)} district(s)")
        else:
            print("(dry run: nothing written; add --apply to save)")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
