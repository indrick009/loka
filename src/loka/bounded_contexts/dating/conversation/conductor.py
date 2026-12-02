"""The member's dating thread, conducted by the model with tools (see ``domain/dating_agent``).

Each tool is carried out here, by the same code as before — the answer recorded
against the person actually proposed, the next person chosen by the matchmaker,
the yes path with its questions and notices — and answers what it did and what
idia will send after the model's own words. Rules no model bends, kept as rules:

- a yes or a withdrawal is taken only on the member's own words, copied from
  the message: « Je veux une belle femme » was read as a yes (bench of 27 Nov);
- one person at a time: nobody new while the one proposed still waits;
- nobody outside the matching's hard filters (``ranked_for``).
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import TYPE_CHECKING

from loka.bounded_contexts.conversation.application.plugs.forms import say
from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn
from loka.bounded_contexts.conversation.application.services.message_language import language_of
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.dating.application.matchmaking import ranked_for
from loka.bounded_contexts.dating.conversation.agent_actions import TurnActions
from loka.bounded_contexts.dating.conversation.keys import LIKE_KEY, PROPOSED_KEY
from loka.bounded_contexts.dating.domain.attributes import MUST, Wish
from loka.bounded_contexts.dating.domain.dating_agent import DatingAgent, DatingSituation
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.shared.domain.knowledge.speech import STICKER_PREFIX
from loka.shared.domain.knowledge.voice import register_of
from loka.shared.infrastructure.conversation_log import journal

if TYPE_CHECKING:
    from loka.bounded_contexts.dating.conversation.turns import DatingTurns

_LOOKING = {
    "QUARTIER": "son quartier",
    "VILLE": "sa ville",
    "PAYS": "tout le pays",
    "ETRANGER": "l'étranger",
    "PEU_IMPORTE": "partout",
}
# A sticker comes just after the reply, never before it.
STICKER_DELAY_SECONDS = 3
# Fewer words than this say nothing of the language (« ok », « 5 »).
MIN_WORDS_TO_SWITCH = 3
# Only when the model failed after acting: the card or the change is already done.
_FALLBACK = {"fr": "C'est noté 👍", "en": "Noted 👍"}


def card(other: Profile) -> str:
    """What a member is shown of someone proposed, nothing more."""
    return f"{other.first_name}, {other.age} ans, {other.profession}, {other.city}"


class DatingConductor:
    def __init__(
        self, turns: DatingTurns, agent: DatingAgent, phones: frozenset[str] | None
    ) -> None:
        self._turns = turns
        self._agent = agent
        # Only these numbers while it is tried; everyone with None.
        self._phones = phones

    def conducts(self, phone: str) -> bool:
        return self._phones is None or phone in self._phones

    async def conduct(
        self, turn: PlugTurn, desk: PlugDesk, member: Profile
    ) -> TurnOutcome | None:
        """One model call leads the turn: its tools act (``TurnActions``), its
        sentence is the whole reply — a person's card follows on its own.
        ``None`` when the model could not be asked and nothing was done."""
        proposed = await self._proposed(turn)
        situation = await self._situation(turn, member, proposed)
        if len((turn.text or "").split()) >= MIN_WORDS_TO_SWITCH:
            # No reading model before the agent any more: the conversation's
            # language follows the member here, so a short « ok » after English
            # is answered in English.
            turn.session.language = situation.language
        actions = TurnActions(self._turns, turn, desk, member, proposed)
        reply = await self._agent.conduct(situation, actions)
        journal(
            "dating_agent_turn",
            str(member.user_id),
            tools=",".join(actions.done) or None,
            refused=",".join(actions.refused) or None,
        )
        if reply is None and not actions.done:
            return None
        said = reply or _FALLBACK["en" if turn.language.startswith("en") else "fr"]
        if actions.outcome is not None:
            # A talk opened: its first words were given to the model to say.
            outcome = replace(actions.outcome, reply_text=said, platform_text=None)
        elif actions.pending is not None:
            pending = actions.pending
            await desk.settle(
                turn, step=pending.step, question_key=pending.question,
                context=pending.context or {},
            )
            outcome = say(said, question=pending.question, step=pending.step, voiced=False)
        else:
            # Nothing changed what the next message answers.
            question = turn.session.context.get("next_question")
            outcome = say(
                said,
                question=question if isinstance(question, str) else None,
                step=turn.session.step,
                voiced=False,
            )
        if actions.sticker:
            await desk.notify(
                member.user_id,
                "",
                now=turn.now,
                media_object_key=f"{STICKER_PREFIX}{actions.sticker}.webp",
                delay_seconds=STICKER_DELAY_SECONDS,
            )
        return outcome

    async def _proposed(self, turn: PlugTurn) -> Profile | None:
        raw = turn.session.context.get(PROPOSED_KEY)
        if turn.session.context.get("next_question") != LIKE_KEY or not isinstance(raw, str):
            return None
        return await self._turns._store.profile(uuid.UUID(raw))

    async def _situation(
        self, turn: PlugTurn, member: Profile, proposed: Profile | None
    ) -> DatingSituation:
        store = self._turns._store
        recent = await store.recent_answers(member.profile_id)
        answers = [
            f"{card(other)} — {'oui' if liked else 'non'}" + (f" ({reason})" if reason else "")
            for other, liked, reason in recent
        ]
        ranked = await ranked_for(store, member, now=turn.now)
        left = (
            f"{len(ranked)} personne(s) compatible(s)"
            if ranked
            else "personne de compatible pour l'instant (critères, âge ou endroit où il cherche)"
        )
        thread_of = self._turns._talk._thread_of
        thread = await thread_of(turn.session.id) if thread_of else []
        text = " ".join((turn.text or "").split())
        if thread and thread[-1].speaker == "member" and thread[-1].text.strip() == text:
            thread = thread[:-1]
        last_no = next(((o, r) for o, liked, r in recent[:1] if not liked), None)
        return DatingSituation(
            last_refused=(
                f"{card(last_no[0])} — raison : {last_no[1] or 'pas encore donnée'}"
                if last_no
                else None
            ),
            member=member.first_name,
            profile=_profile(member),
            proposed=card(proposed) if proposed else None,
            answers=answers,
            standing=await self._turns._standing(member, turn.language),
            left=left,
            thread=thread,
            message=text,
            language=language_of(text, turn.language),
            register=register_of(
                [line.text for line in thread if line.speaker == "member"] + [text]
            ),
        )


def _profile(member: Profile) -> str:
    ages = (
        f"{member.age_min or '?'} à {member.age_max or 'plus'} ans"
        if member.age_min or member.age_max
        else "pas dit"
    )
    where = ", ".join(_LOOKING.get(item, item) for item in member.looking) or "pas dit"
    wishes = "; ".join(_wish(wish) for wish in member.all_wishes())
    sought = "un homme" if member.sought_sex == "HOMME" else "une femme"
    return (
        f"{card(member)}, {member.sex.lower()}. Cherche {sought}, âge {ages}, où : {where}. "
        f"Critères : {wishes or 'aucun'}"
    )


def _wish(wish: Wish) -> str:
    what = " / ".join(wish.values) or f"{wish.low or ''}-{wish.high or ''}"
    absolute = " (absolu)" if wish.strength == MUST else ""
    return f"{wish.key} {'veut' if wish.wants else 'évite'} {what}{absolute}"
