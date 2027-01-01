"""SQLAlchemy implementation of ``DatingStore``."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from loka.bounded_contexts.dating.domain.attributes import Wish
from loka.bounded_contexts.dating.domain.matching import UNANSWERED_PROFILES
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.domain.talk import MATCHED, OPEN, Side, Talk
from loka.bounded_contexts.dating.infrastructure.models import (
    DatingAnswerRow,
    DatingProfileRow,
    DatingTalkRow,
)

ACTIVE = "ACTIVE"
REFUSED_MINOR = "REFUSED_MINOR"
# Kept out by the team from the dashboard (owner, 29 Dec 2026). A row like
# ``REFUSED_MINOR``, with or without a profile; every query reads ``ACTIVE`` only.
BLOCKED = "BLOCKED"
_BLOCK_KEYS = ("_blocked_was", "_blocked_reason", "_blocked_at")
# Contacts exchanged: out of the proposals, both ways, until the member says
# it did not work out.
IN_RELATION = "EN_RELATION"


def _profile(row: DatingProfileRow) -> Profile:
    return Profile(
        profile_id=row.id,
        user_id=row.user_id,
        first_name=row.first_name,
        age=row.age,
        sex=row.sex,
        profession=row.profession,
        country=row.country,
        city=row.city,
        photo_key=row.photo_key,
        description=row.description,
        looking=tuple(row.looking or ()),
        seeking=row.seeking,
        age_min=row.age_min,
        age_max=row.age_max,
        traits={str(k): str(v) for k, v in (row.traits or {}).items()},
        wishes=tuple(w for w in (Wish.from_dict(raw) for raw in row.wishes or []) if w),
        face=tuple(float(x) for x in row.face or ()),
        rating=row.rating,
        created_at=row.created_at,
    )


def _side(profile_id: uuid.UUID, raw: dict[str, int]) -> Side:
    return Side(
        profile_id=profile_id,
        sent=int(raw.get("sent", 0)),
        photos=int(raw.get("photos", 0)),
        packs=int(raw.get("packs", 1)),
        confirmed=bool(raw.get("confirmed", 0)),
        last_at=int(raw.get("last_at", 0)),
    )


def _raw(side: Side) -> dict[str, int]:
    return {
        "sent": side.sent,
        "photos": side.photos,
        "packs": side.packs,
        "confirmed": int(side.confirmed),
        "last_at": side.last_at,
    }


def _talk(row: DatingTalkRow) -> Talk:
    return Talk(
        talk_id=row.id,
        first=_side(row.first_profile, row.first_side or {}),
        second=_side(row.second_profile, row.second_side or {}),
        status=row.status,
        created_at=row.created_at,
    )


class SqlAlchemyDatingStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _row_of(self, user_id: uuid.UUID) -> DatingProfileRow | None:
        return (
            await self._session.execute(
                select(DatingProfileRow).where(DatingProfileRow.user_id == user_id)
            )
        ).scalar_one_or_none()

    async def profile_of(self, user_id: uuid.UUID) -> Profile | None:
        row = await self._row_of(user_id)
        return _profile(row) if row is not None and row.status == ACTIVE else None

    async def profile(self, profile_id: uuid.UUID) -> Profile | None:
        row = await self._session.get(DatingProfileRow, profile_id)
        return _profile(row) if row is not None and row.status == ACTIVE else None

    async def add(self, profile: Profile) -> None:
        self._session.add(
            DatingProfileRow(
                id=profile.profile_id,
                user_id=profile.user_id,
                status=ACTIVE,
                first_name=profile.first_name,
                age=profile.age,
                sex=profile.sex,
                profession=profile.profession,
                country=profile.country,
                city=profile.city,
                photo_key=profile.photo_key,
                description=profile.description,
                looking=list(profile.looking),
                seeking=profile.seeking,
                age_min=profile.age_min,
                age_max=profile.age_max,
                traits=dict(profile.traits),
                wishes=[wish.as_dict() for wish in profile.wishes],
                created_at=profile.created_at,
            )
        )
        await self._session.flush()

    async def refused_minor(self, user_id: uuid.UUID) -> bool:
        row = await self._row_of(user_id)
        return row is not None and row.status == REFUSED_MINOR

    async def refuse_minor(self, user_id: uuid.UUID, *, now: datetime) -> None:
        """Remember the refusal, and nothing else about the person."""
        if await self._row_of(user_id) is None:
            self._session.add(
                DatingProfileRow(
                    id=uuid.uuid4(), user_id=user_id, status=REFUSED_MINOR, created_at=now
                )
            )
            await self._session.flush()

    async def blocked(self, user_id: uuid.UUID) -> bool:
        row = await self._row_of(user_id)
        return row is not None and row.status == BLOCKED

    async def block(self, user_id: uuid.UUID, reason: str, *, now: datetime) -> None:
        """Out of Rencontre, the profile kept as it was; an open talk is closed."""
        row = await self._row_of(user_id)
        if row is not None and row.status == BLOCKED:
            return
        if row is None:
            row = DatingProfileRow(id=uuid.uuid4(), user_id=user_id, status="", created_at=now)
            self._session.add(row)
        else:
            talk = await self.open_talk_of(row.id)
            if talk is not None:
                talk.close()
                await self.save_talk(talk)
        was = (row.status, reason, now.isoformat(timespec="seconds"))
        row.traits = {**(row.traits or {}), **dict(zip(_BLOCK_KEYS, was, strict=True))}
        row.status = BLOCKED
        await self._session.flush()

    async def unblock(self, user_id: uuid.UUID) -> bool:
        """Back as before; someone who had no profile may create one."""
        row = await self._row_of(user_id)
        if row is None or row.status != BLOCKED:
            return False
        was = row.traits.get("_blocked_was")
        if was:
            row.status = was
            row.traits = {k: v for k, v in row.traits.items() if k not in _BLOCK_KEYS}
        else:
            await self._session.delete(row)
        await self._session.flush()
        return True

    async def named(self, user_id: uuid.UUID) -> Profile | None:
        """The profile whatever its status, for a name in a message."""
        row = await self._row_of(user_id)
        return _profile(row) if row is not None and row.status in (ACTIVE, IN_RELATION) else None

    async def in_relation(self, user_id: uuid.UUID) -> bool:
        row = await self._row_of(user_id)
        return row is not None and row.status == IN_RELATION

    async def start_relation(self, *user_ids: uuid.UUID) -> None:
        for user_id in user_ids:
            row = await self._row_of(user_id)
            if row is not None and row.status == ACTIVE:
                row.status = IN_RELATION
        await self._session.flush()

    async def withdraw(self, user_id: uuid.UUID) -> None:
        row = await self._row_of(user_id)
        if row is not None and row.status in (ACTIVE, IN_RELATION):
            await self._session.delete(row)
            await self._session.flush()

    async def back_on_market(self, user_id: uuid.UUID) -> None:
        row = await self._row_of(user_id)
        if row is not None and row.status == IN_RELATION:
            row.status = ACTIVE
            await self._session.flush()

    async def said_yes_to(self, profile_id: uuid.UUID) -> list[Profile]:
        rows = (
            await self._session.execute(
                select(DatingProfileRow)
                .join(DatingAnswerRow, DatingAnswerRow.to_profile == DatingProfileRow.id)
                .where(
                    DatingAnswerRow.from_profile == profile_id,
                    DatingAnswerRow.liked.is_(True),
                    DatingProfileRow.status == ACTIVE,
                )
                .order_by(DatingAnswerRow.created_at.desc())
                .limit(5)
            )
        ).scalars()
        return [_profile(row) for row in rows]

    async def passed_on(self, profile_id: uuid.UUID) -> list[Profile]:
        rows = (
            await self._session.execute(
                select(DatingProfileRow)
                .join(DatingAnswerRow, DatingAnswerRow.to_profile == DatingProfileRow.id)
                .where(
                    DatingAnswerRow.from_profile == profile_id,
                    DatingAnswerRow.liked.is_(False),
                    DatingProfileRow.status == ACTIVE,
                )
                .order_by(DatingAnswerRow.created_at.desc())
            )
        ).scalars()
        return [_profile(row) for row in rows]

    async def update_photo(self, user_id: uuid.UUID, photo_key: str) -> None:
        row = await self._row_of(user_id)
        if row is not None:
            row.photo_key = photo_key
            await self._session.flush()

    async def refusals(self) -> dict[uuid.UUID, tuple[int, int]]:
        rows = await self._session.execute(
            select(
                DatingAnswerRow.to_profile,
                func.count().filter(DatingAnswerRow.liked.is_(False)),
                func.count(),
            ).group_by(DatingAnswerRow.to_profile)
        )
        return {profile: (int(no), int(total)) for profile, no, total in rows.all()}

    async def update_looking(self, user_id: uuid.UUID, looking: tuple[str, ...]) -> None:
        row = await self._row_of(user_id)
        if row is not None:
            row.looking = list(looking)
            await self._session.flush()

    async def update_attributes(
        self, user_id: uuid.UUID, traits: dict[str, str], wishes: tuple[Wish, ...]
    ) -> None:
        row = await self._row_of(user_id)
        if row is not None:
            row.traits = dict(traits)
            row.wishes = [wish.as_dict() for wish in wishes]
            await self._session.flush()

    async def attribute_keys(self) -> set[str]:
        """Every key a member's traits or wishes already use: the vocabulary grows."""
        rows = await self._session.execute(select(DatingProfileRow.traits, DatingProfileRow.wishes))
        keys: set[str] = set()
        for traits, wishes in rows.all():
            keys.update(str(key) for key in (traits or {}))
            keys.update(str(w.get("key")) for w in wishes or [] if isinstance(w, dict))
        return keys

    async def update_ages(self, user_id: uuid.UUID, low: int | None, high: int | None) -> None:
        row = await self._row_of(user_id)
        if row is not None:
            row.age_min, row.age_max = low, high
            await self._session.flush()

    async def rating_starts(self) -> dict[uuid.UUID, tuple[float | None, str]]:
        rows = await self._session.execute(
            select(
                DatingProfileRow.id, DatingProfileRow.rating_start, DatingProfileRow.rating_photo
            )
        )
        return {pid: (start, photo or "") for pid, start, photo in rows.all()}

    async def update_rating(
        self, profile_id: uuid.UUID, rating: float, start: float | None, photo: str
    ) -> None:
        row = await self._session.get(DatingProfileRow, profile_id)
        if row is not None:
            row.rating, row.rating_start, row.rating_photo = rating, start, photo
            await self._session.flush()

    async def members(self) -> list[Profile]:
        rows = (
            await self._session.execute(
                select(DatingProfileRow).where(
                    DatingProfileRow.status == ACTIVE,
                    # No valid photo, no proposal: the account waits for one
                    # (decision of 25 Nov 2026).
                    DatingProfileRow.photo_key != "",
                )
            )
        ).scalars()
        return [_profile(row) for row in rows]

    async def pool(self, member: Profile, *, matched_since: datetime) -> list[Profile]:
        """One query instead of every profile loaded and filtered in Python
        (architecture v2, 2 Dec 2026)."""
        other = DatingProfileRow
        answered = select(DatingAnswerRow.id).where(
            DatingAnswerRow.from_profile == member.profile_id,
            DatingAnswerRow.to_profile == other.id,
        )
        refused_me = select(DatingAnswerRow.id).where(
            DatingAnswerRow.from_profile == other.id,
            DatingAnswerRow.to_profile == member.profile_id,
            DatingAnswerRow.liked.is_(False),
        )
        matched = select(DatingTalkRow.id).where(
            DatingTalkRow.status == MATCHED,
            DatingTalkRow.created_at >= matched_since,
            or_(DatingTalkRow.first_profile == other.id, DatingTalkRow.second_profile == other.id),
        )
        rows = (
            await self._session.execute(
                select(other).where(
                    other.status == ACTIVE,
                    other.photo_key != "",
                    other.id != member.profile_id,
                    other.sex == member.sought_sex,
                    ~answered.exists(),
                    ~refused_me.exists(),
                    ~matched.exists(),
                )
            )
        ).scalars()
        return [_profile(row) for row in rows]

    async def answered(self, profile_id: uuid.UUID) -> set[str]:
        rows = await self._session.execute(
            select(DatingAnswerRow.to_profile).where(DatingAnswerRow.from_profile == profile_id)
        )
        return {str(value) for value in rows.scalars()}

    async def passed_by(self, profile_id: uuid.UUID) -> set[str]:
        rows = await self._session.execute(
            select(DatingAnswerRow.from_profile).where(
                DatingAnswerRow.to_profile == profile_id, DatingAnswerRow.liked.is_(False)
            )
        )
        return {str(value) for value in rows.scalars()}

    async def answer(
        self,
        *,
        from_profile: uuid.UUID,
        to_profile: uuid.UUID,
        liked: bool,
        score: float,
        now: datetime,
    ) -> None:
        existing = (
            await self._session.execute(
                select(DatingAnswerRow).where(
                    DatingAnswerRow.from_profile == from_profile,
                    DatingAnswerRow.to_profile == to_profile,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.liked = liked
        else:
            self._session.add(
                DatingAnswerRow(
                    id=uuid.uuid4(),
                    from_profile=from_profile,
                    to_profile=to_profile,
                    liked=liked,
                    score=score,
                    created_at=now,
                )
            )
        await self._session.flush()

    async def likes(self, from_profile: uuid.UUID, to_profile: uuid.UUID) -> bool | None:
        value = (
            await self._session.execute(
                select(DatingAnswerRow.liked).where(
                    DatingAnswerRow.from_profile == from_profile,
                    DatingAnswerRow.to_profile == to_profile,
                )
            )
        ).scalar_one_or_none()
        return None if value is None else bool(value)

    async def talk(self, talk_id: uuid.UUID) -> Talk | None:
        row = await self._session.get(DatingTalkRow, talk_id)
        return _talk(row) if row is not None else None

    async def open_talk_of(self, profile_id: uuid.UUID) -> Talk | None:
        row = (
            await self._session.execute(
                select(DatingTalkRow)
                .where(
                    DatingTalkRow.status == OPEN,
                    or_(
                        DatingTalkRow.first_profile == profile_id,
                        DatingTalkRow.second_profile == profile_id,
                    ),
                )
                .order_by(DatingTalkRow.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return _talk(row) if row is not None else None

    async def answer_counts(self, profile_id: uuid.UUID) -> tuple[int, int]:
        """How many yeses and noes the member gave in all."""
        rows = await self._session.execute(
            select(DatingAnswerRow.liked, func.count())
            .where(DatingAnswerRow.from_profile == profile_id)
            .group_by(DatingAnswerRow.liked)
        )
        counts = {bool(liked): int(number) for liked, number in rows.all()}
        return counts.get(True, 0), counts.get(False, 0)

    async def recent_answers(
        self, profile_id: uuid.UUID, limit: int = 6
    ) -> list[tuple[Profile, bool, str | None]]:
        """The member's latest answers, newest first: who, yes or no, why."""
        rows = await self._session.execute(
            select(DatingAnswerRow.to_profile, DatingAnswerRow.liked, DatingAnswerRow.reason)
            .where(DatingAnswerRow.from_profile == profile_id)
            .order_by(DatingAnswerRow.created_at.desc())
            .limit(limit)
        )
        answers: list[tuple[Profile, bool, str | None]] = []
        for target, liked, reason in rows.all():
            other = await self.profile(target)
            if other is not None:
                answers.append((other, bool(liked), reason))
        return answers

    async def note_reason(
        self, from_profile: uuid.UUID, to_profile: uuid.UUID, reason: str
    ) -> None:
        row = (
            await self._session.execute(
                select(DatingAnswerRow).where(
                    DatingAnswerRow.from_profile == from_profile,
                    DatingAnswerRow.to_profile == to_profile,
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            row.reason = reason[:500]

    async def update_description(self, user_id: uuid.UUID, description: str) -> None:
        row = await self._row_of(user_id)
        if row is not None:
            row.description = description

    async def update_face(self, user_id: uuid.UUID, face: tuple[float, ...]) -> None:
        row = await self._row_of(user_id)
        if row is not None:
            row.face = list(face)

    async def all_answers(self) -> dict[uuid.UUID, list[tuple[uuid.UUID, bool]]]:
        rows = await self._session.execute(
            select(DatingAnswerRow.from_profile, DatingAnswerRow.to_profile, DatingAnswerRow.liked)
        )
        answers: dict[uuid.UUID, list[tuple[uuid.UUID, bool]]] = {}
        for source, target, liked in rows.all():
            answers.setdefault(source, []).append((target, bool(liked)))
        return answers

    async def last_wrote(self) -> dict[uuid.UUID, datetime]:
        """Per user, when they last wrote to idia."""
        rows = await self._session.execute(
            text(
                "select sender_user_id, max(received_at) from inbound_messages "
                "where sender_user_id is not null group by sender_user_id"
            )
        )
        return {uuid.UUID(str(user)): at for user, at in rows.all() if at is not None}

    async def open_to_profiles(self, user_id: uuid.UUID) -> bool:
        cards = await self._session.scalar(
            text(
                "select count(*) from outbound_messages o join users u "
                "on u.phone_e164 = o.recipient_phone where u.id = :user "
                # A card, as ``presentation.exact.card`` writes it.
                "and o.text ~ '^[^\\n]+ · [0-9]{2}( ans)? · [^\\n]+ · [^\\n]+$' "
                "and o.queued_at > coalesce((select max(i.received_at) from inbound_messages i "
                "where i.sender_phone = u.phone_e164), '-infinity')"
            ),
            {"user": user_id},
        )
        return int(cards or 0) < UNANSWERED_PROFILES

    async def matched_since(self, profile_id: uuid.UUID, since: datetime) -> bool:
        """A match opened since ``since``: the member is not shown anyone else."""
        found = await self._session.execute(
            select(DatingTalkRow.id)
            .where(
                DatingTalkRow.status == MATCHED,
                DatingTalkRow.created_at >= since,
                or_(
                    DatingTalkRow.first_profile == profile_id,
                    DatingTalkRow.second_profile == profile_id,
                ),
            )
            .limit(1)
        )
        return found.first() is not None

    async def ever_talked(self, a: uuid.UUID, b: uuid.UUID) -> bool:
        found = await self._session.scalar(
            select(DatingTalkRow.id).where(
                or_(
                    and_(DatingTalkRow.first_profile == a, DatingTalkRow.second_profile == b),
                    and_(DatingTalkRow.first_profile == b, DatingTalkRow.second_profile == a),
                )
            )
        )
        return found is not None

    async def save_talk(self, talk: Talk) -> None:
        row = await self._session.get(DatingTalkRow, talk.talk_id)
        if row is None:
            row = DatingTalkRow(
                id=talk.talk_id,
                first_profile=talk.first.profile_id,
                second_profile=talk.second.profile_id,
                created_at=talk.created_at,
            )
            self._session.add(row)
        row.status = talk.status
        row.first_side = _raw(talk.first)
        row.second_side = _raw(talk.second)
        await self._session.flush()

    async def open_talks(self) -> list[Talk]:
        rows = await self._session.execute(
            select(DatingTalkRow).where(DatingTalkRow.status == OPEN)
        )
        return [_talk(row) for row in rows.scalars()]

    async def unanswered_yeses(
        self, before: datetime, since: datetime
    ) -> list[tuple[Profile, Profile]]:
        """``(waiting, silent)``: a yes given before ``before`` that the other,
        still active, has neither answered nor turned into a talk."""
        back = aliased(DatingAnswerRow)
        rows = await self._session.execute(
            select(DatingAnswerRow.from_profile, DatingAnswerRow.to_profile).where(
                DatingAnswerRow.liked.is_(True),
                DatingAnswerRow.created_at < before,
                DatingAnswerRow.created_at >= since,
                ~select(back.id)
                .where(
                    back.from_profile == DatingAnswerRow.to_profile,
                    back.to_profile == DatingAnswerRow.from_profile,
                )
                .exists(),
            )
        )
        pairs: list[tuple[Profile, Profile]] = []
        for waiting_id, silent_id in rows.all():
            waiting, silent = await self.profile(waiting_id), await self.profile(silent_id)
            if waiting is not None and silent is not None:
                pairs.append((waiting, silent))
        return pairs

    async def liked_by_both(self, profile_id: uuid.UUID) -> list[uuid.UUID]:
        mine = aliased(DatingAnswerRow)
        rows = await self._session.execute(
            select(DatingAnswerRow.from_profile)
            .where(
                DatingAnswerRow.to_profile == profile_id,
                DatingAnswerRow.liked.is_(True),
                DatingAnswerRow.from_profile.in_(
                    select(mine.to_profile).where(
                        mine.from_profile == profile_id, mine.liked.is_(True)
                    )
                ),
            )
            .order_by(DatingAnswerRow.created_at)
        )
        return list(rows.scalars())
