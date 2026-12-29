"""Every morning, a new profile for whoever has nothing under way.

Proposals only came when a member wrote « rencontre »: Aimée, quiet since the
24th, was never shown anyone again (decision of 26 Nov 2026). Once a day,
between ``HOUR`` and ``HOUR + 1`` (Douala), a member with no talk, no recent
match and nothing asked lately gets the best profile they have not answered.

One newcomer was the best pick of 18 members the same morning (28 Dec 2026):
a person is proposed to ``SHOWN_PER_MORNING`` members at most per round, the
others get their next best, or wait for the next morning.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.infrastructure.composition import domain_turns
from loka.bounded_contexts.conversation.infrastructure.messaging_composition import (
    CONVERSATION_SESSION_REPOSITORY,
)
from loka.bounded_contexts.dating.application.results import Proposed
from loka.bounded_contexts.dating.conversation.keys import PROPOSED_KEY
from loka.bounded_contexts.dating.conversation.ranking import proposing
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.infrastructure.store import SqlAlchemyDatingStore
from loka.bounded_contexts.dating.presentation import notices
from loka.bounded_contexts.food.domain.menu import DOUALA
from loka.interfaces.worker.maintenance_desk import under_maintenance
from loka.interfaces.workers import profile_pushes
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

HOUR = 9
SWEEP_EVERY_SECONDS = 10 * 60
# Someone who wrote this recently asks for profiles themselves.
QUIET_HOURS = 20
MATCH_QUIET_DAYS = 7
_KEY = "dating:morning:{day}:{profile}"
_KEEP_SECONDS = 2 * 86400
SHOWN_PER_MORNING = 3
_SHOWN = "dating:morning:{day}:shown"


async def _owes_a_yes(
    store: SqlAlchemyDatingStore, desk: ConversationDesk, member: Profile
) -> bool:
    """Someone who said yes is in front of the member, unanswered: the nudges
    remind him; a morning profile would take that person's place (Milly would
    have seen Donald a third time, 28 Dec 2026)."""
    shown = await desk.shown(member.user_id, PROPOSED_KEY)
    if not shown or str(shown) in await store.answered(member.profile_id):
        return False
    return bool(await store.likes(uuid.UUID(str(shown)), member.profile_id))


async def propose_once(
    database: Database, redis: Redis, settings: Settings, *, now: datetime
) -> int:
    local = now.astimezone(DOUALA)
    if local.hour != HOUR or await under_maintenance(redis):
        return 0
    sent = 0
    async with unit_of_work(database) as uow:
        turns = domain_turns(uow, settings)["dating"]
        store = SqlAlchemyDatingStore(uow.session)
        desk = ConversationDesk(uow, uow.repository(CONVERSATION_SESSION_REPOSITORY))
        wrote = await store.last_wrote()
        shown_key = _SHOWN.format(day=local.date().isoformat())
        shown = {str(k): int(v) for k, v in (await redis.hgetall(shown_key)).items()}
        for member in await store.members():
            key = _KEY.format(day=local.date().isoformat(), profile=member.profile_id)
            last = wrote.get(member.user_id)
            if member.paused or await redis.exists(key) or (
                last is not None and now - last < timedelta(hours=QUIET_HOURS)
            ):
                continue
            if await store.open_talk_of(member.profile_id) is not None or (
                await store.matched_since(member.profile_id, now - timedelta(days=MATCH_QUIET_DAYS))
            ):
                continue
            if await desk.busy(member.user_id, now=now):
                continue
            if await _owes_a_yes(store, desk, member):
                continue
            if not await profile_pushes.may_send(redis, member.user_id, last):
                continue  # two profiles unanswered: none more until he writes
            # The matchmaker chooses, as in the conversation (``Matchmaking``).
            spare = frozenset(
                uuid.UUID(k) for k, n in shown.items() if n >= SHOWN_PER_MORNING
            )
            result = await turns.matchmaking.next_for(member, now=now, spare=spare)
            if not isinstance(result, Proposed):
                # Not marked when only the spared were left: a sweep of the
                # same hour may find someone else, the next morning surely.
                if not spare:
                    await redis.set(key, "1", ex=_KEEP_SECONDS)
                continue
            await redis.set(key, "1", ex=_KEEP_SECONDS)
            other = result.person
            # Written by the agent from the member's situation, the card after it.
            what = f"{notices.morning_hello()} {notices.proposal(other, 'fr')}"
            if await turns.writer.tell(
                desk, member, what, now=now, card=other, steer=proposing(other),
                push="dating_morning",
            ):
                await profile_pushes.sent(redis, member.user_id, now)
                journal(
                    "dating_morning", str(member.user_id), other=other.first_name, why=result.why
                )
                shown[str(other.profile_id)] = shown.get(str(other.profile_id), 0) + 1
                await redis.hincrby(shown_key, str(other.profile_id), 1)
                await redis.expire(shown_key, _KEEP_SECONDS)
                sent += 1
        await uow.commit()
    return sent


async def propose_forever(database: Database, settings: Settings) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    while True:
        try:
            await propose_once(database, redis, settings, now=datetime.now(UTC))
        except Exception as exc:  # the next sweep tries again
            _logger.warning("dating_morning_failed", error=type(exc).__name__)
        await asyncio.sleep(SWEEP_EVERY_SECONDS)
