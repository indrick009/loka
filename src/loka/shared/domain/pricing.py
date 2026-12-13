"""Every price idia asks, in one place (decision of 26 Nov 2026).

Read once at start from the environment, so a price is changed in the
server's ``.env`` and takes effect at the next restart, with no code change:

    PRICES__DATING_UNLOCK_XAF   a match's number, paid by the man
    PRICES__DATING_PACK_XAF     10 more messages and 5 more photos in a talk
    PRICES__FOUND_UNLOCK_XAF    being put in touch with whoever found a document
    PRICES__LODGING_FEE_XAF     a landlord's number and the lodging's place
    PRICES__RESTAURANT_MONTH_XAF what a restaurant pays a month; 0 = free
    PRICES__AGENCY_SEAT_XAF     idia's commission per seat a travel agency sells
    PRICES__SERVICE_<KEY>_XAF   a service of « Prestation de service »
                                (PRICES__SERVICE_DESIGN_XAF: any design request)
    PRICES__PROVIDER_SHARE_PERCENT what the chosen provider earns of it
    PRICES__WEBSITE_DEPOSIT_PERCENT the part of a website's quote paid before work
    PRICES__WEBSITE_DEV_SHARE_PERCENT what the developer earns of his quote
    PRICES__PROMO               shown next to the unlock prices (« promo -50 % »);
                                empty, nothing is shown

Every text, every prompt and every payment request reads its amount here.
"""

from __future__ import annotations

import os


def _amount(name: str, default: int) -> int:
    raw = os.environ.get(f"PRICES__{name}", "").strip()
    return int(raw) if raw.isdigit() else default


def fcfa(amount: int) -> str:
    """« 500 FCFA », « 2 000 FCFA »."""
    return f"{amount:,}".replace(",", " ") + " FCFA"


DATING_UNLOCK_XAF = _amount("DATING_UNLOCK_XAF", 500)
DATING_PACK_XAF = _amount("DATING_PACK_XAF", 500)
FOUND_UNLOCK_XAF = _amount("FOUND_UNLOCK_XAF", 500)
LODGING_FEE_XAF = _amount("LODGING_FEE_XAF", 500)
RESTAURANT_MONTH_XAF = _amount("RESTAURANT_MONTH_XAF", 0)
AGENCY_SEAT_XAF = _amount("AGENCY_SEAT_XAF", 200)
PROMO = os.environ.get("PRICES__PROMO", "promo -50 %").strip()
# The provider's share of a service's price; idia keeps the rest (4 Dec 2026).
PROVIDER_SHARE_PERCENT = min(100, _amount("PROVIDER_SHARE_PERCENT", 50))
# A website is priced by its developer's quote: a deposit before any work, the
# rest once the site is shown; his share is owed at delivery (13 Dec 2026).
WEBSITE_DEPOSIT_PERCENT = min(100, _amount("WEBSITE_DEPOSIT_PERCENT", 50))
WEBSITE_DEV_SHARE_PERCENT = min(100, _amount("WEBSITE_DEV_SHARE_PERCENT", PROVIDER_SHARE_PERCENT))
# Services priced by a quote, not by a price here.
QUOTED_SERVICES = frozenset({"website"})
# A service without its own price here has none: it is not sold.
_SERVICE_DEFAULTS = {"design": 500}


def service_price(key: str) -> int | None:
    """The price of a catalogue service in FCFA, or ``None`` when it is free."""
    amount = _amount(f"SERVICE_{key.upper()}_XAF", _SERVICE_DEFAULTS.get(key, 0))
    return amount or None

DATING_UNLOCK = fcfa(DATING_UNLOCK_XAF)
DATING_PACK = fcfa(DATING_PACK_XAF)
FOUND_UNLOCK = fcfa(FOUND_UNLOCK_XAF)
LODGING_FEE = fcfa(LODGING_FEE_XAF)
# The match's price as members see it, with the promotion when there is one.
DATING_UNLOCK_SHOWN = f"{DATING_UNLOCK} ({PROMO})" if PROMO else DATING_UNLOCK


def restaurant_offer(language: str = "fr") -> str:
    """What publishing costs a restaurant, as said to it."""
    if RESTAURANT_MONTH_XAF <= 0:
        if language == "en":
            return "Publishing is free during the launch promotion 🎉"
        return "La publication est gratuite pendant la promotion de lancement 🎉"
    price = fcfa(RESTAURANT_MONTH_XAF)
    if language == "en":
        return f"Publishing costs {price} a month."
    return f"La publication coûte {price} par mois."
