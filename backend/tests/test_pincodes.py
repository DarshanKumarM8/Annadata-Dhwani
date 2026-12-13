"""Phase 7: PIN code by keypad. The GeoNames file reader, then the lookup and the helper ticket against real Postgres."""
import asyncio

import asyncpg
import pytest

from app import db, migrate
from app.config import settings
from app.engine.deps import PgDeps
from app.services import helper
from load_pincodes import load, read_rows
from test_d5 import clean5, hdr, login  # noqa: F401  (clean5 is a fixture)
from test_reliability import STACK_UP

db_only = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")


def _line(pin, lat, lon, district="Mandya"):
    return "\t".join(["IN", pin, "Some Post Office", "Karnataka", "19", district, "564", "", "", str(lat), str(lon), "4"]) + "\n"


def test_reader_takes_the_middle_of_a_pins_post_offices_and_skips_bad_rows():
    rows = read_rows([_line("571401", 12.50, 76.90), _line("571401", 12.52, 76.92), _line("571401", 13.90, 76.91),
                      _line("12345", 12.5, 76.9), _line("571402", 0, 0), _line("571403", "", ""), "junk\n"])
    assert rows == [("571401", "Mandya", "Karnataka", 12.52, 76.91)]


@db_only
def test_points_near_a_pin_and_the_ticket_goes_to_that_fpo(clean5):
    from fastapi.testclient import TestClient
    from app.main import app
    phone = "+919700012399"

    async def clear():
        c = await asyncpg.connect(settings.database_url)
        await c.execute("DELETE FROM triage_tickets WHERE phone = $1", phone)
        await c.execute("DELETE FROM pincodes")
        await c.close()

    asyncio.run(migrate.apply_url(settings.database_url))
    asyncio.run(clear())
    try:
        with TestClient(app) as client:
            run = client.portal.call
            pg = PgDeps(db.pool)
            assert run(pg.pins_loaded) is False
            cp = run(db.pool.fetchrow, """SELECT id::text, fpo_id, name, ST_Y(geog::geometry) AS lat, ST_X(geog::geometry) AS lon
                                          FROM collection_points ORDER BY id LIMIT 1""")
            run(load, db.pool, [("571401", "Mandya", "Karnataka", cp["lat"] + 0.02, cp["lon"]),
                                ("110001", "New Delhi", "Delhi", 28.63, 77.22)])
            assert run(pg.pins_loaded) is True
            points = run(pg.points_near_pin, "571401")
            assert points[0]["km"] >= 1 and len(points) <= 3 and cp["id"] in [p["id"] for p in points]
            assert run(pg.points_near_pin, "110001") == [] and run(pg.points_near_pin, "999999") is None

            run(pg.open_ticket, phone, None, "UNKNOWN_CALLER")
            run(pg.set_ticket_place, phone, "571401", cp["id"])
            other_fpo = run(db.pool.fetchval, "SELECT gen_random_uuid()")

            async def seen(fpo):
                async with db.pool.acquire() as c:
                    return [t for t in await helper.tickets_for(c, fpo, "none") if t["pin"] == "571401"]

            mine = run(seen, cp["fpo_id"])
            assert len(mine) == 1 and mine[0]["village"] == f"near {cp['name']}"
            assert run(seen, other_fpo) == []

            # another FPO's agent cannot claim it either
            from app.api.auth import ApiError
            agent = run(db.pool.fetchval, "SELECT id::text FROM agents LIMIT 1")
            with pytest.raises(ApiError) as e:
                run(helper.claim, db.pool, mine[0]["id"], agent, other_fpo)
            assert e.value.body["error"] == "ALREADY_CLAIMED"
    finally:
        asyncio.run(clear())
