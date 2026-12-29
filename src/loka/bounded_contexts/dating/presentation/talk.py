"""What idia tells while two members ask each other questions through it:
content for the voice, except another member's own words (``relayed``) and an
amount (``plus_offer``, ``used_up``), which go out exactly."""

from __future__ import annotations

from loka.bounded_contexts.dating.domain.profile import Profile
from loka.bounded_contexts.dating.domain.talk import MESSAGES_PER_PACK, PHOTOS_PER_PACK
from loka.bounded_contexts.payment.domain.value_objects.mobile_operator import validation_hint
from loka.shared.domain.pricing import DATING_PACK

_DECIDE = "Quand tu es décidé(e), écris CONFIRMER si {name} te plaît, ou STOP pour arrêter."


def _fr(language: str) -> bool:
    return not language.startswith("en")


def opened(other: Profile, language: str) -> str:
    if _fr(language):
        return (
            f"Bonne nouvelle : {other.first_name} a aussi dit oui ! Avant de confirmer, "
            "vous pouvez vous poser des questions et échanger des photos à travers moi : "
            "écris ici, je transmets. Vos numéros restent cachés.\n"
            f"Tu as {MESSAGES_PER_PACK} messages et {PHOTOS_PER_PACK} photos.\n"
            + _DECIDE.format(name=other.first_name)
        )
    return (
        f"Good news: {other.first_name} said yes too! Before confirming, you can ask "
        "each other questions and share photos through me: write here, I pass it on. "
        "Your numbers stay hidden.\n"
        f"You have {MESSAGES_PER_PACK} messages and {PHOTOS_PER_PACK} photos.\n"
        f"When you have decided, write CONFIRM if you like {other.first_name}, or STOP."
    )


def away(other: Profile, language: str) -> str:
    """The other is not on WhatsApp now: said at once, so no one waits for an
    instant answer and leaves (Daryl, 28 Dec 2026, 08:45 to 08:57)."""
    if _fr(language):
        return (
            f"{other.first_name} n'est pas en ligne en ce moment : tes messages l'attendent "
            "et je te transmets sa réponse dès son retour."
        )
    return (
        f"{other.first_name} is not online right now: your messages wait for them and I "
        "pass on the answer as soon as they are back."
    )


def waiting(other: Profile) -> str:
    return f"{other.first_name} t'a aussi dit oui ! Je vous mets en relation très bientôt."


def relayed(sender: Profile, text: str) -> str:
    return f"{sender.first_name} : « {text} »"


def photo_caption(sender: Profile, *, video: bool = False) -> str:
    return f"{'Vidéo' if video else 'Photo'} de {sender.first_name}"


def sent(other: Profile, left: int) -> str:
    return f"✓ Transmis à {other.first_name}. Il te reste {left} message(s)."


def photo_sent(other: Profile, left: int, *, video: bool = False) -> str:
    what = "Vidéo transmise" if video else "Photo transmise"
    return f"✓ {what} à {other.first_name}. Il te reste {left} photo(s) ou vidéo(s)."


def contact_refused() -> str:
    return (
        "Je ne transmets aucun moyen de vous joindre ou de vous retrouver (numéro, même "
        "écrit autrement, réseau social, pseudo, adresse, rendez-vous) 🙏 Vos contacts se "
        "débloquent seulement quand vous avez confirmé le match tous les deux et que le "
        "déblocage est réglé. Reformule ton message."
    )


def inappropriate() -> str:
    return "Ce message ne peut pas être transmis. Reste respectueux(se), s'il te plaît."


def relay_or_not(other: Profile, text: str) -> str:
    return (
        f"Tu veux que je transmette ce message à {other.first_name} ?\n« {text} »\n"
        "Réponds OUI pour l'envoyer, ou NON."
    )


def profile_photo(other: Profile) -> str:
    return f"Photo de profil de {other.first_name}"


def profile_photo_sent(other: Profile) -> str:
    return (
        f"Voici à nouveau la photo de profil de {other.first_name} 📸 Pour en voir "
        f"d'autres, demande-les-lui : je lui transmets."
    )


def not_relayed(other: Profile) -> str:
    return f"(Rien n'a été transmis à {other.first_name}.)"


def nothing_to_send(other: Profile) -> str:
    return f"Écris ici le message pour {other.first_name}, je le lui transmets."


def kept_back(other: Profile) -> str:
    return f"D'accord, je ne l'envoie pas. Écris ta question pour {other.first_name} quand tu veux."


def only_text_and_photos() -> str:
    return (
        "Je ne transmets que les messages écrits, les photos et les vidéos "
        "(16 Mo au plus, environ une minute)."
    )


def used_up(other: Profile, what: str) -> str:
    return (
        f"Tu as utilisé tes {what}. Écris CONFIRMER si {other.first_name} te plaît, "
        f"STOP pour arrêter, ou PLUS pour {MESSAGES_PER_PACK} messages et "
        f"{PHOTOS_PER_PACK} photos de plus ({DATING_PACK})."
    )


def confirmed(other: Profile) -> str:
    return (
        f"C'est noté, tu as confirmé. J'attends la réponse de {other.first_name} ; "
        "vous pouvez encore échanger en attendant."
    )


def they_confirmed(sender: Profile) -> str:
    return (
        f"{sender.first_name} a confirmé : tu lui plais ! Écris CONFIRMER si c'est "
        "réciproque, ou STOP."
    )


def stopped() -> str:
    return "D'accord, j'arrête cette discussion."


def they_stopped(sender: Profile) -> str:
    return (
        f"{sender.first_name} a préféré ne pas aller plus loin. Ne t'en fais pas : "
        "je continue à te chercher la bonne personne."
    )


def plus_offer(other: Profile) -> str:
    return (
        f"Pour {DATING_PACK}, tu as {MESSAGES_PER_PACK} messages et {PHOTOS_PER_PACK} "
        f"photos de plus avec {other.first_name}. Réponds PAYER pour payer avec ce "
        "numéro, envoie le numéro Mobile Money à utiliser, ou NON."
    )


def plus_requested(phone: str) -> str:
    return (
        f"J'ai envoyé la demande de {DATING_PACK} au {phone}. Valide-la sur ton téléphone : "
        "tes messages en plus arrivent dès que c'est fait. En attendant, tu peux "
        "écrire CONFIRMER ou STOP. " + validation_hint(phone)
    )


def plus_declined(other: Profile) -> str:
    return "D'accord. " + _DECIDE.format(name=other.first_name)


def plus_unavailable(other: Profile) -> str:
    return "Le paiement n'est pas disponible pour le moment. " + _DECIDE.format(
        name=other.first_name
    )
