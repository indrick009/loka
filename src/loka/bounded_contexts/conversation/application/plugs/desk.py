"""The engine's side of ``PlugDesk``: sessions moved, messages staged."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from loka.bounded_contexts.auth.domain.value_objects.phone_number import PhoneNumber
from loka.bounded_contexts.conversation.application.plugs.turn import PlugTurn, Steer
from loka.bounded_contexts.conversation.application.services.conversation_voice import WRITES_FIRST
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    ConversationSession,
    FlowStep,
)
from loka.bounded_contexts.conversation.domain.events.message_events import (
    WhatsAppMessageSendRequested,
)
from loka.bounded_contexts.conversation.domain.repositories.conversation_session_repository import (
    ConversationSessionRepository,
)
from loka.shared.application.context import current_context
from loka.shared.application.unit_of_work import UnitOfWork
from loka.shared.domain.errors import DomainError
from loka.shared.infrastructure.conversation_log import journal

# Messages idia sends unasked, per member and per day (Douala).
PUSHES_PER_DAY = 2


class ConversationDesk:
    def __init__(self, uow: UnitOfWork, sessions: ConversationSessionRepository) -> None:
        self._uow = uow
        self._sessions = sessions

    async def settle(
        self,
        turn: PlugTurn,
        *,
        step: FlowStep,
        question_key: str | None,
        context: dict[str, Any] | None = None,
    ) -> None:
        """Open the task if this turn starts it, then record where it stands."""
        await self._move(
            turn.session,
            flow=turn.flow,
            fresh=turn.fresh,
            step=step,
            question_key=question_key,
            context=context or {},
            now=turn.now,
        )

    async def notify(
        self,
        user_id: uuid.UUID,
        text: str,
        *,
        now: datetime,
        steer: Steer | None = None,
        media_object_key: str | None = None,
        delay_seconds: float = 0,
        voiced: bool = True,
        document_name: str | None = None,
        push: str | None = None,
    ) -> bool:
        """Write to another user, on the thread he last used. ``False`` when he has none.

        ``text`` says what to tell him; the model writes it in his own register
        before it goes out (skill ``kora-ai-decides``). ``voiced=False`` only for
        exact copy: a person's card, a menu, an amount, a contact, a link, a
        ticket, another member's own words.

        With ``media_object_key`` the stored image goes out, ``text`` as its caption;
        with ``document_name`` too, it goes as a file of that name, full quality.
        ``delay_seconds`` holds it back, so a photo follows the list it illustrates.

        ``push`` names a message idia sends unasked (a reminder, a proposal, a
        relaunch): it goes only within the member's daily allowance, one of
        each kind and ``PUSHES_PER_DAY`` in all; ``False`` when it is spent.
        """
        session = await self._sessions.latest_by_user(user_id)
        if session is None:
            return False
        if push is not None:
            observed = session.revision
            if not session.allow_push(push, now=now, limit=PUSHES_PER_DAY):
                journal("push_skipped", session.phone.e164, kind=push)
                return False
            await self._sessions.save(session, expected_revision=observed)
        if steer is not None:
            await self._move(
                session,
                flow=steer.flow,
                fresh=session.flow is not steer.flow or not session.is_active,
                step=steer.step,
                question_key=steer.question_key,
                context=steer.context,
                now=now,
            )
        self._uow.events.stage(
            [
                WhatsAppMessageSendRequested(
                    aggregate_type="ConversationSession",
                    aggregate_id=session.id,
                    aggregate_version=session.revision,
                    occurred_at=now,
                    session_id=session.id,
                    recipient_phone=session.phone.e164,
                    reply_kind="QUESTION" if steer and steer.question_key else "ACK",
                    question_key=steer.question_key if steer else None,
                    text=text,
                    media_object_key=media_object_key,
                    document_name=document_name,
                    intent="NOTIFY",
                    language=session.language,
                    answering=WRITES_FIRST if voiced and text else None,
                    # From the clock, not ``now``: the turn's moment is the
                    # inbound message's, already seconds old after the model.
                    not_before=(
                        max(now, datetime.now(UTC)) + timedelta(seconds=delay_seconds)
                        if delay_seconds
                        else None
                    ),
                )
            ],
            correlation_id=current_context().get("correlation_id") or "unknown",
        )
        return True

    async def may_push(self, user_id: uuid.UUID, kind: str, *, now: datetime) -> bool:
        """Whether an unprompted ``kind`` would still go today: asked before a
        model writes it, so a refused message costs nothing."""
        session = await self._sessions.latest_by_user(user_id)
        return session is not None and session.may_push(kind, now=now, limit=PUSHES_PER_DAY)

    async def busy(self, user_id: uuid.UUID, *, now: datetime) -> bool:
        """A question of his is open and he wrote lately: a notice would cut in.

        « Aimée n'a pas donné suite » reached Dave mid-talk and his next words
        went to Margaret (journal of 25 Nov 2026, 08:37); a proposal steered
        onto someone answering another one takes their thread away.
        """
        session = await self._sessions.latest_by_user(user_id)
        return (
            session is not None
            and session.is_active
            and not session.is_idle(now)
            and bool(session.context.get("next_question"))
        )

    async def session_of(self, user_id: uuid.UUID) -> uuid.UUID | None:
        """The conversation another user was last written to on."""
        session = await self._sessions.latest_by_user(user_id)
        return session.id if session is not None else None

    async def shown(self, user_id: uuid.UUID, key: str) -> Any:
        """A value his conversation holds, such as the person last shown to him."""
        session = await self._sessions.latest_by_user(user_id)
        return session.context.get(key) if session is not None else None

    async def notify_phone(self, phone: str, text: str, *, now: datetime) -> bool:
        """Write to a number that is not a user, such as an agency's, on the
        thread it last used with idia. ``False`` when it never wrote."""
        try:
            number = PhoneNumber.normalize(phone)
        except DomainError:
            return False
        session = await self._sessions.latest_by_phone(number)
        if session is None:
            return False
        self._stage(session, text, now=now, question_key=None)
        return True

    def _stage(
        self, session: ConversationSession, text: str, *, now: datetime, question_key: str | None
    ) -> None:
        self._uow.events.stage(
            [
                WhatsAppMessageSendRequested(
                    aggregate_type="ConversationSession",
                    aggregate_id=session.id,
                    aggregate_version=session.revision,
                    occurred_at=now,
                    session_id=session.id,
                    recipient_phone=session.phone.e164,
                    reply_kind="QUESTION" if question_key else "ACK",
                    question_key=question_key,
                    text=text,
                    intent="NOTIFY",
                    language=session.language,
                )
            ],
            correlation_id=current_context().get("correlation_id") or "unknown",
        )

    async def _move(
        self,
        session: ConversationSession,
        *,
        flow: Any,
        fresh: bool,
        step: FlowStep,
        question_key: str | None,
        context: dict[str, Any],
        now: datetime,
    ) -> None:
        observed = session.revision
        if fresh or session.flow is not flow or not session.is_active:
            session.start_flow(flow, now=now, first_step=step)
        else:
            session.transition(step, now=now, expected_revision=session.revision)
        session.merge_context(context, now=now)
        session.record_pending_question(question_key)
        await self._sessions.save(session, expected_revision=observed)
