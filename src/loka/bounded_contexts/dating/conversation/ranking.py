"""Who to propose to a member next, with all the matching knows (see ``matching``).

One place for the proposals a member asks for, the morning proposals and the
nudges: each read the same answers, faces and activity.
"""

from __future__ import annotations

from loka.bounded_contexts.conversation.application.plugs.turn import Steer
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.dating.conversation.keys import LIKE_KEY, PROPOSED_KEY
from loka.bounded_contexts.dating.domain.profile import Profile


def proposing(other: Profile) -> Steer:
    """A proposal sent unasked: the member's next answer is a yes or a no to ``other``."""
    return Steer(
        flow=FlowName.DATING_PROFILE,
        step=FlowStep.COLLECT_CHOICE,
        question_key=LIKE_KEY,
        context={PROPOSED_KEY: str(other.profile_id), "_score": 0.0},
    )
