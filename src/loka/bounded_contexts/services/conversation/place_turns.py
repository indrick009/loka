"""A search for a place, answered by its agent (decision of 4 Dec 2026, step 5).

One model call per message while the search is open (``ServiceTurns.leads``):
the agent searches idia's own base and says what it found — or, honestly,
that it has nothing yet — and invites the member to share a place. Without a
model, the same search by rules and a short answer.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from loka.bounded_contexts.conversation.application.plugs.forms import say
from loka.bounded_contexts.conversation.application.plugs.turn import (
    PlugDesk,
    PlugTurn,
    hand_back,
)
from loka.bounded_contexts.conversation.application.services.message_language import language_of
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowStep
from loka.bounded_contexts.services.conversation.place_actions import PlaceActions
from loka.bounded_contexts.services.conversation.spec import SERVICES
from loka.bounded_contexts.services.domain.place_agent import PlaceAgent, PlaceSituation
from loka.bounded_contexts.services.domain.place_store import PlacesStore
from loka.bounded_contexts.services.domain.service_agent import ServiceLine
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.presentation import fallback, place_texts
from loka.shared.domain.knowledge.voice import register_of
from loka.shared.infrastructure.conversation_log import journal

PLACE_KEY = SERVICES.question_key("place")
PLACES = "places"


class PlaceTurns:
    def __init__(
        self,
        services: ServicesStore,
        places: PlacesStore,
        *,
        agent: PlaceAgent | None,
        thread_of: Callable[[uuid.UUID], Awaitable[list[ServiceLine]]] | None,
    ) -> None:
        self._services = services
        self._places = places
        self._agent = agent
        self._thread_of = thread_of

    @property
    def conducted(self) -> bool:
        return self._agent is not None

    async def apply(self, turn: PlugTurn, desk: PlugDesk) -> TurnOutcome:
        lang = turn.language
        service = await self._services.service(PLACES)
        if service is None or not service.active:
            await desk.settle(turn, step=FlowStep.PUBLISHED, question_key=None)
            return say(fallback.not_open(lang), step=FlowStep.PUBLISHED)
        text = " ".join((turn.text or "").split())
        actions = PlaceActions(self._places, known_city=_city(turn.known))
        reply = None
        if self._agent is not None and text:
            reply = await self._agent.conduct(await self._situation(turn, text), actions)
            if actions.handed_back:
                hand_back()
                reply = None
        voiced = True
        if reply is None:
            reply, voiced = await self._by_rules(turn, actions, text)
        journal(
            "place_search",
            str(turn.session.user_id),
            city=actions.city,
            found=len(actions.found) if actions.found is not None else None,
            refused=",".join(actions.refused) or None,
        )
        await desk.settle(turn, step=FlowStep.COLLECT_FIELD, question_key=PLACE_KEY)
        return say(reply, question=PLACE_KEY, step=FlowStep.COLLECT_FIELD, voiced=voiced)

    async def _by_rules(
        self, turn: PlugTurn, actions: PlaceActions, text: str
    ) -> tuple[str, bool]:
        lang = turn.language
        need = turn.facts.get("place_need")
        words = need if isinstance(need, str) and need else text
        city = turn.facts.get("place")
        named = city.get("city") if isinstance(city, dict) else None
        await actions.search([words], named if isinstance(named, str) else None)
        if actions.found is None:
            return place_texts.ask_city_or_need(lang), True
        if not actions.found:
            return place_texts.nothing_yet(actions.city or "", lang), True
        # A list of names goes out exactly (skill ``kora-ai-decides``).
        return place_texts.found(actions.found, lang), False

    async def _situation(self, turn: PlugTurn, text: str) -> PlaceSituation:
        thread = await self._thread_of(turn.session.id) if self._thread_of else []
        if thread and thread[-1].speaker == "member" and thread[-1].text.strip() == text:
            thread = thread[:-1]
        said = [line.text for line in thread if line.speaker == "member"] + [text]
        return PlaceSituation(
            city=_city(turn.known),
            thread=thread,
            message=text,
            language=language_of(text, turn.language),
            register=register_of(said),
        )


def _city(known: dict[str, Any]) -> str | None:
    place = known.get("place")
    city = place.get("city") if isinstance(place, dict) else None
    return city if isinstance(city, str) and city else None
