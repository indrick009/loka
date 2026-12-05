"""The places guide on PostgreSQL (``domain/place_store.PlacesStore``).

The base is small and per city: the places of the city are read and scored here,
which keeps the matching rule in the domain (``places.score``).
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from loka.bounded_contexts.services.domain.places import (
    Experience,
    FoundPlace,
    Place,
    score,
)
from loka.bounded_contexts.services.infrastructure.place_models import (
    PlaceExperienceRow,
    PlaceRow,
)

# A city's places read at most, before scoring.
SCANNED = 500
# What members said, shown per place.
SAID = 2


class SqlAlchemyPlacesStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search_places(
        self, *, city: str | None, words: list[str], limit: int
    ) -> list[FoundPlace]:
        statement = select(PlaceRow).where(PlaceRow.active.is_(True)).limit(SCANNED)
        if city:
            statement = statement.where(func.lower(PlaceRow.city) == city.lower())
        places = [_place(row) for row in (await self._session.execute(statement)).scalars()]
        scored = [(score(p, words), p) for p in places] if words else [(1, p) for p in places]
        best = sorted((s for s in scored if s[0] > 0), key=lambda s: -s[0])[:limit]
        return [await self._found(place) for _, place in best]

    async def save_place(self, place: Place) -> None:
        row = await self._session.get(PlaceRow, place.place_id)
        if row is None:
            row = PlaceRow(id=place.place_id, created_at=place.created_at)
            self._session.add(row)
        row.name, row.kind, row.city = place.name, place.kind, place.city
        row.neighbourhood, row.about, row.tags = place.neighbourhood, place.about, list(place.tags)
        row.latitude, row.longitude = place.latitude, place.longitude
        row.source, row.added_by, row.active = place.source, place.added_by, place.active
        await self._session.flush()

    async def add_experience(self, experience: Experience) -> None:
        self._session.add(
            PlaceExperienceRow(
                id=experience.experience_id,
                place_id=experience.place_id,
                member_user_id=experience.member_user_id,
                text=experience.text,
                rating=experience.rating,
                created_at=experience.created_at,
            )
        )
        await self._session.flush()

    async def _found(self, place: Place) -> FoundPlace:
        rows = (
            await self._session.execute(
                select(PlaceExperienceRow)
                .where(PlaceExperienceRow.place_id == place.place_id)
                .order_by(PlaceExperienceRow.created_at.desc())
            )
        ).scalars().all()
        marks = [row.rating for row in rows if row.rating is not None]
        return FoundPlace(
            place=place,
            rating=round(sum(marks) / len(marks), 1) if marks else None,
            reviews=len(rows),
            said=tuple(row.text for row in rows[:SAID]),
        )


def _place(row: PlaceRow) -> Place:
    return Place(
        place_id=row.id,
        name=row.name,
        kind=row.kind,
        city=row.city,
        neighbourhood=row.neighbourhood,
        about=row.about,
        tags=tuple(row.tags or ()),
        latitude=row.latitude,
        longitude=row.longitude,
        source=row.source,
        added_by=row.added_by,
        created_at=row.created_at,
        active=row.active,
    )
