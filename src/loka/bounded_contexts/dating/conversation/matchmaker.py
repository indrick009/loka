"""The matchmaker's pick, shared by every path that proposes someone.

The conversation asked the model (``MatchJudge``) for the best person, but the
morning proposal and the relaunch after a pause took the first of the rule
ranking: the matchmaker only judged what members wrote next, never what was
already waiting (product owner, 1 Dec 2026). Every proposal now goes through
here.
"""

from __future__ import annotations

import uuid

from loka.bounded_contexts.dating.domain.judge import SHORTLIST, MatchJudge
from loka.bounded_contexts.dating.domain.matching import appeal
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.domain.store import DatingStore

# The member's answers the model reads before choosing.
HISTORY = 10


async def pick(
    store: DatingStore,
    judge: MatchJudge | None,
    member: Profile,
    ranked: list[tuple[Profile, float]],
    refusals: dict[uuid.UUID, tuple[int, int]],
) -> tuple[Profile, float, str]:
    """The model's pick among the best few, read both ways; else the first.

    The model's score is weighed by how often each profile was turned down,
    as the first ranking is.
    """
    shortlist = [profile for profile, _ in ranked[:SHORTLIST]]
    if judge is None or len(shortlist) < 2:
        return ranked[0][0], ranked[0][1], ""
    history = tuple(
        f"{other.first_name}, {other.age} ans, {other.city} — "
        f"{'oui' if liked else 'non'}" + (f" ({reason})" if reason else "")
        for other, liked, reason in await store.recent_answers(member.profile_id, limit=HISTORY)
    )
    verdicts = await judge.rank(member, shortlist, history)
    if not verdicts:
        return ranked[0][0], ranked[0][1], ""
    weighed = sorted(
        ((v.score * appeal(*refusals.get(v.profile_id, (0, 0))), v) for v in verdicts),
        key=lambda item: item[0],
        reverse=True,
    )
    score, verdict = weighed[0]
    best = next(p for p in shortlist if p.profile_id == verdict.profile_id)
    return best, score, verdict.reason
