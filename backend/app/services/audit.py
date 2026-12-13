"""Audit trail for admin actions. Owner: Darshan.

Every admin change writes one row in the same transaction as the change: who, what, when, and the record before and after.
No personal data is stored in `before`/`after` beyond what the admin screens already show; farmer deletion stores no name or phone.
"""
import json


def _plain(v):
    """JSON-safe copy (dates, decimals, uuids become text); the pool's jsonb codec encodes it."""
    return None if v is None else json.loads(json.dumps(v, default=str))


async def log(conn, who: dict, action: str, target_type: str, target_id=None, before=None, after=None) -> None:
    label = await conn.fetchval("""SELECT email FROM admins WHERE id = $1::uuid
                                   UNION ALL SELECT email FROM fpo_managers WHERE id = $1::uuid""", who["sub"]) if who.get("sub") else None
    await conn.execute("""INSERT INTO audit_log (actor_id, actor_label, action, target_type, target_id, before, after)
                          VALUES ($1, $2, $3, $4, $5, $6, $7)""",
                       who.get("sub", "system"), label or who.get("sub", "system"), action, target_type,
                       str(target_id) if target_id is not None else None,
                       _plain(before), _plain(after))
