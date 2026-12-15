"""The model that leads a website request (decision of 13 Dec 2026).

The code decides what is true and allowed — the stage of the request, the
quote, what is due — and the agent says it, in the client's language and
register (skill ``kora-ai-decides``). Its tools are the only way anything changes.
"""

from __future__ import annotations

from typing import Any, Protocol

from loka.bounded_contexts.services.domain.service_agent import ServiceSituation


class WebsiteActions(Protocol):
    """Each returns what it did and ``a_dire``: what idia must say now."""

    async def note_brief(self, brief: str) -> dict[str, Any]: ...

    async def submit(self) -> dict[str, Any]: ...

    async def accept_quote(self, member_words: str) -> dict[str, Any]: ...

    async def pay(self, member_words: str, phone: str | None) -> dict[str, Any]: ...

    async def tell_developer(self, message: str) -> dict[str, Any]: ...

    async def cancel(self, member_words: str) -> dict[str, Any]: ...

    async def other_service(self) -> dict[str, Any]: ...


class WebsiteAgent(Protocol):
    async def conduct(self, situation: ServiceSituation, actions: WebsiteActions) -> str | None:
        """idia's reply after its tools acted; ``None`` when the model failed."""
