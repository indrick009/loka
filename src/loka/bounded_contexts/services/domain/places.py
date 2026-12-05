"""Places: a guide « like Google », filled by members and venues (decision of 4 Dec 2026).

idia proposes only the places of its own base, with what members said of them;
when it has none it says so honestly and never names one from memory. The base
grows from members' shared experiences and from venue managers who register
their place (step 6).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime

from loka.shared.domain.errors import DomainError

# Words that say nothing about a place.
_EMPTY = frozenset(
    {
        "les", "des", "une", "pour", "avec", "dans", "sur", "par", "pas", "que", "qui", "quoi",
        "est", "son", "ses", "mon", "mes", "ton", "tes", "endroit", "lieu", "coin", "truc", "bien",
        "bon", "tres", "plus", "aller", "faire", "veux", "voudrais", "cherche", "the", "and", "for",
        "with", "place", "spot",
    }
)


def words_of(text: str) -> list[str]:
    """The words a search matches on: folded, without the empty ones."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", plain)
    return list(dict.fromkeys(w for w in words if len(w) >= 3 and w not in _EMPTY))


def score(place: Place, words: list[str]) -> int:
    """How many of the words the place answers (a word's start is enough)."""
    haystack = set(
        words_of(
            " ".join((place.name, place.kind, place.about, place.neighbourhood or "", *place.tags))
        )
    )
    return sum(1 for w in words if any(h.startswith(w[:5]) for h in haystack))


# Who added the place: a member who went there, or its manager.
MEMBER = "MEMBER"
OWNER = "OWNER"


@dataclass(frozen=True, slots=True)
class Place:
    place_id: uuid.UUID
    name: str
    # What it is, in a few words: « café », « lounge », « hôtel », « salle des fêtes ».
    kind: str
    city: str
    neighbourhood: str | None
    # What it offers, for the search and for the model; never sent as written.
    about: str
    tags: tuple[str, ...]
    latitude: float | None
    longitude: float | None
    source: str
    added_by: uuid.UUID | None
    created_at: datetime
    active: bool = True

    @classmethod
    def new(
        cls,
        name: str,
        *,
        kind: str,
        city: str,
        about: str = "",
        neighbourhood: str | None = None,
        tags: tuple[str, ...] = (),
        latitude: float | None = None,
        longitude: float | None = None,
        source: str = MEMBER,
        added_by: uuid.UUID | None = None,
        now: datetime,
    ) -> Place:
        name, kind, city = " ".join(name.split()), " ".join(kind.split()), city.strip()
        if not name or not city:
            raise DomainError("a place has a name and a city")
        if source not in (MEMBER, OWNER):
            raise DomainError(
                "a place comes from a member or its manager", context={"source": source}
            )
        return cls(
            place_id=uuid.uuid4(),
            name=name[:120],
            kind=kind[:60] or "lieu",
            city=city,
            neighbourhood=(neighbourhood or "").strip() or None,
            about=" ".join(about.split())[:600],
            tags=tuple(t.strip().lower() for t in tags if t.strip())[:12],
            latitude=latitude,
            longitude=longitude,
            source=source,
            added_by=added_by,
            created_at=now,
        )


@dataclass(frozen=True, slots=True)
class Experience:
    """What a member lived there, in his words, and his mark out of 5."""

    experience_id: uuid.UUID
    place_id: uuid.UUID
    member_user_id: uuid.UUID
    text: str
    rating: int | None
    created_at: datetime

    @classmethod
    def new(
        cls,
        place_id: uuid.UUID,
        member_user_id: uuid.UUID,
        *,
        text: str,
        rating: int | None,
        now: datetime,
    ) -> Experience:
        text = " ".join(text.split())
        if not text:
            raise DomainError("an experience says what was lived")
        if rating is not None and not 1 <= rating <= 5:
            raise DomainError("a mark is from 1 to 5", context={"rating": rating})
        return cls(uuid.uuid4(), place_id, member_user_id, text[:600], rating, now)


@dataclass(frozen=True, slots=True)
class FoundPlace:
    """A place as a search returns it, with what members said."""

    place: Place
    rating: float | None
    reviews: int
    said: tuple[str, ...]
