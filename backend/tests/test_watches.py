"""Phase 7: a buyer's watches, and the place names the map needs on each cluster."""
import asyncio

import asyncpg
import pytest

from app import migrate
from app.config import settings
from test_d5 import clean5, hdr, login, teardown5  # noqa: F401  (clean5 is a fixture)
from test_deals import TEST_BUYERS, Trade, _buyers
from test_reliability import STACK_UP

pytestmark = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")


@pytest.fixture
def world(clean5):
    asyncio.run(migrate.apply_url(settings.database_url))
    asyncio.run(teardown5())
    asyncio.run(_buyers(True))                            # deleting a buyer deletes their watches
    yield
    asyncio.run(teardown5())
    asyncio.run(_buyers(False))


def test_watch_add_list_remove_and_cluster_places(world):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as client:
        t = Trade(client)
        other, _ = login(client, TEST_BUYERS[1])
        add = lambda body, tok=None: client.post("/api/watches", headers=hdr(tok or t.tb), json=body)
        r = add({"crop": "maize", "district_code": "KA-MANDYA", "state": "Karnataka"})
        assert r.status_code == 201, r.text
        assert add({"crop": "maize", "district_code": "KA-MANDYA"}).json()["error"] == "ALREADY_WATCHING"
        assert add({"crop": "maize"}).status_code == 201                      # anywhere is a different watch
        assert add({"crop": "gold"}).status_code == 422
        assert add({"crop": "maize", "state": "Atlantis"}).status_code == 422
        assert add({"crop": "maize"}, t.ta).status_code == 403
        mine = client.get("/api/watches", headers=hdr(t.tb)).json()["watches"]
        assert len(mine) == 2 and mine[0]["district"] == "Mandya" and mine[0]["state"] is None
        assert client.get("/api/watches", headers=hdr(other)).json()["watches"] == []
        assert client.post(f"/api/watches/{r.json()['id']}/remove", headers=hdr(other)).status_code == 404
        assert client.post(f"/api/watches/{r.json()['id']}/remove", headers=hdr(t.tb)).status_code == 200
        c = next(c for c in client.get("/api/clusters?status=READY", headers=hdr(t.tb)).json()["clusters"] if c["id"] == t.cid)
        assert c["district_code"] == "KA-MANDYA" and c["state"] == "Karnataka"
