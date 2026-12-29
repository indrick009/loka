"""Who may open the dashboard: an admin number, proven by a code sent on WhatsApp.

The dashboard shows members' threads and numbers (owner, 29 Dec 2026: « code
WhatsApp »). Only the numbers in ``WHATSAPP__ALERT_PHONES`` get a code; any
other number gets the same answer, so the page never tells who is an admin.
A code lives 10 minutes and allows 5 tries; one code a minute per number. The
session is a random token in an HttpOnly cookie, its hash kept in Redis for
12 hours.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime

from redis.asyncio import Redis

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.infrastructure.persistence.conversation_session_repository import (  # noqa: E501
    SqlAlchemyConversationSessionRepository,
)
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.db.engine import Database

COOKIE = "idia_admin"
SESSION_SECONDS = 12 * 3600
_CODE_SECONDS = 600
_MAX_TRIES = 5


def digits_of(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return f"237{digits}" if len(digits) == 9 else digits


def admins(settings: Settings) -> set[str]:
    return {digits_of(p) for p in settings.whatsapp.alert_phones.split(",") if p.strip()}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def send_code(redis: Redis, database: Database, settings: Settings, phone: str) -> None:
    """A code to this number on WhatsApp, if it is an admin's; silent otherwise."""
    number = digits_of(phone)
    if number not in admins(settings):
        return
    if not await redis.set(f"admin:sent:{number}", "1", ex=60, nx=True):
        return
    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis.set(f"admin:code:{number}", _hash(code), ex=_CODE_SECONDS)
    await redis.delete(f"admin:tries:{number}")
    async with unit_of_work(database) as uow:
        desk = ConversationDesk(uow, SqlAlchemyConversationSessionRepository(uow.session))
        await desk.notify_phone(
            f"+{number}",
            f"🔐 Ton code pour le tableau de bord idia : {code}\n"
            "Il expire dans 10 minutes. Ne le donne à personne.",
            now=datetime.now(UTC),
        )
        await uow.commit()


async def open_session(redis: Redis, settings: Settings, phone: str, code: str) -> str | None:
    """A session token when the code is right, ``None`` otherwise."""
    number = digits_of(phone)
    if number not in admins(settings):
        return None
    tries = await redis.incr(f"admin:tries:{number}")
    await redis.expire(f"admin:tries:{number}", _CODE_SECONDS)
    stored = await redis.get(f"admin:code:{number}")
    if tries > _MAX_TRIES or not stored:
        return None
    if not hmac.compare_digest(str(stored), _hash(code.strip())):
        return None
    await redis.delete(f"admin:code:{number}", f"admin:tries:{number}")
    token = secrets.token_urlsafe(32)
    await redis.set(f"admin:session:{_hash(token)}", number, ex=SESSION_SECONDS)
    return token


async def admin_of(redis: Redis, token: str | None) -> str | None:
    """The admin's number behind this cookie, or ``None``."""
    if not token:
        return None
    number = await redis.get(f"admin:session:{_hash(token)}")
    return str(number) if number else None


async def close_session(redis: Redis, token: str | None) -> None:
    if token:
        await redis.delete(f"admin:session:{_hash(token)}")
