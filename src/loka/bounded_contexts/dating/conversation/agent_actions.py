"""The matchmaker agent's tools for one turn, carried out by ``Matchmaking``.

Each tool asks the application layer (``dating/application``), which decides
and answers with a result; the tool reports the facts back to the model
(``a_dire``), which says them in the member's words. The session follows the
result: the person shown, the question asked, or nothing pending. Nothing here
writes a sentence the member reads — only a person's card goes out, exactly
(``cards.send_card``). Rules no model bends, kept here as rules:

- a yes or a withdrawal is taken only on the member's own words, copied from
  the message: « Je veux une belle femme » was read as a yes (bench of 27 Nov);
- one person at a time: nobody new while the one proposed still waits.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn, Steer
from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.dating.application.matchmaking import ranked_for
from loka.bounded_contexts.dating.application.results import (
    AskTrait,
    BothSaidYes,
    NobodyLeft,
    Notice,
    Proposed,
    Standing,
    YesNoted,
    YesStopped,
)
from loka.bounded_contexts.dating.conversation.cards import send_card
from loka.bounded_contexts.dating.conversation.keys import (
    ASKED_TRAIT,
    FOR_KEY,
    LIKE_KEY,
    PROPOSED_AT,
    PROPOSED_KEY,
    TRAIT_KEY,
    TRAIT_TOPIC,
)
from loka.bounded_contexts.dating.conversation.shown import remember_shown, shown_before
from loka.bounded_contexts.dating.domain.matching import by_day, wishes_fit
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.presentation import notices as said
from loka.shared.domain.knowledge.speech import stickers

if TYPE_CHECKING:
    from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
        TurnOutcome,
    )
    from loka.bounded_contexts.dating.conversation.turns import DatingTurns


# The card and its photo went out this recently: they are just above.
PHOTO_JUST_SENT_SECONDS = 120

@dataclass(slots=True)
class Pending:
    """What the member's next message answers, once the turn is over."""

    step: FlowStep = FlowStep.PUBLISHED
    question: str | None = None
    context: dict[str, object] | None = None


def card_line(other: Profile) -> str:
    return f"{other.first_name}, {other.age} ans, {other.profession}, {other.city}"


def standing_facts(standing: Standing) -> str:
    parts = []
    if standing.waiting_on:
        parts.append(f"il attend encore la réponse de {', '.join(standing.waiting_on)}")
    if standing.not_followed:
        parts.append(f"{', '.join(standing.not_followed)} n'ont pas donné suite")
    return " ; ".join(parts)


class TurnActions:
    """``DatingActions`` on the application layer (architecture v2)."""

    def __init__(
        self,
        turns: DatingTurns,
        turn: PlugTurn,
        desk: PlugDesk,
        member: Profile,
        proposed: Profile | None,
    ) -> None:
        self._turns, self._turn, self._desk = turns, turn, desk
        self._mm = turns._matchmaking
        self.member, self.proposed = member, proposed
        # Set by a tool that changed what the next message answers; ``None``
        # keeps the session as it is (a person still awaited stays so).
        self.pending: Pending | None = None
        # A talk opened by a mutual yes says its own first words (see talk).
        self.outcome: TurnOutcome | None = None
        self.sticker: str | None = None
        # The last application result, said by the fallback when the model is down.
        self.result: object = None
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

    def _report(self, tool: str, what: str, say: str | None = None) -> dict[str, Any]:
        self.done.append(tool)
        report: dict[str, Any] = {"fait": True, "ce_qui_est_fait": what}
        if say:
            report["a_dire"] = say
        return report

    # -- the tools -------------------------------------------------------

    async def answer_proposal(
        self, liked: bool, member_words: str, reason: str | None
    ) -> dict[str, Any]:
        other = self.proposed
        if other is None:
            return self._refuse("answer_proposal", "personne n'est proposée en ce moment")
        if not self._said(member_words):
            return self._refuse(
                "answer_proposal",
                "member_words doit être recopié mot pour mot de son message ; s'il n'a "
                "pas dit oui ou non, n'enregistre rien et redemande-lui",
            )
        self.proposed = None
        self.pending = Pending()
        now = self._turn.now
        if not liked:
            outcome = await self._mm.say_no(self.member, other, reason=reason, now=now)
            self.member = outcome.member or self.member
            await self._deliver(outcome.notices)
            return self._report(
                "answer_proposal",
                f"non à {other.first_name} enregistré",
                "appelle next_person pour la suite ; demande-lui pourquoi, avec tes mots, "
                "seulement s'il n'a encore rien dit de ce qu'il cherche",
            )
        raw = self._turn.session.context.get("_score")
        score = float(raw) if isinstance(raw, int | float) else 0.0
        outcome = await self._mm.say_yes(self.member, other, score=score, now=now)
        self.member = outcome.member or self.member
        await self._deliver(outcome.notices)
        self.result = outcome.result
        return await self._after_yes(outcome.result, other)

    async def answer_trait(self, continues: bool, other: Profile) -> dict[str, Any]:
        """Told what ``other`` prefers, the member goes on or stops; reports what
        follows, as a tool does."""
        raw = self._turn.session.context.get("_score")
        score = float(raw) if isinstance(raw, int | float) else 0.0
        outcome = await self._mm.answer_trait(
            self.member, other, continues=continues, score=score, now=self._turn.now
        )
        self.member = outcome.member or self.member
        self.pending = Pending()
        await self._deliver(outcome.notices)
        self.result = outcome.result
        return await self._after_yes(outcome.result, other)

    async def answer_question(self, continues: bool, member_words: str) -> dict[str, Any]:
        """His answer to « tu veux toujours continuer ? », asked before his yes
        goes on."""
        context = self._turn.session.context
        key, raw = context.get(ASKED_TRAIT), context.get(FOR_KEY)
        if context.get("next_question") != TRAIT_KEY or not isinstance(key, str):
            return self._refuse("answer_question", "aucune question n'est posée")
        if not self._said(member_words):
            return self._refuse(
                "answer_question", "member_words doit être recopié mot pour mot de son message"
            )
        other = await self._turns._store.profile(uuid.UUID(str(raw))) if raw else None
        if other is None:
            return self._refuse("answer_question", "personne introuvable")
        if TRAIT_TOPIC not in context:
            # Asked the old way (« tu fumes ? », before 28 Dec 2026): any answer
            # lets the yes go on, a « non » there is a fact, not a stop.
            continues = True
        return await self.answer_trait(continues, other)

    async def _after_yes(self, result: object, other: Profile) -> dict[str, Any]:
        if isinstance(result, AskTrait):
            self.pending = Pending(
                FlowStep.COLLECT_CHOICE,
                TRAIT_KEY,
                {
                    ASKED_TRAIT: result.trait,
                    FOR_KEY: str(other.profile_id),
                    TRAIT_TOPIC: f"{other.first_name} préfère : {result.topic} ; "
                    "tu veux toujours continuer ?",
                },
            )
            return self._report(
                "answer_proposal",
                f"oui à {other.first_name} noté",
                f"avant de transmettre son oui, dis-lui avec tact ce que {other.first_name} "
                f"préfère ({result.topic}) — une préférence, jamais un jugement ni une "
                "question sur lui (l'alcool : sans excès) — puis demande s'il veut "
                "toujours continuer",
            )
        if isinstance(result, YesStopped):
            return self._report(
                "answer_proposal",
                f"oui à {other.first_name} arrêté",
                f"d'après ce que {other.first_name} recherche, ses réponses ne lui "
                "conviendraient pas : dis-le avec douceur, sans juger, puis next_person",
            )
        if isinstance(result, BothSaidYes):
            return await self._both_said_yes(result.person, "answer_proposal")
        standing = standing_facts(result.standing) if isinstance(result, YesNoted) else ""
        # Never « réclamation » here: nobody was met yet, and Saddam wrote the
        # word as the next step to take (R-2C3F1E, 30 Dec 2026, 07:14).
        return self._report(
            "answer_proposal",
            f"oui à {other.first_name} enregistré et transmis",
            "dis-lui que tu présentes son profil et que tu le préviens si c'est "
            "réciproque ; il peut demander quelqu'un d'autre en attendant ; ne parle pas "
            "de réclamation ni d'abus, même si une ligne plus haut le fait"
            + (f" ; où il en est : {standing}" if standing else ""),
        )


    async def give_reason(self, reason: str) -> dict[str, Any]:
        refused = next(
            (
                o
                for o, liked, _ in await self._turns._store.recent_answers(self.member.profile_id)
                if not liked
            ),
            None,
        )
        if refused is None or not reason.strip():
            return self._refuse("give_reason", "aucun non récent à expliquer")
        self.member = await self._mm.learn_reason(self.member, refused, reason.strip())
        return self._report(
            "give_reason", f"raison du non à {refused.first_name} notée", "appelle next_person"
        )

    async def next_person(self) -> dict[str, Any]:
        if self.proposed is not None:
            return self._refuse(
                "next_person",
                f"{self.proposed.first_name} attend encore sa réponse : une personne à la fois",
            )
        if self.outcome is not None:
            return self._refuse("next_person", "une discussion vient de s'ouvrir")
        if "stop_proposals" in self.done:
            return self._refuse("next_person", "il vient de demander qu'on arrête")
        if self.member.paused:
            self.member = await self._mm.pause(self.member, False)
        result = await self._mm.next_for(
            self.member, now=self._turn.now, spare=shown_before(self._turn.session)
        )
        self.result = result
        if isinstance(result, BothSaidYes):
            return await self._both_said_yes(result.person, "next_person")
        if isinstance(result, NobodyLeft):
            self.pending = Pending()
            facts = ["personne d'autre à lui présenter pour l'instant"]
            if result.wider_place_helps:
                facts.append("chercher plus loin (pays ou peu importe) en trouverait")
            if standing_facts(result.standing):
                facts.append(standing_facts(result.standing))
            facts.append("il sera prévenu dès qu'une personne compatible s'inscrit")
            return self._report("next_person", "aucune proposition", " ; ".join(facts))
        await self._show(result)
        why = f" ; pourquoi cette personne : {result.why}" if result.why else ""
        near = self.member.age_near
        if near is not None and result.person.age != near:
            # Ismaël, 22, shown to « celui de 30 ans » without a word (bench, 29 Dec 2026).
            why += (
                f" ; il a demandé {near} ans et cette personne en a {result.person.age} : "
                "dis-le franchement, c'est la plus proche de cet âge pour l'instant"
            )
        return self._report(
            "next_person",
            f"{card_line(result.person)} proposé(e)",
            "sa fiche et sa photo partent juste après ta réponse : annonce-la en une "
            f"phrase et demande s'il aimerait faire sa connaissance (oui ou non){why}",
        )

    async def show_photo(self) -> dict[str, Any]:
        other = self.proposed
        if other is None or not other.photo_key:
            return self._refuse("show_photo", "pas de personne proposée avec une photo")
        shown_at = self._turn.session.context.get(PROPOSED_AT)
        if (
            isinstance(shown_at, (int, float))
            and self._turn.now.timestamp() - shown_at < PHOTO_JUST_SENT_SECONDS
        ):
            # « La photo » ten seconds after the card got the same card again,
            # twice (replay of 2 Dec 2026): it is just above.
            return self._report(
                "show_photo",
                f"photo de {other.first_name} pas renvoyée : elle vient de partir avec sa fiche",
                "dis-lui que sa photo est juste au-dessus ; si « la photo » voulait dire "
                "qu'elle ne lui plaît pas, demande-lui si c'est un non",
            )
        await send_card(
            self._desk, self.member.user_id, other, now=self._turn.now,
            language=self._turn.language,
        )
        return self._report(
            "show_photo", f"photo de {other.first_name} renvoyée",
            "redemande-lui doucement oui ou non",
        )

    async def add_wishes(
        self,
        wishes: str | None,
        age_min: int | None,
        age_max: int | None,
        age_near: int | None = None,
    ) -> dict[str, Any]:
        ages = [a for a in (age_min, age_max, age_near) if a is not None]
        if not (wishes and wishes.strip()) and not ages:
            return self._refuse("add_wishes", "aucun souhait donné")
        if any(not 18 <= a <= 99 for a in ages):
            return self._refuse("add_wishes", "un âge doit être entre 18 et 99 ans")
        high = age_max if age_max != age_min else None
        low = age_min
        if age_near is not None and age_min is None and age_max is None:
            # Asking for 18 moves a limit of 25 that would hide everyone of 18.
            old_low, old_high = self.member.age_min, self.member.age_max
            low = old_low if old_low is None or old_low <= age_near else age_near
            high = old_high if old_high is None or old_high >= age_near else age_near
        self.member = await self._mm.add_wishes(
            self.member, wishes, low=low, high=high, near=age_near
        )
        return self._report("add_wishes", "souhait noté", self._still_fits())

    async def set_looking(self, places: list[str]) -> dict[str, Any]:
        member = await self._mm.set_looking(self.member, tuple(places))
        if member is None:
            return self._refuse(
                "set_looking", "choisis parmi QUARTIER, VILLE, PAYS, ETRANGER, PEU_IMPORTE"
            )
        self.member = member
        return self._report("set_looking", "lieu de recherche noté", self._still_fits())

    async def stop_proposals(self, member_words: str) -> dict[str, Any]:
        """« Ne me proposez plus de prétendants »: two members asked it, were
        shown someone again, and deleted their profile (29 Dec 2026)."""
        if not self._said(member_words):
            return self._refuse(
                "stop_proposals", "member_words doit être recopié mot pour mot de son message"
            )
        self.member = await self._mm.pause(self.member, True)
        self.proposed, self.pending = None, Pending()
        return self._report(
            "stop_proposals", "plus aucun profil ne lui sera envoyé",
            "c'est noté, idia ne lui envoie plus de profils et ne présente plus le sien ; "
            "son profil est gardé : il écrit « rencontre » s'il veut reprendre, ou "
            "« supprimer mon profil » pour l'effacer",
        )

    async def withdraw(self, member_words: str) -> dict[str, Any]:
        if not self._said(member_words):
            return self._refuse(
                "withdraw", "member_words doit être recopié mot pour mot de son message"
            )
        await self._turns.leave(self._desk, self.member, now=self._turn.now)
        self.proposed, self.pending = None, Pending()
        return self._report(
            "withdraw", "profil supprimé",
            "plus personne ne le verra et il ne recevra plus de propositions ; pour "
            "revenir il écrira « rencontre »",
        )

    async def send_sticker(self, sticker_id: str) -> dict[str, Any]:
        if sticker_id not in stickers():
            return self._refuse("send_sticker", "ce sticker n'existe pas")
        self.sticker = sticker_id
        return self._report("send_sticker", "sticker envoyé juste après ta réponse")

    # -- what follows ----------------------------------------------------

    def _still_fits(self) -> str:
        """New criteria: the person proposed still waits when they still fit."""
        other = self.proposed
        if other is None:
            return "personne n'est proposée : appelle next_person pour la suite"
        if self.member.could_meet(other) and wishes_fit(self.member, other)[0]:
            return f"{other.first_name} correspond toujours et attend sa réponse"
        self.proposed, self.pending = None, Pending()
        return f"{other.first_name} ne correspond plus : appelle next_person"

    async def _show(self, proposed: Proposed) -> None:
        other = proposed.person
        self.pending = Pending(
            FlowStep.COLLECT_CHOICE,
            LIKE_KEY,
            {
                PROPOSED_KEY: str(other.profile_id),
                "_score": round(proposed.score, 3),
                "_why": proposed.why,
                PROPOSED_AT: self._turn.now.timestamp(),
            },
        )
        self.proposed = other
        remember_shown(self._turn.session, other)
        await send_card(
            self._desk, self.member.user_id, other, now=self._turn.now,
            language=self._turn.language,
        )

    async def _both_said_yes(self, partner: Profile, tool: str) -> dict[str, Any]:
        turns, turn, desk, member = self._turns, self._turn, self._desk, self.member
        self.outcome = await turns._talk.begin(
            turn, desk, member, partner, prefix="",
            propose=lambda again: turns._propose(turn, desk, member, prefix=again),
        )
        return self._report(
            tool, f"{partner.first_name} et lui se sont dit oui : leur discussion s'ouvre",
            self.outcome.reply_text,
        )

    async def _shown_at_once(self, to: Profile) -> bool:
        """Someone who wrote today, by day. Aimée, silent for two days, got a
        card at 23:54 for each yes, whatever its rating (30 Dec 2026)."""
        now = self._turn.now
        last = (await self._turns._store.last_wrote()).get(to.user_id)
        return by_day(now) and last is not None and now - last < timedelta(hours=24)

    async def _deliver(self, notices: tuple[Notice, ...]) -> None:
        """News for other members, when they are free to hear it: never into a
        talk under way nor while they answer something else."""
        desk, now = self._desk, self._turn.now
        for notice in notices:
            to, about = notice.to, notice.about
            if to.paused or await desk.busy(to.user_id, now=now):
                continue
            if await self._turns._store.open_talk_of(to.profile_id) is not None:
                continue
            writer = self._turns.writer
            if notice.kind == "no_follow_up":
                more = bool(await ranked_for(self._turns._store, to, now=now))
                await writer.tell(
                    desk,
                    to,
                    said.no_follow_up(about, more=more),
                    now=now,
                    names=(about.first_name,),
                )
            elif notice.kind == "proposed":
                if not await self._shown_at_once(to):
                    continue  # the reminders show the best rated first, by day
                steer = Steer(
                    flow=FlowName.DATING_PROFILE,
                    step=FlowStep.COLLECT_CHOICE,
                    question_key=LIKE_KEY,
                    context={PROPOSED_KEY: str(about.profile_id), "_score": 0.0},
                )
                await writer.tell(
                    desk, to, said.proposal(about, "fr"), now=now, card=about, steer=steer
                )
