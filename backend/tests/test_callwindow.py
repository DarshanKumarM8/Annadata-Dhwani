"""D2.3: calling hours (IST). Pure time arithmetic plus the job worker's behaviour outside the window."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.services import callwindow as cw

IST = cw.IST
W = cw.parse("08:00-20:00")


def ist(h, m=0, day=6):
    return datetime(2026, 12, day, h, m, tzinfo=IST)


def test_in_window_edges():
    assert cw.in_window(ist(8), W) and cw.in_window(ist(19, 59), W)
    assert not cw.in_window(ist(7, 59), W) and not cw.in_window(ist(20), W)
    assert cw.in_window(ist(3), None)                                    # no window: always


def test_a_job_due_at_21_00_runs_at_08_00_next_day():
    assert cw.next_open(ist(21), W) == ist(8, day=7)
    assert cw.next_open(ist(5), W) == ist(8)                             # early morning: same day
    assert cw.next_open(ist(12), W) == ist(12)                           # inside: unchanged


def test_deadline_skips_the_night():
    assert cw.deadline(ist(10), 2 * 3600, W) == ist(12)                  # all inside the window
    assert cw.deadline(ist(19), 2 * 3600, W) == ist(9, day=7)            # 1 h tonight + 1 h tomorrow
    assert cw.deadline(ist(21), 3600, W) == ist(9, day=7)                # starts outside: counts from the opening
    assert cw.deadline(ist(19), 3 * 3600, None) == ist(22)               # no window: plain addition
    assert cw.deadline(ist(10), 30 * 3600, W) == ist(16, day=8)          # 10 h today + 12 h on the 7th + 8 h on the 8th


def test_utc_and_ist_agree():
    utc = datetime(2026, 12, 6, 15, 30, tzinfo=timezone.utc)             # 21:00 IST
    assert not cw.in_window(utc, W)
    assert cw.next_open(utc, W) == datetime(2026, 12, 7, 2, 30, tzinfo=timezone.utc)   # 08:00 IST


def test_bad_spec_is_refused():
    with pytest.raises(ValueError):
        cw.parse("20:00-08:00")
    assert cw.parse("off") is None and cw.parse("") is None


def test_demo_mode_ignores_the_window():
    assert settings.demo_mode and cw.window() is None
    object.__setattr__(settings, "demo_mode", False)
    try:
        assert cw.window() == W
    finally:
        object.__setattr__(settings, "demo_mode", True)
