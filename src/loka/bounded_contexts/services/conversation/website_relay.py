"""What moves between a website's client and its developer (decision of 13 Dec 2026).

Everything goes through idia: the brief to the developers (never the client's
number), the quote and the site to the client, their questions both ways, and
the two payments. Each thread written to is steered back onto the request
unless its owner is answering another question.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, Steer
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.services.conversation.spec import SERVICES
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.domain.website import (
    DEPOSIT_DUE,
    READY,
    WEBSITE,
    WebsiteRequest,
)
from loka.bounded_contexts.services.domain.website_store import WebsiteStore
from loka.bounded_contexts.services.presentation import website_texts as texts
from loka.shared.domain.pricing import WEBSITE_DEV_SHARE_PERCENT
from loka.shared.infrastructure.conversation_log import journal

# The client's thread on his site; a developer's thread on the sites he answers.
WEBSITE_KEY = SERVICES.question_key("website")
DEV_KEY = SERVICES.question_key("website_dev")
# The site a developer's thread was last steered onto.
DEV_ANSWERING = "website_answering"
# A file follows the message it belongs to.
FILE_DELAY_SECONDS = 2.0


async def send_to_devs(
    services: ServicesStore, desk: PlugDesk, request: WebsiteRequest, *, now: datetime
) -> int:
    """The brief and the client's files to every validated developer."""
    card = texts.dev_card(request)
    sent = 0
    for dev in await services.providers_of(WEBSITE):
        if dev.user_id == request.client_user_id:
            continue
        if not await _write(desk, dev.user_id, card, request, now=now, to_dev=True, voiced=False):
            continue
        sent += 1
        for index, key in enumerate(request.attachments, start=1):
            await desk.notify(
                dev.user_id,
                "",
                now=now,
                media_object_key=key,
                delay_seconds=FILE_DELAY_SECONDS * index,
                voiced=False,
            )
    journal("website_dispatched", str(request.client_user_id), request=request.reference, sent=sent)
    return sent


async def tell_client(
    desk: PlugDesk,
    request: WebsiteRequest,
    text: str,
    *,
    now: datetime,
    voiced: bool = True,
    media: str | None = None,
) -> bool:
    return await _write(
        desk, request.client_user_id, text, request, now=now, voiced=voiced, media=media
    )


async def tell_dev(
    services: ServicesStore,
    desk: PlugDesk,
    request: WebsiteRequest,
    text: str,
    *,
    now: datetime,
    voiced: bool = True,
) -> bool:
    dev = await services.provider(request.dev_id) if request.dev_id else None
    if dev is None:
        return False
    return await _write(desk, dev.user_id, text, request, now=now, to_dev=True, voiced=voiced)


async def website_paid(
    websites: WebsiteStore,
    services: ServicesStore,
    desk: PlugDesk,
    request_id: uuid.UUID,
    *,
    now: datetime,
) -> bool:
    """A website's deposit or balance settled; ``False`` when it is not a website's."""
    request = await websites.website(request_id)
    if request is None:
        return False
    if request.status == DEPOSIT_DUE:
        request.deposit_paid(now)
        await websites.save_website(request)
        await tell_client(desk, request, texts.deposit_received(request), now=now)
        await tell_dev(services, desk, request, texts.deposit_paid(request), now=now)
    elif request.status == READY:
        earning = request.balance_paid(share_percent=WEBSITE_DEV_SHARE_PERCENT, now=now)
        await websites.save_website(request)
        await services.record_earning(earning)
        await tell_client(desk, request, texts.balance_received(request), now=now)
        await tell_dev(
            services, desk, request, texts.balance_paid(request, earning.amount_xaf), now=now
        )
    journal("website_paid", str(request.client_user_id), request=request.reference,
            status=request.status)
    return True


async def website_payment_failed(
    websites: WebsiteStore, desk: PlugDesk, request_id: uuid.UUID, *, now: datetime
) -> bool:
    """Not paid: what is due stands, the client may try again."""
    request = await websites.website(request_id)
    if request is None:
        return False
    if request.status in (DEPOSIT_DUE, READY):
        request.payer_phone = None
        await websites.save_website(request)
        await tell_client(desk, request, texts.payment_failed(), now=now)
    return True


async def _write(
    desk: PlugDesk,
    user_id: uuid.UUID,
    text: str,
    request: WebsiteRequest,
    *,
    now: datetime,
    to_dev: bool = False,
    voiced: bool = True,
    media: str | None = None,
) -> bool:
    steer = None
    if not await desk.busy(user_id, now=now):
        steer = (
            Steer(
                flow=FlowName.SERVICE_PROVIDER,
                step=FlowStep.COLLECT_FIELD,
                question_key=DEV_KEY,
                context={DEV_ANSWERING: str(request.request_id)},
            )
            if to_dev
            else Steer(
                flow=FlowName.WEBSITE_REQUEST,
                step=FlowStep.COLLECT_FIELD,
                question_key=WEBSITE_KEY,
            )
        )
    return await desk.notify(
        user_id, text, now=now, steer=steer, voiced=voiced, media_object_key=media
    )
