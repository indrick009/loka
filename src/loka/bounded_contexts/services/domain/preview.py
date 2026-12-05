"""The port that turns a provider's file into what the client sees first.

The client sees a reduced copy marked « idia » until he chooses; the original
stays stored and goes out only to him, once chosen (decision of 4 Dec 2026).
"""

from __future__ import annotations

import uuid
from typing import Protocol


class PreviewMaker(Protocol):
    async def make(self, original_key: str, *, request_id: uuid.UUID) -> str | None:
        """The stored preview's key, or ``None`` when the file cannot be read."""
        ...
