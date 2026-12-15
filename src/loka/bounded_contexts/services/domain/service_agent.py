"""The model that leads a « Prestation de service » request (decision of 4 Dec 2026).

The code decides what is true and allowed — the services switched on, the
price, what the request still lacks, whether a payment may be asked — and the
agent says it, in the member's language and register (skill ``kora-ai-decides``).
Its tools are the only way anything changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class ServiceLine:
    """One exchange of the thread: who spoke, and what."""

    speaker: str
    text: str


@dataclass(frozen=True, slots=True)
class ServiceSituation:
    # The services switched on, each « name : what it does — price ».
    offered: list[str]
    # The request as it stands: its service, brief, status, price.
    request: str
    thread: list[ServiceLine] = field(default_factory=list)
    message: str = ""
    language: str = "fr"
    register: str | None = None


class ServiceActions(Protocol):
    """Each returns what it did and ``a_dire``: what idia must say now."""

    async def note_brief(self, brief: str) -> dict[str, Any]: ...

    async def ask_payment(self) -> dict[str, Any]: ...

    async def pay(self, member_words: str, phone: str | None) -> dict[str, Any]: ...

    async def cancel(self, member_words: str) -> dict[str, Any]: ...

    async def choose(self, number: int, member_words: str) -> dict[str, Any]: ...

    async def other_service(self) -> dict[str, Any]: ...


class ServiceAgent(Protocol):
    async def conduct(self, situation: ServiceSituation, actions: ServiceActions) -> str | None:
        """idia's reply after its tools acted; ``None`` when the model failed."""
