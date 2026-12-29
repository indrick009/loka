"""Texts sent one after the other are one turn, not several.

Members split a sentence over two or three WhatsApp messages. Read one by one,
each got its own answer, written without the next: ••4411 wrote « Non » then,
2 s later, « Montre un peu celle de 18 ans »; the « Non » brought a new card,
and the second message was answered « elle attend encore ta réponse »
(29 Dec 2026, 07:25 Douala). Yvan's « Je dis ici à do » / « Douala » got two
replies the same way (28 Dec 2026).

Run under the conversation lock, before any desk: a text waits a moment; if
another text of the same conversation follows within ``WINDOW``, it is handed
over to that one (the later message now carries both, one line each) and this
turn ends without a reply. The later turn answers everything at once.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

from sqlalchemy import select

from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    InboundMessageRow,
)
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

WAIT_SECONDS = 3.0
WINDOW = timedelta(seconds=10)
_TEXT = "TEXT"


class BurstDesk:
    def __init__(self, database: Database, *, wait_seconds: float = WAIT_SECONDS) -> None:
        self._database = database
        self._wait = wait_seconds

    async def handed_over(self, message_id: uuid.UUID) -> bool:
        """Whether this text went to the one that follows it: nothing to answer."""
        try:
            return await self._hand_over(message_id)
        except Exception as exc:  # a desk that fails lets the message through
            _logger.warning("burst_desk_failed", error=type(exc).__name__)
            return False

    async def _hand_over(self, message_id: uuid.UUID) -> bool:
        async with unit_of_work(self._database) as uow:
            row = await uow.session.get(InboundMessageRow, message_id)
            if row is None or row.processed or row.message_kind != _TEXT or not row.text:
                return False
            session_id, received_at = row.session_id, row.received_at
        if session_id is None:
            return False
        await asyncio.sleep(self._wait)
        async with unit_of_work(self._database) as uow:
            row = await uow.session.get(InboundMessageRow, message_id)
            later = (
                await uow.session.execute(
                    select(InboundMessageRow)
                    .where(
                        InboundMessageRow.session_id == session_id,
                        InboundMessageRow.id != message_id,
                        InboundMessageRow.message_kind == _TEXT,
                        InboundMessageRow.processed.is_(False),
                        InboundMessageRow.received_at >= received_at,
                        InboundMessageRow.received_at <= received_at + WINDOW,
                    )
                    .order_by(InboundMessageRow.received_at)
                    .limit(1)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if row is None or row.processed or later is None or not later.text:
                return False
            later.text = f"{row.text}\n{later.text}"
            row.processed = True
            await uow.commit()
            journal("merged", row.sender_phone, into=str(later.id))
            return True
