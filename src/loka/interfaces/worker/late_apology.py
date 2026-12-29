"""A reply that goes out long after the message it answers opens with an apology.

After the maintenance of 27 Nov to 1 Dec 2026, fifteen members had waited up to
four days; the product owner wanted each one greeted in their own tone
(« Waaah mama, pardon pour l'attente… »), not with a stock sentence. One short
sentence written by the model, once per conversation in a while, before the
reply the turn decided. Any failure falls back to a plain apology: the reply
itself is never held back by it.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import httpx
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select

from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    InboundMessageRow,
)
from loka.shared.domain.knowledge.voice import LANGUE, REGISTRE
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import AISettings
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

# Later than this, the member has waited: an hour is already long on WhatsApp.
LATE = timedelta(hours=1)
# Said once for a wait, not on every reply that follows it.
_ONCE = "late_apology:{}"
_ONCE_SECONDS = 6 * 3600

_FALLBACK = {
    "fr": "Pardon pour l'attente 🙏 On avait un petit souci, c'est réglé.",
    "en": "Sorry for the wait 🙏 We had a small issue, it is fixed now.",
}
_PROMPT = (
    "Tu es idia, une assistante WhatsApp au Cameroun, chaleureuse. Un membre t'a écrit "
    "il y a {waited} et n'a pas eu de réponse à cause d'un petit souci technique, "
    "maintenant réglé. Écris UNE courte phrase d'excuse pour l'attente, à mettre avant "
    "ta réponse. "
    + REGISTRE
    + " "
    + LANGUE
    + " Le parler d'ici (« waaah mama », « mon gars », « pardon ») seulement s'il est "
    "familier ou l'emploie. Ne dis rien de ce que contient la réponse, ne promets "
    "rien. Réponds avec la phrase seule."
)


async def last_written(database: Database, session_id: uuid.UUID) -> datetime | None:
    """When the member wrote the message being answered, as WhatsApp dated it —
    not when the worker took it: after a maintenance that is minutes ago."""
    try:
        async with unit_of_work(database) as uow:
            found: datetime | None = (
                await uow.session.execute(
                    select(func.max(InboundMessageRow.provider_timestamp)).where(
                        InboundMessageRow.session_id == session_id
                    )
                )
            ).scalar_one_or_none()
            return found
    except Exception as exc:  # no apology rather than no reply
        _logger.warning("late_apology_unreadable", error=type(exc).__name__)
        return None


def waited(occurred_at: datetime | None, now: datetime) -> timedelta | None:
    """How long the member waited, when long enough to apologise for."""
    if occurred_at is None:
        return None
    delay = now - occurred_at
    return delay if delay >= LATE else None


def _said(delay: timedelta) -> str:
    hours = int(delay.total_seconds() // 3600)
    if hours >= 48:
        return f"{hours // 24} jours"
    if hours >= 24:
        return "plus d'un jour"
    return f"{hours} heure{'s' if hours > 1 else ''}"


async def apology(
    settings: AISettings,
    redis: Redis,
    *,
    session_id: uuid.UUID,
    member_said: str | None,
    reply: str,
    language: str,
    delay: timedelta,
) -> str | None:
    """The sentence to put first, or ``None`` when it was already said lately."""
    try:
        if not await redis.set(_ONCE.format(session_id), "1", nx=True, ex=_ONCE_SECONDS):
            return None
    except RedisError:
        return None
    fallback = _FALLBACK["en" if language.startswith("en") else "fr"]
    if not settings.api_key.get_secret_value():
        return fallback
    body = {
        "model": settings.default_model,
        "temperature": 0.7,
        "max_tokens": 80,
        "messages": [
            {"role": "system", "content": _PROMPT.format(waited=_said(delay))},
            {
                "role": "user",
                "content": f"Son message : {member_said or '(inconnu)'}\n"
                f"Ta réponse qui suivra : {reply[:400]}",
            },
        ],
    }
    headers = {"Authorization": f"Bearer {settings.api_key.get_secret_value()}"}
    try:
        async with httpx.AsyncClient(base_url=settings.base_url, timeout=20) as client:
            response = await client.post("/chat/completions", json=body, headers=headers)
        response.raise_for_status()
        ai_health.answered()
        sentence = str(response.json()["choices"][0]["message"]["content"]).strip().strip('"')
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        ai_health.failed(exc)
        _logger.warning("late_apology_failed", error=type(exc).__name__)
        return fallback
    return " ".join(sentence.split())[:300] or fallback
