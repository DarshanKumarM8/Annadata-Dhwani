"""Calling hours for outbound calls (India Standard Time). Owner: Darshan.

CALL_WINDOW="08:00-20:00". A job that falls due outside the window waits for the next opening, and the farmers' confirmation
deadline is stretched by the hours spent outside the window, so an evening auction is not lost overnight.
Demo mode ignores the window (settings.demo_mode), and CALL_WINDOW="" or "off" switches it off.
"""
from datetime import datetime, time, timedelta, timezone

from ..config import settings

IST = timezone(timedelta(hours=5, minutes=30))


def parse(spec: str) -> tuple[time, time] | None:
    spec = (spec or "").strip().lower()
    if spec in ("", "off", "none"):
        return None
    a, b = spec.split("-")
    start, end = time.fromisoformat(a.strip()), time.fromisoformat(b.strip())
    if end <= start:
        raise ValueError("CALL_WINDOW must be like 08:00-20:00 (same day)")
    return start, end


def window(spec: str | None = None) -> tuple[time, time] | None:
    """The window in force, or None when calls may go out any time."""
    if settings.demo_mode and spec is None:
        return None
    return parse(settings.call_window if spec is None else spec)


def _local(dt: datetime) -> datetime:
    return dt.astimezone(IST)


def in_window(dt: datetime, w: tuple[time, time] | None) -> bool:
    if w is None:
        return True
    t = _local(dt).timetz().replace(tzinfo=None)
    return w[0] <= t < w[1]


def next_open(dt: datetime, w: tuple[time, time] | None) -> datetime:
    """`dt` itself if calls are allowed then, else the next moment the window opens."""
    if w is None or in_window(dt, w):
        return dt
    loc = _local(dt)
    opening = loc.replace(hour=w[0].hour, minute=w[0].minute, second=0, microsecond=0)
    if loc.timetz().replace(tzinfo=None) >= w[1]:
        opening += timedelta(days=1)
    return opening.astimezone(dt.tzinfo or timezone.utc)


def deadline(start: datetime, seconds: float, w: tuple[time, time] | None) -> datetime:
    """When `seconds` of calling time have passed since `start`: hours outside the window do not count."""
    if w is None:
        return start + timedelta(seconds=seconds)
    cur, left = next_open(start, w), timedelta(seconds=seconds)
    while True:
        loc = _local(cur)
        close = loc.replace(hour=w[1].hour, minute=w[1].minute, second=0, microsecond=0).astimezone(cur.tzinfo)
        room = close - cur
        if left <= room:
            return cur + left
        left -= room
        cur = next_open(close, w)
