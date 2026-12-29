"""The model conducts a member's dating thread with tools; the code keeps its rules.

Decision of 27 Nov 2026 (« es que c'est piloté par l'IA ? … l'IA n'aurait pas de
problème à comprendre un non »), rebuilt on 29 Nov as a tool loop: the model
reads the situation, acts through tools (record a yes or a no, a reason, a wish,
show the next person…), sees what each one did, and only then writes its reply.
A move it chose but could not see the result of made its words contradict what
the code then did (bench of 27 Nov 2026).

The code alone carries out each action and keeps the rules no model can bend:
a yes is taken only on the member's own words, nobody is proposed outside the
matching's hard filters, no contact passes before a paid match.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from loka.bounded_contexts.dating.domain.talk_reader import TalkLine


@dataclass(frozen=True, slots=True)
class DatingSituation:
    member: str
    # The member's own profile, as idia knows it: card, criteria, where they look.
    profile: str
    # The person proposed and waiting for a yes or a no, or None.
    proposed: str | None
    # The member's latest answers, newest first: « Helena, 20 ans — non (physique) ».
    answers: list[str]
    # Yeses and noes given in all: ``answers`` holds only the latest, and Arturo
    # was told 6 yeses for about 15 (29 Dec 2026).
    given: tuple[int, int]
    # Yeses given and not answered yet, matches, talks: where things stand.
    standing: str
    # How many people are left to propose, and why none when there is none.
    left: str
    thread: list[TalkLine]
    message: str
    # The member's last answer when it was a no, with its reason or « pas encore
    # donnée »: a short reason that follows is that no's.
    last_refused: str | None = None
    language: str = "fr"
    # « vous » or « tu », as the member writes; ``None`` when unknown.
    register: str | None = None
    # The question asked before the member's yes goes on (« tu fumes ? »).
    asked: str | None = None


class DatingActions(Protocol):
    """What the model may do in one turn; each answers what it did."""

    async def answer_proposal(
        self, liked: bool, member_words: str, reason: str | None
    ) -> dict[str, Any]: ...

    async def give_reason(self, reason: str) -> dict[str, Any]: ...

    async def answer_question(self, continues: bool, member_words: str) -> dict[str, Any]: ...

    async def next_person(self) -> dict[str, Any]: ...

    async def show_photo(self) -> dict[str, Any]: ...

    async def add_wishes(
        self,
        wishes: str | None,
        age_min: int | None,
        age_max: int | None,
        age_near: int | None = None,
    ) -> dict[str, Any]: ...

    async def set_looking(self, places: list[str]) -> dict[str, Any]: ...

    async def stop_proposals(self, member_words: str) -> dict[str, Any]: ...

    async def withdraw(self, member_words: str) -> dict[str, Any]: ...

    async def send_sticker(self, sticker_id: str) -> dict[str, Any]: ...


class DatingAgent(Protocol):
    async def conduct(self, situation: DatingSituation, actions: DatingActions) -> str | None:
        """The reply idia sends before what the actions add; ``None`` when the
        model could not be asked: the thread falls back to the rules."""

    async def write(self, situation: DatingSituation, what: str) -> str | None:
        """A message idia sends on its own (a proposal, a reminder, news about
        another member): ``what`` says what to tell; the words are the
        model's, from the member's situation. ``None`` when it cannot be asked."""
