"""A website request: idia's developer builds it (decision of 13 Dec 2026).

The rules, each the owner's:

- the client says what the site is for; idia gathers what a developer needs;
- the brief goes to idia's validated developers, without the client's number;
  the first who sends a quote takes the request (one developer per site);
- the client accepts the quote or not; a deposit (``pricing``) is paid before
  any work, the rest once the site is shown to him;
- everything goes through idia: the developer and the client never see each
  other's number; their questions and answers are relayed;
- the developer earns a share of the quote once the balance is paid; nothing
  is paid out for now, what is owed is only recorded (``Earning``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from loka.bounded_contexts.services.domain.design import Earning
from loka.shared.domain.errors import DomainError, InvalidStateTransition

WEBSITE = "website"

# The brief is written with the client; it waits for a developer's quote; the
# client weighs the quote; the deposit is due; the developer builds; the site
# is shown and the balance due; done.
BRIEFING = "BRIEFING"
QUOTING = "QUOTING"
QUOTED = "QUOTED"
DEPOSIT_DUE = "DEPOSIT_DUE"
BUILDING = "BUILDING"
READY = "READY"
DELIVERED = "DELIVERED"
CANCELLED = "CANCELLED"
# Before the deposit is paid, the client may still give up.
CANCELLABLE = (BRIEFING, QUOTING, QUOTED, DEPOSIT_DUE)
# What the client sends for the site (logo, photos), at most.
MAX_ATTACHMENTS = 15
# A quote below this is a typo, not a website.
MIN_QUOTE_XAF = 5_000


@dataclass(slots=True)
class WebsiteRequest:
    request_id: uuid.UUID
    client_user_id: uuid.UUID
    # What the client wants, in their words, gathered by the model.
    brief: str
    status: str
    created_at: datetime
    attachments: list[str] = field(default_factory=list)
    # The developer who quoted first, and his price.
    dev_id: uuid.UUID | None = None
    quote_xaf: int | None = None
    # Where the developer shows the site once built.
    site_url: str | None = None
    # The number the current payment was asked on, once it was.
    payer_phone: str | None = None
    deposit_paid_at: datetime | None = None
    balance_paid_at: datetime | None = None

    @classmethod
    def start(cls, client_user_id: uuid.UUID, *, now: datetime) -> WebsiteRequest:
        return cls(uuid.uuid4(), client_user_id, "", BRIEFING, now)

    @property
    def reference(self) -> str:
        """What a developer writes to say which site he means."""
        return f"W-{self.request_id.hex[:4].upper()}"

    def deposit_xaf(self, percent: int) -> int:
        return (self.quote_xaf or 0) * percent // 100

    def balance_xaf(self, percent: int) -> int:
        return (self.quote_xaf or 0) - self.deposit_xaf(percent)

    def due_xaf(self, percent: int) -> int | None:
        """What the client pays now: the deposit, then the balance."""
        if self.status == DEPOSIT_DUE:
            return self.deposit_xaf(percent)
        if self.status == READY:
            return self.balance_xaf(percent)
        return None

    def describe(self, brief: str) -> None:
        if self.status != BRIEFING:
            raise InvalidStateTransition("the brief is closed once sent to the developers")
        self.brief = " ".join(brief.split())

    def attach(self, media_key: str) -> None:
        if self.status not in (BRIEFING, QUOTING, QUOTED, DEPOSIT_DUE, BUILDING):
            raise InvalidStateTransition("the site is built already")
        if len(self.attachments) >= MAX_ATTACHMENTS:
            raise DomainError("too many files", context={"max": MAX_ATTACHMENTS})
        if media_key not in self.attachments:
            self.attachments.append(media_key)

    def submit(self) -> None:
        """The brief is enough: it goes to the developers for a quote."""
        if self.status != BRIEFING:
            raise InvalidStateTransition("sent already", context={"status": self.status})
        if not self.brief:
            raise DomainError("no quote before the client said what they need")
        self.status = QUOTING

    def quote(self, dev_id: uuid.UUID, amount_xaf: int) -> None:
        """The first developer to quote takes the request."""
        if self.status != QUOTING:
            raise InvalidStateTransition("taken or not open", context={"status": self.status})
        if amount_xaf < MIN_QUOTE_XAF:
            raise DomainError("quote too low", context={"min": MIN_QUOTE_XAF})
        self.dev_id, self.quote_xaf, self.status = dev_id, amount_xaf, QUOTED

    def accept(self) -> None:
        if self.status != QUOTED:
            raise InvalidStateTransition("no quote to accept", context={"status": self.status})
        self.status = DEPOSIT_DUE

    def payment_requested(self, phone: str) -> None:
        if self.status not in (DEPOSIT_DUE, READY):
            raise InvalidStateTransition("nothing due", context={"status": self.status})
        self.payer_phone = phone

    def deposit_paid(self, now: datetime) -> None:
        if self.status != DEPOSIT_DUE:
            raise InvalidStateTransition("no deposit due", context={"status": self.status})
        self.deposit_paid_at, self.payer_phone, self.status = now, None, BUILDING

    def ready(self, url: str) -> None:
        """The developer shows the site: the balance is due."""
        if self.status not in (BUILDING, READY):
            raise InvalidStateTransition("not being built", context={"status": self.status})
        self.site_url, self.status = url, READY

    def balance_paid(self, *, share_percent: int, now: datetime) -> Earning:
        if self.status != READY or self.dev_id is None:
            raise InvalidStateTransition("no balance due", context={"status": self.status})
        self.balance_paid_at, self.payer_phone, self.status = now, None, DELIVERED
        amount = (self.quote_xaf or 0) * share_percent // 100
        return Earning(uuid.uuid4(), self.dev_id, self.request_id, amount, now)

    def cancel(self) -> None:
        """Given up before the deposit; once paid, the developer is at work."""
        if self.status not in CANCELLABLE:
            raise InvalidStateTransition("the deposit is paid: the site is being built")
        self.status = CANCELLED
