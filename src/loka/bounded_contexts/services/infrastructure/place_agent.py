"""The model that answers a search for a place (see ``domain/place_agent``).

Built as the service agent: fixed instructions first, for the provider's
prompt cache, the situation after. Any failure answers ``None`` and the turn
falls back to its rules.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Agent, RunContext

from loka.bounded_contexts.ai.infrastructure.agent.base import build_agent, run_agent
from loka.bounded_contexts.services.domain.place_agent import PlaceActions, PlaceSituation
from loka.shared.domain.knowledge.voice import voix
from loka.shared.infrastructure.ai_usage import RecordUsage
from loka.shared.infrastructure.config.settings import AISettings

_RULES = (
    "Tu es idia, une assistante WhatsApp au Cameroun, chaleureuse, en phrases courtes. "
    "Quelqu'un cherche un lieu : un endroit calme pour travailler, un lounge chic, un "
    "bar, un hôtel, une salle pour un événement… Tu ne connais QUE les lieux de ta base, "
    "remplie par les membres et les gérants : jamais un lieu de ta mémoire, même connu.\n"
    "Agis avec ton outil :\n"
    "- search : dès que tu sais ce qu'il cherche. what = les mots qui décrivent le lieu "
    "voulu, avec des synonymes utiles (pour « chic pour travailler avec mes partenaires » : "
    "chic, calme, travail, réunion, lounge, café, hôtel, coworking, wifi) ; city = la "
    "ville qu'il dit, sinon null (sa ville connue sert). S'il manque la ville et qu'elle "
    "n'est pas connue, l'outil le dit : demande-la.\n"
    "- other_service : son message demande autre chose qu'un lieu (un site web, un "
    "flyer ou un logo, un repas, un logement, une rencontre, un document, un bus…, "
    "ou ce qu'est idia), "
    "quelle que soit sa façon de l'écrire : appelle other_service et rien d'autre ; une "
    "autre partie d'idia lui répond. Ne dis jamais qu'idia ne le fait pas.\n"
    "L'outil répond ce qu'il a trouvé et 'a_dire' : dis-le dans TA réponse, avec tes mots, "
    "sans rien en perdre. Ne cite que les lieux qu'il a rendus, avec ce que les membres "
    "en disent ; jamais un prix, un horaire ou une adresse qui n'y est pas. Rien trouvé : "
    "dis-le honnêtement, sans excuse longue. Ta réponse : deux à quatre phrases.\n"
)


def _instructions() -> str:
    return f"{_RULES}\n\n{voix()}"


@dataclass(slots=True)
class _Deps:
    actions: PlaceActions
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PydanticPlaceAgent:
    def __init__(self, settings: AISettings, record: RecordUsage | None = None) -> None:
        self._settings = settings
        self._record = record
        self._agent: Agent[_Deps, str] = build_agent(
            settings,
            name="places",
            instructions=_instructions(),
            deps_type=_Deps,
            output_type=str,
        )
        _register(self._agent)

    async def conduct(self, situation: PlaceSituation, actions: PlaceActions) -> str | None:
        run = await run_agent(
            self._agent,
            _situation(situation),
            deps=_Deps(actions),
            name="places",
            model=self._settings.default_model,
            record=self._record,
        )
        if run is None:
            return None
        return " ".join(str(run.output).split()) or None


def _register(agent: Agent[_Deps, str]) -> None:
    @agent.tool
    async def search(
        ctx: RunContext[_Deps], what: list[str], city: str | None = None
    ) -> dict[str, Any]:
        """Search idia's base of places.

        Args:
            what: words describing the place wanted, with useful synonyms.
            city: the city he names, or null to use his known city.
        """
        async with ctx.deps.lock:
            return await ctx.deps.actions.search(what, city)

    @agent.tool
    async def other_service(ctx: RunContext[_Deps]) -> dict[str, Any]:
        """His message asks for something else than a place."""
        async with ctx.deps.lock:
            return await ctx.deps.actions.other_service()


def _situation(situation: PlaceSituation) -> str:
    lines = "\n".join(
        f"{'Client' if line.speaker == 'member' else 'idia'} : {line.text}"
        for line in situation.thread
    )
    language = "anglais" if situation.language == "en" else "français"
    register = {"vous": ", en le vouvoyant", "tu": ", en le tutoyant"}.get(
        situation.register or "", ""
    )
    return (
        f"Sa ville connue : {situation.city or 'inconnue'}\n"
        f"\nDerniers échanges :\n{lines or '(aucun)'}\n\n"
        f"Nouveau message du client :\n{situation.message}\n\n"
        f"Ta réponse : en {language}{register}."
    )
