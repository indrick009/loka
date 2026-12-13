"""The port website requests persist through."""

from __future__ import annotations

import uuid
from typing import Protocol

from loka.bounded_contexts.services.domain.website import WebsiteRequest


class WebsiteStore(Protocol):
    async def website(self, request_id: uuid.UUID) -> WebsiteRequest | None: ...

    async def open_website_of(self, client_user_id: uuid.UUID) -> WebsiteRequest | None:
        """The client's site not delivered nor cancelled, if any."""

    async def save_website(self, request: WebsiteRequest) -> None: ...

    async def quoting(self) -> list[WebsiteRequest]:
        """The sites waiting for a developer's quote, oldest first."""

    async def websites_of_dev(self, dev_id: uuid.UUID) -> list[WebsiteRequest]:
        """The sites a developer took and has not delivered, oldest first."""
