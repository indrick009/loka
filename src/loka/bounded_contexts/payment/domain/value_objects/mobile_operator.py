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


# What a payer dials when the request does not show on his phone (owner,
# 29 Dec 2026): it lists his pending payments.
PENDING_CODES: dict[Operator, str] = {"ORANGE": "#150*50#", "MTN": "*126#"}


def validation_hint(phone: str) -> str:
    """The line that follows a payment request: the code for his operator."""
    operator = operator_of(phone)
    code = (
        PENDING_CODES[operator]
        if operator
        else f"{PENDING_CODES['ORANGE']} (Orange) ou {PENDING_CODES['MTN']} (MTN)"
    )
    return (
        f"Si rien ne s'affiche, tape {code} pour la valider. Le réseau est parfois lent : "
        "si ça ne passe pas, dis-le-moi et on réessaie."
    )


def operator_named(text: str) -> Operator | None:
    """The operator a member names in words (« j'ai seulement Orange Money »)."""
    words = set(re.findall(r"[a-z]+", text.casefold()))
    if words & {"orange", "om"}:
        return "ORANGE"
    if words & {"mtn", "momo"}:
        return "MTN"
    return None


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
