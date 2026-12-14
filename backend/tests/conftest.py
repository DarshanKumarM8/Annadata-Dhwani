"""Tests must not depend on a developer's personal .env: pin the settings that change behaviour."""
import os

import pytest

from app.config import settings

os.environ["DATA_GOV_KEY"] = ""                     # tests never call the live price service
os.environ.setdefault("SEED_PASSWORD", "change-me")   # what the test seed uses when there is no .env (CI)


@pytest.fixture(autouse=True, scope="session")
def _standard_rules():
    saved = (settings.verify_radius_m, settings.team_phones)
    object.__setattr__(settings, "real_calls_default", "on")      # tests use fake providers; the switch has its own tests
    object.__setattr__(settings, "verify_radius_m", 500)          # the real rule, even if .env has a rehearsal radius
    yield
    object.__setattr__(settings, "verify_radius_m", saved[0])


@pytest.fixture(autouse=True, scope="session")
def _fresh_login_counters():
    """The security test makes 30 wrong logins on purpose; without this, a run within 15 minutes of it cannot sign in."""
    try:
        import redis
        r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        for k in r.scan_iter("rl:*"):
            r.delete(k)
        r.close()
    except Exception:
        pass                                             # no Valkey: the database tests are skipped anyway


@pytest.fixture
def sample_day(monkeypatch):
    """Run as if today were the last day in the saved Agmarknet samples, so they count as current prices."""
    import importlib
    from datetime import date
    for name in ("app.services.pricing", "scripts.ingest_prices", "ingest_prices", "pricing"):
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        monkeypatch.setattr(mod, "today_ist", lambda: date(2026, 11, 13))
