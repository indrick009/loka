"""The port the places guide persists through."""

from __future__ import annotations

from typing import Protocol

from loka.bounded_contexts.services.domain.places import Experience, FoundPlace, Place


class PlacesStore(Protocol):
    async def search_places(
        self, *, city: str | None, words: list[str], limit: int
    ) -> list[FoundPlace]:
        """The active places matching most of ``words`` (folded), best first."""
        ...

    async def save_place(self, place: Place) -> None: ...

    async def add_experience(self, experience: Experience) -> None: ...
