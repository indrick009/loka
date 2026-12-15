"""The catalogue's open services, told to the idia agent before each message.

Read on every message, so « services on website » reaches the next message
without a restart.
"""

from __future__ import annotations

from loka.bounded_contexts.services.domain.store import ServicesStore


class CatalogueOpenServices:
    def __init__(self, store: ServicesStore) -> None:
        self._store = store

    async def describe(self) -> tuple[str, ...]:
        services = await self._store.services(active_only=True)
        return tuple(f"{s.name_fr}: {s.about}" for s in services)
