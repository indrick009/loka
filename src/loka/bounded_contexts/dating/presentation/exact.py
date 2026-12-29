"""What the member reads exactly as written: a person's card, an amount, a
legal rule. Never rewritten by the voice (``voiced=False``); skill
``kora-ai-decides``."""

from __future__ import annotations

from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.payment.domain.value_objects.mobile_operator import validation_hint
from loka.shared.domain.pricing import DATING_UNLOCK, DATING_UNLOCK_SHOWN


def _fr(language: str) -> bool:
    return not language.startswith("en")


def _names(names: list[str], fr: bool) -> str:
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} {'et' if fr else 'and'} {names[-1]}"


def card(other: Profile, language: str) -> str:
    """A person as shown: data only, sent exactly with the photo. Never the
    description: members write it for idia's matching alone, on the promise
    that nobody else reads it. Every sentence around it is the model's
    (« Voici quelqu'un qui pourrait te plaire » was still fixed copy, 1 Dec 2026)."""
    age = f"{other.age} ans" if _fr(language) else str(other.age)
    return f"{other.first_name} · {age} · {other.profession} · {other.city} ({other.country})"


def match(other: Profile, language: str) -> str:
    if _fr(language):
        return (
            f"C'est un match ! {other.first_name} ({other.age} ans, {other.city}) a dit oui "
            "aussi. idia ne donne jamais un contact sans l'accord des deux : c'est le "
            "cas. Pour obtenir son numéro WhatsApp, réponds PAYER : "
            + DATING_UNLOCK_SHOWN
            + " par Mobile Money sur ce numéro, ou envoie le numéro à utiliser."
        )
    return (
        f"It's a match! {other.first_name} ({other.age}, {other.city}) said yes too. "
        "Reply PAY to get their WhatsApp number: " + DATING_UNLOCK + " by Mobile Money."
    )


def unlock_sent(phone: str) -> str:
    return (
        f"J'ai envoyé la demande de paiement de {DATING_UNLOCK} au {phone}. Valide-la sur ton "
        "téléphone : je t'envoie son numéro dès que c'est fait. " + validation_hint(phone)
    )


def pay_or_not() -> str:
    return f"Réponds PAYER pour obtenir son numéro ({DATING_UNLOCK_SHOWN}), ou NON."


def photo_needed(language: str) -> str:
    """A profile without a valid photo: shown to nobody until one comes."""
    if _fr(language):
        return (
            "Ton profil Rencontre n'est pas encore activé : il lui manque une vraie photo "
            "de toi 📸 Envoie une photo nette où l'on voit bien ton visage, sans filtre ni "
            "IA. Dès qu'elle est validée, je te présente des personnes qui te correspondent."
        )
    return (
        "Your dating profile is not active yet: it needs a real photo of you, face "
        "clearly visible. Send one and I will start proposing people."
    )


def minor(language: str) -> str:
    if _fr(language):
        return "idia Rencontres est réservé aux personnes majeures. Je ne peux pas créer de profil."
    return "idia Dating is for adults only. I cannot create a profile."
