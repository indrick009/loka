"""Each morning, a restaurant whose menu of the day is not out is reminded.

« Même chose » brings yesterday's menu back (``same_menu``). Once a day per
restaurant, between 07:00 and 11:00 in Douala, and never into a conversation
under way: a busy owner is tried again at the next beat, until 11:00.

An owner who answered none of the last ``UNANSWERED_LIMIT`` reminders is no
longer reminded (decision of 27 Dec 2026): a message from him, whatever it
says, starts them again.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.application.plugs.turn import Steer
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.conversation.infrastructure.messaging_composition import (
    CONVERSATION_SESSION_REPOSITORY,
)
from loka.bounded_contexts.food.conversation import texts
from loka.bounded_contexts.food.conversation.spec import FOOD
from loka.bounded_contexts.food.domain.menu import DOUALA, menu_day
from loka.bounded_contexts.food.infrastructure.store import SqlAlchemyFoodStore
from loka.interfaces.worker.maintenance_desk import under_maintenance
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

SWEEP_INTERVAL_SECONDS = 900.0
FIRST_HOUR, LAST_HOUR = 7, 11
_KEY = "food:menu-reminder:{restaurant}:{day}"
UNANSWERED_LIMIT = 3
# Reminders sent since the owner last wrote, and when the last one went.
_UNANSWERED = "food:menu-reminder:unanswered:{restaurant}"


async def _owner_wrote_since(session: AsyncSession, owner: object, since: datetime) -> bool:
    """Whether the owner sent idia anything after ``since``."""
    wrote = await session.scalar(
        text(
            "select exists(select 1 from inbound_messages i "
            "where i.sender_user_id = :u and i.received_at > :t "
            # An answering machine says the same long thing every time: not
            # the owner showing interest (see ``closing_desk``).
            "and not exists(select 1 from inbound_messages j "
            "where j.sender_user_id = :u and j.id <> i.id and j.text = i.text "
            "and length(i.text) >= 30))"
        ),
        {"u": owner, "t": since},
    )
    return bool(wrote)


async def _interested(
    redis: Redis, session: AsyncSession, restaurant: object, owner: object
) -> bool:
    """Not once ``UNANSWERED_LIMIT`` reminders in a row went unanswered."""
    key = _UNANSWERED.format(restaurant=restaurant)
    state = await redis.hgetall(key)
    count, last = int(state.get("count") or 0), state.get("last")
    since = datetime.fromisoformat(str(last)) if last else None
    if count and since and await _owner_wrote_since(session, owner, since):
        await redis.delete(key)
        return True
    return count < UNANSWERED_LIMIT


async def remind_once(database: Database, redis: Redis, *, now: datetime) -> int:
    local = now.astimezone(DOUALA)
    if not FIRST_HOUR <= local.hour < LAST_HOUR:
        return 0
    if await under_maintenance(redis):
        return 0
    day = menu_day(now)
    sent = 0
    async with unit_of_work(database) as uow:
        store = SqlAlchemyFoodStore(uow.session)
        desk = ConversationDesk(uow, uow.repository(CONVERSATION_SESSION_REPOSITORY))
        for restaurant in await store.restaurants():
            key = _KEY.format(restaurant=restaurant.restaurant_id, day=day.isoformat())
            if await redis.exists(key):
                continue
            if await store.menu_of(restaurant.restaurant_id, day) is not None:
                continue
            if await desk.busy(restaurant.owner_user_id, now=now):
                continue
            if not await _interested(
                redis, uow.session, restaurant.restaurant_id, restaurant.owner_user_id
            ):
                continue
            last = await store.last_menu(restaurant.restaurant_id)
            told = await desk.notify(
                restaurant.owner_user_id,
                texts.morning_reminder(restaurant.name, last.dishes if last else []),
                now=now, voiced=False, push="menu_reminder",
                steer=Steer(
                    flow=FlowName.FOOD_RESTAURANT,
                    step=FlowStep.COLLECT_FIELD,
                    question_key=FOOD.question_key("dishes"),
                ),
            )
            await redis.set(key, "1", ex=2 * 86400)
            if told:
                tally = _UNANSWERED.format(restaurant=restaurant.restaurant_id)
                await redis.hincrby(tally, "count", 1)
                await redis.hset(tally, "last", now.isoformat())
                await redis.expire(tally, 60 * 86400)
            sent += int(told)
        await uow.commit()
    if sent:
        _logger.info("menu_reminders_sent", count=sent)
    return sent


async def sweep_forever(
    database: Database, settings: Settings, *, interval: float = SWEEP_INTERVAL_SECONDS
) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    while True:
        try:
            await remind_once(database, redis, now=datetime.now(UTC))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - resilience path
            _logger.exception("menu_reminders_failed", error=str(exc))
        await asyncio.sleep(interval)
