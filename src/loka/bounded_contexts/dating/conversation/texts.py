"""Every sentence Dating writes itself."""

from __future__ import annotations

from loka.bounded_contexts.conversation.application.services.complaints import report_hint
from loka.bounded_contexts.dating.domain.profile import Profile
from loka.shared.domain.pricing import DATING_UNLOCK, DATING_UNLOCK_SHOWN


def _fr(language: str) -> bool:
    return not language.startswith("en")


def minor(language: str) -> str:
    if _fr(language):
        return "idia Rencontres est réservé aux personnes majeures. Je ne peux pas créer de profil."
    return "idia Dating is for adults only. I cannot create a profile."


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


def proposal(other: Profile, language: str) -> str:
    # Never the description: members write it for idia's matching alone, on the
    # promise that nobody else reads it.
    where = f"{other.city} ({other.country})"
    if _fr(language):
        return (
            f"Voici quelqu'un qui pourrait te plaire : {other.first_name}, {other.age} ans, "
            f"{other.profession}, {where}. Vos descriptions vont bien ensemble.\n\n"
            "Tu aimerais faire sa connaissance ? Réponds OUI ou NON. Si vous dites oui "
            "tous les deux, vous pourrez vous poser des questions à travers moi avant "
            "de confirmer."
        )
    return (
        f"Here is someone you might like: {other.first_name}, {other.age}, "
        f"{other.profession}, {where}. Your descriptions fit well together.\n\n"
        "Would you like to meet? Reply YES or NO. If you both say yes, you can ask "
        "each other questions through me before confirming."
    )


def yes_or_no(language: str) -> str:
    if _fr(language):
        return "Réponds simplement OUI si cette personne t'intéresse, ou NON."
    return "Just reply YES if you are interested, or NO."


def photo_again(other: Profile, language: str) -> str:
    if _fr(language):
        return (
            f"Voici à nouveau la photo de {other.first_name} 📸 Tu aimerais faire sa "
            "connaissance ? Réponds OUI ou NON."
        )
    return f"Here is {other.first_name}'s photo again 📸 Reply YES or NO."


def yes_or_no_to(other: Profile, language: str) -> str:
    if _fr(language):
        return f"Réponds simplement OUI si {other.first_name} t'intéresse, ou NON."
    return f"Just reply YES if {other.first_name} interests you, or NO."


def trait_question_for(other: Profile, question: str) -> str:
    """Asked after a yes, before ``other`` hears of it."""
    return (
        f"C'est noté pour {other.first_name} 💛 Pour être sûr que ça peut marcher entre "
        f"vous, une petite question : {question}"
    )


def not_for_them(other: Profile) -> str:
    """The answer contradicts what ``other`` will never accept: said kindly."""
    return (
        f"Merci pour ta réponse 🙏 D'après ce que {other.first_name} recherche, ça ne "
        "pourra malheureusement pas coller entre vous. Je ne lui transmets pas ton oui."
    )


def trait_noted(language: str) -> str:
    return "Merci, c'est noté 💛" if _fr(language) else "Thanks, noted 💛"


def wishes_noted(language: str) -> str:
    if _fr(language):
        return "C'est noté 💛 J'en tiens compte pour les prochaines personnes que je te présente."
    return "Noted 💛 I'll take it into account for the next people I introduce."


def ages_noted(language: str) -> str:
    return (
        "C'est noté, je ne te propose que des personnes de l'âge que tu cherches."
        if _fr(language)
        else "Noted: I only propose people of the age you are looking for."
    )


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


def no_follow_up(other: Profile) -> str:
    """To a member whose yes got a no: the fact, never the word « refused »."""
    return (
        f"{other.first_name} n'a pas donné suite 💛 Ce n'était peut-être pas la bonne personne. "
        "Tu veux voir d'autres profils ? Écris « rencontre » et je t'en présente."
    )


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


def photo_updated(language: str) -> str:
    return (
        "📸 Ta photo de profil est mise à jour."
        if _fr(language)
        else "📸 Your profile photo is updated."
    )


def liked(language: str) -> str:
    if _fr(language):
        return (
            "C'est noté ! Je lui présente ton profil ; si c'est réciproque, je te préviens. "
            "Si tu veux découvrir quelqu'un d'autre en attendant, dis-le-moi.\n"
            f"{report_hint(language)}"
        )
    return (
        "Noted! I am introducing your profile; if it is mutual, I will let you know. "
        "If you'd like to meet someone else meanwhile, just tell me.\n"
        f"{report_hint(language)}"
    )


def why_not(other: Profile, language: str) -> str:
    """After a « non »: what did not suit, to choose the next one better."""
    if _fr(language):
        return (
            f"D'accord 👍 Pour mieux choisir la prochaine personne : qu'est-ce qui ne t'a "
            f"pas plu chez {other.first_name} ? (l'âge, la distance, la photo, le métier, "
            "la description… ou écris « passer »)"
        )
    return (
        f"All right 👍 To choose the next one better: what didn't suit you about "
        f"{other.first_name}? (age, distance, photo, job… or write « skip »)"
    )


def reason_noted(language: str) -> str:
    return (
        "Merci, j'en tiens compte pour la suite 💛"
        if _fr(language)
        else "Thanks, I'll keep it in mind 💛"
    )


def passed(language: str) -> str:
    return "D'accord." if _fr(language) else "All right."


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


def match_waiting(other: Profile, language: str) -> str:
    """To the woman of a match: nothing to pay, his number comes to her."""
    if _fr(language):
        return (
            f"C'est un match ! {other.first_name} ({other.age} ans, {other.city}) a dit oui "
            "aussi 💛 C'est lui qui débloque la conversation : dès que c'est fait, je "
            "t'envoie son numéro WhatsApp. Tu n'as rien à faire."
        )
    return (
        f"It's a match! {other.first_name} ({other.age}, {other.city}) said yes too. He "
        "unlocks the conversation: I will send you his WhatsApp number as soon as he does."
    )


def unlock_sent(phone: str) -> str:
    return (
        f"J'ai envoyé la demande de paiement de {DATING_UNLOCK} au {phone}. Valide-la sur ton "
        "téléphone : je t'envoie son numéro dès que c'est fait."
    )


def unlock_failed() -> str:
    return "Le paiement n'a pas pu être lancé. Envoie un autre numéro Mobile Money."


def unlock_later() -> str:
    return "D'accord. Réponds PAYER quand tu veux obtenir son numéro."


def pay_or_not() -> str:
    return f"Réponds PAYER pour obtenir son numéro ({DATING_UNLOCK_SHOWN}), ou NON."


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


def still_waiting_yes(silent: list[str]) -> str:
    """Yeses left unanswered for hours: nobody is held waiting (26 Nov 2026)."""
    names = _names(silent, True)
    verb = "n'a" if len(silent) == 1 else "n'ont"
    return (
        f"{names} {verb} pas encore répondu 💛 Tu n'as pas besoin d'attendre : "
        "écris « rencontre » et je te présente d'autres profils en attendant. "
        "Dès qu'une réponse arrive, je te préviens."
    )


def still_waiting_next(silent: list[str]) -> str:
    """Three hours without an answer: the next profile comes with the news
    (decision of 26 Nov 2026)."""
    names = _names(silent, True)
    verb = "n'a" if len(silent) == 1 else "n'ont"
    return (
        f"{names} {verb} pas encore répondu 💛 Je te préviens dès qu'une réponse "
        "arrive. Tu n'as pas besoin d'attendre :"
    )


def morning_hello() -> str:
    """The morning proposal, to someone who asked nothing lately."""
    return "Bonjour 💛 Une nouvelle personne pour toi aujourd'hui :"


def someone_waits() -> str:
    """A yes this member never answered, put back in front of them once."""
    return "Quelqu'un aimerait faire ta connaissance et attend ta réponse 💛"


def still_awaits(other: Profile) -> str:
    """The reminder for a person already shown and not answered: never the card
    again (Duclair's card reached the same member at 05:53 and at 08:02, 1 Dec 2026)."""
    return (
        f"{other.first_name} attend toujours ta réponse 💛 Tu aimerais faire sa "
        "connaissance ? Réponds OUI ou NON."
    )


def still_waiting_talk(silent: Profile, *, confirmed: bool, wanted: bool = False) -> str:
    """A talk where the other has not answered for hours; ``wanted`` when
    someone else said yes to this member meanwhile."""
    what = "à ton CONFIRMER" if confirmed else "à ton dernier message"
    if wanted:
        return (
            f"{silent.first_name} n'a pas encore répondu {what}. Pendant ce temps, "
            "quelqu'un d'autre aimerait faire ta connaissance 💛 Si tu veux voir son "
            f"profil, dis-le-moi : je fermerai ta discussion avec {silent.first_name} "
            "et je te le présente."
        )
    return (
        f"{silent.first_name} n'a pas encore répondu {what}. Votre discussion reste "
        "ouverte. Si tu préfères découvrir d'autres profils, dis-le-moi : je fermerai "
        "cette discussion et je t'en présente d'autres."
    )
