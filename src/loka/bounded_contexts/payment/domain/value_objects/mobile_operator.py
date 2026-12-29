"""Which Mobile Money operator a Cameroon number belongs to.

Fapshi only charges MTN Mobile Money and Orange Money. A WhatsApp number on
another network (Camtel Blue 62x, Nexttel 66x, a foreign number) cannot pay,
so the member is asked for an MTN or Orange number instead (owner, 29 Dec
2026). No official, current table was found: these ranges are the common
split, checked on 692 (Orange) and 678 (MTN) on 28 Dec 2026; 640 to 642
are Orange (owner, 29 Dec 2026). A range not listed is treated as unknown,
so the member is asked rather than charged on a guess.
"""

from __future__ import annotations

import re
from typing import Literal

Operator = Literal["MTN", "ORANGE"]

_MTN = ("650", "651", "652", "653", "654", "67", "680", "681", "682", "683")
_ORANGE = (
    "655", "656", "657", "658", "659", "69", "640", "641", "642", "686", "687", "688", "689",
)


def local_number(phone: str) -> str | None:
    """The 9-digit Cameroon number, or ``None`` for any other number."""
    digits = re.sub(r"\D", "", phone or "")
    for prefix in ("00237", "237"):
        if len(digits) == len(prefix) + 9 and digits.startswith(prefix):
            digits = digits[len(prefix) :]
    return digits if len(digits) == 9 and digits.startswith("6") else None


def operator_of(phone: str) -> Operator | None:
    """MTN or ORANGE, or ``None`` when the number cannot pay by Mobile Money."""
    local = local_number(phone)
    if local is None:
        return None
    if local.startswith(_MTN):
        return "MTN"
    if local.startswith(_ORANGE):
        return "ORANGE"
    return None
