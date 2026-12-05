"""What follows a proposal: the client sees it, then gets the one he chose.

A new proposal reaches the client as its watermarked preview, numbered in the
order received. Once he chooses, the original goes to him as a file — full
quality — the chosen provider learns his share is recorded, and the others
that their proposal was not taken (decision of 4 Dec 2026, step 4).
"""

from __future__ import annotations

import posixpath
from datetime import datetime

from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, Steer
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.services.conversation.spec import SERVICES
from loka.bounded_contexts.services.domain.design import DesignRequest, Proposal
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.presentation import delivery_texts as texts
from loka.shared.domain.pricing import PROVIDER_SHARE_PERCENT
from loka.shared.infrastructure.conversation_log import journal

REQUEST_KEY = SERVICES.question_key("request")
# The file follows the sentence that announces it.
FILE_DELAY_SECONDS = 3.0


async def show_proposal(
    desk: PlugDesk, request: DesignRequest, proposal: Proposal, *, now: datetime
) -> bool:
    """The client sees the new proposal's preview, his thread on his request."""
    if proposal.preview_key is None:
        return False
    number = request.proposals.index(proposal) + 1
    steer = None
    if not await desk.busy(request.client_user_id, now=now):
        steer = Steer(
            flow=FlowName.SERVICE_REQUEST, step=FlowStep.COLLECT_FIELD, question_key=REQUEST_KEY
        )
    return await desk.notify(
        request.client_user_id,
        texts.new_proposal(request, number),
        now=now,
        steer=steer,
        media_object_key=proposal.preview_key,
    )


async def deliver(
    store: ServicesStore, desk: PlugDesk, request: DesignRequest, *, now: datetime
) -> None:
    """Chosen: the original to the client, the news to every provider who proposed."""
    chosen = request.chosen
    if chosen is None:
        return
    extension = posixpath.splitext(chosen.original_key)[1] or ".jpg"
    await desk.notify(
        request.client_user_id,
        texts.file_caption(request),
        now=now,
        media_object_key=chosen.original_key,
        document_name=f"idia-{request.reference}{extension}",
        delay_seconds=FILE_DELAY_SECONDS,
        voiced=False,
    )
    share = request.price_xaf * PROVIDER_SHARE_PERCENT // 100
    for proposal in request.proposals:
        provider = await store.provider(proposal.provider_id)
        if provider is None:
            continue
        told = (
            texts.chosen_provider(request.reference, share)
            if proposal.proposal_id == chosen.proposal_id
            else texts.not_chosen(request.reference)
        )
        await desk.notify(provider.user_id, told, now=now)
    journal(
        "service_delivered",
        str(request.client_user_id),
        request=request.reference,
        proposals=len(request.proposals),
    )
