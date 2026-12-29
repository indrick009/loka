"""What the Rencontre rules answer outside the matchmaker's thread: the end of
a registration, a relation, a new photo, a withdrawal, a payment left for
later. Content for the voice, which says it in the member's register
(``say``/``notify`` are voiced); exact copy lives in ``exact``."""

from __future__ import annotations

from loka.bounded_contexts.dating.domain.profile import Profile


def _fr(language: str) -> bool:
    return not language.startswith("en")


def inappropriate(language: str) -> str:
    if _fr(language):
        return "Ta description ne peut pas être acceptée telle quelle. Reformule-la simplement."
    return "Your description cannot be accepted as it is. Please rephrase it simply."


def looks_like_another(language: str) -> str:
    """Said once, when the new profile resembles one already registered."""
    if _fr(language):
        return (
            "⚠️ Ton profil ressemble beaucoup à un profil déjà inscrit avec un autre "
            "numéro. C'est un seul compte par personne : si nous constatons que les "
            "deux sont à toi, les deux comptes seront supprimés."
        )
    return (
        "⚠️ Your profile looks a lot like one already registered with another number. "
        "It's one account per person: if we find both are yours, both will be deleted."
    )


def ready(language: str) -> str:
    if _fr(language):
        return "Ton profil est prêt !"
    return "Your profile is ready!"


def yes_or_no_to(other: Profile, language: str) -> str:
    if _fr(language):
        return f"Réponds simplement OUI si {other.first_name} t'intéresse, ou NON."
    return f"Just reply YES if {other.first_name} interests you, or NO."


def _names(names: list[str], fr: bool) -> str:
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} {'et' if fr else 'and'} {names[-1]}"


def standing(waiting: list[str], silent: list[str], language: str) -> str:
    """Where the member's yeses stand: never « refused », « did not follow up »."""
    fr = _fr(language)
    lines = []
    # « Tu as dit oui à Sandra, Joyce : j'attends sa réponse » and « Ornela,
    # Aimée n'a pas donné suite » (journal of 25 Nov 2026, 10:26).
    if waiting:
        names = _names(waiting, fr)
        awaited = "leurs réponses" if len(waiting) > 1 else "sa réponse"
        lines.append(
            f"Tu as dit oui à {names} : j'attends {awaited}, "
            "je te préviens si c'est réciproque."
            if fr
            else f"You said yes to {names}: I am waiting for an answer and will tell you."
        )
    if silent:
        names, verb = _names(silent, fr), "n'ont" if len(silent) > 1 else "n'a"
        lines.append(
            f"{names} {verb} pas donné suite."
            if fr
            else f"{names} did not follow up."
        )
    return "\n".join(lines)


# After the first, quieter answers: the same sentence a third time puts the
# conversation on hold (``services/stuck``), as it did twice on 24 Nov 2026.
_QUIET_FR = (
    "Pas encore de nouveau profil compatible. Je te fais signe dès qu'il y en a un 💛",
    "Rien de neuf pour l'instant de mon côté. En attendant, je peux aussi t'aider pour "
    "un logement, un repas ou un billet de car 🙂",
    "D'accord 👍",
)
_QUIET_EN = (
    "No new compatible profile yet. I will tell you as soon as there is one 💛",
    "Nothing new on my side for now. Meanwhile I can help with a room, a meal or a bus ticket 🙂",
    "All right 👍",
)


def nobody_now(
    state: str, quiet: int, language: str, *, seen_any: bool = True, narrow: bool = False
) -> str:
    """Nobody left to propose: the state first, then something different each time.

    ``seen_any``: whether the member was ever proposed someone; a new profile
    was told « tu as vu tous les profils » (journal of 24 Nov 2026, 16:48).
    ``narrow``: people exist, only where the member looks rules them out.
    """
    if quiet % 4 == 0:
        fr = _fr(language)
        if narrow:
            last = (
                "Personne ne correspond encore à l'endroit où tu cherches, mais d'autres "
                "profils existent ailleurs. Si tu veux les voir, dis-moi « peu importe » 💛"
                if fr
                else "Nobody matches where you look yet, but others exist elsewhere. "
                "Say « anywhere » to see them 💛"
            )
        elif seen_any:
            last = (
                "Tu as vu tous les profils compatibles pour l'instant ; je te présente la "
                "prochaine personne dès qu'elle s'inscrit 💛"
                if fr
                else "You have seen every compatible profile for now; I will introduce the "
                "next one as soon as they join 💛"
            )
        else:
            last = (
                "Je n'ai pas encore de profil compatible avec le tien ; je te présente la "
                "première personne qui te correspond dès qu'elle s'inscrit 💛"
                if fr
                else "No compatible profile yet; I will introduce the first one who fits "
                "as soon as they join 💛"
            )
        return f"{state}\n{last}".strip()
    variants = _QUIET_FR if _fr(language) else _QUIET_EN
    return variants[(quiet % 4) - 1]


_PHOTO_REFUSED_FR = {
    "CONTACT": "Cette photo montre un moyen de te joindre (numéro, réseau, QR code)",
    "AI": "Cette photo semble générée ou retouchée par une IA",
    "STOCK": "Cette photo ressemble à une photo de pub ou d'internet",
    "CELEBRITY": "Cette photo montre une personne connue",
    "NO_FACE": "Je ne vois pas bien ton visage sur cette photo",
    "GROUP": "Il y a plusieurs personnes sur cette photo",
    "CHILD": "Cette photo montre un enfant",
    "NOT_PHOTO": "Ce n'est pas une photo de toi",
    "OTHER_SEX": "Cette photo ne montre pas toi, mais une personne de l'autre sexe",
}


def photo_refused(reason: str | None, language: str) -> str:
    """The photo rule, applied: a real photo of the member, or none."""
    if not _fr(language):
        return (
            "I can't use this photo: idia Dating needs a real photo of you, face visible, "
            "with no AI or filter. Please send another one 📸"
        )
    why = _PHOTO_REFUSED_FR.get(reason or "", "Je ne peux pas utiliser cette photo")
    return (
        f"{why} : je ne peux pas l'utiliser 🙏🏾 idia Rencontres demande une vraie photo de "
        "toi, visage bien visible, sans filtre ni IA. Envoie-m'en une autre 📸"
    )


def photo_advice(language: str) -> str:
    """A kept photo that would show the member better: asked once, never blocking."""
    if _fr(language):
        return (
            "Ta photo est gardée 👍🏾 Si tu peux, envoie-en une plus nette où l'on voit bien "
            "ton visage : ceux qui la recevront te verront mieux."
        )
    return (
        "Your photo is kept 👍🏾 If you can, send a clearer one showing your face well: "
        "people who receive it will see you better."
    )


def nothing_to_withdraw(language: str) -> str:
    """Asked to erase a profile already gone: content for the voice."""
    if _fr(language):
        return (
            "Ton profil Rencontre est déjà supprimé, il n'y a plus rien à retirer. "
            "Pour revenir un jour, écris « rencontre »."
        )
    return (
        "Your dating profile is already deleted, there is nothing left to remove. "
        "To come back, write « dating »."
    )


def withdrawn(language: str) -> str:
    """The profile erased, as asked: said only once it is done."""
    if _fr(language):
        return (
            "C'est fait ✅ Ton profil Rencontre est supprimé : plus personne ne le verra, "
            "et je ne te proposerai plus de profils. Pour revenir un jour, écris "
            "« rencontre » et on en crée un nouveau."
        )
    return (
        "Done ✅ Your dating profile is deleted: nobody will see it any more, and I "
        "will propose no more profiles. To come back, write « dating » and we create "
        "a new one."
    )


def blocked(language: str) -> str:
    """To someone the team keeps out of Rencontre: the fact, and the rest open."""
    if language == "en":
        return (
            "idia Dating is closed for this account. For anything else "
            "(lodging, food, a lost document), I am here."
        )
    return (
        "idia Rencontre est fermé pour ce compte. Pour le reste "
        "(logement, repas, document perdu), je suis là."
    )


def photo_updated(language: str) -> str:
    return (
        "📸 Ta photo de profil est mise à jour."
        if _fr(language)
        else "📸 Your profile photo is updated."
    )


def unlock_failed() -> str:
    return "Le paiement n'a pas pu être lancé. Envoie un autre numéro Mobile Money."


def payment_number_other() -> str:
    """He named an operator his WhatsApp number is not on."""
    return (
        "D'accord 🙏 Envoie-moi le numéro Mobile Money avec lequel tu veux payer "
        "(6XX XX XX XX), et je lance la demande dessus."
    )


def payment_number_needed() -> str:
    """His number is not MTN or Orange, the only ones Fapshi charges."""
    return (
        "Ce numéro n'est ni MTN ni Orange, je ne peux pas lancer le paiement dessus. "
        "Envoie-moi le numéro MTN Mobile Money ou Orange Money avec lequel tu veux payer "
        "(6XX XX XX XX)."
    )


def operator_down(operator: str) -> str:
    """The owner marked this operator unavailable: the other one, or later."""
    down, other = (
        ("Orange Money", "MTN Mobile Money")
        if operator == "ORANGE"
        else ("MTN Mobile Money", "Orange Money")
    )
    return (
        f"Le paiement par {down} est indisponible en ce moment chez notre opérateur de "
        f"paiement. Si tu as un numéro {other}, envoie-le-moi et je lance le paiement "
        "dessus. Sinon, je te fais signe dès que ça remarche."
    )


def unlock_later() -> str:
    return "D'accord. Réponds PAYER quand tu veux obtenir son numéro."


def in_relation(language: str) -> str:
    if _fr(language):
        return (
            "Tu es en relation avec ton dernier match, alors je ne te propose plus "
            "personne pour l'instant 💛 Si ça n'a pas marché entre vous, réponds OUI "
            "et je te remets dans les propositions."
        )
    return (
        "You are seeing your last match, so I am not proposing anyone for now 💛 "
        "If it did not work out, reply YES and I will propose profiles again."
    )


def back_on_market(language: str) -> str:
    if _fr(language):
        return (
            "Dommage, mais ce n'était peut-être pas la bonne personne. "
            "Je relance les propositions."
        )
    return "Too bad, maybe it was not the right person. Back to the proposals."


def stay_in_relation(language: str) -> str:
    if _fr(language):
        return "Super, je vous souhaite le meilleur ! Écris-moi si ça change."
    return "Great, all the best to you both! Write to me if that changes."

