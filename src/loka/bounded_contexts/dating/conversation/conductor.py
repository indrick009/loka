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
from typing import TYPE_CHECKING, Any

from loka.bounded_contexts.conversation.application.plugs.forms import say
from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn
from loka.bounded_contexts.conversation.application.services.conversation_voice import numbers_in
from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowStep
from loka.bounded_contexts.dating.application.matchmaking import ranked_for
from loka.bounded_contexts.dating.conversation import texts
from loka.bounded_contexts.dating.conversation.cards import send_card
from loka.bounded_contexts.dating.conversation.keys import LIKE_KEY, PROPOSED_KEY
from loka.bounded_contexts.dating.domain.attributes import MUST, Wish
from loka.bounded_contexts.dating.domain.dating_agent import DatingAgent, DatingSituation
from loka.bounded_contexts.dating.domain.matching import wishes_fit
from loka.bounded_contexts.dating.domain.profile import LOOKING, Profile
from loka.shared.domain.knowledge.speech import STICKER_PREFIX, stickers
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
        """``None`` when the model cannot be asked and did nothing: the rules decide."""
        proposed = await self._proposed(turn)
        situation = await self._situation(turn, member, proposed)
        actions = _TurnActions(self._turns, turn, desk, member, proposed)
        reply = await self._agent.conduct(situation, actions)
        journal(
            "dating_agent_turn",
            str(member.user_id),
            tools=",".join(actions.done) or None,
            refused=",".join(actions.refused) or None,
        )
        if reply is None and actions.outcome is None:
            return None
        outcome = actions.outcome
        if outcome is None:
            outcome = (
                say(reply or "", question=LIKE_KEY, step=FlowStep.COLLECT_CHOICE, voiced=False)
                if actions.proposed is not None
                else await self._turns._close(turn, desk, reply or "")
            )
        elif reply:
            said = f"{reply}\n\n{_exact_part(outcome, reply)}".strip()
            outcome = replace(outcome, reply_text=said, platform_text=None)
        elif outcome.platform_text is not None:
            # No sentence from the model: the domain's says what to say, in the
            # member's voice.
            outcome = replace(outcome, platform_text=outcome.reply_text)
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
            language=turn.language,
        )


class _TurnActions:
    """The tools of one turn (``DatingActions``): carried out, then reported."""

    def __init__(
        self,
        turns: DatingTurns,
        turn: PlugTurn,
        desk: PlugDesk,
        member: Profile,
        proposed: Profile | None,
    ) -> None:
        self._turns, self._turn, self._desk = turns, turn, desk
        self.member, self.proposed = member, proposed
        self.outcome: TurnOutcome | None = None
        self.sticker: str | None = None
        self.done: list[str] = []
        self.refused: list[str] = []

    # -- the rules -------------------------------------------------------

    def _said(self, words: str) -> bool:
        """The member's own words, found in the message."""
        quoted = fold(" ".join(words.split()))
        return bool(quoted) and quoted in fold(" ".join((self._turn.text or "").split()))

    def _refuse(self, tool: str, why: str) -> dict[str, Any]:
        self.refused.append(tool)
        return {"fait": False, "pourquoi": why}

    def _report(self, tool: str, what: str) -> dict[str, Any]:
        self.done.append(tool)
        then = self.outcome.reply_text if self.outcome is not None else None
        return {"fait": True, "ce_qui_est_fait": what, "a_dire": then}

    # -- the tools -------------------------------------------------------

    async def answer_proposal(
        self, liked: bool, member_words: str, reason: str | None
    ) -> dict[str, Any]:
        other, turns, turn = self.proposed, self._turns, self._turn
        if other is None:
            return self._refuse("answer_proposal", "personne n'est proposée en ce moment")
        if self.outcome is not None:
            return self._refuse("answer_proposal", "une action a déjà répondu à ce message")
        if not self._said(member_words):
            return self._refuse(
                "answer_proposal",
                "member_words doit être recopié mot pour mot de son message ; "
                "s'il n'a pas dit oui ou non, n'enregistre rien et redemande-lui",
            )
        self.proposed = None
        if liked:
            raw = turn.session.context.get("_score")
            score = float(raw) if isinstance(raw, int | float) else 0.0
            self.outcome = await turns._decide(
                turn, self._desk, self.member, other, liked=True, score=score
            )
            return self._report("answer_proposal", f"oui à {other.first_name} enregistré")
        await turns._store.answer(
            from_profile=self.member.profile_id,
            to_profile=other.profile_id,
            liked=False,
            score=0.0,
            now=turn.now,
        )
        await turns._tell_no_follow_up(turn, self._desk, self.member, other)
        if reason and reason.strip():
            self.member = await turns._learn_reason(self.member, other, reason.strip())
            self.outcome = await self._next()
            return self._report("answer_proposal", f"non à {other.first_name} enregistré")
        # Never a stock « qu'est-ce qui ne t'a pas plu ? » after each no: asked
        # five times in five minutes to Hermann, who had said « physique » and
        # « je veux de belles filles » (journal of 1 Dec 2026, 17:37). The model
        # decides: the next person, or one question in its own words.
        self.done.append("answer_proposal")
        return {
            "fait": True,
            "ce_qui_est_fait": f"non à {other.first_name} enregistré",
            "ensuite": "appelle next_person pour la suite ; demande-lui pourquoi, avec "
            "tes mots, seulement s'il n'a encore rien dit de ce qu'il cherche",
        }

    async def give_reason(self, reason: str) -> dict[str, Any]:
        turns = self._turns
        refused = next(
            (o for o, liked, _ in await turns._store.recent_answers(self.member.profile_id)
             if not liked),
            None,
        )
        if refused is None or not reason.strip():
            return self._refuse("give_reason", "aucun non récent à expliquer")
        self.member = await turns._learn_reason(self.member, refused, reason.strip())
        if self.outcome is None:
            self.outcome = await self._keep_or_next()
        return self._report("give_reason", f"raison du non à {refused.first_name} notée")

    async def next_person(self) -> dict[str, Any]:
        if self.proposed is not None:
            return self._refuse(
                "next_person",
                f"{self.proposed.first_name} attend encore sa réponse : une personne à la fois",
            )
        if self.outcome is not None:
            return self._refuse("next_person", "la suite est déjà prévue")
        self.outcome = await self._next()
        return self._report("next_person", "l'entremetteuse a choisi la suite")

    async def show_photo(self) -> dict[str, Any]:
        other = self.proposed
        if other is None or not other.photo_key:
            return self._refuse("show_photo", "pas de personne proposée avec une photo")
        if self.outcome is None:
            turn = self._turn
            await send_card(self._desk, self.member.user_id, other, now=turn.now,
                            language=turn.language)
            self.outcome = say(
                texts.photo_again(other, turn.language),
                question=LIKE_KEY,
                step=FlowStep.COLLECT_CHOICE,
            )
        return self._report("show_photo", f"photo de {other.first_name} renvoyée")

    async def add_wishes(
        self, wishes: str | None, age_min: int | None, age_max: int | None
    ) -> dict[str, Any]:
        turns, member = self._turns, self.member
        ages = [a for a in (age_min, age_max) if a is not None]
        if not (wishes and wishes.strip()) and not ages:
            return self._refuse("add_wishes", "aucun souhait donné")
        if any(not 18 <= a <= 99 for a in ages):
            return self._refuse("add_wishes", "un âge doit être entre 18 et 99 ans")
        if wishes and wishes.strip() and wishes not in member.description:
            description = f"{member.description}\nCe que je recherche aussi : {wishes.strip()}"
            await turns._store.update_description(member.user_id, description)
            member = await turns._read(replace(member, description=description))
        if ages:
            low = age_min
            high = age_max if age_max != age_min else None
            await turns._store.update_ages(member.user_id, low, high)
            member = replace(member, age_min=low, age_max=high)
        self.member = member
        return self._report("add_wishes", self._still_fits())

    async def set_looking(self, places: list[str]) -> dict[str, Any]:
        wanted = tuple(p for p in places if p in LOOKING)
        if not wanted:
            return self._refuse("set_looking", f"choisis parmi {', '.join(LOOKING)}")
        await self._turns._store.update_looking(self.member.user_id, wanted)
        self.member = replace(self.member, looking=wanted)
        return self._report("set_looking", self._still_fits())

    async def withdraw(self, member_words: str) -> dict[str, Any]:
        if not self._said(member_words):
            return self._refuse(
                "withdraw", "member_words doit être recopié mot pour mot de son message"
            )
        self.outcome = await self._turns._withdraw(self._turn, self._desk, self.member.user_id)
        return self._report("withdraw", "profil supprimé")

    async def send_sticker(self, sticker_id: str) -> dict[str, Any]:
        if sticker_id not in stickers():
            return self._refuse("send_sticker", "ce sticker n'existe pas")
        self.sticker = sticker_id
        return self._report("send_sticker", "sticker envoyé juste après ta réponse")

    # -- what follows ----------------------------------------------------

    def _still_fits(self) -> str:
        """New criteria: the person proposed still waits when they still fit — a
        new person put in their place came back later (bench of 27 Nov 2026)."""
        other = self.proposed
        if other is None:
            return "noté ; personne n'est proposée, appelle next_person pour la suite"
        if self.member.could_meet(other) and wishes_fit(self.member, other)[0]:
            return f"noté ; {other.first_name} correspond toujours et attend sa réponse"
        self.proposed = None
        return f"noté ; {other.first_name} ne correspond plus : appelle next_person"

    async def _keep_or_next(self) -> TurnOutcome:
        if self.proposed is not None:
            return say(
                texts.yes_or_no_to(self.proposed, self._turn.language),
                question=LIKE_KEY,
                step=FlowStep.COLLECT_CHOICE,
            )
        return await self._next()

    async def _next(self) -> TurnOutcome:
        """The next person, as the matchmaker picks; nobody left says so."""
        return await self._turns._propose(self._turn, self._desk, self.member, prefix="")


def _exact_part(outcome: TurnOutcome, reply: str) -> str:
    """What of the domain's text must still follow the model's sentence: a
    text carrying a number (an amount, a price) the sentence did not say; a
    person's card goes on its own (``cards.send_card``). Anything else the model was told
    (``a_dire``) and said in its own words: never both, which sent
    « je te montre quelqu'un d'autre » glued to « qu'est-ce qui ne t'a pas plu ? »
    (journal of 1 Dec 2026, 12:35)."""
    text = outcome.reply_text or ""
    if set(numbers_in(text)) - set(numbers_in(reply)):
        return text
    return ""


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
