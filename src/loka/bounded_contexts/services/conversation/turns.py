"""A « Prestation de service » request, led by its agent (decision of 4 Dec 2026).

One model call per message once a request is open (``leads``): the agent reads
the situation, acts through its tools (``actions``) and writes idia's reply.
Without a model, the same tools by rules and a short fallback. Photos are kept
by the code for the designers, whatever the model says. A designer's own thread
(joining, sending his proposals) is ``provider_turns``'.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable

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
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    ConversationSession,
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.payment.application.unlock_contact import UnlockContact
from loka.bounded_contexts.services.conversation.actions import (
    DESIGN,
    ServiceActions,
    request_facts,
)
from loka.bounded_contexts.services.conversation.delivery import deliver
from loka.bounded_contexts.services.conversation.dispatch import PROPOSAL_KEY
from loka.bounded_contexts.services.conversation.place_turns import PLACE_KEY, PlaceTurns
from loka.bounded_contexts.services.conversation.provider_turns import ProviderTurns
from loka.bounded_contexts.services.conversation.spec import SERVICES
from loka.bounded_contexts.services.conversation.website_relay import DEV_KEY
from loka.bounded_contexts.services.conversation.website_turns import WebsiteTurns
from loka.bounded_contexts.services.domain.catalogue import Service
from loka.bounded_contexts.services.domain.design import BRIEFING, CANCELLED, DELIVERED, OPEN
from loka.bounded_contexts.services.domain.preview import PreviewMaker
from loka.bounded_contexts.services.domain.service_agent import (
    ServiceAgent,
    ServiceLine,
    ServiceSituation,
)
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.presentation import fallback
from loka.shared.domain.knowledge.voice import register_of
from loka.shared.domain.pricing import fcfa, service_price
from loka.shared.infrastructure.conversation_log import journal

REQUEST_KEY = SERVICES.question_key("request")
# Without a model, a choice is a bare number: « 2 », « la 3 », « numéro 1 ».
_NUMBER = re.compile(r"^\D{0,12}\b([1-9])\b\D{0,12}$")
# The services whose conversation is built; places comes at step 5.
LED = frozenset({DESIGN})


class ServiceTurns:
    def __init__(
        self,
        store: ServicesStore,
        *,
        unlock: UnlockContact | None,
        agent: ServiceAgent | None,
        thread_of: Callable[[uuid.UUID], Awaitable[list[ServiceLine]]] | None,
        previews: PreviewMaker | None = None,
        places: PlaceTurns | None = None,
        websites: WebsiteTurns | None = None,
    ) -> None:
        self._store = store
        self._unlock = unlock
        self._agent = agent
        self._thread_of = thread_of
        self._providers = ProviderTurns(store, previews, websites.devs if websites else None)
        self._places = places
        self._websites = websites

    async def leads(self, session: ConversationSession, text: str) -> str | None:
        """Once a request is open, every message is the agent's, without a
        reading model: one model call per message (as the matchmaker). A
        designer asked for his proposal is answered by the rules alone."""
        if (
            session.flow is FlowName.PLACE_SEARCH
            and session.context.get("next_question") == PLACE_KEY
            and self._places is not None
            and self._places.conducted
            and text.strip()
        ):
            return "PLACE_SEARCH"
        if session.flow is FlowName.WEBSITE_REQUEST:
            found = self._websites is not None and await self._websites.leads(session, text)
            return "WEBSITE_REQUEST" if found else None
        if (
            session.flow is FlowName.SERVICE_PROVIDER
            and session.context.get("next_question") in (PROPOSAL_KEY, DEV_KEY)
            and session.user_id is not None
            and text.strip()
        ):
            return "SERVICE_PROVIDER" if await self._providers.leads(session.user_id) else None
        if (
            self._agent is None
            or not text.strip()
            or session.flow is not FlowName.SERVICE_REQUEST
            or session.user_id is None
        ):
            return None
        request = await self._store.open_request_of(session.user_id)
        return "SERVICE_REQUEST" if request is not None else None

    async def apply(self, turn: PlugTurn, desk: PlugDesk) -> TurnOutcome:
        if turn.flow is FlowName.SERVICE_PROVIDER:
            return await self._providers.apply(turn, desk)
        if turn.flow is FlowName.WEBSITE_REQUEST:
            if self._websites is None:
                return await self._close(turn, desk, fallback.not_open(turn.language), voiced=True)
            return await self._websites.apply(turn, desk)
        if turn.flow is FlowName.PLACE_SEARCH:
            if self._places is None:
                return await self._close(turn, desk, fallback.not_open(turn.language), voiced=True)
            return await self._places.apply(turn, desk)
        user, lang = turn.session.user_id, turn.language
        request = await self._store.open_request_of(user) if user is not None else None
        if request is None and self._websites is not None and await self._websites.has_open(user):
            # His site's thread, read as a design request: the site leads.
            return await self._websites.apply(turn, desk)
        offered = [s for s in await self._store.services(active_only=True) if s.key in LED]
        if request is None and not any(s.key == DESIGN for s in offered):
            return await self._close(turn, desk, fallback.not_open(lang), voiced=True)
        actions = ServiceActions(self._store, self._unlock, turn, request)
        media = turn.facts.get("media_key")
        photos = await actions.attach(media) if isinstance(media, str) else 0
        text = " ".join((turn.text or "").split())
        if turn.text and turn.text.startswith("("):
            # A media placeholder such as « (photo) », not words.
            text = ""
        reply = None
        if self._agent is not None:
            situation = await self._situation(turn, offered, actions, text, photos)
            reply = await self._agent.conduct(situation, actions)
            if actions.handed_back:
                hand_back()
                reply = None
        journal(
            "service_agent_turn",
            str(user),
            tools=",".join(actions.done) or None,
            refused=",".join(actions.refused) or None,
        )
        said = reply or await self._by_rules(actions, turn, text, photos)
        current = actions.request
        if current is not None and actions.chosen is not None:
            await deliver(self._store, desk, current, now=turn.now)
        if current is None or current.status in (CANCELLED, DELIVERED):
            return await self._close(turn, desk, said, voiced=reply is None)
        await desk.settle(turn, step=FlowStep.COLLECT_FIELD, question_key=REQUEST_KEY)
        return say(said, question=REQUEST_KEY, step=FlowStep.COLLECT_FIELD, voiced=reply is None)

    async def _by_rules(
        self, actions: ServiceActions, turn: PlugTurn, text: str, photos: int
    ) -> str:
        """Without the model: the need is kept as written, nothing else moves."""
        lang = turn.language
        request = actions.request
        need = turn.facts.get("need")
        words = need if isinstance(need, str) and need else text
        if words and (request is None or request.status == BRIEFING):
            known = request.brief if request is not None else ""
            await actions.note_brief(f"{known} {words}".strip())
            request = actions.request
        if request is None:
            return fallback.not_open(lang)
        if photos:
            return fallback.photo_kept(photos, lang)
        number = _NUMBER.match(text)
        if request.status == OPEN and request.proposals and number:
            await actions.choose(int(number.group(1)), text)
            if actions.chosen is not None:
                return fallback.chosen(lang)
        if request.status == BRIEFING:
            return fallback.tell_more(lang)
        return fallback.waiting(lang)

    async def _situation(
        self,
        turn: PlugTurn,
        offered: list[Service],
        actions: ServiceActions,
        text: str,
        photos: int,
    ) -> ServiceSituation:
        thread = await self._thread_of(turn.session.id) if self._thread_of else []
        if thread and thread[-1].speaker == "member" and thread[-1].text.strip() == text:
            thread = thread[:-1]
        said = [line.text for line in thread if line.speaker == "member"] + ([text] if text else [])
        names = {s.key: s.name_fr for s in offered}
        message = text
        if photos:
            message = f"{text} [photo envoyée, gardée pour les designers : {photos} au total]"
        return ServiceSituation(
            offered=[_offer(service) for service in offered],
            request=request_facts(
                actions.request,
                service_name=names.get(actions.request.service_key, "")
                if actions.request
                else "",
            ),
            thread=thread,
            message=message.strip(),
            language=language_of(text, turn.language) if text else turn.language,
            register=register_of(said),
        )

    async def _close(
        self, turn: PlugTurn, desk: PlugDesk, text: str, *, voiced: bool
    ) -> TurnOutcome:
        await desk.settle(turn, step=FlowStep.PUBLISHED, question_key=None)
        return say(text, step=FlowStep.PUBLISHED, voiced=voiced)


def _offer(service: Service) -> str:
    price = service_price(service.key)
    cost = fcfa(price) if price else "gratuit"
    return f"{service.name_fr} : {service.about} — {cost}"
