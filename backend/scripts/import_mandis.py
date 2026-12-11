"""Load the list of mandis (markets) from a CSV: name,district_code,lat,lon. Names must be spelled exactly as Agmarknet spells them.

    python scripts/import_mandis.py mandis.csv            (shows what it would do)
    python scripts/import_mandis.py mandis.csv --apply
"""
import asyncio
import csv
import os
import sys

import asyncpg


async def main(path: str, apply: bool) -> None:
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    c = await asyncpg.connect(os.environ["DATABASE_URL"])
    codes = {r["code"] for r in await c.fetch("SELECT code FROM districts")}
    ok = bad = 0
    for i, r in enumerate(rows, start=2):
        name, dc = (r.get("name") or "").strip(), (r.get("district_code") or "").strip()
        try:
            lat, lon = float(r["lat"]), float(r["lon"])
            assert name and dc in codes and 8 <= lat <= 20 and 70 <= lon <= 80
        except Exception:
            bad += 1
            print(f"row {i}: skipped ({name!r}, {dc!r})")
            continue
        ok += 1
        if apply:
            await c.execute("""INSERT INTO mandis (name, district_code, lat, lon) VALUES ($1, $2, $3, $4)
                               ON CONFLICT (name, district_code) DO UPDATE SET lat = EXCLUDED.lat, lon = EXCLUDED.lon""", name, dc, lat, lon)
    print(f"{ok} good rows, {bad} skipped. {'Saved.' if apply else 'Nothing saved: add --apply.'}")
    await c.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], "--apply" in sys.argv))
