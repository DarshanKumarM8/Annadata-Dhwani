"""Load PIN code coordinates into the pincodes table (D7.7).

    python scripts/load_pincodes.py <IN.zip | IN.txt>

The input is the GeoNames India postal code file (https://download.geonames.org/export/zip/IN.zip), licence CC BY 4.0,
credit "GeoNames (geonames.org)". It has one row per post office; a PIN gets the middle (median) of its post offices.
Safe to run again: existing PINs are updated.
"""
import asyncio
import io
import re
import statistics
import sys
import zipfile
from pathlib import Path

import asyncpg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402

PIN = re.compile(r"^[1-9][0-9]{5}$")


def read_rows(lines) -> list[tuple]:
    """GeoNames columns: country, pin, place, state, state code, district, ..., latitude (9), longitude (10), accuracy."""
    pins: dict[str, dict] = {}
    for line in lines:
        f = line.rstrip("\n").split("\t")
        if len(f) < 11 or not PIN.match(f[1]):
            continue
        try:
            lat, lon = float(f[9]), float(f[10])
        except ValueError:
            continue
        if not (6 <= lat <= 38 and 68 <= lon <= 98):        # outside India: a bad row
            continue
        p = pins.setdefault(f[1], {"district": f[5], "state": f[3], "lat": [], "lon": []})
        p["lat"].append(lat)
        p["lon"].append(lon)
    return [(pin, p["district"], p["state"], statistics.median(p["lat"]), statistics.median(p["lon"]))
            for pin, p in sorted(pins.items())]


def open_lines(path: Path):
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            return io.StringIO(z.read("IN.txt").decode("utf-8"))
    return io.StringIO(path.read_text(encoding="utf-8"))


async def load(conn, rows: list[tuple]) -> None:
    await conn.executemany("""INSERT INTO pincodes (pin, district, state, lat, lon) VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (pin) DO UPDATE SET district = EXCLUDED.district, state = EXCLUDED.state,
            lat = EXCLUDED.lat, lon = EXCLUDED.lon""", rows)


async def main(path: str) -> None:
    rows = read_rows(open_lines(Path(path)))
    if not rows:
        sys.exit("no PIN codes found in that file")
    conn = await asyncpg.connect(settings.database_url)
    try:
        await load(conn, rows)
        print(f"loaded {len(rows)} PIN codes")
    finally:
        await conn.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1]))
