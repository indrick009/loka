"""What the dashboard changes, through the same paths as the WhatsApp commands.

Taking a thread, writing to a member and handing back to idia go through the
team desk, exactly as « prends 6XX », « I-XXXX message » and « I-XXXX fin »;
the operator switch is the one ``cli/payments`` drives; services are switched
like ``cli/services on|off``. Nothing here writes to a member on its own.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

import httpx
from redis.asyncio import Redis

from loka.bounded_contexts.payment.infrastructure.operator_switch import DOWN_KEY, waiting_key
from loka.bounded_contexts.services.infrastructure.store import SqlAlchemyServicesStore
from loka.interfaces.worker.team_desk import TeamDesk
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.db.engine import Database

OPERATORS = ("ORANGE", "MTN")
_TEST_SECONDS = 30.0


async def take(database: Database, redis: Redis, settings: Settings, phone: str) -> str:
    async with unit_of_work(database) as uow:
        answer = await TeamDesk(database, redis, settings).take(uow, phone, datetime.now(UTC))
        await uow.commit()
    return answer


async def command(
    database: Database, redis: Redis, settings: Settings, incident: str, words: str
) -> str:
    """Words for the member, « fin » to hand back, « note … » for a note."""
    async with unit_of_work(database) as uow:
        answer = await TeamDesk(database, redis, settings).command(
            uow, incident.upper(), words.strip(), datetime.now(UTC)
        )
        await uow.commit()
    return answer or "Message envoyé."


async def switch_operator(redis: Redis, operator: str, *, down: bool) -> None:
    if operator not in OPERATORS:
        raise ValueError(operator)
    if down:
        await redis.sadd(DOWN_KEY, operator)
    else:
        await redis.srem(DOWN_KEY, operator)


async def forget_waiting(redis: Redis, operator: str) -> None:
    if operator not in OPERATORS:
        raise ValueError(operator)
    await redis.delete(waiting_key(operator))


async def services(database: Database) -> list[dict[str, object]]:
    async with unit_of_work(database) as uow:
        found = await SqlAlchemyServicesStore(uow.session).services(active_only=False)
    return [{"key": s.key, "name": s.name_fr, "kind": s.kind, "active": s.active} for s in found]


async def switch_service(database: Database, key: str, *, active: bool) -> bool:
    async with unit_of_work(database) as uow:
        store = SqlAlchemyServicesStore(uow.session)
        found = await store.service(key)
        if found is None:
            return False
        await store.save_service(found.activated() if active else found.deactivated())
        await uow.commit()
    return True


async def restore_ai(redis: Redis, settings: Settings) -> str:
    """« IA rétablie »: one test call; only if it answers does idia leave
    « IA indisponible », and the worker replays the kept messages by itself."""
    ai = settings.ai
    try:
        async with httpx.AsyncClient(base_url=ai.base_url, timeout=_TEST_SECONDS) as client:
            response = await client.post(
                "/chat/completions",
                json={
                    "model": ai.default_model,
                    "messages": [{"role": "user", "content": "Réponds juste : ok"}],
                    "max_tokens": 20,
                },
                headers={"Authorization": f"Bearer {ai.api_key.get_secret_value()}"},
            )
        works = response.status_code == 200 and bool(response.json().get("choices"))
        why = f"code {response.status_code}"
    except (httpx.HTTPError, ValueError) as exc:
        works, why = False, type(exc).__name__
    if not works:
        return f"L'IA ne répond toujours pas ({why}). Réessaie dans quelques minutes."
    await redis.set(ai_health.RESTORED_KEY, str(time.time()))
    await redis.delete(ai_health.DOWN_KEY)
    return "IA rétablie : idia répond maintenant aux messages en attente."
