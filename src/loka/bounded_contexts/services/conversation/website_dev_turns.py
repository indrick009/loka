"""A developer's side of a website request (decision of 13 Dec 2026).

By rules, no reading model, as a designer's side: the code finds which site a
message is about (its reference W-XXXX, or the site his thread was steered
onto) and what it is — a quote on a site waiting for one, the site's link once
the deposit is paid, or words and files for the client, relayed as written.
The first quote takes the request.
"""

from __future__ import annotations

import re

from loka.bounded_contexts.conversation.application.plugs.forms import say
from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, PlugTurn
from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
    TurnOutcome,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowStep
from loka.bounded_contexts.services.conversation.website_relay import (
    DEV_ANSWERING,
    DEV_KEY,
    tell_client,
)
from loka.bounded_contexts.services.domain.design import Provider
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.domain.website import (
    BUILDING,
    MIN_QUOTE_XAF,
    QUOTING,
    READY,
    WEBSITE,
    WebsiteRequest,
)
from loka.bounded_contexts.services.domain.website_store import WebsiteStore
from loka.bounded_contexts.services.presentation import website_texts as texts
from loka.shared.domain.errors import DomainError
from loka.shared.infrastructure.conversation_log import journal

# « W-3F9A », « w3f9a », « W 3F9A ».
_REFERENCE = re.compile(r"\bW[- ]?([0-9A-F]{4})\b", re.IGNORECASE)
_URL = re.compile(
    r"(?<![@\w.])(https?://\S+|(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/\S*)?)",
    re.IGNORECASE,
)
# A design's reference: that file is a designer's, not a developer's.
_DESIGN = re.compile(r"\bD[- ]?[0-9A-F]{4}\b", re.IGNORECASE)
# « 150000 », « 150 000 », « 150.000 FCFA », « 150k », « 150 mille », « 150 mil »
# (how a developer wrote it in the replay of 15 Dec 2026).
_AMOUNT = re.compile(
    r"(\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+|\d+)\s*(k\b|mille?\b|mil\b)?", re.IGNORECASE
)


def reference_in(text: str | None) -> str | None:
    found = _REFERENCE.search(text or "")
    return f"W-{found.group(1).upper()}" if found else None


def url_in(text: str) -> str | None:
    found = _URL.search(text)
    return found.group(1).rstrip(".,;)") if found else None


def amount_in(text: str) -> int | None:
    """The price in a quote: its largest number (« 2 semaines, 150 000 »)."""
    amounts = [
        int(re.sub(r"\D", "", found.group(1))) * (1000 if found.group(2) else 1)
        for found in _AMOUNT.finditer(text)
    ]
    return max(amounts) if amounts else None


class WebsiteDevTurns:
    def __init__(self, services: ServicesStore, websites: WebsiteStore) -> None:
        self._services = services
        self._websites = websites

    async def claims(self, turn: PlugTurn, provider: Provider) -> bool:
        """His message is about a site, not a design."""
        if not provider.offers(WEBSITE):
            return False
        if reference_in(turn.text):
            return True
        if _DESIGN.search(turn.text or ""):
            return False
        if turn.session.context.get("next_question") == DEV_KEY or not provider.offers("design"):
            return True
        # Words without a reference from a designer who builds sites too: his
        # site in progress, unless he sends a file (a design proposal).
        if turn.facts.get("media_key"):
            return False
        return bool(await self._websites.websites_of_dev(provider.provider_id))

    async def apply(self, turn: PlugTurn, desk: PlugDesk, provider: Provider) -> TurnOutcome:
        mine = await self._websites.websites_of_dev(provider.provider_id)
        quoting = [
            r for r in await self._websites.quoting() if r.client_user_id != provider.user_id
        ]
        named = reference_in(turn.text)
        target = self._target(turn, named, mine + quoting)
        if target is None:
            if named is not None:
                return await self._close(turn, desk, texts.taken(named))
            refs = [r.reference for r in mine + quoting]
            if refs:
                return await self._ask(turn, desk, texts.which_site(refs), None)
            return await self._close(turn, desk, texts.nothing_open())
        words = _REFERENCE.sub("", turn.text or "").strip(" :-\n")
        if turn.text and turn.text.startswith("("):
            words = ""
        if target.status == QUOTING:
            return await self._quote(turn, desk, provider, target, words)
        if target.dev_id != provider.provider_id:
            return await self._close(turn, desk, texts.taken(target.reference))
        return await self._for_client(turn, desk, target, words)

    def _target(
        self, turn: PlugTurn, named: str | None, candidates: list[WebsiteRequest]
    ) -> WebsiteRequest | None:
        if named is not None:
            return next((r for r in candidates if r.reference == named), None)
        steered = turn.session.context.get(DEV_ANSWERING)
        found = next((r for r in candidates if str(r.request_id) == steered), None)
        if found is None and len(candidates) == 1:
            found = candidates[0]
        return found

    async def _quote(
        self,
        turn: PlugTurn,
        desk: PlugDesk,
        provider: Provider,
        request: WebsiteRequest,
        words: str,
    ) -> TurnOutcome:
        amount = amount_in(words)
        if amount is None:
            return await self._ask(turn, desk, texts.quote_needed(request.reference), request)
        try:
            request.quote(provider.provider_id, amount)
        except DomainError:
            return await self._ask(turn, desk, texts.quote_too_low(MIN_QUOTE_XAF), request)
        await self._websites.save_website(request)
        await tell_client(desk, request, texts.quote_ready(request), now=turn.now)
        journal("website_quoted", str(provider.user_id), request=request.reference, amount=amount)
        return await self._ask(turn, desk, texts.quote_sent(request), request)

    async def _for_client(
        self, turn: PlugTurn, desk: PlugDesk, request: WebsiteRequest, words: str
    ) -> TurnOutcome:
        media = turn.facts.get("media_key")
        if isinstance(media, str) and media:
            text = texts.dev_said(request, words) if words else ""
            await tell_client(desk, request, text, now=turn.now, voiced=False, media=media)
            return await self._ask(turn, desk, texts.relayed(request.reference), request)
        if not words:
            refs = [request.reference]
            return await self._ask(turn, desk, texts.open_sites(refs), request)
        link = url_in(words)
        if link and request.status in (BUILDING, READY):
            request.ready(link if link.startswith("http") else f"https://{link}")
            await self._websites.save_website(request)
            await tell_client(desk, request, texts.site_ready(request), now=turn.now)
            journal("website_ready", str(request.client_user_id), request=request.reference)
            return await self._ask(turn, desk, texts.link_sent(request.reference), request)
        await tell_client(desk, request, texts.dev_said(request, words), now=turn.now, voiced=False)
        return await self._ask(turn, desk, texts.relayed(request.reference), request)

    async def _ask(
        self, turn: PlugTurn, desk: PlugDesk, text: str, request: WebsiteRequest | None
    ) -> TurnOutcome:
        context = {DEV_ANSWERING: str(request.request_id)} if request else None
        await desk.settle(turn, step=FlowStep.COLLECT_FIELD, question_key=DEV_KEY, context=context)
        return say(text, question=DEV_KEY, step=FlowStep.COLLECT_FIELD)

    async def _close(self, turn: PlugTurn, desk: PlugDesk, text: str) -> TurnOutcome:
        await desk.settle(turn, step=FlowStep.PUBLISHED, question_key=None)
        return say(text, step=FlowStep.PUBLISHED)

