"""The port « Prestation de service » persists through."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Protocol

from loka.bounded_contexts.services.domain.catalogue import Service
from loka.bounded_contexts.services.domain.design import DesignRequest, Earning, Provider


class ServicesStore(Protocol):
    async def services(self, *, active_only: bool) -> list[Service]: ...

    async def service(self, key: str) -> Service | None: ...

    async def save_service(self, service: Service) -> None: ...

    async def providers_of(self, service_key: str) -> list[Provider]:
        """The active providers who offer this service."""

    async def provider_of(self, user_id: uuid.UUID) -> Provider | None: ...

    async def provider(self, provider_id: uuid.UUID) -> Provider | None: ...

    async def all_providers(self) -> list[Provider]:
        """Every provider, the ones waiting for the owner too."""

    async def save_provider(self, provider: Provider) -> None: ...

    async def request(self, request_id: uuid.UUID) -> DesignRequest | None: ...

    async def open_request_of(self, client_user_id: uuid.UUID) -> DesignRequest | None:
        """The client's request not delivered yet, if any."""

    async def save_request(self, request: DesignRequest) -> None: ...

    async def answerable(self, service_key: str, *, now: datetime) -> list[DesignRequest]:
        """The paid requests of this service still taking proposals, oldest first."""

    async def record_earning(self, earning: Earning) -> None: ...

    async def owed(self) -> dict[uuid.UUID, int]:
        """What idia owes each provider, in FCFA; nothing is paid out yet."""
