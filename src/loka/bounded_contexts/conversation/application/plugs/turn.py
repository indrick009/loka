"""One turn handed to a plugged domain, and what it may do with the conversation."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    ConversationSession,
    FlowName,
    FlowStep,
)

if TYPE_CHECKING:
    from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
        TurnOutcome,
    )


# idia's message the user answered with WhatsApp's « reply », for this turn
# only ("" when none). Underscored: never shown to a model as a fact.
QUOTED_KEY = "_quoted"


@dataclass(frozen=True, slots=True)
class PlugTurn:
    """What the engine understood. ``known`` is the task's facts with this
    turn's merged on top; ``fresh`` says the turn opens a new task."""

    session: ConversationSession
    flow: FlowName
    intent: str
    facts: dict[str, Any]
    known: dict[str, Any]
    fresh: bool
    text: str | None
    now: datetime
    model_reply: str | None = None
    open_field: str | None = None
    rejected: dict[str, str] = field(default_factory=dict)

    @property
    def language(self) -> str:
        return self.session.language

    @property
    def quoted(self) -> str:
        """idia's message this one replies to, or ""."""
        return str(self.session.context.get(QUOTED_KEY) or "")


@dataclass(frozen=True, slots=True)
class Steer:
    """Put another user's thread on a question, so their answer comes back here."""

    flow: FlowName
    step: FlowStep
    question_key: str | None
    context: dict[str, Any] = field(default_factory=dict)


class PlugDesk(Protocol):
    """What a domain may do to conversations: move this one, write to another."""

    async def settle(
        self,
        turn: PlugTurn,
        *,
        step: FlowStep,
        question_key: str | None,
        context: dict[str, Any] | None = None,
    ) -> None: ...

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
    ) -> bool: ...

    async def notify_phone(self, phone: str, text: str, *, now: datetime) -> bool: ...

    async def may_push(self, user_id: uuid.UUID, kind: str, *, now: datetime) -> bool:
        """Whether an unprompted message of ``kind`` would still go today."""
        ...

    async def session_of(self, user_id: uuid.UUID) -> uuid.UUID | None:
        """The conversation another user was last written to on."""
        ...

    async def busy(self, user_id: uuid.UUID, *, now: datetime) -> bool:
        """The user is answering a question right now: nothing unasked cuts in."""
        ...


class HandedBack(Exception):
    """Raised by a domain whose agent leads the thread (``leads``) when the
    message is for another service: the pipeline then reads it as usual.
    Raised through ``hand_back`` only: a message the reading model already
    routed here has nowhere else to go.

    « jveux aussi un site pr ma boutique » mid-design was answered « les sites
    web ne font pas partie de nos services » (replay of 15 Dec 2026): no regex
    reads every way members write, the agent already reading the message does.
    """


_LED: ContextVar[bool] = ContextVar("plug_led", default=False)


@contextmanager
def leading() -> Iterator[None]:
    """The message reaches a domain through its ``leads``, unread."""
    token = _LED.set(True)
    try:
        yield
    finally:
        _LED.reset(token)


def hand_back() -> None:
    """Give the message back to the pipeline, when it came through ``leads``."""
    if _LED.get():
        raise HandedBack


class DomainTurns(Protocol):
    """A photo reaches ``apply`` too, as the facts ``media_key`` and ``media_kind``."""

    async def apply(self, turn: PlugTurn, desk: PlugDesk) -> TurnOutcome: ...
