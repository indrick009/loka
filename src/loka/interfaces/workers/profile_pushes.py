"""Profiles idia sends unasked stop when two in a row went unanswered.

Owner's rule (29 Dec 2026), like the menu reminder for restaurants: « si une
personne ne répond pas à 1 ou 2 profils on envoie plus ». A profile is a card,
or a reminder about one already shown. Other unprompted messages (news, a
relaunch) are not counted: new features must still reach everyone.

The count starts again as soon as the member writes. A member who asks for
someone (« une autre », « rencontre ») always gets an answer: only what idia
sends on its own is held back.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from redis.asyncio import Redis

LIMIT = 2
_KEY = "dating:profile-pushes:{user}"
_KEEP_SECONDS = 30 * 86400


async def may_send(redis: Redis, user_id: uuid.UUID, last_wrote: datetime | None) -> bool:
    """Fewer than ``LIMIT`` profiles sent since the member last wrote."""
    key = _KEY.format(user=user_id)
    state = await redis.hgetall(key)
    count, first = int(state.get("count") or 0), state.get("first")
    if count and first and last_wrote is not None and last_wrote > datetime.fromisoformat(
        str(first)
    ):
        await redis.delete(key)
        return True
    return count < LIMIT


async def sent(redis: Redis, user_id: uuid.UUID, now: datetime) -> None:
    key = _KEY.format(user=user_id)
    await redis.hsetnx(key, "first", now.isoformat())
    await redis.hincrby(key, "count", 1)
    await redis.expire(key, _KEEP_SECONDS)
