"""A designer's side of « Prestation de service » (decision of 4 Dec 2026, step 3).

He joins (waiting for the owner, who lets each provider in: providers receive
the clients' briefs and photos), then answers the requests sent to him with a
file: an image or a PDF. The code decides which request the file answers and
whether it is still taken; the voice says it in his register. One proposal per
provider and request, at most four, within the 24 hours after the payment.
"""

from __future__ import annotations

import re
import uuid

from loka.bounded_contexts.conversation.application.plugs.forms import say
from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowStep
from loka.bounded_contexts.services.conversation.actions import DESIGN
from loka.bounded_contexts.services.conversation.delivery import show_proposal
from loka.bounded_contexts.services.conversation.dispatch import ANSWERING_KEY, PROPOSAL_KEY
from loka.bounded_contexts.services.conversation.website_dev_turns import WebsiteDevTurns
from loka.bounded_contexts.services.domain.design import DesignRequest, Provider
from loka.bounded_contexts.services.domain.preview import PreviewMaker
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.domain.website import WEBSITE
from loka.bounded_contexts.services.presentation import provider_texts as texts
from loka.shared.domain.pricing import PROVIDER_SHARE_PERCENT
from loka.shared.infrastructure.conversation_log import journal

# « D-3F9A », « d3f9a », « D 3F9A » in a caption.
_REFERENCE = re.compile(r"\bD[- ]?([0-9A-F]{4})\b", re.IGNORECASE)
# A web developer says so in his own words, when the reading model did not.
_DEVELOPER = re.compile(r"\b(d[ée]velopp|dev\b|site|web)", re.IGNORECASE)
# What a provider may send as a proposal; a picture sent as a file is an IMAGE
# already (``receive_inbound_message``), so a DOCUMENT here is a PDF.
FILE_KINDS = frozenset({"IMAGE", "DOCUMENT"})


def reference_in(text: str | None) -> str | None:
    found = _REFERENCE.search(text or "")
    return f"D-{found.group(1).upper()}" if found else None


class ProviderTurns:
    def __init__(
        self,
        store: ServicesStore,
        previews: PreviewMaker | None = None,
        websites: WebsiteDevTurns | None = None,
    ) -> None:
        self._store = store
        self._previews = previews
        self._websites = websites

    async def leads(self, user_id: uuid.UUID) -> bool:
        """His words on a request go straight to these rules, no reading model."""
        provider = await self._store.provider_of(user_id)
        return provider is not None and provider.active

    async def apply(self, turn: PlugTurn, desk: PlugDesk) -> TurnOutcome:
        user, lang = turn.session.user_id, turn.language
        if user is None:
            return await self._close(turn, desk, texts.nothing_to_answer(lang))
        provider = await self._store.provider_of(user)
        if provider is None:
            return await self._join(turn, desk, user)
        if not provider.active:
            return await self._close(turn, desk, texts.waiting_approval(lang))
        if self._websites is not None and await self._websites.claims(turn, provider):
            return await self._websites.apply(turn, desk, provider)
        media = turn.facts.get("media_key")
        if not isinstance(media, str) or not media:
            return await self._status(turn, desk, provider)
        if str(turn.facts.get("media_kind") or "") not in FILE_KINDS:
            return await self._ask(turn, desk, texts.not_a_file(lang))
        return await self._receive(turn, desk, provider, media)

    async def _receive(
        self, turn: PlugTurn, desk: PlugDesk, provider: Provider, media: str
    ) -> TurnOutcome:
        lang = turn.language
        open_ = await self._open_for(provider, turn)
        unanswered = [r for r in open_ if not r.answered_by(provider.provider_id)]
        named = reference_in(turn.text)
        if named is not None:
            target = next((r for r in open_ if r.reference == named), None)
            if target is None:
                # Closed, or mistyped: he may send it again for one still open.
                finish = self._ask if unanswered else self._close
                return await finish(turn, desk, texts.closed(named, lang))
            if target.answered_by(provider.provider_id):
                return await self._close(turn, desk, texts.already_sent(named, lang))
        else:
            steered = turn.session.context.get(ANSWERING_KEY)
            target = next((r for r in unanswered if str(r.request_id) == steered), None)
            if target is None and len(unanswered) > 1:
                return await self._ask(
                    turn, desk, texts.which_request([r.reference for r in unanswered], lang)
                )
            if target is None and unanswered:
                target = unanswered[0]
        if target is None:
            return await self._close(turn, desk, texts.nothing_to_answer(lang))
        preview = None
        if self._previews is not None:
            preview = await self._previews.make(media, request_id=target.request_id)
            if preview is None:
                return await self._ask(turn, desk, texts.unreadable(lang))
        proposal = target.receive(
            provider.provider_id, original_key=media, preview_key=preview, now=turn.now
        )
        await self._store.save_request(target)
        await show_proposal(desk, target, proposal, now=turn.now)
        journal(
            "service_proposal",
            str(provider.user_id),
            request=target.reference,
            proposals=len(target.proposals),
        )
        left = [r for r in unanswered if r.request_id != target.request_id]
        if left:
            return await self._ask(turn, desk, texts.received(target.reference, lang))
        return await self._close(turn, desk, texts.received(target.reference, lang))

    async def _status(self, turn: PlugTurn, desk: PlugDesk, provider: Provider) -> TurnOutcome:
        """Words without a file: what is open for him."""
        lang = turn.language
        open_ = await self._open_for(provider, turn)
        unanswered = [r.reference for r in open_ if not r.answered_by(provider.provider_id)]
        if not unanswered:
            return await self._close(turn, desk, texts.nothing_to_answer(lang))
        return await self._ask(turn, desk, texts.open_requests(unanswered, lang))

    async def _join(self, turn: PlugTurn, desk: PlugDesk, user: uuid.UUID) -> TurnOutcome:
        named = turn.facts.get("provider_name")
        name = named if isinstance(named, str) and named.strip() else ""
        said = turn.facts.get("provider_service")
        developer = said == WEBSITE or (said is None and bool(_DEVELOPER.search(turn.text or "")))
        provider = Provider.join(
            user,
            name=name or f"Prestataire {turn.session.phone.e164[-4:]}",
            service_keys=(WEBSITE,) if developer else (DESIGN,),
            now=turn.now,
        )
        await self._store.save_provider(provider)
        journal(
            "service_provider_joined",
            str(user),
            provider=str(provider.provider_id),
            services=",".join(provider.service_keys),
        )
        joined = (
            texts.joined_developer(turn.language)
            if developer
            else texts.joined(PROVIDER_SHARE_PERCENT, turn.language)
        )
        return await self._close(turn, desk, joined)

    async def _open_for(self, provider: Provider, turn: PlugTurn) -> list[DesignRequest]:
        requests: list[DesignRequest] = []
        for key in provider.service_keys:
            requests += await self._store.answerable(key, now=turn.now)
        return [r for r in requests if r.client_user_id != provider.user_id]

    async def _ask(self, turn: PlugTurn, desk: PlugDesk, text: str) -> TurnOutcome:
        await desk.settle(turn, step=FlowStep.COLLECT_FIELD, question_key=PROPOSAL_KEY)
        return say(text, question=PROPOSAL_KEY, step=FlowStep.COLLECT_FIELD)

    async def _close(self, turn: PlugTurn, desk: PlugDesk, text: str) -> TurnOutcome:
        await desk.settle(turn, step=FlowStep.PUBLISHED, question_key=None)
        return say(text, step=FlowStep.PUBLISHED)
