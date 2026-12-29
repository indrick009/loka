"""Nobody is held waiting on someone who does not answer (decision of 26 Nov 2026).

A yes unanswered: after an hour the one who has not answered is shown that
person again, once; after ``WAIT_HOURS`` the one who waits gets the next
profile with the news. A message or a CONFIRMER left without a word back:
the one who waits is told, once. Only in the day
(Douala), and never while the member is in the middle of something else.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis

from loka.bounded_contexts.conversation.application.plugs.desk import ConversationDesk
from loka.bounded_contexts.conversation.infrastructure.composition import domain_turns
from loka.bounded_contexts.conversation.infrastructure.messaging_composition import (
    CONVERSATION_SESSION_REPOSITORY,
)
from loka.bounded_contexts.dating.application.matchmaking import ranked_for
from loka.bounded_contexts.dating.application.results import Proposed
from loka.bounded_contexts.dating.conversation.keys import PROPOSED_KEY
from loka.bounded_contexts.dating.conversation.ranking import proposing
from loka.bounded_contexts.dating.conversation.turns import DatingTurns
from loka.bounded_contexts.dating.domain.matching import suits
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

WAIT_HOURS = 3
# Older yeses are left alone: a nudge about a week-old yes reads as noise.
LOOK_BACK_DAYS = 3
FIRST_HOUR, LAST_HOUR = 8, 21
SWEEP_EVERY_SECONDS = 15 * 60
_YES_KEY = "dating:nudged:yes:{waiting}:{silent}"
_TALK_KEY = "dating:nudged:talk:{talk}:{side}:{at}"
_KEEP_SECONDS = 30 * 86400
_PUSH = "dating_nudge"
# The one who has not answered sees the person again after an hour, and gets
# at most one such reminder per ``ASK_SPACING_SECONDS``.
ASK_AFTER_MINUTES = 60
# A recent match: nobody pushes other profiles at its members.
MATCH_QUIET_DAYS = 7
ASK_SPACING_SECONDS = 3 * 3600
_ASK_KEY = "dating:ask:{silent}:{waiting}"
_ASKED_KEY = "dating:asked:{silent}"


@dataclass(frozen=True, slots=True)
class _Nudge:
    key: str
    member: Profile
    # Said by the model in the member's register.
    text: str
    # A person to show: the card follows the text, exactly, with the photo.
    card: Profile | None = None
    # Who the notice is about: the written message must name them.
    names: tuple[str, ...] = ()


async def _still_waiting(
    store: SqlAlchemyDatingStore, now: datetime, since: datetime
) -> list[tuple[Profile, Profile]]:
    """Yeses unanswered for an hour whose giver still waits: not one matched
    since, nor one talking with someone else. Eva, matched with Ismaël, would
    have been put before Dave as « quelqu'un qui t'attend » (26 Nov 2026)."""
    matched_after = now - timedelta(days=MATCH_QUIET_DAYS)
    pairs = []
    for waiting, silent in await store.unanswered_yeses(
        now - timedelta(minutes=ASK_AFTER_MINUTES), since
    ):
        if await store.matched_since(waiting.profile_id, matched_after):
            continue
        if await store.open_talk_of(waiting.profile_id) is not None:
            continue
        pairs.append((waiting, silent))
    return pairs


async def _silent_side(
    store: SqlAlchemyDatingStore, desk: ConversationDesk, redis: Redis, now: datetime
) -> list[_Nudge]:
    """A yes not answered after ``ASK_AFTER_MINUTES``: the one who has not
    answered sees that person again, once. Laure's yes to Morel never reached
    him, he was answering someone else (journal of 26 Nov 2026, 07:13)."""
    nudges: list[_Nudge] = []
    asked: set[str] = set()
    since = now - timedelta(days=LOOK_BACK_DAYS)
    for waiting, silent in await _still_waiting(store, now, since):
        sid = str(silent.profile_id)
        # One person at a time: a second proposal would take the first one's place.
        if sid in asked or await redis.exists(_ASKED_KEY.format(silent=sid)):
            continue
        if silent.paused or not suits(silent, waiting):
            continue
        if await store.open_talk_of(silent.profile_id) is not None:
            continue
        key = _ASK_KEY.format(silent=sid, waiting=waiting.profile_id)
        if await redis.exists(key):
            continue
        asked.add(sid)
        if await desk.shown(silent.user_id, PROPOSED_KEY) == str(waiting.profile_id):
            # Already in front of him, waiting for his yes or no: a reminder only.
            nudges.append(
                _Nudge(key, silent, notices.still_awaits(waiting), names=(waiting.first_name,))
            )
            continue
        text = f"{notices.someone_waits()} {notices.proposal(waiting, 'fr')}"
        nudges.append(_Nudge(key, silent, text, waiting))
    return nudges


async def _next_for(turns: DatingTurns, member: Profile, now: datetime) -> Profile | None:
    """The matchmaker's pick, as in the conversation; nobody when none."""
    result = await turns.matchmaking.next_for(member, now=now)
    return result.person if isinstance(result, Proposed) else None


async def _may_be_told(
    store: SqlAlchemyDatingStore,
    desk: ConversationDesk,
    redis: Redis,
    member: Profile,
    key: str,
    last_wrote: datetime | None,
    now: datetime,
) -> bool:
    """The rules a nudge meets before it goes, read before the matchmaker's
    model is asked: nine members it could not write to were compared again
    every 15 minutes, all day (audit of 29 Dec 2026)."""
    if member.paused or await redis.exists(key):
        return False
    if await store.matched_since(member.profile_id, now - timedelta(days=MATCH_QUIET_DAYS)):
        return False
    if await desk.busy(member.user_id, now=now):
        return False
    if not await desk.may_push(member.user_id, _PUSH, now=now):
        return False
    # Someone to show means a card: only within the unanswered-profiles limit.
    return await profile_pushes.may_send(redis, member.user_id, last_wrote) or not (
        await ranked_for(store, member, now=now)
    )


async def nudge_once(
    database: Database, redis: Redis, settings: Settings, *, now: datetime
) -> int:
    if not FIRST_HOUR <= now.astimezone(DOUALA).hour < LAST_HOUR:
        return 0
    if await under_maintenance(redis):
        return 0
    cutoff = now - timedelta(hours=WAIT_HOURS)
    sent = 0
    async with unit_of_work(database) as uow:
        store = SqlAlchemyDatingStore(uow.session)
        turns = domain_turns(uow, settings)["dating"]
        desk = ConversationDesk(uow, uow.repository(CONVERSATION_SESSION_REPOSITORY))
        nudges = await _silent_side(store, desk, redis, now)
        since = now - timedelta(days=LOOK_BACK_DAYS)
        wrote = await store.last_wrote()
        # One message per member, naming everyone he waits on.
        yeses: dict[str, tuple[Profile, list[Profile]]] = {}
        for waiting, silent in await store.unanswered_yeses(cutoff, since):
            if await store.open_talk_of(waiting.profile_id) is not None:
                continue
            yeses.setdefault(str(waiting.profile_id), (waiting, []))[1].append(silent)
        for waiting, silents in yeses.values():
            ids = ".".join(sorted(str(s.profile_id) for s in silents))
            key = _YES_KEY.format(waiting=waiting.profile_id, silent=ids)
            names = [s.first_name for s in silents]
            if not await _may_be_told(
                store, desk, redis, waiting, key, wrote.get(waiting.user_id), now
            ):
                continue
            # Three hours at most: the next profile comes with the news
            # (decision of 26 Nov 2026).
            other = await _next_for(turns, waiting, now)
            if other is None:
                nudges.append(
                    _Nudge(key, waiting, notices.still_waiting_yes(names), names=tuple(names))
                )
                continue
            text = f"{notices.still_waiting_next(names)} {notices.proposal(other, 'fr')}"
            nudges.append(_Nudge(key, waiting, text, other, names=tuple(names)))
        # Members someone said yes to, still unanswered: Morel, in a talk
        # Margaret left, is told someone else waits for him.
        wanted = {silent.profile_id for _, silent in await _still_waiting(store, now, since)}
        for talk in await store.open_talks():
            pair = talk.waiting()
            if pair is None or pair[0].last_at > int(cutoff.timestamp()):
                continue
            waiter, other_side = pair
            member = await store.profile(waiter.profile_id)
            them = await store.profile(other_side.profile_id)
            if member is None or them is None:
                continue
            key = _TALK_KEY.format(talk=talk.talk_id, side=waiter.profile_id, at=waiter.last_at)
            text = notices.still_waiting_talk(
                them,
                confirmed=waiter.confirmed,
                wanted=member.profile_id in wanted,
                more=not member.paused and bool(await ranked_for(store, member, now=now)),
            )
            nudges.append(_Nudge(key, member, text, names=(them.first_name,)))
        told: set[str] = set()
        matched_after = now - timedelta(days=MATCH_QUIET_DAYS)
        for nudge in nudges:
            uid = str(nudge.member.user_id)
            if uid in told or await redis.exists(nudge.key):
                continue
            if await store.matched_since(nudge.member.profile_id, matched_after):
                # Eva, matched with Ismaël, was told four minutes later to look
                # at other profiles (journal of 26 Nov 2026, 10:43).
                continue
            if await desk.busy(nudge.member.user_id, now=now):
                continue
            # A card, or a reminder of one: a profile, counted (owner, 29 Dec 2026).
            profile = nudge.card is not None or nudge.key.startswith("dating:ask:")
            if profile and not await profile_pushes.may_send(
                redis, nudge.member.user_id, wrote.get(nudge.member.user_id)
            ):
                continue
            # Written by the agent from the member's situation; the card after it.
            said = await turns.writer.tell(
                desk,
                nudge.member,
                nudge.text,
                now=now,
                card=nudge.card,
                steer=proposing(nudge.card) if nudge.card is not None else None,
                names=nudge.names,
                push=_PUSH,
            )
            if said:
                told.add(uid)
                if profile:
                    await profile_pushes.sent(redis, nudge.member.user_id, now)
                await redis.set(nudge.key, "1", ex=_KEEP_SECONDS)
                if nudge.key.startswith("dating:ask:"):
                    await redis.set(
                        _ASKED_KEY.format(silent=nudge.member.profile_id),
                        "1",
                        ex=ASK_SPACING_SECONDS,
                    )
                journal("dating_nudge", uid, text=nudge.text[:80])
                sent += 1
        await uow.commit()
    return sent


async def sweep_forever(database: Database, settings: Settings) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    while True:
        try:
            await nudge_once(database, redis, settings, now=datetime.now(UTC))
        except Exception as exc:  # the next sweep tries again
            _logger.warning("dating_nudges_failed", error=type(exc).__name__)
        await asyncio.sleep(SWEEP_EVERY_SECONDS)
