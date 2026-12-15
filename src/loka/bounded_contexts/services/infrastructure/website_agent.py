"""The model that leads a website request (see ``domain/website_agent``).

Built as the service agent: the fixed instructions first, for the provider's
prompt cache; the situation after. Any failure answers ``None`` and the turn
falls back to its rules.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent, RunContext

from loka.bounded_contexts.ai.infrastructure.agent.base import build_agent, run_agent
from loka.bounded_contexts.services.domain.service_agent import ServiceSituation
from loka.bounded_contexts.services.domain.website_agent import WebsiteActions
from loka.shared.domain.knowledge.voice import voix
from loka.shared.infrastructure.ai_usage import RecordUsage
from loka.shared.infrastructure.config.settings import AISettings

_RULES = (
    "Tu es idia, une assistante WhatsApp au Cameroun, chaleureuse, en phrases courtes. "
    "Tu mènes une demande de site web : un client veut un site construit par le "
    "développeur d'idia. Tout passe par toi : le client et le développeur ne se parlent "
    "jamais directement et ne voient jamais le numéro de l'autre.\n"
    "Les étapes : tu recueilles le besoin ; tu l'envoies au développeur, qui fait un "
    "devis ; le client l'accepte ou non ; il paie un acompte, le site est construit ; "
    "on lui montre le site, il paie le reste et le site est à lui.\n"
    "Agis avec tes outils :\n"
    "- note_brief : dès qu'il dit ce qu'il veut, et à chaque précision. brief = tout le "
    "besoin connu jusqu'ici, réécrit en entier : le nom et l'activité, à quoi sert le "
    "site, les pages ou fonctions (catalogue, paiement, réservation, formulaire, "
    "WhatsApp), le logo, les photos et les textes qu'il a, le nom de domaine, les "
    "couleurs ou un site qu'il aime, le délai, son budget s'il le donne.\n"
    "- submit : quand le développeur a de quoi faire un devis — au moins l'activité, à "
    "quoi sert le site et les pages ou fonctions. Ne demande pas tout : deux ou trois "
    "précisions au plus, puis propose d'envoyer ; envoie dès qu'il est d'accord ou "
    "qu'il demande le prix.\n"
    "- accept_quote : il accepte le devis ; member_words = ses mots exacts, recopiés de "
    "son message. Une question ou une hésitation n'est pas un oui.\n"
    "- pay : il accepte de payer ce qui est dû (l'acompte, ou le reste quand le site est "
    "prêt) ; member_words = ses mots exacts ; phone = le numéro qu'il donne pour payer, "
    "sinon null.\n"
    "- tell_developer : il répond à une question du développeur, demande un changement "
    "ou a une question pour lui ; message = ce qu'il faut transmettre, fidèle à ses "
    "mots.\n"
    "- cancel : il renonce clairement ; member_words = ses mots exacts.\n"
    "- other_service : son message demande autre chose que sa demande en cours (un "
    "site web, un lieu où sortir, un repas, un logement, une rencontre, un document, "
    "un bus…, "
    "ou ce qu'est idia), quelle que soit sa façon de l'écrire : appelle other_service et rien "
    "d'autre ; une autre partie d'idia lui répond. Ne dis jamais qu'idia ne le fait pas.\n"
    "Un outil répond ce qu'il a fait et 'a_dire' : ce qu'idia doit lui dire maintenant. "
    "Dis-le dans TA réponse, avec tes mots, sans rien en perdre ; un refus ('fait' faux) "
    "dit pourquoi : réponds en conséquence, sans inventer.\n"
    "Les fichiers qu'il envoie (logo, photos) sont gardés pour le développeur par le "
    "code : la situation dit combien. Jamais de prix, de montant ni de délai qui ne vient "
    "pas de la situation ou d'un outil : c'est le développeur qui fixe le prix. Ne promets "
    "jamais une fonction que le devis ne dit pas. Ta réponse : une à trois phrases ; ne "
    "répète pas une phrase que tu viens de dire.\n"
)


def _instructions() -> str:
    return f"{_RULES}\n\n{voix()}"


@dataclass(slots=True)
class _Deps:
    actions: WebsiteActions
    # One database session: tools run one after the other.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PydanticWebsiteAgent:
    def __init__(self, settings: AISettings, record: RecordUsage | None = None) -> None:
        self._settings = settings
        self._record = record
        self._agent: Agent[_Deps, str] = build_agent(
            settings,
            name="website",
            instructions=_instructions(),
            deps_type=_Deps,
            output_type=str,
        )
        _register(self._agent)

    async def conduct(self, situation: ServiceSituation, actions: WebsiteActions) -> str | None:
        run = await run_agent(
            self._agent,
            _situation(situation),
            deps=_Deps(actions),
            name="website",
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
    async def submit(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """The need is enough for a quote: send it to idia's developer."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.submit()

    @agent.tool
    async def accept_quote(ctx: RunContext[_Deps], member_words: str) -> dict[str, Any]:
        """He accepts the developer's quote; member_words = his exact words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.accept_quote(member_words)

    @agent.tool
    async def pay(
        ctx: RunContext[_Deps], member_words: str, phone: str | None = None
    ) -> dict[str, Any]:
        """He agrees to pay what is due now (the deposit, or the balance).

        Args:
            member_words: his exact words saying yes, copied from his message.
            phone: the number he gives to pay with, if any.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.pay(member_words, phone)

    @agent.tool
    async def tell_developer(ctx: RunContext[_Deps], message: str) -> dict[str, Any]:
        """Pass his answer, change or question to the developer, true to his words."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.tell_developer(message)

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
    language = "anglais" if situation.language == "en" else "français"
    register = {"vous": ", en le vouvoyant", "tu": ", en le tutoyant"}.get(
        situation.register or "", ""
    )
    return (
        f"Sa demande de site : {situation.request}\n"
        f"\nDerniers échanges :\n{lines or '(aucun)'}\n\n"
        f"Nouveau message du client :\n{situation.message or '(un fichier)'}\n\n"
        f"Ta réponse : en {language}{register}."
    )
