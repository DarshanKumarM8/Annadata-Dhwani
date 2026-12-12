"""Rate limits that work across accounts (D6.2). Owner: Darshan. Per-account lockout lives with each login."""
from fastapi import Request

from .. import cache

IP_FAILS, IP_WINDOW_S = 30, 900
BIDS_PER_MIN = 60


def client_ip(request: Request) -> str:
    return request.client.host if request and request.client else "?"       # uvicorn --proxy-headers gives the real address


async def ip_blocked(request: Request) -> bool:
    """Too many wrong passwords from one address, whatever account they aimed at."""
    return int(await cache.redis.get(f"rl:loginip:{client_ip(request)}") or 0) >= IP_FAILS


async def ip_failed(request: Request) -> None:
    key = f"rl:loginip:{client_ip(request)}"
    if await cache.redis.incr(key) == 1:
        await cache.redis.expire(key, IP_WINDOW_S)


async def too_many(key: str, limit: int, window_s: int) -> bool:
    k = f"rl:{key}"
    n = await cache.redis.incr(k)
    if n == 1:
        await cache.redis.expire(k, window_s)
    return n > limit
