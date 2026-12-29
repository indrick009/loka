"""What idia means to tell a member on its own (a proposal, a reminder, news
about another member): content for the voice, which writes it in the member's
register before it goes out (``notify`` is voiced by default)."""

from __future__ import annotations

from loka.bounded_contexts.dating.domain.profile import Profile


def _fr(language: str) -> bool:
    return not language.startswith("en")


def _names(names: list[str], fr: bool) -> str:
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} {'et' if fr else 'and'} {names[-1]}"


def proposal(other: Profile, language: str) -> str:
    """What to say with a card, written by the model in the member's voice."""
    if _fr(language):
        return (
            f"Une personne pour toi : {other.first_name}. Tu aimerais faire sa "
            "connaissance ? Oui ou non. Si vous dites oui tous les deux, vous pourrez vous "
            "poser des questions à travers moi avant de confirmer."
        )
    return (
        f"Someone for you: {other.first_name}. Would you like to meet? Yes or no. If you "
        "both say yes, you can ask each other questions through me before confirming."
    )


def no_follow_up(other: Profile, *, more: bool) -> str:
    """To a member whose yes got a no: the fact, never the word « refused »;
    other profiles offered only when there are some (``more``)."""
    said = f"{other.first_name} n'a pas donné suite 💛 Ce n'était peut-être pas la bonne personne. "
    if not more:
        return said + "Je te préviens dès qu'une nouvelle personne te correspond."
    return said + "Tu veux voir d'autres profils ? Écris « rencontre » et je t'en présente."


def still_waiting_yes(silent: list[str]) -> str:
    """Yeses left unanswered for hours, and nobody else to show: said so. It used
    to invite « écris rencontre », which brought « personne » (29 Dec 2026)."""
    names = _names(silent, True)
    verb = "n'a" if len(silent) == 1 else "n'ont"
    return (
        f"{names} {verb} pas encore répondu 💛 Je te préviens dès qu'une réponse arrive, "
        "ou dès qu'une nouvelle personne te correspond."
    )


def still_waiting_next(silent: list[str]) -> str:
    """Three hours without an answer: the next profile comes with the news
    (decision of 26 Nov 2026)."""
    names = _names(silent, True)
    verb = "n'a" if len(silent) == 1 else "n'ont"
    return (
        f"{names} {verb} pas encore répondu. Je te préviens dès qu'une réponse "
        "arrive. En attendant, une autre personne pour toi."
    )


def still_waiting_talk(
    silent: Profile, *, confirmed: bool, wanted: bool = False, more: bool = False
) -> str:
    """A talk where the other has not answered for hours; ``wanted`` when
    someone else said yes to this member meanwhile, ``more`` when there are
    other profiles to show. Closing takes plain words: Daryl's « D'accord » closed
    her talk with Armand (29 Dec 2026)."""
    what = "à ton CONFIRMER" if confirmed else "à ton dernier message"
    if wanted:
        return (
            f"{silent.first_name} n'a pas encore répondu {what}. Pendant ce temps, "
            "quelqu'un d'autre aimerait faire ta connaissance 💛 Pour voir son profil, écris "
            f"« autre profil » : je fermerai ta discussion avec {silent.first_name} "
            "et je te le présente."
        )
    return (
        f"{silent.first_name} n'a pas encore répondu {what}. Votre discussion reste "
        "ouverte."
        + (
            " Si tu préfères découvrir d'autres profils, écris « autre profil » : je "
            "fermerai cette discussion et je t'en présente d'autres."
            if more
            else ""
        )
    )


def morning_hello() -> str:
    """The morning proposal, to someone who asked nothing lately."""
    return "Bonjour, une nouvelle personne pour toi aujourd'hui."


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
