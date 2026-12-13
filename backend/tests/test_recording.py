"""Phase 7: crop not in the menu. The farmer's recording reaches only the claiming agent, and is gone when the ticket closes."""
import asyncio
import base64

import asyncpg
import pytest

from app import migrate
from app.config import settings
from app.services import helper
from test_d5 import clean5, hdr, login  # noqa: F401  (clean5 is a fixture)
from test_reliability import STACK_UP

db_only = pytest.mark.skipif(not STACK_UP, reason="docker compose stack (Postgres + Valkey) is not running")
AUDIO = b"\x1a\x45\xdf\xa3" + b"spoken crop name" * 10


def test_only_audio_bytes_are_accepted():
    assert helper._kind(AUDIO) == "audio/webm" and helper._kind(b"OggS....") == "audio/ogg"
    assert helper._kind(b"\x00\x00\x00\x20ftypM4A ") == "audio/mp4"
    assert helper._kind(b"<html><script>") is None and helper._kind(b"") is None


@db_only
def test_recording_is_attached_played_by_the_claimer_and_deleted(clean5, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.engine.deps import PgDeps
    from app import db
    from app.main import app
    monkeypatch.setattr(helper, "_file", lambda name: tmp_path / "r" / name)
    phone = "+919700012398"

    async def clear():
        c = await asyncpg.connect(settings.database_url)
        await c.execute("DELETE FROM triage_tickets WHERE phone = $1", phone)
        await c.close()

    asyncio.run(migrate.apply_url(settings.database_url))
    asyncio.run(clear())
    try:
        with TestClient(app) as client:
            run = client.portal.call
            pg = PgDeps(db.pool)
            assert run(helper.save_recording, db.pool, phone, AUDIO) is False      # no ticket, nothing stored
            run(pg.open_ticket, phone, None, "HELP_KEY")
            run(pg.open_ticket, phone, None, "UNLISTED_CROP")                       # same ticket, now about the crop
            assert run(helper.save_recording, db.pool, phone, b"<html>") is False
            assert run(helper.save_recording, db.pool, phone, AUDIO) is True
            tid = run(db.pool.fetchval, "SELECT id::text FROM triage_tickets WHERE phone = $1", phone)
            files = list((tmp_path / "r").iterdir())
            assert len(files) == 1 and files[0].read_bytes() == AUDIO
            assert client.get(f"/media/r/{files[0].name}").status_code == 404      # never public

            agent = run(db.pool.fetchrow, "SELECT id::text, fpo_id FROM agents ORDER BY phone LIMIT 1")
            with pytest.raises(Exception) as e:
                run(helper.recording_for, db.pool, tid, agent["id"], agent["fpo_id"])
            assert e.value.body["error"] == "NOT_CLAIMED"
            run(helper.claim, db.pool, tid, agent["id"], agent["fpo_id"])
            assert run(helper.recording_for, db.pool, tid, agent["id"], agent["fpo_id"]) == (AUDIO, "audio/webm")
            assert client.get(f"/api/agent/triage/{tid}/recording").status_code == 401

            run(helper.resolve, db.pool, tid, agent["id"], agent["fpo_id"], "HELPED")
            assert not files[0].exists()
            assert run(db.pool.fetchval, "SELECT recording FROM triage_tickets WHERE id = $1::uuid", tid) is None
    finally:
        asyncio.run(clear())


@db_only
def test_simulator_takes_the_recording_and_ends_with_a_helper(clean5, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import db
    from app.main import app
    monkeypatch.setattr(helper, "_file", lambda name: tmp_path / "r" / name)
    asyncio.run(migrate.apply_url(settings.database_url))
    with TestClient(app) as client:
        run = client.portal.call
        phone = "+919700012397"
        run(db.pool.execute, """INSERT INTO farmers (phone, name, fpo_id, village, district_code, geog, collection_point_id, lang,
                                                     consent_version, consent_at)
            SELECT $1, 'Voice Test', p.fpo_id, 'Test village', p.district_code, p.geog, p.id, 'kn', 'v1', now()
            FROM collection_points p ORDER BY p.id LIMIT 1 ON CONFLICT (phone) DO NOTHING""", phone)
        run(db.pool.execute, "DELETE FROM triage_tickets WHERE phone = $1", phone)
        run(db.pool.execute, "DELETE FROM listings WHERE farmer_id = (SELECT id FROM farmers WHERE phone = $1)", phone)
        try:
            with client.websocket_connect(f"/tel/sim/ws?phone=%2B{phone[1:]}") as ws:
                def until(kind):
                    while True:
                        m = ws.receive_json()
                        if m["t"] == kind:
                            return m
                ws.send_json({"t": "missed_call"})
                cid = until("ring")["call_id"]
                ws.send_json({"t": "answer", "call_id": cid})
                assert until("play")["state"] == "CROP"
                ws.send_json({"t": "digit", "call_id": cid, "d": "0", "ts_ms": 1000, "seq": 1})
                p = until("play")
                assert p["state"] == "SPEAK_CROP" and p["record_s"] == 3
                ws.send_json({"t": "recording", "call_id": cid, "data": base64.b64encode(AUDIO).decode()})
                assert until("play")["state"] == "HELP"
                ws.send_json({"t": "hangup", "call_id": cid})
            row = run(db.pool.fetchrow, "SELECT reason, recording FROM triage_tickets WHERE phone = $1", phone)
            assert row["reason"] == "UNLISTED_CROP" and (tmp_path / "r" / row["recording"]).read_bytes() == AUDIO
        finally:
            run(db.pool.execute, "DELETE FROM triage_tickets WHERE phone = $1", phone)
            for t in ("call_sessions", "call_jobs", "consent_log"):
                col = "phone" if t != "consent_log" else "farmer_id::text"
                val = phone if t != "consent_log" else run(db.pool.fetchval, "SELECT id::text FROM farmers WHERE phone = $1", phone)
                run(db.pool.execute, f"DELETE FROM {t} WHERE {col} = $1", val)
            run(db.pool.execute, "DELETE FROM farmers WHERE phone = $1", phone)
