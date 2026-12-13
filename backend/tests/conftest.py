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
