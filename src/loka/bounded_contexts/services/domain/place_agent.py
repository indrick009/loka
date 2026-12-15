"""The model that answers a search for a place (decision of 4 Dec 2026, step 5).

The code decides what is true — only the places of idia's base, with what
members said — and the agent says it in the member's language and register
(skill ``kora-ai-decides``). It never names a place its tool did not return.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from loka.bounded_contexts.services.domain.service_agent import ServiceLine


@dataclass(frozen=True, slots=True)
class PlaceSituation:
    # The city known for him, if any.
    city: str | None
    thread: list[ServiceLine] = field(default_factory=list)
    message: str = ""
    language: str = "fr"
    register: str | None = None


class PlaceActions(Protocol):
    async def search(self, what: list[str], city: str | None) -> dict[str, Any]: ...

    async def other_service(self) -> dict[str, Any]: ...


class PlaceAgent(Protocol):
    async def conduct(self, situation: PlaceSituation, actions: PlaceActions) -> str | None:
        """idia's reply after its tools acted; ``None`` when the model failed."""
        ...
