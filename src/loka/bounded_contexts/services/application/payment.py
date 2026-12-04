"""A service request's payment, settled or failed (decision of 4 Dec 2026).

Called by the sweep that polls Mobile Money (``interfaces/workers/unlock_payments``).
Answers what idia must tell the client — content for the voice, which writes it
in the client's register — or ``None`` when there is nothing to say.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from loka.bounded_contexts.services.domain.design import (
    ANSWER_HOURS,
    AWAITING_PAYMENT,
    MAX_PROPOSALS,
)
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.shared.domain.pricing import fcfa


async def payment_settled(
    store: ServicesStore, request_id: uuid.UUID, *, now: datetime
) -> str | None:
    """The request is paid: it goes to the providers (step 3 dispatches it)."""
    request = await store.request(request_id)
    if request is None or request.status != AWAITING_PAYMENT:
        return None
    request.pay(now)
    await store.save_request(request)
    return (
        f"Paiement de {fcfa(request.price_xaf)} reçu ✅ Ta demande part chez nos designers : "
        f"tu recevras jusqu'à {MAX_PROPOSALS} propositions en {ANSWER_HOURS} h, en "
        "aperçu, et tu choisiras celle que tu veux."
    )


async def payment_failed(store: ServicesStore, request_id: uuid.UUID) -> str | None:
    """Not paid: the price stands, the client may try again."""
    request = await store.request(request_id)
    if request is None or request.status != AWAITING_PAYMENT:
        return None
    request.payer_phone = None
    await store.save_request(request)
    return "Le paiement n'a pas abouti. Dis-moi si tu veux réessayer, avec ce numéro ou un autre."
