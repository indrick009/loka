"""What idia says without a model: content for the voice, never the normal path.

A last resort (skill ``kora-ai-decides``, rule 11): short, neutral, in French
and English, said in the member's register by the voice.
"""

from __future__ import annotations


def _fr(language: str) -> bool:
    return not language.startswith("en")


def not_open(language: str) -> str:
    """The service asked for is not offered yet."""
    if _fr(language):
        return "Ce service n'est pas encore disponible sur idia. Je te préviens dès qu'il l'est."
    return "This service is not available on idia yet. I will let you know as soon as it is."


def tell_more(language: str) -> str:
    """The need is being written: what to say next."""
    if _fr(language):
        return (
            "C'est noté. Dis-moi ce qu'il faut écrire dessus, pour quelle date, et "
            "envoie les photos à utiliser s'il y en a."
        )
    return (
        "Noted. Tell me what should be written on it, for which date, and send the "
        "photos to use if there are any."
    )


def photo_kept(count: int, language: str) -> str:
    if _fr(language):
        return f"Photo bien reçue ({count}), je la garde pour les designers."
    return f"Photo received ({count}), I am keeping it for the designers."


def chosen(language: str) -> str:
    if _fr(language):
        return "C'est noté, je t'envoie l'original en pleine qualité juste après ce message."
    return "Noted, I am sending you the original in full quality right after this message."


def waiting(language: str) -> str:
    """Paid, or the payment asked: nothing to do but wait."""
    if _fr(language):
        return "Ta demande est bien en cours, je te préviens dès qu'il y a du nouveau."
    return "Your request is under way, I will let you know as soon as there is news."
