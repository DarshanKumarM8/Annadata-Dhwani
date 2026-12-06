"""Keeps the last few server errors in memory for the admin System page. Owner: Darshan."""
import logging
from collections import deque
from datetime import datetime, timezone

_recent: deque = deque(maxlen=50)


class _Handler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= logging.ERROR:
            _recent.appendleft({"at": datetime.now(timezone.utc).isoformat(), "logger": record.name, "message": record.getMessage()[:300]})


def install() -> None:
    root = logging.getLogger()
    if not any(isinstance(h, _Handler) for h in root.handlers):
        root.addHandler(_Handler(level=logging.ERROR))


def recent(n: int = 20) -> list[dict]:
    return list(_recent)[:n]
