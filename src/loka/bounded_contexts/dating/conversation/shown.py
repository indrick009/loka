"""Everyone already shown to a member, kept in the session's memory.

A profile erased and made again, or a person dropped when the criteria
changed, must not bring the same faces back (28 Dec 2026: Ornela shown twice,
three refused people shown again after a new profile).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from loka.bounded_contexts.conversation.domain.entities.conversation_session import MEMORY_KEY

if TYPE_CHECKING:
    from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
        ConversationSession,
    )
    from loka.bounded_contexts.dating.domain.profile import Profile

_SHOWN = "dating_shown"
_KEPT = 300


def shown_before(session: ConversationSession) -> frozenset[uuid.UUID]:
    kept = session.memory.get(_SHOWN)
    ids: set[uuid.UUID] = set()
    for raw in kept if isinstance(kept, list) else []:
        try:
            ids.add(uuid.UUID(str(raw)))
        except ValueError:
            continue
    return frozenset(ids)


def remember_shown(session: ConversationSession, other: Profile) -> None:
    memory = session.memory
    kept = memory.get(_SHOWN)
    shown = [str(x) for x in kept] if isinstance(kept, list) else []
    if str(other.profile_id) not in shown:
        shown.append(str(other.profile_id))
    memory[_SHOWN] = shown[-_KEPT:]
    session.context[MEMORY_KEY] = memory
