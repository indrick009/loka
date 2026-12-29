"""A profile's rating, from 1 to 5: how much the other sex likes it.

Owner, 29 Dec 2026: after each « non », the next person must rate at least as
high (3.5, then 4.0, then 4.2…), so women see idia propose better and better.
Answers decide; a model only gives a starting point, between the most liked
and the least liked faces of the same sex (the « mesurette »), and the
answers take over as they come. Never shown to anyone.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from loka.bounded_contexts.dating.domain.profile import Profile

LOW, HIGH, MIDDLE = 1.0, 5.0, 3.0
# Answers before a profile can stand as the top or bottom of the scale.
ANCHOR_ANSWERS = 5
# How many answers the model's starting point is worth: after ten real
# answers, it counts for a third.
PRIOR_WEIGHT = 5


def observed(yes: int, seen: int) -> float | None:
    """The share of yeses received, on the 1-to-5 scale; ``None`` unseen."""
    if seen <= 0:
        return None
    return LOW + (HIGH - LOW) * yes / seen


def rating(start: float | None, yes: int, seen: int) -> float:
    """The model's starting point, moved toward the answers received."""
    prior = MIDDLE if start is None else min(max(start, LOW), HIGH)
    found = observed(yes, seen)
    if found is None:
        return round(prior, 2)
    return round((PRIOR_WEIGHT * prior + seen * found) / (PRIOR_WEIGHT + seen), 2)


def ladder(
    ranked: list[tuple[Profile, float]], floor: float | None
) -> list[tuple[Profile, float]]:
    """After a « non », those rated at least as high as the one turned down,
    in their order; with nobody that high, the best rated first. A profile
    not rated yet stands in the middle."""
    if floor is None:
        return ranked
    above = [item for item in ranked if _of(item[0]) >= floor]
    return above or sorted(ranked, key=lambda item: _of(item[0]), reverse=True)


def _of(profile: Profile) -> float:
    return MIDDLE if profile.rating is None else profile.rating


@dataclass(frozen=True, slots=True)
class Anchors:
    """The most and the least liked profile of one sex, with enough answers."""

    top: uuid.UUID
    bottom: uuid.UUID


def anchors(
    candidates: list[uuid.UUID], answers: Mapping[uuid.UUID, tuple[int, int]]
) -> Anchors | None:
    """``answers`` is (yes, seen) per profile; ``None`` without two anchors."""
    known = [
        (yes / seen, seen, pid)
        for pid in candidates
        for yes, seen in [answers.get(pid, (0, 0))]
        if seen >= ANCHOR_ANSWERS
    ]
    if len(known) < 2:
        return None
    known.sort(key=lambda item: (item[0], item[1]))
    return Anchors(top=known[-1][2], bottom=known[0][2])
