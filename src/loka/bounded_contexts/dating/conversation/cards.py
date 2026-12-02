"""A person's card goes out on its own, exactly, with the photo.

The sentence that presents the person is the model's, in the member's voice
(skill ``kora-ai-decides``); the card is data and is never rewritten.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from loka.bounded_contexts.conversation.application.plugs.turn import PlugDesk, Steer
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.presentation import exact

# Just after the sentence that presents the person.
CARD_DELAY_SECONDS = 3


async def send_card(
    desk: PlugDesk,
    user_id: uuid.UUID,
    other: Profile,
    *,
    now: datetime,
    language: str = "fr",
    steer: Steer | None = None,
) -> bool:
    return await desk.notify(
        user_id,
        exact.card(other, language),
        now=now,
        steer=steer,
        media_object_key=other.photo_key or None,
        delay_seconds=CARD_DELAY_SECONDS,
        voiced=False,
    )
