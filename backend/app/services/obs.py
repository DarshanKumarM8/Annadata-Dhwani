"""Request ids, structured logs and security headers (D6.2, D6.4). Owner: Darshan."""
import json
import logging
import re
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

request_id: ContextVar[str] = ContextVar("request_id", default="-")
log = logging.getLogger("http")
SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SECURITY_HEADERS = [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin")]


class _AddRequestId(logging.Filter):
    def filter(self, record):
        record.request_id = request_id.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, r):
        out = {"at": datetime.fromtimestamp(r.created, timezone.utc).isoformat(timespec="milliseconds"), "level": r.levelname,
               "logger": r.name, "message": r.getMessage(), "request_id": getattr(r, "request_id", "-")}
        if r.exc_info:
            out["exception"] = self.formatException(r.exc_info)
        return json.dumps(out, ensure_ascii=False)


def setup_logging(as_json: bool) -> None:
    h = logging.StreamHandler()
    h.addFilter(_AddRequestId())
    h.setFormatter(JsonFormatter() if as_json else logging.Formatter("%(asctime)s %(name)s %(levelname)s [%(request_id)s] %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


def clean_path(path: str) -> str:
    """The Exotel webhook path carries a secret: never log it."""
    return re.sub(r"^(/tel/exotel/)[^/]+", r"\1***", path)


class Observe:
    """ASGI middleware: give every request an id (returned as X-Request-ID), add security headers, log failures and slow calls."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        rid = given if SAFE_ID.match(given) else uuid.uuid4().hex[:16]
        token = request_id.set(rid)
        t0, status = time.perf_counter(), 500

        async def wrapped(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
                extra = [(b"x-request-id", rid.encode())] + SECURITY_HEADERS
                if scope["path"].startswith("/api/"):
                    extra.append((b"cache-control", b"no-store"))          # answers carry account data
                msg["headers"] = list(msg.get("headers", [])) + extra
            await send(msg)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            ms = (time.perf_counter() - t0) * 1000
            if status >= 500 or ms > 2000:
                log.warning("%s %s -> %s in %.0f ms", scope["method"], clean_path(scope["path"]), status, ms)
            request_id.reset(token)
