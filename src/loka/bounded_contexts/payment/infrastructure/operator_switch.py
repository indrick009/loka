"""Which Mobile Money operators the owner has marked unavailable.

Orange Money direct pay failed within seconds at Fapshi on 28 Dec 2026 while
MTN went through. The owner decides when an operator is down
(``python -m loka.interfaces.cli.payments down orange``); a member who wants to
pay on it is told so, offered the other operator, and remembered, so he can be
told when it works again (owner, 28 Dec 2026). If Redis cannot be read, every
operator counts as available: the switch never blocks a payment by accident.
"""

from __future__ import annotations

import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError

from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

DOWN_KEY = "payments:operators:down"
_clients: dict[str, Redis] = {}


def waiting_key(operator: str) -> str:
    return f"payments:operators:waiting:{operator}"


def payer_key(user_id: uuid.UUID) -> str:
    return f"payments:payer_number:{user_id}"


def _client(url: str) -> Redis:
    if url not in _clients:
        _clients[url] = Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=3, socket_timeout=3
        )
    return _clients[url]


class RedisOperatorSwitch:
    def __init__(self, redis_url: str) -> None:
        self._url = redis_url

    async def is_down(self, operator: str) -> bool:
        try:
            return bool(await _client(self._url).sismember(DOWN_KEY, operator))
        except RedisError as exc:
            _logger.warning("operator_switch_unreadable", error=str(exc))
            return False

    async def remember(self, operator: str, user_id: uuid.UUID) -> None:
        try:
            await _client(self._url).sadd(waiting_key(operator), str(user_id))
        except RedisError as exc:
            _logger.warning("operator_waiting_not_saved", error=str(exc))

    async def payer_number(self, user_id: uuid.UUID) -> str | None:
        """Unreadable, the member's WhatsApp number is used, as before."""
        try:
            kept = await _client(self._url).get(payer_key(user_id))
        except RedisError as exc:
            _logger.warning("payer_number_unreadable", error=str(exc))
            return None
        return str(kept) if kept else None

    async def keep_payer_number(self, user_id: uuid.UUID, phone: str) -> None:
        try:
            await _client(self._url).set(payer_key(user_id), phone)
        except RedisError as exc:
            _logger.warning("payer_number_not_saved", error=str(exc))
