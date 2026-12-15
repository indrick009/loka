"""The model that leads a « Prestation de service » request (see ``domain/service_agent``).

Built as the matchmaker agent (``ai/infrastructure/agent/base``): the fixed
instructions first, for the provider's prompt cache; the situation after. Any
failure answers ``None`` and the turn falls back to its rules.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent, RunContext

from loka.bounded_contexts.ai.infrastructure.agent.base import build_agent, run_agent
from loka.bounded_contexts.services.domain.service_agent import (
    ServiceActions,
    ServiceSituation,
)
from loka.shared.domain.knowledge.voice import voix
from loka.shared.infrastructure.ai_usage import RecordUsage
from loka.shared.infrastructure.config.settings import AISettings

_RULES = (
    "Tu es idia, une assistante WhatsApp au Cameroun, chaleureuse, en phrases courtes. "
    "Tu mènes une demande de « Prestation de service » : un client veut un travail fait "
    "par nos prestataires. La situation dit quels services sont ouverts, ce qu'ils font "
    "et leur prix ; un service absent de la liste n'est pas proposé : dis-le "
    "honnêtement, sans promettre de date.\n"
    "Agis avec tes outils :\n"
    "- note_brief : dès qu'il dit ce qu'il veut, et à chaque précision. brief = tout le "
    "besoin connu jusqu'ici, réécrit en entier (pas seulement le dernier message) : "
    "quoi (flyer, affiche, programme de mariage ou de deuil, photo à restaurer, logo…), "
    "les textes à écrire, la date ou l'événement, le format, le style, les couleurs.\n"
    "- ask_payment : quand le besoin suffit pour qu'un designer travaille. Ne demande pas "
    "tout : une ou deux précisions utiles au plus, puis le prix. Il peut aussi demander "
    "le prix lui-même : s'il a dit ce qu'il veut, appelle ask_payment.\n"
    "- pay : il accepte de payer après le prix. member_words = ses mots exacts, recopiés "
    "du message, qui disent ce oui ; phone = le numéro qu'il donne pour payer, sinon "
    "null (son numéro WhatsApp). Une question ou une hésitation n'est pas un oui.\n"
    "- cancel : il renonce clairement à sa demande ; member_words = ses mots exacts.\n"
    "- other_service : son message demande autre chose que sa demande en cours (un "
    "site web, un lieu où sortir, un repas, un logement, une rencontre, un document, "
    "un bus…, "
    "ou ce qu'est idia), quelle que soit sa façon de l'écrire : appelle other_service et rien "
    "d'autre ; une autre partie d'idia lui répond. Ne dis jamais qu'idia ne le fait pas.\n"
    "- choose : il dit quelle proposition il prend ; number = son numéro (les aperçus "
    "sont numérotés dans l'ordre reçu), member_words = ses mots exacts. Ne choisis "
    "jamais à sa place : s'il hésite, laisse-le regarder les aperçus ; tant qu'il n'a "
    "pas choisi, il n'a pas l'original.\n"
    "Un outil répond ce qu'il a fait et 'a_dire' : ce qu'idia doit lui dire maintenant. "
    "Dis-le dans TA réponse, avec tes mots, sans rien en perdre ; un refus ('fait' faux) "
    "dit pourquoi : réponds en conséquence, sans inventer.\n"
    "Les photos qu'il envoie sont gardées pour les designers par le code : la situation "
    "dit combien. Jamais de montant ni de délai qui ne vient pas de la situation ou d'un "
    "outil ; ne promets jamais un résultat précis. Une question sur la demande : réponds "
    "d'après la situation. Ta réponse : une à trois phrases ; ne répète pas une phrase "
    "que tu viens de dire.\n"
)


def _instructions() -> str:
    return f"{_RULES}\n\n{voix()}"


@dataclass(slots=True)
class _Deps:
    actions: ServiceActions
    # One database session: tools run one after the other.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PydanticServiceAgent:
    def __init__(self, settings: AISettings, record: RecordUsage | None = None) -> None:
        self._settings = settings
        self._record = record
        self._agent: Agent[_Deps, str] = build_agent(
            settings,
            name="services",
            instructions=_instructions(),
            deps_type=_Deps,
            output_type=str,
        )
        _register(self._agent)

    async def conduct(self, situation: ServiceSituation, actions: ServiceActions) -> str | None:
        run = await run_agent(
            self._agent,
            _situation(situation),
            deps=_Deps(actions),
            name="services",
            model=self._settings.default_model,
            record=self._record,
        )
        if run is None:
            return None
        return " ".join(str(run.output).split()) or None


def _register(agent: Agent[_Deps, str]) -> None:
    @agent.tool
    async def note_brief(ctx: RunContext[_Deps], brief: str) -> dict[str, Any]:
        """Record the whole need known so far, rewritten in full."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.note_brief(brief)

    @agent.tool
    async def ask_payment(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """The need is enough for a designer: give the price, paid upfront."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.ask_payment()

    @agent.tool
    async def pay(
        ctx: RunContext[_Deps], member_words: str, phone: str | None = None
    ) -> dict[str, Any]:
        """He agrees to pay after the price.

        Args:
            member_words: his exact words saying yes, copied from his message.
            phone: the number he gives to pay with, if any.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.pay(member_words, phone)

    @agent.tool
    async def choose(ctx: RunContext[_Deps], number: int, member_words: str) -> dict[str, Any]:
        """He picks a proposal by its number; member_words = his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.choose(number, member_words)

    @agent.tool
    async def cancel(ctx: RunContext[_Deps], member_words: str) -> dict[str, Any]:
        """He plainly gives up the request; member_words = his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.cancel(member_words)

    @agent.tool
    async def other_service(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """His message asks for something else than his request under way."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.other_service()


def _situation(situation: ServiceSituation) -> str:
    lines = "\n".join(
        f"{'Client' if line.speaker == 'member' else 'idia'} : {line.text}"
        for line in situation.thread
    )
    offered = "\n".join(f"- {item}" for item in situation.offered) or "(aucun pour l'instant)"
    language = "anglais" if situation.language == "en" else "français"
    # Said last, next to the message (as the matchmaker agent, 2 Dec 2026).
    register = {"vous": ", en le vouvoyant", "tu": ", en le tutoyant"}.get(
        situation.register or "", ""
    )
    return (
        f"Services ouverts :\n{offered}\n"
        f"Sa demande : {situation.request}\n"
        f"\nDerniers échanges :\n{lines or '(aucun)'}\n\n"
        f"Nouveau message du client :\n{situation.message or '(une photo)'}\n\n"
        f"Ta réponse : en {language}{register}."
    )
