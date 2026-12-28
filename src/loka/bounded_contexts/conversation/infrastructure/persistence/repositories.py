"""AI read-model persistence.

The ledger is append-only and queried by (day, user): the budget guard reads
spend *before* spending, so the number it reads has to come from the database
rather than from a counter that a crash could lose. ``SUM`` over an indexed
``(user_id, occurred_on)`` pair is cheap and, unlike a Prometheus counter,
survives a restart.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, literal, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.ai.infrastructure.models import (
    AiUsageLedgerRow,
    DecisionShadowRow,
)
from loka.bounded_contexts.conversation.application.ports import (
    ConversationTurn,
    Exchange,
    ShadowDecision,
    TurnSummary,
    UsageEntry,
)
from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    ConversationTurnRow,
    InboundMessageRow,
    OutboundMessageRow,
)
from loka.shared.domain.clock import ensure_utc

# A line of the thread is context, not a transcript: a pasted essay must not
# turn every later prompt into a long one.
_EXCHANGE_CHARS = 280
# The member's own lines are kept whole: Joseph pasted his services and said
# « c'est ça plus haut », and idia only saw the first 280 characters (28 Dec 2026).
_MEMBER_CHARS = 2000


class SqlAlchemyConversationExchanges:
    """The last lines of a thread, both sides, read from what was stored.

    idia's side is what the outbound layer actually sent — templates included —
    so the model sees the sentence the user read, not the key it came from.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def recent(
        self, session_id: uuid.UUID, *, excluding: uuid.UUID | None = None, limit: int = 6
    ) -> list[Exchange]:
        inbound = select(
            literal("user").label("speaker"),
            InboundMessageRow.text.label("text"),
            InboundMessageRow.received_at.label("at"),
        ).where(
            InboundMessageRow.session_id == session_id,
            InboundMessageRow.text.is_not(None),
        )
        if excluding is not None:
            inbound = inbound.where(InboundMessageRow.id != excluding)
        outbound = select(
            literal("idia").label("speaker"),
            OutboundMessageRow.text.label("text"),
            OutboundMessageRow.queued_at.label("at"),
        ).where(
            OutboundMessageRow.session_id == session_id,
            OutboundMessageRow.text.is_not(None),
        )
        thread = union_all(inbound, outbound).subquery()
        result = await self._session.execute(
            select(thread.c.speaker, thread.c.text).order_by(thread.c.at.desc()).limit(limit)
        )
        return [
            Exchange(
                speaker=speaker,
                text=str(text)[: _EXCHANGE_CHARS if speaker == "idia" else _MEMBER_CHARS],
            )
            for speaker, text in result.all()
        ][::-1]


class SqlAlchemyConversationTurnRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, turn: ConversationTurn) -> uuid.UUID:
        row = ConversationTurnRow(
            id=turn.turn_id or uuid.uuid4(),
            session_id=turn.session_id,
            direction=turn.direction,
            message_id=turn.message_id,
            intent=turn.intent,
            confidence=turn.confidence,
            used_llm=turn.used_llm,
            latency_ms=turn.latency_ms,
            created_at=ensure_utc(turn.occurred_at),
        )
        self._session.add(row)
        await self._session.flush()
        return row.id

    async def recent(self, session_id: uuid.UUID, *, limit: int = 5) -> list[TurnSummary]:
        # Newest first, then reversed: the prompt wants the last turns in the
        # order they happened.
        result = await self._session.execute(
            select(
                ConversationTurnRow.direction,
                ConversationTurnRow.intent,
                ConversationTurnRow.confidence,
                ConversationTurnRow.used_llm,
            )
            .where(ConversationTurnRow.session_id == session_id)
            .order_by(ConversationTurnRow.created_at.desc(), ConversationTurnRow.id.desc())
            .limit(limit)
        )
        return [
            TurnSummary(
                direction=row[0],
                intent=row[1] or "UNKNOWN",
                confidence=float(row[2] or 0.0),
                used_llm=bool(row[3]),
            )
            for row in result.all()
        ][::-1]


class SqlAlchemyDecisionShadowLog:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, entry: ShadowDecision) -> None:
        decisions = entry.decisions
        self._session.add(
            DecisionShadowRow(
                id=uuid.uuid4(),
                message_id=entry.message_id,
                session_id=entry.session_id,
                occurred_at=ensure_utc(entry.occurred_at),
                flow_before=entry.flow_before,
                step_before=entry.step_before,
                pending_question=entry.pending_question,
                model=decisions.model if decisions else None,
                answers=(
                    {
                        name: {
                            "choice": answer.choice,
                            "confidence": answer.confidence,
                            "probabilities": dict(answer.probabilities),
                        }
                        for name, answer in decisions.answers.items()
                    }
                    if decisions
                    else None
                ),
                latency_ms=decisions.latency_ms if decisions else None,
                cost_usd=decisions.cost_usd if decisions else None,
                error=entry.error,
                pipeline_intent=entry.pipeline_intent,
                pipeline_accepted=entry.pipeline_accepted,
                pipeline_used_llm=entry.pipeline_used_llm,
                pipeline_next_step=entry.pipeline_next_step,
            )
        )
        await self._session.flush()


class SqlAlchemyAiUsageLedger:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(self, entry: UsageEntry) -> uuid.UUID:
        occurred_at = ensure_utc(entry.occurred_at)
        row = AiUsageLedgerRow(
            id=uuid.uuid4(),
            occurred_at=occurred_at,
            # Denormalised on purpose: every budget query filters on the day,
            # and `ensure_utc` has already fixed the offset, so this stays the
            # day the platform charged for, not the client's local midnight.
            occurred_on=occurred_at.date(),
            user_id=entry.user_id,
            conversation_id=entry.conversation_id,
            use_case=entry.use_case,
            provider=entry.provider,
            model=entry.model,
            input_tokens=entry.input_tokens,
            output_tokens=entry.output_tokens,
            latency_ms=entry.latency_ms,
            cost_usd=entry.cost_usd,
            was_cached=entry.cached_tokens > 0,
            correlation_id=entry.correlation_id,
        )
        self._session.add(row)
        await self._session.flush()
        return row.id

    async def total_cost_usd(
        self, *, on: date, user_id: uuid.UUID | None = None
    ) -> Decimal:
        statement = select(func.coalesce(func.sum(AiUsageLedgerRow.cost_usd), 0)).where(
            AiUsageLedgerRow.occurred_on == on
        )
        if user_id is not None:
            statement = statement.where(AiUsageLedgerRow.user_id == user_id)
        total = (await self._session.execute(statement)).scalar_one()
        return Decimal(str(total or 0))
