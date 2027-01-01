"""Ask a payer's phone for the fee that unlocks someone's contact."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Protocol

from loka.bounded_contexts.payment.domain.contact_unlock import (
    DATING_PLUS,
    ContactUnlock,
    fee_for,
)
from loka.bounded_contexts.payment.domain.value_objects.mobile_operator import (
    Operator,
    local_number,
    operator_named,
    operator_of,
)

_NO = ("non", "no", "pas maintenant", "plus tard", "annule")
# « Payé » was not understood (Bérenger, 29 Dec 2026).
_YES = ("payer", "paye", "payé", "oui", "yes", "ok", "d'accord", "dac", "vas-y", "go")

_DENIES = frozenset({"pas", "aucun", "aucune", "sans", "jamais", "not", "without", "don"})

NEEDS_NUMBER = "needs-number"
OTHER_NUMBER = "other-number"
"""He named an operator his WhatsApp number is not on: ask that number."""
"""The member must send an MTN or Orange number: his own is neither, or the
one he typed is neither (owner, 29 Dec 2026)."""


class MobileMoney(Protocol):
    async def request(
        self, *, reservation_id: uuid.UUID, amount_xaf: int, payer_phone: str, label: str
    ) -> str | None: ...

    async def status(self, reference: str) -> str | None: ...


class UnlockStore(Protocol):
    async def save(self, unlock: ContactUnlock) -> None: ...

    async def awaits(
        self, payer_user_id: uuid.UUID, subject_id: uuid.UUID, purpose: str, payer_phone: str
    ) -> bool:
        """Whether this same request already waits on that phone."""
        ...


class OperatorSwitch(Protocol):
    """The operators the owner marked unavailable, and who waits for them."""

    async def is_down(self, operator: str) -> bool: ...

    async def remember(self, operator: str, user_id: uuid.UUID) -> None: ...

    async def payer_number(self, user_id: uuid.UUID) -> str | None:
        """The number this member last chose to pay with, when not his own."""
        ...

    async def keep_payer_number(self, user_id: uuid.UUID, phone: str) -> None: ...


def payer_answer(text: str | None, own_phone: str) -> str | None:
    """The number to charge: his own on a yes, the one he typed, ``""`` for no,
    ``None`` when he said neither, ``NEEDS_NUMBER`` when the number is not an
    MTN or Orange one."""
    folded = (text or "").strip().casefold()
    digits = re.sub(r"\D", "", folded)
    if len(digits) >= 9:
        typed = local_number(digits) or digits[-9:]
        return f"+237{typed}" if operator_of(typed) else NEEDS_NUMBER
    if folded.startswith(_NO):
        return ""
    if _DENIES & set(re.findall(r"[a-zéèà]+", folded)):
        # « J'ai pas de numéro camerounais avec momo » was charged for naming
        # MoMo (Joseph, 30 Dec 2026): what he does not have is never charged.
        return None
    named = operator_named(folded)
    if named is not None:
        # « J'ai seulement Orange Money » (Patrick, 28 Dec 2026) was read as
        # nothing and answered « c'est noté »: it names the number to use.
        return own_phone if operator_of(own_phone) == named else OTHER_NUMBER
    if folded.startswith(_YES):
        return own_phone if operator_of(own_phone) else NEEDS_NUMBER
    return None


def wants_to_pay(text: str | None) -> bool:
    """A number to charge, or PAYER: said once the request is out or has failed.

    Donald sent another number after the request; the conversation's model, which
    cannot charge anyone, promised it would be used (29 Dec 2026)."""
    folded = (text or "").strip().casefold()
    digits = re.sub(r"\D", "", folded)
    return folded.startswith(("payer", "paye", "payé")) or (
        len(digits) in (9, 12) and operator_of(digits) is not None
    )


class UnlockContact:
    def __init__(
        self, payments: MobileMoney, store: UnlockStore, switch: OperatorSwitch | None = None
    ) -> None:
        self._payments = payments
        self._store = store
        self._switch = switch

    async def payer(self, text: str | None, own_phone: str, user_id: uuid.UUID) -> str | None:
        """``payer_answer``, with the number the member chose before in place of
        his WhatsApp one. Patrick gave his Orange number, was told Orange was
        down, and PAYER the next day would have charged his MTN line again
        (29 Dec 2026)."""
        chosen = await self._switch.payer_number(user_id) if self._switch else None
        usual = chosen or own_phone
        answer = payer_answer(text, usual)
        if answer == OTHER_NUMBER and chosen is not None:
            # He names the operator of his own line, not of the number kept.
            answer = payer_answer(text, own_phone)
        if self._switch is not None and answer and answer.startswith("+") and answer != usual:
            await self._switch.keep_payer_number(user_id, answer)
        return answer

    async def down_for(self, payer_phone: str, payer_user_id: uuid.UUID) -> Operator | None:
        """The operator of this number when the owner marked it unavailable; the
        payer is then remembered, to be told when it works again."""
        operator = operator_of(payer_phone)
        if operator is None or self._switch is None:
            return None
        if not await self._switch.is_down(operator):
            return None
        await self._switch.remember(operator, payer_user_id)
        return operator

    async def request(
        self,
        *,
        payer_user_id: uuid.UUID,
        target_user_id: uuid.UUID,
        purpose: str,
        subject_id: uuid.UUID,
        payer_phone: str,
        now: datetime,
        amount_xaf: int | None = None,
        label: str | None = None,
    ) -> bool:
        """``amount_xaf`` and ``label`` for a purpose priced elsewhere (a service).

        The same request already waiting on that phone is not sent twice."""
        if await self._store.awaits(payer_user_id, subject_id, purpose, payer_phone):
            return True
        unlock_id = uuid.uuid4()
        amount = amount_xaf if amount_xaf is not None else fee_for(purpose)
        reference = await self._payments.request(
            reservation_id=unlock_id,
            amount_xaf=amount,
            payer_phone=payer_phone,
            label=label
            or (
                "idia - questions supplementaires"
                if purpose == DATING_PLUS
                else f"idia - mise en relation {purpose.lower()}"
            ),
        )
        if reference is None:
            return False
        unlock = ContactUnlock.requested(
            payer_user_id=payer_user_id,
            target_user_id=target_user_id,
            purpose=purpose,
            subject_id=subject_id,
            payer_phone=payer_phone,
            payment_reference=reference,
            now=now,
            amount_xaf=amount,
        )
        unlock.unlock_id = unlock_id
        await self._store.save(unlock)
        return True
