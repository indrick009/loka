"""A design request: a flyer, a photo restored, a programme… (decision of 4 Dec 2026).

The rules, each the owner's:

- paid first: nothing reaches a provider before the client's payment settles;
- every provider may answer, until ``ANSWER_HOURS`` after the payment, and the
  client sees at most ``MAX_PROPOSALS``, one per provider;
- the client must choose one; only then is the original delivered;
- only the chosen provider earns, a share of the price (``pricing``); nothing is
  paid out for now, what is owed is only recorded (``Earning``).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from loka.shared.domain.errors import DomainError, InvalidStateTransition

ANSWER_HOURS = 24
MAX_PROPOSALS = 4

# The brief is being written with the client; the price is asked; providers
# work on it; the client chooses; the original went out.
BRIEFING = "BRIEFING"
AWAITING_PAYMENT = "AWAITING_PAYMENT"
OPEN = "OPEN"
DELIVERED = "DELIVERED"
CANCELLED = "CANCELLED"
# Photos the client sends with the brief (the photo to restore…), at most.
MAX_ATTACHMENTS = 10


@dataclass(frozen=True, slots=True)
class Proposal:
    proposal_id: uuid.UUID
    provider_id: uuid.UUID
    # The file as the provider sent it, and the reduced, watermarked copy
    # the client sees (made at step 4).
    original_key: str
    preview_key: str | None
    received_at: datetime


@dataclass(frozen=True, slots=True)
class Earning:
    """What idia owes a provider for a chosen proposal; not paid out yet."""

    earning_id: uuid.UUID
    provider_id: uuid.UUID
    request_id: uuid.UUID
    amount_xaf: int
    created_at: datetime


@dataclass(slots=True)
class DesignRequest:
    request_id: uuid.UUID
    client_user_id: uuid.UUID
    service_key: str
    # What the client wants, in their words, gathered by the model.
    brief: str
    status: str
    price_xaf: int
    created_at: datetime
    paid_at: datetime | None = None
    chosen_id: uuid.UUID | None = None
    # The number the payment was asked on, once it was.
    payer_phone: str | None = None
    attachments: list[str] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)

    @classmethod
    def start(
        cls, client_user_id: uuid.UUID, service_key: str, *, price_xaf: int, now: datetime
    ) -> DesignRequest:
        if price_xaf <= 0:
            raise DomainError("a design request has a price", context={"service": service_key})
        return cls(
            request_id=uuid.uuid4(),
            client_user_id=client_user_id,
            service_key=service_key,
            brief="",
            status=BRIEFING,
            price_xaf=price_xaf,
            created_at=now,
        )

    @property
    def reference(self) -> str:
        """What a provider writes to say which request his file answers."""
        return f"D-{self.request_id.hex[:4].upper()}"

    @property
    def deadline(self) -> datetime | None:
        return self.paid_at + timedelta(hours=ANSWER_HOURS) if self.paid_at else None

    def describe(self, brief: str) -> None:
        """The client's need, completed as the conversation goes."""
        if self.status not in (BRIEFING, AWAITING_PAYMENT):
            raise InvalidStateTransition("the brief is closed once paid")
        self.brief = " ".join(brief.split())

    def attach(self, media_key: str) -> None:
        """A photo for the designers, sent while the need is written."""
        if self.status not in (BRIEFING, AWAITING_PAYMENT):
            raise InvalidStateTransition("the brief is closed once paid")
        if len(self.attachments) >= MAX_ATTACHMENTS:
            raise DomainError("too many photos", context={"max": MAX_ATTACHMENTS})
        if media_key not in self.attachments:
            self.attachments.append(media_key)

    def payment_requested(self, phone: str) -> None:
        if self.status != AWAITING_PAYMENT:
            raise InvalidStateTransition("the price was not given", context={"status": self.status})
        self.payer_phone = phone

    def cancel(self) -> None:
        """Given up before paying; once paid, providers are already at work."""
        if self.status not in (BRIEFING, AWAITING_PAYMENT):
            raise InvalidStateTransition("paid requests are not cancelled")
        self.status = CANCELLED

    def ask_payment(self) -> None:
        if self.status != BRIEFING:
            raise InvalidStateTransition("payment asked twice", context={"status": self.status})
        if not self.brief:
            raise DomainError("no payment before the client said what they need")
        self.status = AWAITING_PAYMENT

    def pay(self, now: datetime) -> None:
        if self.status != AWAITING_PAYMENT:
            raise InvalidStateTransition("nothing to pay", context={"status": self.status})
        self.paid_at = now
        self.status = OPEN

    def takes_proposals(self, now: datetime) -> bool:
        deadline = self.deadline
        return (
            self.status == OPEN
            and deadline is not None
            and now <= deadline
            and len(self.proposals) < MAX_PROPOSALS
        )

    def answered_by(self, provider_id: uuid.UUID) -> bool:
        return any(p.provider_id == provider_id for p in self.proposals)

    def receive(
        self,
        provider_id: uuid.UUID,
        *,
        original_key: str,
        preview_key: str | None,
        now: datetime,
    ) -> Proposal:
        if not self.takes_proposals(now):
            raise InvalidStateTransition(
                "this request takes no more proposals", context={"request": str(self.request_id)}
            )
        if self.answered_by(provider_id):
            raise DomainError("one proposal per provider", context={"provider": str(provider_id)})
        proposal = Proposal(uuid.uuid4(), provider_id, original_key, preview_key, now)
        self.proposals.append(proposal)
        return proposal

    def choose(self, proposal_id: uuid.UUID, *, share_percent: int, now: datetime) -> Earning:
        """The client's choice: the original goes out, the provider's share is owed."""
        if self.status != OPEN:
            raise InvalidStateTransition("nothing to choose", context={"status": self.status})
        chosen = next((p for p in self.proposals if p.proposal_id == proposal_id), None)
        if chosen is None:
            raise DomainError("not a proposal of this request", context={"id": str(proposal_id)})
        self.chosen_id = proposal_id
        self.status = DELIVERED
        return Earning(
            uuid.uuid4(),
            chosen.provider_id,
            self.request_id,
            self.price_xaf * share_percent // 100,
            now,
        )

    @property
    def chosen(self) -> Proposal | None:
        return next((p for p in self.proposals if p.proposal_id == self.chosen_id), None)


@dataclass(frozen=True, slots=True)
class Provider:
    """Someone who answers design requests; registered on WhatsApp."""

    provider_id: uuid.UUID
    user_id: uuid.UUID
    name: str
    service_keys: tuple[str, ...]
    active: bool
    created_at: datetime

    @classmethod
    def join(
        cls, user_id: uuid.UUID, *, name: str, service_keys: tuple[str, ...], now: datetime
    ) -> Provider:
        """Registered on WhatsApp, waiting for the owner: a provider receives
        the clients' briefs and photos, so the owner lets each one in."""
        if not service_keys:
            raise DomainError("a provider offers at least one service")
        return cls(
            provider_id=uuid.uuid4(),
            user_id=user_id,
            name=" ".join(name.split())[:80] or "Prestataire",
            service_keys=service_keys,
            active=False,
            created_at=now,
        )

    def offers(self, service_key: str) -> bool:
        return self.active and service_key in self.service_keys
