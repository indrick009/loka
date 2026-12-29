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
from datetime import datetime
from typing import TYPE_CHECKING

from loka.bounded_contexts.conversation.application.plugs.forms import say
from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn
from loka.bounded_contexts.conversation.application.services.message_language import language_of
from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.dating.application.matchmaking import ranked_for
from loka.bounded_contexts.dating.conversation.agent_actions import Pending, TurnActions
from loka.bounded_contexts.dating.conversation.answers import NEXT, read_answer
from loka.bounded_contexts.dating.conversation.keys import (
    ASKED_TRAIT,
    FOR_KEY,
    LIKE_KEY,
    PROPOSED_KEY,
    TRAIT_KEY,
    TRAIT_TOPIC,
)
from loka.bounded_contexts.dating.domain.attributes import MUST, Wish
from loka.bounded_contexts.dating.domain.dating_agent import DatingAgent, DatingSituation
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.domain.store import DatingStore
from loka.bounded_contexts.dating.domain.talk_reader import TalkLine
from loka.bounded_contexts.dating.presentation import fallback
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
# Words that ask for something rather than answer a question.
_COMMANDS = frozenset({"rencontre", "rencontres", "dating", "menu", "aide", "help", "stop"})
# Fewer words than this say nothing of the language (« ok », « 5 »).
MIN_WORDS_TO_SWITCH = 3


def card(other: Profile) -> str:
    """What a member is shown of someone proposed, nothing more."""
    return f"{other.first_name}, {other.age} ans, {other.profession}, {other.city}"


class DatingConductor:
    def __init__(
        self, turns: DatingTurns, agent: DatingAgent | None, phones: frozenset[str] | None
    ) -> None:
        self._turns = turns
        self._agent = agent
        # Only these numbers while it is tried; everyone with None.
        self._phones = phones

    def led_by_model(self, phone: str) -> bool:
        return self._agent is not None and (self._phones is None or phone in self._phones)

    def conducts(self, phone: str) -> bool:
        """Without a model, everyone: the fallback answers (see ``_fallback``)."""
        return self._agent is None or self._phones is None or phone in self._phones

    async def conduct(self, turn: PlugTurn, desk: PlugDesk, member: Profile) -> TurnOutcome:
        """One model call leads the turn: its tools act (``TurnActions``), its
        sentence is the whole reply — a person's card follows on its own.
        Without the model, the same tools by rules and a short fallback."""
        proposed = await self._proposed(turn)
        situation = await self._situation(turn, member, proposed)
        if len((turn.text or "").split()) >= MIN_WORDS_TO_SWITCH:
            # No reading model before the agent any more: the conversation's
            # language follows the member here, so a short « ok » after English
            # is answered in English.
            turn.session.language = situation.language
        actions = TurnActions(self._turns, turn, desk, member, proposed)
        led = self.led_by_model(turn.session.phone.e164)
        reply = await self._agent.conduct(situation, actions) if led and self._agent else None
        journal(
            "dating_agent_turn",
            str(member.user_id),
            tools=",".join(actions.done) or None,
            refused=",".join(actions.refused) or None,
        )
        voiced = reply is None
        if reply is None and not actions.done:
            # The model could not be asked: the same tools, by rules.
            await self._by_rules(turn, actions, proposed)
        said = reply or fallback.sentence(
            actions.result,
            turn.language,
            pending=actions.proposed.first_name if actions.proposed else None,
        )
        if actions.outcome is not None:
            # A talk opened: its first words were given to the model to say.
            outcome = replace(actions.outcome, reply_text=said, platform_text=None)
        elif actions.pending is not None:
            pending = actions.pending
            await desk.settle(
                turn, step=pending.step, question_key=pending.question,
                context=pending.context or {},
            )
            outcome = say(said, question=pending.question, step=pending.step, voiced=voiced)
        else:
            # Nothing changed what the next message answers.
            question = turn.session.context.get("next_question")
            outcome = say(
                said,
                question=question if isinstance(question, str) else None,
                step=turn.session.step,
                voiced=voiced,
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

    async def _by_rules(
        self, turn: PlugTurn, actions: TurnActions, proposed: Profile | None
    ) -> None:
        """Without the model: a plain yes or no to the person shown, else the
        next person — the same tools, so the same rules and results."""
        if proposed is None:
            await actions.next_person()
            return
        answer = read_answer(turn)
        if answer is None:
            return
        await actions.answer_proposal(answer, turn.text or "", None)
        if answer is False:
            await actions.next_person()

    async def answer_trait(
        self, turn: PlugTurn, desk: PlugDesk, member: Profile
    ) -> TurnOutcome | None:
        """A plain yes or no to « tu veux toujours continuer ? », asked before a
        yes goes on; ``None`` when the message is something else, for the agent."""
        key = turn.session.context.get(ASKED_TRAIT)
        raw = turn.session.context.get(FOR_KEY)
        text = " ".join((turn.text or "").split())
        if not isinstance(key, str) or not isinstance(raw, str) or not text or "?" in text:
            return None
        if NEXT.search(fold(text)) or fold(text).strip(" .!") in _COMMANDS:
            # « rencontre » was recorded as a height (check of 2 Dec 2026).
            return None
        # A question of the old kind (« tu bois de l'alcool ? », before 28 Dec
        # 2026) still open: its « non » is a fact, not a stop — the yes goes on.
        old = TRAIT_TOPIC not in turn.session.context
        answer = True if old and len(text) <= 80 else read_answer(turn)
        other = await self._turns._store.profile(uuid.UUID(raw))
        if other is None or answer is None:
            return None
        actions = TurnActions(self._turns, turn, desk, member, None)
        await actions.answer_trait(answer, other)
        result = actions.result
        if actions.outcome is not None:
            return actions.outcome
        pending = actions.pending or Pending()
        await desk.settle(
            turn, step=pending.step, question_key=pending.question, context=pending.context or {}
        )
        # Said by the voice in the member's register (``say`` is voiced).
        return say(
            fallback.sentence(result, turn.language),
            question=pending.question,
            step=pending.step,
        )

    async def _proposed(self, turn: PlugTurn) -> Profile | None:
        raw = turn.session.context.get(PROPOSED_KEY)
        if turn.session.context.get("next_question") != LIKE_KEY or not isinstance(raw, str):
            return None
        return await self._turns._store.profile(uuid.UUID(raw))

    async def _situation(
        self, turn: PlugTurn, member: Profile, proposed: Profile | None
    ) -> DatingSituation:
        thread_of = self._turns._talk._thread_of
        thread = await thread_of(turn.session.id) if thread_of else []
        text = " ".join((turn.text or "").split())
        if thread and thread[-1].speaker == "member" and thread[-1].text.strip() == text:
            thread = thread[:-1]
        return await describe(
            self._turns, member, thread=thread, text=text, language=turn.language,
            proposed=proposed, asked=_asked(turn), now=turn.now,
        )


async def describe(
    turns: DatingTurns,
    member: Profile,
    *,
    thread: list[TalkLine],
    text: str,
    language: str,
    proposed: Profile | None,
    now: datetime,
    asked: str | None = None,
) -> DatingSituation:
    """All the agent is told about a member: in a turn, or when idia writes first."""
    store = turns._store
    recent = await store.recent_answers(member.profile_id)
    answers = [
        f"{card(other)} — {'oui' if liked else 'non'}" + (f" ({reason})" if reason else "")
        for other, liked, reason in recent
    ]
    ranked = await ranked_for(store, member, now=now)
    left = (
        f"{len(ranked)} personne(s) compatible(s)"
        if ranked
        else "personne de compatible pour l'instant. " + await _if_widened(store, member, now)
    )
    if member.paused:
        left = (
            "il a demandé de ne plus recevoir de profils : next_person seulement s'il en redemande"
        )
    last_no = next(((o, r) for o, liked, r in recent[:1] if not liked), None)
    said = [line.text for line in thread if line.speaker == "member"] + ([text] if text else [])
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
        given=await store.answer_counts(member.profile_id),
        standing=await turns._standing(member, language),
        left=left,
        thread=thread,
        message=text,
        language=language_of(text, language) if text else language,
        asked=asked,
        register=register_of(said),
    )

async def _if_widened(store: DatingStore, member: Profile, now: datetime) -> str:
    """Who widening would bring, counted before it is offered: « tu veux élargir ? »
    was asked three times when widening brought nobody (journal of 15 Dec 2026)."""
    anywhere = ("PEU_IMPORTE",)
    tries = {
        "la ville": replace(member, looking=anywhere),
        "l'âge": replace(member, age_min=None, age_max=None),
        "les deux": replace(member, looking=anywhere, age_min=None, age_max=None),
    }
    counts = {
        what: len(await ranked_for(store, wider, now=now))
        for what, wider in tries.items()
        if wider != member
    }
    if not any(counts.values()):
        return (
            "Élargir n'amènerait personne : ne propose pas d'élargir, dis-le "
            "franchement et qu'idia le préviendra dès qu'une personne compatible s'inscrit."
        )
    found = ", ".join(f"{what} → {n}" for what, n in counts.items() if n)
    return f"En élargissant ({found} personne(s)) : propose seulement ce qui en amène."


def _asked(turn: PlugTurn) -> str | None:
    """The question asked before the member's yes goes on, if one waits."""
    if turn.session.context.get("next_question") != TRAIT_KEY:
        return None
    topic = turn.session.context.get(TRAIT_TOPIC)
    return topic if isinstance(topic, str) else None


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
