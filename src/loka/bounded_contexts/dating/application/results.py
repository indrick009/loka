"""What a Rencontre command did: facts for the agent to say, never words."""

from __future__ import annotations

from dataclasses import dataclass, field

from loka.bounded_contexts.dating.domain.profile import Profile


@dataclass(frozen=True, slots=True)
class Standing:
    """The member's yeses: still awaited, and not followed up."""

    waiting_on: tuple[str, ...] = ()
    not_followed: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Proposed:
    """The matchmaker's pick, shown to the member."""

    person: Profile
    why: str = ""
    score: float = 0.0


@dataclass(frozen=True, slots=True)
class NobodyLeft:
    """Nobody to show now, and what would change it."""

    standing: Standing
    seen_any: bool
    wider_place_helps: bool


@dataclass(frozen=True, slots=True)
class BothSaidYes:
    """Both said yes: their talk through idia can open."""

    person: Profile


@dataclass(frozen=True, slots=True)
class AskTrait:
    """Before the yes goes on: a fact ``person`` cares about that the
    member's profile does not say (« tu fumes ? »)."""

    person: Profile
    trait: str
    topic: str


@dataclass(frozen=True, slots=True)
class YesNoted:
    """A yes kept; the other is told when ``notice`` is delivered."""

    person: Profile
    standing: Standing


@dataclass(frozen=True, slots=True)
class YesStopped:
    """The member's answers contradict what ``person`` never accepts: the
    yes stops here and ``person`` never hears of it."""

    person: Profile


@dataclass(frozen=True, slots=True)
class Notice:
    """News for another member, delivered by the caller when they are free:
    ``proposed`` (someone said yes to them) or ``no_follow_up``."""

    to: Profile
    about: Profile
    kind: str


Next = Proposed | NobodyLeft | BothSaidYes
AfterYes = AskTrait | YesNoted | YesStopped | BothSaidYes


@dataclass(frozen=True, slots=True)
class Outcome:
    """A command's result and the notices it leaves for other members."""

    result: Next | AfterYes | None = None
    member: Profile | None = None
    notices: tuple[Notice, ...] = field(default_factory=tuple)
