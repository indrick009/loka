"""What the dashboard reads: figures, held threads, payments, services.

Read-only, straight from the tables the domains already write. Times are
returned in UTC (ISO 8601); the page shows them in Douala time.
"""

from __future__ import annotations

import uuid
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.conversation.infrastructure.adapters.redis_holds import (
    RedisConversationHolds,
)
from loka.bounded_contexts.payment.infrastructure.operator_switch import DOWN_KEY, waiting_key
from loka.interfaces.worker.maintenance_desk import PENDING_KEY
from loka.shared.infrastructure import ai_health

_FIGURES = {
    "inscrits": "select count(*) from users",
    "nouveaux_24h": "select count(*) from users where created_at > now() - interval '24 hours'",
    "profils_rencontre_actifs": "select count(*) from dating_profiles where status = 'ACTIVE'",
    "ont_ecrit_aujourdhui": (
        "select count(distinct sender_phone) from inbound_messages "
        "where received_at >= date_trunc('day', now() at time zone 'Africa/Douala') "
        "at time zone 'Africa/Douala'"
    ),
    "recus_aujourdhui": (
        "select count(*) from inbound_messages "
        "where received_at >= date_trunc('day', now() at time zone 'Africa/Douala') "
        "at time zone 'Africa/Douala'"
    ),
    "envoyes_aujourdhui": (
        "select count(*) from outbound_messages where sent_at >= "
        "date_trunc('day', now() at time zone 'Africa/Douala') at time zone 'Africa/Douala'"
    ),
    "deblocages_payes": "select count(*) from contact_unlocks where status = 'PAID'",
}


async def overview(session: AsyncSession, redis: Redis) -> dict[str, Any]:
    figures = {name: int(await session.scalar(text(sql)) or 0) for name, sql in _FIGURES.items()}
    figures["en_attente"] = len(await RedisConversationHolds(redis).all())
    return figures


async def holds(redis: Redis) -> list[dict[str, Any]]:
    held = await RedisConversationHolds(redis).all()
    return [
        {
            "incident": h.incident,
            "phone": h.phone,
            "signal": h.signal,
            "since": h.since,
            "withheld": h.withheld,
            "note": h.note,
            "session_id": h.session_id,
        }
        for h in sorted(held, key=lambda h: h.since, reverse=True)
    ]


async def thread(session: AsyncSession, phone: str, limit: int = 40) -> dict[str, Any]:
    """The last lines with this number, both sides, oldest first."""
    rows = await session.execute(
        text(
            "select * from ("
            " select 'membre' as who, text, received_at as at from inbound_messages"
            "  where sender_phone = :p and text is not null"
            " union all"
            " select 'idia', text, coalesce(sent_at, queued_at) from outbound_messages"
            "  where recipient_phone = :p and text is not null"
            ") t order by at desc limit :n"
        ),
        {"p": phone, "n": limit},
    )
    lines = [{"who": r.who, "text": r.text, "at": r.at.isoformat()} for r in rows]
    name = await session.scalar(
        text("select display_name from users where phone_e164 = :p"), {"p": phone}
    )
    return {"phone": phone, "name": name, "lines": lines[::-1]}


async def payments(session: AsyncSession, redis: Redis) -> dict[str, Any]:
    rows = await session.execute(
        text(
            "select c.created_at, c.purpose, c.amount_xaf, c.payer_phone, c.status,"
            " c.payment_reference, u.display_name"
            " from contact_unlocks c left join users u on u.id = c.payer_user_id"
            " order by c.created_at desc limit 100"
        )
    )
    down = sorted(str(o) for o in await redis.smembers(DOWN_KEY))
    waiting: dict[str, list[dict[str, Any]]] = {}
    for operator in ("ORANGE", "MTN"):
        ids = [uuid.UUID(str(i)) for i in await redis.smembers(waiting_key(operator))]
        people = []
        if ids:
            found = await session.execute(
                text("select phone_e164, display_name from users where id = any(:ids)"),
                {"ids": ids},
            )
            people = [{"phone": p.phone_e164, "name": p.display_name} for p in found]
        waiting[operator] = people
    return {
        "unlocks": [
            {
                "at": r.created_at.isoformat(),
                "purpose": r.purpose,
                "amount": r.amount_xaf,
                "phone": r.payer_phone,
                "name": r.display_name,
                "status": r.status,
                "reference": r.payment_reference,
            }
            for r in rows
        ],
        "down": down,
        "waiting": waiting,
    }


async def blocked(session: AsyncSession) -> list[dict[str, Any]]:
    """Who the team keeps out of Rencontre, latest first."""
    rows = await session.execute(
        text(
            "select u.phone_e164, u.display_name, p.first_name,"
            " p.traits->>'_blocked_reason' as reason, p.traits->>'_blocked_at' as at"
            " from dating_profiles p join users u on u.id = p.user_id"
            " where p.status = 'BLOCKED' order by at desc nulls last"
        )
    )
    return [
        {
            "phone": r.phone_e164,
            "name": r.first_name or r.display_name,
            "reason": r.reason,
            "at": r.at,
        }
        for r in rows
    ]


async def ai_state(redis: Redis) -> dict[str, Any]:
    """« IA indisponible » since when, and what waits for it (``ai_health``)."""
    since = await redis.get(ai_health.DOWN_KEY)
    kept = [str(entry) for entry in await redis.lrange(PENDING_KEY, 0, -1)]
    return {
        "down_since": since or None,
        "waiting_messages": len(kept),
        "waiting_members": len({entry.partition(" ")[2] for entry in kept}),
    }
