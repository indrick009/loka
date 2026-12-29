"""The matchmaker: who to show a member, and what an answer leads to.

Rules only, no words: each command returns a result (``results``) the agent
says in the member's voice, and the news it leaves for other members
(``Notice``), delivered by the caller when they are free.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from loka.bounded_contexts.dating.application.results import (
    AfterYes,
    AskTrait,
    BothSaidYes,
    Next,
    NobodyLeft,
    Notice,
    Outcome,
    Proposed,
    Standing,
    YesNoted,
    YesStopped,
)
from loka.bounded_contexts.dating.domain.attributes import (
    ASKED_PREFIX,
    BASE_KEYS,
    PREFER,
    Wish,
    fit,
    missing_wishes,
    preference_of,
)
from loka.bounded_contexts.dating.domain.judge import SHORTLIST, MatchJudge
from loka.bounded_contexts.dating.domain.matching import (
    appeal,
    best_candidates,
    is_active,
    is_present,
    tastes_of,
)
from loka.bounded_contexts.dating.domain.profile import AGE_NEAR, LOOKING, PAUSED, Profile
from loka.bounded_contexts.dating.domain.profile_reader import ProfileReader
from loka.bounded_contexts.dating.domain.rating import ladder
from loka.bounded_contexts.dating.domain.store import DatingStore
from loka.bounded_contexts.dating.domain.talk import CLOSED

MATCH_QUIET_DAYS = 7
# The member's answers the model reads before choosing.
HISTORY = 10
# Counted in the traits: a member who skipped the « why » this often is not asked.
REASON_SKIPS = "_reason_skips"


async def ranked_for(
    store: DatingStore, member: Profile, *, now: datetime
) -> list[tuple[Profile, float]]:
    """Everyone the member may still meet, best first: the pool is filtered in
    the database (``DatingStore.pool``), place and wishes scored here. Nobody
    on a pause, nor silent for long unless they already said yes to the member."""
    wrote = await store.last_wrote()
    pool = [
        other
        for other in await store.pool(
            member, matched_since=now - timedelta(days=MATCH_QUIET_DAYS)
        )
        if not other.paused
        and (
            is_present(wrote.get(other.user_id), now)
            or await store.likes(other.profile_id, member.profile_id)
        )
    ]
    ranked = best_candidates(
        member,
        pool,
        excluded=set(),
        refusals=await store.refusals(),
        tastes=tastes_of(await store.members(), await store.all_answers()),
        last_wrote=wrote,
        now=now,
    )
    if member.sex != "FEMME":
        return ranked
    # A woman who says no sees idia propose better and better (owner, 29 Dec 2026).
    recent = await store.recent_answers(member.profile_id, limit=1)
    turned_down = recent[0][0] if recent and not recent[0][1] else None
    return ladder(ranked, None if turned_down is None else turned_down.rating)


async def pick(
    store: DatingStore,
    judge: MatchJudge | None,
    member: Profile,
    ranked: list[tuple[Profile, float]],
    refusals: dict[uuid.UUID, tuple[int, int]],
) -> tuple[Profile, float, str]:
    """The model's pick among the best few, read both ways; else the first.
    Its score is weighed by how often each profile was turned down."""
    # The model chooses among the active first: it never prefers a silent
    # member over one who answers (see ``is_active``).
    wrote = await store.last_wrote()
    now = datetime.now(UTC)
    lead = is_active(wrote.get(ranked[0][0].user_id), now)
    shortlist = [
        profile
        for profile, _ in ranked[:SHORTLIST]
        if is_active(wrote.get(profile.user_id), now) == lead
    ]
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


async def partner_waiting(store: DatingStore, member: Profile) -> Profile | None:
    """Someone both said yes with, not yet talked to: their talk could not open
    when they did, one of them was talking with someone else."""
    if await store.open_talk_of(member.profile_id) is not None:
        return None
    for partner_id in await store.liked_by_both(member.profile_id):
        if await store.ever_talked(member.profile_id, partner_id):
            continue
        if await store.open_talk_of(partner_id) is not None:
            continue
        partner = await store.profile(partner_id)
        if partner is not None:
            return partner
    return None


class Matchmaking:
    """The Rencontre commands and queries the agent and the workers call."""

    def __init__(
        self,
        store: DatingStore,
        *,
        judge: MatchJudge | None = None,
        profiles: ProfileReader | None = None,
    ) -> None:
        self._store = store
        self._judge = judge
        self._profiles = profiles

    # -- queries ---------------------------------------------------------

    async def standing(self, member: Profile) -> Standing:
        waiting: list[str] = []
        silent: list[str] = []
        for other in await self._store.said_yes_to(member.profile_id):
            answer = await self._store.likes(other.profile_id, member.profile_id)
            if answer is None:
                waiting.append(other.first_name)
            elif answer is False:
                silent.append(other.first_name)
        return Standing(tuple(waiting), tuple(silent))

    async def next_for(
        self, member: Profile, *, now: datetime, spare: frozenset[uuid.UUID] = frozenset()
    ) -> Next:
        """Who to show now: a pending mutual yes first, else the matchmaker's pick.

        ``spare``: people not to show this time, when others can be shown
        instead (the morning round spreads its proposals)."""
        partner = await partner_waiting(self._store, member)
        if partner is not None:
            return BothSaidYes(partner)
        ranked = await ranked_for(self._store, member, now=now)
        if spare and ranked:
            ranked = [(other, score) for other, score in ranked if other.profile_id not in spare]
            if not ranked:
                return NobodyLeft(
                    await self.standing(member), seen_any=True, wider_place_helps=False
                )
        if ranked:
            other, score, why = await pick(
                self._store, self._judge, member, ranked, await self._store.refusals()
            )
            return Proposed(other, why, score)
        seen = await self._store.answered(member.profile_id)
        anywhere = replace(member, looking=("PEU_IMPORTE",))
        wider = "PEU_IMPORTE" not in member.looking and bool(
            await ranked_for(self._store, anywhere, now=now)
        )
        return NobodyLeft(await self.standing(member), seen_any=bool(seen), wider_place_helps=wider)

    # -- commands --------------------------------------------------------

    async def say_no(
        self, member: Profile, other: Profile, *, reason: str | None, now: datetime
    ) -> Outcome:
        """A no, kept; whoever had said yes to the member hears it kindly."""
        await self._store.answer(
            from_profile=member.profile_id, to_profile=other.profile_id,
            liked=False, score=0.0, now=now,
        )
        notices: tuple[Notice, ...] = ()
        if await self._store.likes(other.profile_id, member.profile_id):
            notices = (Notice(to=other, about=member, kind="no_follow_up"),)
        if reason and reason.strip():
            member = await self.learn_reason(member, other, reason.strip())
        return Outcome(member=member, notices=notices)

    async def say_yes(
        self, member: Profile, other: Profile, *, score: float, now: datetime
    ) -> Outcome:
        """A yes, kept at once (so ``other`` is never shown twice), then the facts
        ``other`` cares about, then it goes on."""
        await self._store.answer(
            from_profile=member.profile_id, to_profile=other.profile_id,
            liked=True, score=score, now=now,
        )
        wishes = missing_wishes(other.all_wishes(), member.all_traits())
        if wishes:
            # What ``other`` prefers is told, once, with « tu veux continuer ? »:
            # one step, never a run of questions (owner, 28 Dec 2026).
            marked = {**member.traits, **{f"{ASKED_PREFIX}{w.key}": "1" for w in wishes}}
            await self._store.update_attributes(member.user_id, marked, member.wishes)
            return Outcome(
                AskTrait(
                    other,
                    ",".join(w.key for w in wishes),
                    " ; ".join(preference_of(w) for w in wishes),
                ),
                replace(member, traits=marked),
            )
        return await self._yes_goes_on(member, other, score=score, now=now)

    async def answer_trait(
        self, member: Profile, other: Profile, *, continues: bool, score: float,
        now: datetime,
    ) -> Outcome:
        """Told what ``other`` prefers: the yes goes on, or it stops there."""
        if not continues:
            await self._store.answer(
                from_profile=member.profile_id, to_profile=other.profile_id,
                liked=False, score=score, now=now,
            )
            return Outcome(YesStopped(other), member)
        return await self._yes_goes_on(member, other, score=score, now=now)

    async def _yes_goes_on(
        self, member: Profile, other: Profile, *, score: float, now: datetime
    ) -> Outcome:
        result: AfterYes
        if not fit(other.all_wishes(), member.all_traits())[0]:
            await self._store.answer(
                from_profile=member.profile_id, to_profile=other.profile_id,
                liked=False, score=score, now=now,
            )
            return Outcome(YesStopped(other), member)
        their_answer = await self._store.likes(other.profile_id, member.profile_id)
        if their_answer:
            return Outcome(BothSaidYes(other), member)
        notices: tuple[Notice, ...] = ()
        if their_answer is None and await self._store.open_talk_of(other.profile_id) is None:
            notices = (Notice(to=other, about=member, kind="proposed"),)
        result = YesNoted(other, await self.standing(member))
        return Outcome(result, member, notices)

    async def learn_reason(self, member: Profile, other: Profile, reason: str) -> Profile:
        """Kept with the no, and read into the member's wishes: « trop jeune »,
        « trop loin », « pas mon style » shape the next proposals."""
        await self._store.note_reason(member.profile_id, other.profile_id, reason)
        line = (
            f"Une personne qui ne m'a pas plu ({other.first_name}, {other.age} ans, "
            f"{other.profession}, {other.city}) : {reason}"
        )
        traits = {k: v for k, v in member.traits.items() if k != REASON_SKIPS}
        description = f"{member.description}\n{line}"
        await self._store.update_description(member.user_id, description)
        return await self.read(replace(member, description=description, traits=traits))

    async def add_wishes(
        self,
        member: Profile,
        wishes: str | None,
        *,
        low: int | None,
        high: int | None,
        near: int | None = None,
    ) -> Profile:
        """What the member wants, said after the profile: kept in their words,
        read again into wishes."""
        if wishes and wishes.strip() and wishes.strip() not in member.description:
            description = f"{member.description}\nCe que je recherche aussi : {wishes.strip()}"
            await self._store.update_description(member.user_id, description)
            member = await self.read(replace(member, description=description))
        if low is not None or high is not None:
            await self._store.update_ages(member.user_id, low, high)
            member = replace(member, age_min=low, age_max=high)
        if near is not None:
            kept = tuple(wish for wish in member.wishes if wish.key != AGE_NEAR)
            wanted = (*kept, Wish(key=AGE_NEAR, low=near, high=near, strength=PREFER))
            await self._store.update_attributes(member.user_id, member.traits, wanted)
            member = replace(member, wishes=wanted)
        return member

    async def set_looking(self, member: Profile, places: tuple[str, ...]) -> Profile | None:
        """Where to look; ``None`` when none of ``places`` is known."""
        wanted = tuple(p for p in places if p in LOOKING)
        if not wanted:
            return None
        await self._store.update_looking(member.user_id, wanted)
        return replace(member, looking=wanted)

    async def pause(self, member: Profile, paused: bool) -> Profile:
        """No more profiles, or again: the profile itself is kept."""
        traits = {k: v for k, v in member.traits.items() if k != PAUSED}
        if paused:
            traits[PAUSED] = "1"
        await self._store.update_attributes(member.user_id, traits, member.wishes)
        return replace(member, traits=traits)

    async def withdraw(self, member: Profile) -> None:
        talk = await self._store.open_talk_of(member.profile_id)
        if talk is not None:
            talk.status = CLOSED
            await self._store.save_talk(talk)
        await self._store.withdraw(member.user_id)

    async def read(self, member: Profile) -> Profile:
        """What the member is and wants, read from the profile; unchanged when
        it cannot be read. A reading adds and corrects, never forgets: read
        again after a reason, Serena's profile lost « hygiène » (26 Nov 2026)."""
        if self._profiles is None:
            return member
        known = await self._store.attribute_keys()
        keys = {**dict.fromkeys(known, ""), **BASE_KEYS}
        reading = await self._profiles.read(member, keys)
        if reading is None:
            return member
        traits = {**member.traits, **reading.traits}
        said = {wish.key for wish in reading.wishes}
        wishes = (*reading.wishes, *(wish for wish in member.wishes if wish.key not in said))
        await self._store.update_attributes(member.user_id, traits, wishes)
        return replace(member, traits=traits, wishes=wishes)
