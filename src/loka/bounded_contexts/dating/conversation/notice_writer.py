"""What idia tells a member on its own, written by the matchmaker agent.

A proposal to someone a member said yes to, a reminder, the morning proposal,
« X n'a pas donné suite »: the code decides that it is said and what it means
(``presentation/notices``); the agent writes it from the member's whole
situation and thread, in their register (architecture v2, step 6). A
person's card follows on its own, exactly. Without the model, the notice
goes out through the voice, as before.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, Steer
from loka.bounded_contexts.conversation.application.services.conversation_voice import (
    keeps_the_facts,
)
from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.dating.conversation.cards import send_card
from loka.bounded_contexts.dating.conversation.conductor import describe
from loka.bounded_contexts.dating.domain.dating_agent import DatingAgent
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.shared.infrastructure.conversation_log import journal

if TYPE_CHECKING:
    from loka.bounded_contexts.dating.conversation.talk import ThreadOf
    from loka.bounded_contexts.dating.conversation.turns import DatingTurns


class NoticeWriter:
    def __init__(
        self, turns: DatingTurns, agent: DatingAgent | None, thread_of: ThreadOf | None
    ) -> None:
        self._turns = turns
        self._agent = agent
        self._thread_of = thread_of

    async def tell(
        self,
        desk: PlugDesk,
        member: Profile,
        what: str,
        *,
        now: datetime,
        card: Profile | None = None,
        steer: Steer | None = None,
        language: str = "fr",
        names: tuple[str, ...] = (),
        push: str | None = None,
    ) -> bool:
        """Write ``what`` to ``member``; ``False`` when they have no thread.

        ``names``: the people the notice is about, which the written message
        must name; with the numbers of ``what``, else the voice says ``what``
        — told « Kerane n'a pas donné suite », the agent wrote about the
        member's criteria instead (check of 2 Dec 2026)."""
        if push is not None and not await desk.may_push(member.user_id, push, now=now):
            # Checked before the model writes: a nudge refused by the daily
            # allowance was rewritten every 15 minutes all night, 26 to 27 Dec 2026.
            return False
        if card is not None and not await self._turns._store.open_to_profiles(member.user_id):
            # Every profile sent unasked passes here, whoever sends it.
            journal("profile_held_back", str(member.user_id), about=card.first_name)
            return False
        written = await self._written(
            desk, member, what, now=now, language=language, card=card
        )
        must = (*names, *((card.first_name,) if card is not None else ()))
        if written is not None and not _keeps(what, written, must):
            journal("dating_notice_rewritten_away", str(member.user_id), written=written[:200])
            written = None
        # Without a card, the steer goes with the words: they ask the question
        # (« Duclair attend ta réponse »), so the answer must come back to it.
        said = await desk.notify(
            member.user_id, written or what, now=now, voiced=written is None,
            steer=steer if card is None else None,
            push=push,
        )
        if said and card is not None:
            said = await send_card(desk, member.user_id, card, now=now, steer=steer)
        journal("dating_notice", str(member.user_id), by_agent=written is not None)
        return said

    async def _written(
        self,
        desk: PlugDesk,
        member: Profile,
        what: str,
        *,
        now: datetime,
        language: str,
        card: Profile | None,
    ) -> str | None:
        if self._agent is None:
            return None
        session_id = await desk.session_of(member.user_id)
        thread = await self._thread_of(session_id) if self._thread_of and session_id else []
        situation = await describe(
            self._turns, member, thread=thread, text="", language=language,
            proposed=card, now=now,
        )
        return await self._agent.write(situation, what)


def _keeps(what: str, written: str, names: tuple[str, ...]) -> bool:
    """Every person named and every number of ``what`` is still there."""
    folded = fold(written)
    if any(fold(name) not in folded for name in names if name):
        return False
    return keeps_the_facts(what, written)
