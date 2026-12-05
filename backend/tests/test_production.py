"""D0.1: a production server (DEMO_MODE=0) refuses example secrets and hides the demo-only tools. No database needed."""
import dataclasses
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import ops
from app.api.auth import ApiError
from app.config import EXAMPLE_SECRET, ROOT, Settings, production_problems, settings
from app.main import app

GOOD = "x" * 40


def prod(**kw) -> Settings:
    return dataclasses.replace(settings, demo_mode=False, **{"jwt_secret": GOOD, "webhook_secret": GOOD, **kw})


@pytest.fixture
def seed_pw(monkeypatch):
    monkeypatch.setenv("SEED_PASSWORD", "a-real-password-for-tests")


@pytest.fixture
def production_mode():
    saved = settings.demo_mode
    object.__setattr__(settings, "demo_mode", False)
    yield
    object.__setattr__(settings, "demo_mode", saved)


def test_demo_mode_never_blocks_start(monkeypatch):
    monkeypatch.setenv("SEED_PASSWORD", "change-me")
    assert production_problems(dataclasses.replace(settings, demo_mode=True, jwt_secret=EXAMPLE_SECRET)) == []


def test_real_secrets_pass(seed_pw):
    assert production_problems(prod()) == []


@pytest.mark.parametrize("field,value,needle", [
    ("jwt_secret", EXAMPLE_SECRET, "JWT_SECRET is still the example"),
    ("webhook_secret", EXAMPLE_SECRET, "WEBHOOK_SECRET is still the example"),
    ("jwt_secret", "short", "JWT_SECRET is shorter than 32"),
    ("webhook_secret", "", "WEBHOOK_SECRET is shorter than 32"),
])
def test_weak_secrets_are_refused(seed_pw, field, value, needle):
    problems = production_problems(prod(**{field: value}))
    assert any(needle in p for p in problems), problems


def test_example_seed_password_is_refused(monkeypatch):
    monkeypatch.setenv("SEED_PASSWORD", "change-me")
    assert any("SEED_PASSWORD" in p for p in production_problems(prod()))


def test_demo_pages_are_hidden_in_production(production_mode):
    client = TestClient(app)          # no lifespan: these routes need no database
    assert client.get("/demo").status_code == 404
    assert client.get("/demo/sample.jpg").status_code == 404


def test_demo_pages_work_in_demo_mode():
    assert settings.demo_mode
    client = TestClient(app)
    assert client.get("/demo").status_code == 200


async def test_demo_admin_tools_are_hidden_in_production(production_mode):
    for call in (ops.flush_redis({}), ops.simulate_farmers("00000000-0000-0000-0000-000000000000", None, {})):
        with pytest.raises(ApiError) as e:
            await call
        assert e.value.status == 404


def test_no_data_gov_key_in_the_repo():
    out = subprocess.run(["git", "grep", "-n", "-E", "579b464db66ec23bdd0000[0-9a-f]{20,}"], cwd=ROOT,
                         capture_output=True, text=True)
    assert out.stdout == "", out.stdout


def test_cors_is_open_only_in_demo_mode():
    assert dataclasses.replace(settings, demo_mode=True, cors_origins=()).allowed_origins() == ["*"]
    site = dataclasses.replace(settings, demo_mode=False, cors_origins=(), public_base_url="https://annadata.duckdns.org/")
    assert site.allowed_origins() == ["https://annadata.duckdns.org"]
    extra = dataclasses.replace(site, cors_origins=("http://localhost:5174",))
    assert extra.allowed_origins() == ["http://localhost:5174"]


def test_phone_simulator_is_shut_on_a_real_phone_server(production_mode):
    from starlette.websockets import WebSocketDisconnect
    saved = settings.provider
    object.__setattr__(settings, "provider", "exotel")
    try:
        with pytest.raises(WebSocketDisconnect) as e:
            with TestClient(app).websocket_connect("/tel/sim/ws?phone=%2B919800000001") as w:
                w.receive_json()
        assert e.value.code == 1008
    finally:
        object.__setattr__(settings, "provider", saved)
