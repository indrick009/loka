"""A website request, led by its agent (decision of 13 Dec 2026).

One model call per message once a request is open (``leads``): the agent reads
the situation, acts through its tools and writes idia's reply. What its tools
decided to send — the brief to the developers, the client's words to his
developer — goes out after the reply. Files are kept by the code. Without a
model, the need is kept as written and nothing else moves.
"""

from __future__ import annotations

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
from loka.bounded_contexts.services.conversation.website_actions import (
    TALKING,
    WebsiteActions,
    website_facts,
)
from loka.bounded_contexts.services.conversation.website_dev_turns import WebsiteDevTurns
from loka.bounded_contexts.services.conversation.website_relay import (
    WEBSITE_KEY,
    send_to_devs,
    tell_dev,
)
from loka.bounded_contexts.services.domain.service_agent import ServiceLine, ServiceSituation
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.domain.website import (
    BRIEFING,
    CANCELLED,
    DELIVERED,
    WEBSITE,
)
from loka.bounded_contexts.services.domain.website_agent import WebsiteAgent
from loka.bounded_contexts.services.domain.website_store import WebsiteStore
from loka.bounded_contexts.services.presentation import fallback
from loka.bounded_contexts.services.presentation import website_texts as texts
from loka.shared.domain.knowledge.voice import register_of
from loka.shared.infrastructure.conversation_log import journal


class WebsiteTurns:
    def __init__(
        self,
        websites: WebsiteStore,
        services: ServicesStore,
        *,
        unlock: UnlockContact | None,
        agent: WebsiteAgent | None,
        thread_of: Callable[[uuid.UUID], Awaitable[list[ServiceLine]]] | None,
    ) -> None:
        self._websites = websites
        self._services = services
        self._unlock = unlock
        self._agent = agent
        self._thread_of = thread_of
        # A developer's own thread (quotes, the site, his questions).
        self.devs = WebsiteDevTurns(services, websites)

    async def leads(self, session: ConversationSession, text: str) -> bool:
        """Once a request is open, every message is the agent's: one call each."""
        if (
            self._agent is None
            or not text.strip()
            or session.flow is not FlowName.WEBSITE_REQUEST
            or session.user_id is None
        ):
            return False
        return await self._websites.open_website_of(session.user_id) is not None

    async def has_open(self, user_id: uuid.UUID | None) -> bool:
        return user_id is not None and await self._websites.open_website_of(user_id) is not None

    async def apply(self, turn: PlugTurn, desk: PlugDesk) -> TurnOutcome:
        user, lang = turn.session.user_id, turn.language
        request = await self._websites.open_website_of(user) if user is not None else None
        service = await self._services.service(WEBSITE)
        if request is None and (service is None or not service.active):
            return await self._close(turn, desk, fallback.not_open(lang), voiced=True)
        actions = WebsiteActions(self._websites, self._services, self._unlock, turn, request)
        media = turn.facts.get("media_key")
        files = await actions.attach(media) if isinstance(media, str) else 0
        text = " ".join((turn.text or "").split())
        if turn.text and turn.text.startswith("("):
            text = ""
        reply = None
        if self._agent is not None:
            situation = await self._situation(turn, actions, text, files)
            reply = await self._agent.conduct(situation, actions)
            if actions.handed_back:
                hand_back()
                reply = None
        journal(
            "website_agent_turn",
            str(user),
            tools=",".join(actions.done) or None,
            refused=",".join(actions.refused) or None,
        )
        said = reply or await self._by_rules(actions, turn, text, files)
        await self._send(actions, desk, turn, media if files and isinstance(media, str) else None)
        current = actions.request
        if current is None or current.status in (CANCELLED, DELIVERED):
            return await self._close(turn, desk, said, voiced=reply is None)
        await desk.settle(turn, step=FlowStep.COLLECT_FIELD, question_key=WEBSITE_KEY)
        return say(said, question=WEBSITE_KEY, step=FlowStep.COLLECT_FIELD, voiced=reply is None)

    async def _send(
        self, actions: WebsiteActions, desk: PlugDesk, turn: PlugTurn, media: str | None
    ) -> None:
        """What the tools decided, after the reply: the brief, the client's words."""
        current = actions.request
        if current is None:
            return
        if actions.submitted:
            await send_to_devs(self._services, desk, current, now=turn.now)
        for words in actions.relayed:
            await tell_dev(
                self._services,
                desk,
                current,
                texts.client_said(current, words),
                now=turn.now,
                voiced=False,
            )
        if media and current.status in TALKING and current.dev_id:
            # A file sent once a developer is on the site goes to him too.
            dev = await self._services.provider(current.dev_id)
            if dev is not None:
                await desk.notify(
                    dev.user_id,
                    texts.client_said(current, "(fichier)"),
                    now=turn.now,
                    media_object_key=media,
                    voiced=False,
                )

    async def _by_rules(
        self, actions: WebsiteActions, turn: PlugTurn, text: str, files: int
    ) -> str:
        request = actions.request
        need = turn.facts.get("need")
        words = need if isinstance(need, str) and need else text
        if words and (request is None or request.status == BRIEFING):
            known = request.brief if request is not None else ""
            await actions.note_brief(f"{known} {words}".strip())
            request = actions.request
        if request is None:
            return fallback.not_open(turn.language)
        if files:
            return texts.file_kept(files)
        if request.status == BRIEFING:
            return texts.tell_more()
        return texts.waiting(request)

    async def _situation(
        self, turn: PlugTurn, actions: WebsiteActions, text: str, files: int
    ) -> ServiceSituation:
        thread = await self._thread_of(turn.session.id) if self._thread_of else []
        if thread and thread[-1].speaker == "member" and thread[-1].text.strip() == text:
            thread = thread[:-1]
        said = [line.text for line in thread if line.speaker == "member"] + ([text] if text else [])
        message = text
        if files:
            message = f"{text} [fichier envoyé, gardé pour le développeur : {files} au total]"
        return ServiceSituation(
            offered=[],
            request=website_facts(actions.request),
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
