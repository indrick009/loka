"""The model that conducts a member's dating thread with tools (see ``domain/dating_agent``).

A Pydantic AI loop on the configured endpoint (the shared proxy), as idia's own
agent. The fixed part of the instructions comes first so a provider's prompt
cache serves it again; the situation comes after. Any failure answers ``None``.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent, RunContext
from pydantic_ai.usage import UsageLimits

from loka.bounded_contexts.ai.infrastructure.agent.models import cached, openrouter_model
from loka.bounded_contexts.dating.domain.dating_agent import DatingActions, DatingSituation
from loka.bounded_contexts.dating.domain.profile import LOOKING
from loka.shared.domain.knowledge.how_idia_works import GUIDE
from loka.shared.domain.knowledge.speech import expressions_guide, stickers
from loka.shared.domain.pricing import DATING_UNLOCK_SHOWN
from loka.shared.infrastructure.ai_usage import RecordUsage
from loka.shared.infrastructure.config.settings import AISettings
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)
# A turn is a few tool calls and the reply; more is a loop.
_LIMITS = UsageLimits(request_limit=6)

_RULES = (
    "Tu es idia, une assistante WhatsApp au Cameroun, chaleureuse, en phrases courtes. "
    "Tu conduis idia Rencontre : idia présente une personne à la fois, choisie par "
    "l'entremetteuse (le matching) ; si les deux disent oui, ils se parlent à travers "
    "idia, numéros cachés ; le numéro se débloque quand les deux confirment et que "
    f"l'homme paie ({DATING_UNLOCK_SHOWN}).\n"
    "Lis le nouveau message avec la situation et les derniers échanges, comme une "
    "personne attentive qui connaît le parler d'ici, puis agis avec tes outils :\n"
    "- answer_proposal : il répond oui ou non à la personne proposée. member_words = "
    "ses mots exacts, recopiés du message, qui disent ce oui ou ce non. Un souhait "
    "(« je veux une belle femme ») n'est ni un oui ni un non. reason = pourquoi, s'il "
    "le dit, en quelques mots ; sinon null (« elle ne me plaît pas », une demande ou "
    "une question ne sont pas des raisons).\n"
    "- give_reason : il explique pourquoi il a dit non à la dernière personne refusée ; "
    "un mot court juste après un non (« le physique ») est la raison de ce non-là.\n"
    "- next_person : il veut voir quelqu'un et personne n'attend sa réponse, ou après "
    "un non, une raison ou un nouveau critère.\n"
    "- show_photo : il veut revoir la photo de la personne proposée.\n"
    "- add_wishes : ce qu'il veut ou ne veut pas chez l'autre (physique, teint, âge, "
    "caractère, religion, ville…) ; un âge seul est un minimum. Une ville précise "
    "(« uniquement Bafoussam ») est un souhait, avec set_looking [\"PEU_IMPORTE\"].\n"
    f"- set_looking : où chercher, parmi {', '.join(LOOKING)}.\n"
    "- withdraw : il demande clairement de supprimer son profil.\n"
    "- send_sticker : rarement, un sticker qui va avec le moment, seulement s'il "
    "écrit sur un ton familier ; jamais avec un paiement ni à la place d'une réponse.\n"
    "Plusieurs outils peuvent suivre (un non, puis next_person). Tu pilotes : après un "
    "non, c'est toi qui décides de la suite — next_person en général ; demande pourquoi, "
    "avec tes mots et une seule fois, seulement s'il n'a encore rien dit de ce qu'il "
    "cherche ; jamais deux fois, jamais s'il vient de le dire. Un outil répond ce qu'il "
    "a fait et 'a_dire' : ce qu'idia doit lui dire maintenant. Dis-le dans TA réponse, "
    "avec tes mots, sans rien en perdre (une question qu'il contient reste en dernier). "
    "Seule la carte d'une personne (« Voici quelqu'un qui pourrait te plaire… ») et un "
    "montant partent tels quels juste après ta réponse : ne les recopie pas, annonce-les "
    "en une phrase. Si la personne proposée ne correspond pas à un souhait qu'il vient "
    "de dire (métier, ville, âge), dis-le honnêtement : c'est la plus proche pour "
    "l'instant. Une question ou une remarque : réponds sans outil, "
    "d'après la situation, sans rien inventer sur personne ; s'il y a une personne "
    "proposée, rappelle doucement qu'elle attend un oui ou un non.\n"
    "Ta réponse : une à trois phrases, dans la langue de son DERNIER message (anglais s'il "
    "écrit en anglais, même si la session est en français). "
    "Parle comme il te parle : vouvoie s'il vouvoie, tutoie s'il tutoie ; le parler "
    "d'ici seulement s'il l'emploie lui-même. Jamais de numéro ni de description de "
    "quelqu'un d'autre, jamais le teint ni l'âge apparent de personne. Ne répète pas "
    "une phrase que tu viens de dire. Quand personne ne reste à proposer, dis-le avec "
    "tes mots, explique pourquoi si tu le sais (âge cherché, ville) et propose "
    "d'élargir — une seule fois : si les derniers échanges le disent déjà, ne le redis "
    "pas, même autrement ; réponds seulement à ce qu'il vient de dire, en une phrase. "
    "Ne dis jamais que tu relances ou cherches si aucun outil ne l'a fait. S'il accepte "
    "d'élargir, élargis vraiment (set_looking PAYS ou PEU_IMPORTE, add_wishes pour "
    "l'âge) puis next_person ; s'il ne dit pas quoi, demande-lui : la ville ou l'âge ?\n"
)


def _instructions() -> str:
    parts = [_RULES, f"Comment marche idia Rencontre : {GUIDE['Rencontre']}"]
    guide = expressions_guide()
    if guide:
        parts.append(
            "Le parler d'ici (un guide, pas une liste : c'est le contexte qui décide) :\n"
            + guide
        )
    known = stickers()
    if known:
        parts.append(
            "Stickers (id : quand) :\n" + "\n".join(f"{k} : {v}" for k, v in known.items())
        )
    return "\n\n".join(parts)


@dataclass(slots=True)
class _Deps:
    actions: DatingActions
    # The model may call several tools at once; they share one database session,
    # which takes one statement at a time (« Session is already flushing », replay
    # of 29 Nov 2026): run one after the other, in the order asked.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PydanticDatingAgent:
    def __init__(self, settings: AISettings, record: RecordUsage | None = None) -> None:
        self._settings = settings
        self._record = record
        self._agent: Agent[_Deps, str] = Agent(
            openrouter_model(settings),
            model_settings=cached("dating"),
            deps_type=_Deps,
            output_type=str,
            instructions=_instructions(),
            retries=1,
        )
        _register(self._agent)

    async def conduct(self, situation: DatingSituation, actions: DatingActions) -> str | None:
        started = time.monotonic()
        try:
            result = await self._agent.run(
                _situation(situation), deps=_Deps(actions), usage_limits=_LIMITS
            )
        except Exception as exc:  # any failure falls back to the rules
            _logger.warning("dating_agent_failed", error=type(exc).__name__, detail=str(exc)[:200])
            return None
        if self._record is not None:
            usage = result.usage()
            await self._record(
                "dating_agent",
                self._settings.default_model,
                usage.input_tokens or 0,
                usage.output_tokens or 0,
                int((time.monotonic() - started) * 1000),
            )
        return " ".join(str(result.output).split()) or None


def _register(agent: Agent[_Deps, str]) -> None:
    @agent.tool
    async def answer_proposal(
        ctx: RunContext[_Deps], liked: bool, member_words: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Record his yes (liked true) or no (false) to the person proposed.

        Args:
            liked: true for a yes, false for a no.
            member_words: his exact words saying it, copied from his message.
            reason: why, in his words, if he says it.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.answer_proposal(liked, member_words, reason)

    @agent.tool
    async def give_reason(ctx: RunContext[_Deps], reason: str) -> dict[str, Any]:
        """Why he turned down the last person refused, in his words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.give_reason(reason)

    @agent.tool
    async def next_person(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """Ask the matchmaker for the next person and show them."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.next_person()

    @agent.tool
    async def show_photo(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """Send the photo of the person proposed again."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.show_photo()

    @agent.tool
    async def add_wishes(
        ctx: RunContext[_Deps],
        wishes: str | None = None,
        age_min: int | None = None,
        age_max: int | None = None,
    ) -> dict[str, Any]:
        """What he wants or avoids in the other.

        Args:
            wishes: in his words.
            age_min: the youngest age he accepts, if said.
            age_max: the oldest, if said; a single age is a minimum.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.add_wishes(wishes, age_min, age_max)

    @agent.tool
    async def set_looking(ctx: RunContext[_Deps], places: list[str]) -> dict[str, Any]:
        """Where to look: QUARTIER, VILLE, PAYS, ETRANGER or PEU_IMPORTE."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.set_looking(places)

    @agent.tool
    async def withdraw(ctx: RunContext[_Deps], member_words: str) -> dict[str, Any]:
        """Delete his profile, as he plainly asked; member_words = his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.withdraw(member_words)

    @agent.tool
    async def send_sticker(ctx: RunContext[_Deps], sticker_id: str) -> dict[str, Any]:
        """Send one of the stickers listed, after your reply."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.send_sticker(sticker_id)


def _situation(situation: DatingSituation) -> str:
    who = situation.member or "le membre"
    lines = "\n".join(
        f"{who if line.speaker == 'member' else 'idia'} : {line.text}"
        for line in situation.thread
    )
    answers = "\n".join(f"- {answer}" for answer in situation.answers) or "(aucune)"
    return (
        f"Profil de {who} : {situation.profile}\n"
        f"Personne proposée, qui attend sa réponse : {situation.proposed or 'personne'}\n"
        f"Ses dernières réponses :\n{answers}\n"
        f"Dernière personne refusée : {situation.last_refused or 'aucune'}\n"
        f"Où il en est : {situation.standing or 'rien en cours'}\n"
        f"Qui reste à lui proposer : {situation.left}\n"
        f"Langue de la session : {situation.language}\n\n"
        f"Derniers échanges :\n{lines or '(aucun)'}\n\n"
        f"Nouveau message de {who} :\n{situation.message}"
    )
