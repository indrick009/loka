"""The services idia offers under « Prestation de service » (decision of 4 Dec 2026).

A service is a catalogue entry the owner adds, activates or deactivates without
a deploy. A deactivated service is never proposed. Its ``about`` is what the
model is told the service does — facts for the AI to say in the member's own
words, never a sentence sent as is (skill ``kora-ai-decides``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime

from loka.shared.domain.errors import DomainError

# Done by idia's own providers (a design); or a place found and rated by members.
INTERNAL = "INTERNAL"
EXTERNAL = "EXTERNAL"
KINDS = (INTERNAL, EXTERNAL)
_KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


@dataclass(frozen=True, slots=True)
class Service:
    key: str
    name_fr: str
    name_en: str
    kind: str
    # What it does, for the model; the member never reads it as written.
    about: str
    active: bool
    created_at: datetime

    @classmethod
    def new(
        cls, key: str, *, name_fr: str, name_en: str, kind: str, about: str, now: datetime
    ) -> Service:
        if not _KEY.match(key):
            raise DomainError(
                "a service key is lowercase letters, digits and _", context={"key": key}
            )
        if kind not in KINDS:
            raise DomainError("a service is INTERNAL or EXTERNAL", context={"kind": kind})
        if not name_fr.strip() or not about.strip():
            raise DomainError("a service needs a name and what it does", context={"key": key})
        return cls(
            key=key,
            name_fr=name_fr.strip(),
            name_en=(name_en or name_fr).strip(),
            kind=kind,
            about=about.strip(),
            # Added switched off: the owner turns it on once its flow is ready.
            active=False,
            created_at=now,
        )

    def activated(self) -> Service:
        return replace(self, active=True)

    def deactivated(self) -> Service:
        return replace(self, active=False)
