"""Switch idia to « IA indisponible » when the model calls keep failing.

See ``shared/infrastructure/ai_health``. Checked every ``CHECK_EVERY_SECONDS``:
once tripped, ``DOWN_KEY`` holds the time it started, the maintenance desk keeps
every message, and the owner is told once on WhatsApp. Switched off only from
the dashboard (« IA rétablie »), after a test call.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from redis.asyncio import Redis

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.infrastructure.messaging_composition import (
    CONVERSATION_SESSION_REPOSITORY,
)
from loka.interfaces.workers.openrouter_watch import ALERT_PHONE
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

CHECK_EVERY_SECONDS = 10
_DOUALA = ZoneInfo("Africa/Douala")


async def check_once(database: Database, redis: Redis) -> bool:
    """Whether idia was switched to « IA indisponible » just now."""
    if await redis.exists(ai_health.DOWN_KEY):
        return False
    restored = float(await redis.get(ai_health.RESTORED_KEY) or 0)
    if not ai_health.tripped(restored_at=restored):
        return False
    now = datetime.now(UTC)
    if not await redis.set(ai_health.DOWN_KEY, now.isoformat(), nx=True):
        return False
    journal("ai_down", ALERT_PHONE)
    text = (
        f"⚠️ idia : l'IA ne répond plus depuis {now.astimezone(_DOUALA):%H:%M}. "
        "Les messages des membres sont gardés en attente, sans réponse. Quand l'IA "
        "remarche, appuie sur « IA rétablie » dans le tableau de bord : idia répondra "
        "alors à tout le monde."
    )
    async with unit_of_work(database) as uow:
        desk = ConversationDesk(uow, uow.repository(CONVERSATION_SESSION_REPOSITORY))
        await desk.notify_phone(ALERT_PHONE, text, now=now)
        await uow.commit()
    return True


async def watch_forever(database: Database, settings: Settings) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    while True:
        try:
            await check_once(database, redis)
        except Exception as exc:  # tried again at the next pass
            _logger.warning("ai_watch_failed", error=type(exc).__name__)
        await asyncio.sleep(CHECK_EVERY_SECONDS)
