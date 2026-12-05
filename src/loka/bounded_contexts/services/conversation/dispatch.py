"""A paid design request goes to every provider (decision of 4 Dec 2026, step 3).

Called once its payment settles (``interfaces/workers/unlock_payments``). Each
active provider of the service gets the request card — never the client's
number — then the client's photos. His thread is steered onto the request, so
the file he sends next lands here, unless he is answering another question:
then his caption's reference brings it back (``provider_turns``).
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
from loka.bounded_contexts.services.domain.design import OPEN
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.presentation import provider_texts
from loka.shared.domain.pricing import PROVIDER_SHARE_PERCENT
from loka.shared.infrastructure.conversation_log import journal

PROPOSAL_KEY = SERVICES.question_key("proposal")
# The request a provider's thread was last steered onto.
ANSWERING_KEY = "services_answering"
# A photo follows the card it belongs to.
PHOTO_DELAY_SECONDS = 2.0


async def dispatch(
    store: ServicesStore, desk: PlugDesk, request_id: uuid.UUID, *, now: datetime
) -> int:
    """Send the request to its providers; how many were written to."""
    request = await store.request(request_id)
    if request is None or request.status != OPEN:
        return 0
    card = provider_texts.request_card(
        request, share_xaf=request.price_xaf * PROVIDER_SHARE_PERCENT // 100
    )
    sent = 0
    for provider in await store.providers_of(request.service_key):
        if provider.user_id == request.client_user_id:
            continue
        steer = None
        if not await desk.busy(provider.user_id, now=now):
            steer = Steer(
                flow=FlowName.SERVICE_PROVIDER,
                step=FlowStep.COLLECT_FIELD,
                question_key=PROPOSAL_KEY,
                context={ANSWERING_KEY: str(request.request_id)},
            )
        if not await desk.notify(provider.user_id, card, now=now, steer=steer, voiced=False):
            continue
        sent += 1
        for index, photo in enumerate(request.attachments, start=1):
            await desk.notify(
                provider.user_id,
                "",
                now=now,
                media_object_key=photo,
                delay_seconds=PHOTO_DELAY_SECONDS * index,
                voiced=False,
            )
    journal("service_dispatched", str(request.client_user_id), request=request.reference, sent=sent)
    return sent
