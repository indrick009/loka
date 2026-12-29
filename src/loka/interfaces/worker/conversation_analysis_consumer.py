"""Conversation analysis handler.

Drains ``ai.requests``, whose messages are the ``ConversationAnalysisRequested``
events staged by the ingestion use case. It re-reads the message through the
messaging repository instead of trusting the event: the event carries ids only,
so the text stays in exactly one place.

What it refuses to do is invent. A payload without the ids of an existing
message and session is a permanent failure and goes to the DLQ, because retrying
it would fail identically for ever. A model outage, on the other hand, is
transient and must be retried.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from redis.asyncio import Redis

from loka.bounded_contexts.conversation.application.services.closing import is_closing
from loka.bounded_contexts.conversation.application.services.unsupported import (
    unsupported_topic,
)
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message import (
    AnalysisCommand,
    AnalysisReport,
)
from loka.bounded_contexts.conversation.infrastructure.adapters.redis_holds import (
    RedisConversationHolds,
)
from loka.bounded_contexts.conversation.infrastructure.composition import (
    analyse_conversation_message_use_case,
)
from loka.bounded_contexts.conversation.infrastructure.persistence.inbound_message_repository import (  # noqa: E501
    SqlAlchemyInboundMessageRepository,
)
from loka.interfaces.worker.burst_desk import BurstDesk
from loka.interfaces.worker.closing_desk import ClosingDesk
from loka.interfaces.worker.complaint_desk import ComplaintDesk
from loka.interfaces.worker.maintenance_desk import MaintenanceDesk
from loka.interfaces.worker.privacy_desk import PrivacyDesk
from loka.interfaces.worker.referral_desk import ReferralDesk
from loka.interfaces.worker.stuck_guard import UNSUPPORTED
from loka.interfaces.worker.team_desk import TeamDesk
from loka.interfaces.worker.voice_desk import VoiceDesk
from loka.shared.domain.errors import RateLimited
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.broker.consumer import (
    ConsumerBase,
    DeferredHandlerError,
    PermanentHandlerError,
    RetryableHandlerError,
)
from loka.shared.infrastructure.broker.topology import Broker, QueueSpec
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger
from loka.shared.infrastructure.redis_client import (
    LockBackendUnavailable,
    NotAcquired,
    RedisLock,
)

AI_REQUEST_QUEUE = "ai.requests"

# Long enough to cover a whole turn: an intent call, a fallback model and a
# reply call all sit inside it. A lock that expires mid-analysis puts the race
# straight back, so the ceiling is generous rather than tight — a stale lock
# costs one delayed turn, a short one costs a lost reply.
LOCK_TTL_MS = 60_000

# Wait for the lock rather than bounce off it. The broker retries with 1s, 2s,
# 4s and 8s of backoff and parks the message after five attempts, so its whole
# budget is roughly fifteen seconds — shorter than one turn carrying an intent
# call, a fallback model and a reply. Bouncing immediately would dead-letter the
# second message of a conversation while the first was still being analysed,
# which is precisely the "no reply at all" symptom this lock exists to remove.
LOCK_WAIT_MS = 15_000

_logger = get_logger(__name__)


class ConversationLock(Protocol):
    """Mutual exclusion over one conversation, for the span of one turn."""

    async def __aenter__(self) -> object: ...

    async def __aexit__(self, *exc_info: object) -> None: ...


# Declared here, by the consumer that needs it, and implemented by Redis in
# infrastructure: the dependency points inward, and a test can serialise turns
# without a Redis to talk to.
ConversationLockFactory = Callable[[str], ConversationLock]


def redis_lock_factory(settings: Settings) -> ConversationLockFactory:
    """The production lock.

    ``redis-py`` connects lazily, so building the client here costs nothing
    until the first turn arrives, and a Redis that is down surfaces as a
    retryable failure on that turn rather than as a worker that will not boot.

    The socket timeouts are not decoration. Without them a half-open connection
    makes ``SET`` wait for ever: ``handle`` never returns, its worker slot is
    never released, and the message is neither retried nor parked nor logged.
    Eight of those stall the consumer in silence.
    """
    redis = Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=3,
        health_check_interval=30,
    )
    return lambda name: RedisLock(
        redis, name=name, ttl_ms=LOCK_TTL_MS, wait_ms=LOCK_WAIT_MS
    )


# How long a held thread waits for a person before idia answers again.
HOLD_EXPIRY = timedelta(hours=6)


# A turn the AI could not lead comes back after this long, this many times. By
# then idia is « IA indisponible » and keeps the message, or this message alone
# is refused and the rules answer it.
AI_RETRY_DELAY_MS = 20_000
AI_RETRIES = 3
_AI_RETRY_KEY = "kora:ai_retry:{message}"


class _TurnLost(Exception):
    """The AI did not answer the call this turn rests on: nothing is saved."""


def _expired(hold: Any, now: datetime) -> bool:
    try:
        since = datetime.fromisoformat(hold.since)
    except (TypeError, ValueError):
        return False
    if since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    return now - since >= HOLD_EXPIRY


class ConversationAnalysisConsumer(ConsumerBase):
    def __init__(
        self,
        spec: QueueSpec,
        broker: Broker,
        database: Database,
        settings: Settings,
        *,
        lock_factory: ConversationLockFactory | None = None,
    ) -> None:
        super().__init__(broker)
        self.queue_spec = spec
        self._database = database
        self._settings = settings
        self._lock_factory = lock_factory or redis_lock_factory(settings)
        redis = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        self._redis = redis
        self._holds = RedisConversationHolds(redis)
        self._privacy = PrivacyDesk(database, redis, settings)
        self._complaints = ComplaintDesk(database, redis, settings)
        self._team = TeamDesk(database, redis, settings)
        self._referral = ReferralDesk(database, settings)
        self._closing = ClosingDesk(database)
        self._maintenance = MaintenanceDesk(database, redis, settings)
        self._voice = VoiceDesk(database, settings)
        self._burst = BurstDesk(database)

    async def _moves_on(self, hold: Any, message_id: uuid.UUID) -> bool:
        """Whether a thread held for an unoffered request now asks for something else."""
        if hold.signal != UNSUPPORTED:
            return False
        try:
            async with unit_of_work(self._database) as uow:
                message = await SqlAlchemyInboundMessageRepository(uow.session).get_by_id(
                    message_id
                )
        except Exception as exc:  # a desk that fails keeps the hold
            _logger.warning("hold_move_on_unreadable", error=type(exc).__name__)
            return False
        text = (message.text if message else None) or ""
        return bool(text.strip()) and not is_closing(text) and unsupported_topic(text) is None

    async def handle(self, payload: dict[str, Any]) -> None:
        message_id, session_id = parse_analysis_payload(payload)
        # A voice note is read as the words it says, by every desk below.
        await self._voice.transcribe(message_id)
        # « I-7F3A2C … » from the admin, even while the admin's own thread is held.
        if await self._team.note(message_id, session_id):
            return
        # Maintenance switched on by hand: nobody is answered (see the desk).
        if await self._maintenance.handle(message_id, session_id):
            return
        hold = await self._holds.get(session_id)
        if hold is not None and not hold.manual and _expired(hold, datetime.now(UTC)):
            # Nobody released it in time: the member is answered again rather
            # than left days without a reply (••0472 waited from 5 to 15 Dec
            # 2026). The team was alerted when it was held.
            await self._holds.release(session_id)
            journal("released", hold.phone, signal=hold.signal, said="expired")
            hold = None
        if hold is not None and not hold.manual and await self._moves_on(hold, message_id):
            # Held for something idia does not offer (homework help), then
            # asked for something it does (« je cherche l'amour »): that is
            # answered now, the team still has the first request (journal of
            # 24 Nov 2026, 18:59 to 19:03, three messages unanswered).
            await self._holds.release(session_id)
            journal("released", hold.phone, signal=hold.signal, said="moved on")
            hold = None
        if hold is not None:
            # Stored already; answered when a person releases the thread (see
            # ``interfaces/worker/stuck_guard``).
            await self._holds.note_pending(hold, message_id)
            journal("held", hold.phone, message_id=str(message_id), signal=hold.signal)
            # The team reads what the member says while a person has the thread.
            await self._team.forward(hold, message_id)
            _logger.info("message_held", session_id=str(session_id))
            return
        # One turn at a time per conversation. Two messages sent seconds apart
        # otherwise race on the session's optimistic lock, and the loser rolls
        # back a transaction that had already staged the user's reply — which is
        # how a message ends up with no answer while the next one gets two.
        async with AsyncExitStack() as stack:
            try:
                # Only the acquisition is guarded. Wrapping the whole turn would
                # relabel any future lock taken inside the use case as
                # contention on this conversation, and retry it on that basis.
                await stack.enter_async_context(
                    self._lock_factory(f"conversation:{session_id}")
                )
            except LockBackendUnavailable as exc:
                # Distinct from contention on purpose: an outage hits every
                # conversation at once, and ``_handle_failure`` records only
                # ``str(exc)`` — so the cause has to be in this message or the
                # DLQ header explains nothing.
                _logger.warning(
                    "lock_backend_unavailable",
                    session_id=str(session_id),
                    error=str(exc),
                )
                raise RetryableHandlerError(
                    f"the conversation lock backend is unavailable: {exc}"
                ) from exc
            except NotAcquired as exc:
                # Retryable, never permanent: this turn still owes the user an
                # answer, and the worker holding the conversation is about to
                # finish.
                _logger.info("lock_contended", session_id=str(session_id))
                raise RetryableHandlerError(
                    f"conversation {session_id} is still being analysed"
                ) from exc
            # « Non » then « montre-moi celle de 18 ans » 2 s later: one turn.
            if await self._burst.handed_over(message_id):
                return
            # The welcome, the privacy summary and the erasure come before any model.
            if await self._privacy.handle(message_id, session_id):
                return
            # « ok », « bien compris » closing an exchange: nothing to answer.
            if await self._closing.handle(message_id, session_id):
                return
            # A complaint, from anyone, goes to a person before any model.
            if await self._complaints.handle(message_id, session_id):
                return
            # « mon lien de parrainage », before it reads as something idia
            # does not offer.
            if await self._referral.handle(message_id, session_id):
                return
            # The admin's instructions, and what idia does not offer yet.
            if await self._team.escalate(message_id, session_id):
                return
            report = await self._analyse(message_id, session_id)
        _logger.info(
            "conversation_message_analysed",
            message_id=str(report.message_id),
            session_id=str(report.session_id),
            intent=report.intent,
            confidence=report.confidence,
            used_llm=report.used_llm,
            accepted=report.accepted,
            reason=report.reason,
            next_step=report.next_step,
            question_key=report.question_key,
            rejected_facts=sorted(report.rejected_facts),
            cost_usd=str(report.cost_usd),
        )

    async def _analyse(
        self, message_id: uuid.UUID, session_id: uuid.UUID
    ) -> AnalysisReport:
        """The turn itself, inside its own transaction.

        Split out so ``handle`` reads as what it is — serialise, analyse, log —
        and so the transaction's lifetime is visibly nested inside the lock's.
        """
        turn = ai_health.watch_turn()
        last_try = await self._ai_tries(message_id) >= AI_RETRIES

        def answered_by_ai() -> None:
            if turn.lost and not last_try:
                raise _TurnLost

        try:
            async with unit_of_work(self._database) as uow:
                uow.before_commit(answered_by_ai)
                return await analyse_conversation_message_use_case(
                    uow, settings=self._settings
                ).execute(
                    AnalysisCommand(message_id=message_id, session_id=session_id),
                    now=datetime.now(UTC),
                )
        except (_TurnLost, RateLimited) as exc:
            if last_try:
                raise
            key = _AI_RETRY_KEY.format(message=message_id)
            await self._redis.incr(key)
            await self._redis.expire(key, 3600)
            journal("ai_retry", str(session_id), message_id=str(message_id))
            raise DeferredHandlerError(AI_RETRY_DELAY_MS) from exc

    async def _ai_tries(self, message_id: uuid.UUID) -> int:
        try:
            return int(await self._redis.get(_AI_RETRY_KEY.format(message=message_id)) or 0)
        except Exception as exc:  # unreadable: answered as before, never lost
            _logger.warning("ai_retry_unreadable", error=type(exc).__name__)
            return AI_RETRIES


def parse_analysis_payload(payload: dict[str, Any]) -> tuple[uuid.UUID, uuid.UUID]:
    """Extract the ids, or refuse the message permanently."""
    body = payload.get("payload")
    if not isinstance(body, dict):
        raise PermanentHandlerError("analysis payload is missing or not an object")
    metadata = body.get("metadata")
    if not isinstance(metadata, dict):
        raise PermanentHandlerError("analysis payload has no metadata")

    def require(name: str) -> uuid.UUID:
        value = metadata.get(name)
        if not isinstance(value, str) or not value.strip():
            raise PermanentHandlerError(f"analysis field '{name}' is missing")
        try:
            return uuid.UUID(value)
        except ValueError as exc:
            raise PermanentHandlerError(
                f"analysis field '{name}' is not a uuid: {value}"
            ) from exc

    return require("message_id"), require("session_id")
