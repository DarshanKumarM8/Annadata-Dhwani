"""Buyer and admin login, buyer self-registration, token checks. Owner: Darshan. The agent login is in api/agent.py.

JWT HS256, 12 h, bcrypt. Five wrong passwords lock the account for 15 minutes (429 LOCKED). Admins are their own table
(`admins`), with their own login; a buyer account can never act as an admin.
"""
import asyncio
import re
import time

import asyncpg
import bcrypt
import jwt
from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from .. import cache, db
from ..config import settings
from ..services import limits
from ..services.phones import normalise_phone

router = APIRouter(prefix="/api/auth")
TTL_S = 12 * 3600
MAX_FAILS, LOCK_S = 5, 900


class ApiError(Exception):
    def __init__(self, status: int, code: str, **extra):
        self.status, self.body = status, {"error": code, **extra}


def make_token(sub: str, role: str) -> str:
    now = int(time.time())
    return jwt.encode({"sub": sub, "role": role, "iat": now, "exp": now + TTL_S}, settings.jwt_secret,
                      algorithm="HS256")


def decode(token: str | None) -> dict | None:
    if not token:
        return None
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def require(*roles: str):
    """FastAPI dependency: a valid token whose role is one of `roles` (admin also passes for 'buyer')."""
    async def dep(authorization: str | None = Header(default=None)) -> dict:
        claims = decode(authorization[7:] if authorization and authorization.startswith("Bearer ") else None)
        if not claims:
            raise ApiError(401, "UNAUTHENTICATED")
        if claims["role"] not in roles and not (claims["role"] == "admin" and "buyer" in roles):
            raise ApiError(403, "FORBIDDEN")
        return claims
    return dep


@router.post("/buyer/login")
async def buyer_login(body: dict, request: Request):
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    if not email or not password:
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    if await limits.ip_blocked(request):
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    key = f"rl:login:{email}"
    if int(await cache.redis.get(key) or 0) >= MAX_FAILS:
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    row = await db.pool.fetchrow("SELECT id, org_name, status, password_hash FROM buyers WHERE email = $1", email)
    ok = bool(row) and await asyncio.to_thread(bcrypt.checkpw, password.encode(), row["password_hash"].encode())
    if not ok:
        await limits.ip_failed(request)
        if await cache.redis.incr(key) == 1:
            await cache.redis.expire(key, LOCK_S)
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    if row["status"] != "APPROVED":
        # PENDING: registered, waiting for the platform to check the licence. SUSPENDED: see the admin.
        return JSONResponse({"error": "NOT_APPROVED", "status": row["status"],
                             "message": "Your registration is awaiting approval." if row["status"] == "PENDING"
                             else "Your account is suspended. Please contact the platform."}, status_code=403)
    await cache.redis.delete(key)
    return {"token": make_token(str(row["id"]), "buyer"),
            "buyer": {"id": str(row["id"]), "org_name": row["org_name"], "status": row["status"]}}


@router.post("/admin/login")
async def admin_login(body: dict, request: Request):
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    if not email or not password:
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    if await limits.ip_blocked(request):
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    key = f"rl:login:admin:{email}"
    if int(await cache.redis.get(key) or 0) >= MAX_FAILS:
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    row = await db.pool.fetchrow("SELECT id, name, password_hash FROM admins WHERE email = $1 AND active", email)
    ok = bool(row) and await asyncio.to_thread(bcrypt.checkpw, password.encode(), row["password_hash"].encode())
    if not ok:
        await limits.ip_failed(request)
        if await cache.redis.incr(key) == 1:
            await cache.redis.expire(key, LOCK_S)
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    await cache.redis.delete(key)
    return {"token": make_token(str(row["id"]), "admin"), "admin": {"id": str(row["id"]), "name": row["name"], "email": email}}


@router.post("/partner/login")
async def partner_login(body: dict, request: Request):
    """Warehouse operators and bank officers (D5.4). Their accounts are created in the admin console."""
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    role = body.get("role")
    if not email or not password or role not in ("warehouse", "lender"):
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    if await limits.ip_blocked(request):
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    key = f"rl:login:{role}:{email}"
    if int(await cache.redis.get(key) or 0) >= MAX_FAILS:
        return JSONResponse({"error": "LOCKED"}, status_code=429)
    table = "warehouses" if role == "warehouse" else "lenders"
    row = await db.pool.fetchrow(f"SELECT id, name, sample, password_hash FROM {table} WHERE email = $1 AND active", email)
    ok = bool(row) and await asyncio.to_thread(bcrypt.checkpw, password.encode(), row["password_hash"].encode())
    if not ok:
        await limits.ip_failed(request)
        if await cache.redis.incr(key) == 1:
            await cache.redis.expire(key, LOCK_S)
        return JSONResponse({"error": "BAD_CREDENTIALS"}, status_code=401)
    await cache.redis.delete(key)
    return {"token": make_token(str(row["id"]), role), "partner": {"id": str(row["id"]), "name": row["name"], "sample": row["sample"], "role": role}}


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 10


@router.post("/buyer/register")
async def buyer_register(body: dict, request: Request):
    """Self-registration. Creates a PENDING buyer; the admin approves after checking the licence. No emails are sent."""
    org = " ".join(str(body.get("org_name", "")).split())
    email = str(body.get("email", "")).strip().lower()
    password = str(body.get("password", ""))
    phone = str(body.get("phone", "")).strip()
    licence = " ".join(str(body.get("license_no", "")).split())
    problems = {}
    if len(org) < 2:
        problems["org_name"] = "Enter the organisation name."
    if not EMAIL_RE.match(email):
        problems["email"] = "Enter a valid email address."
    if len(password) < MIN_PASSWORD:
        problems["password"] = f"Use at least {MIN_PASSWORD} characters."
    norm = normalise_phone(phone)
    if not norm:
        problems["phone"] = "Enter a valid Indian mobile number."
    if len(licence) < 5:
        problems["license_no"] = "Enter your APMC licence or GST number."
    if problems:
        return JSONResponse({"error": "INVALID", "fields": problems}, status_code=422)
    ip = request.client.host if request.client else "?"
    key = f"rl:register:{ip}"
    if await cache.redis.incr(key) == 1:
        await cache.redis.expire(key, 3600)
    if int(await cache.redis.get(key) or 0) > 10:
        return JSONResponse({"error": "TOO_MANY"}, status_code=429)
    h = await asyncio.to_thread(lambda: bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode())
    try:
        await db.pool.execute("""INSERT INTO buyers (org_name, email, password_hash, phone, license_no, status)
                                 VALUES ($1, $2, $3, $4, $5, 'PENDING')""", org, email, h, norm, licence)
    except asyncpg.UniqueViolationError:
        return JSONResponse({"error": "EMAIL_TAKEN"}, status_code=409)
    return JSONResponse({"status": "PENDING", "message": "Registered. You can sign in once the platform approves your account."}, status_code=201)
