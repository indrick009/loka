"""What idia tells a provider (decision of 4 Dec 2026, step 3).

The request card is exact copy (skill ``kora-ai-decides``: a ticket, an amount,
the client's own need): it goes out as written. Every other function is content
for the voice, which says it in the provider's register.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from loka.bounded_contexts.services.domain.design import DesignRequest
from loka.shared.domain.pricing import fcfa

# Cameroon: West Africa Time, no daylight saving.
_WAT = timezone(timedelta(hours=1))


def _fr(language: str) -> bool:
    return not language.startswith("en")


def _when(moment: datetime | None) -> str:
    if moment is None:
        return ""
    local = moment.astimezone(_WAT)
    return f"{local:%d/%m} à {local:%H:%M}"


def request_card(request: DesignRequest, *, share_xaf: int) -> str:
    """The request as every provider receives it, without the client's number."""
    photos = len(request.attachments)
    shown = f"{photos} photo(s) du client, juste en dessous" if photos else "aucune photo"
    return (
        f"🎨 *Nouvelle demande idia {request.reference}*\n"
        f"Besoin : {request.brief}\n"
        f"Photos : {shown}\n"
        f"À rendre avant le {_when(request.deadline)}\n\n"
        f"Envoie ta proposition ici, en image ou en PDF, avec {request.reference} en "
        f"légende. Seule la proposition choisie par le client est payée : {fcfa(share_xaf)} "
        "pour toi."
    )


def received(reference: str, language: str) -> str:
    if _fr(language):
        return (
            f"Proposition reçue pour {reference} ✅ Le client la verra en aperçu ; "
            "je te préviens s'il la choisit."
        )
    return (
        f"Proposal received for {reference} ✅ The client will see a preview; "
        "I will tell you if it is chosen."
    )


def which_request(references: list[str], language: str) -> str:
    listed = ", ".join(references)
    if _fr(language):
        return f"Pour quelle demande est ce fichier ? Écris sa référence en légende : {listed}."
    return f"Which request is this file for? Write its reference as the caption: {listed}."


def nothing_to_answer(language: str) -> str:
    if _fr(language):
        return (
            "Il n'y a aucune demande ouverte pour toi en ce moment. Je t'envoie la "
            "prochaine dès qu'un client paie."
        )
    return (
        "There is no open request for you right now. I will send the next one as "
        "soon as a client pays."
    )


def closed(reference: str, language: str) -> str:
    """Past its deadline, or it has its proposals already."""
    if _fr(language):
        return (
            f"La demande {reference} ne prend plus de propositions : le délai est "
            "passé ou elle est complète."
        )
    return f"Request {reference} takes no more proposals: its time is up or it is full."


def already_sent(reference: str, language: str) -> str:
    if _fr(language):
        return f"Tu as déjà envoyé ta proposition pour {reference} : une seule par prestataire."
    return f"You already sent your proposal for {reference}: one per provider."


def not_a_file(language: str) -> str:
    if _fr(language):
        return (
            "Envoie ta proposition en image ou en PDF, avec la référence de la "
            "demande en légende."
        )
    return "Send your proposal as an image or a PDF, with the request's reference as the caption."


def unreadable(language: str) -> str:
    if _fr(language):
        return (
            "Je n'arrive pas à ouvrir ce fichier. Renvoie-le en JPG, PNG ou PDF, avec "
            "la référence de la demande en légende."
        )
    return (
        "I cannot open this file. Send it again as a JPG, PNG or PDF, with the "
        "reference as the caption."
    )


def open_requests(references: list[str], language: str) -> str:
    listed = ", ".join(references)
    if _fr(language):
        return (
            f"Demandes ouvertes pour toi : {listed}. Envoie ton fichier avec sa "
            "référence en légende."
        )
    return f"Requests open for you: {listed}. Send your file with its reference as the caption."


def joined(share_percent: int, language: str) -> str:
    """Registered, waiting for the owner; told how providers are paid."""
    if _fr(language):
        return (
            "C'est noté, ton inscription comme prestataire design est enregistrée. "
            "L'équipe idia la valide, puis je t'envoie les demandes des clients. "
            "Pour chaque demande, plusieurs prestataires proposent et le client choisit : "
            f"seule la proposition choisie est payée, {share_percent} % du prix."
        )
    return (
        "Noted, your registration as a design provider is recorded. The idia team "
        "approves it, then I send you the clients' requests. Several providers "
        "propose for each request and the client chooses: only the chosen proposal "
        f"is paid, {share_percent}% of the price."
    )


def joined_developer(language: str) -> str:
    """A web developer registered, waiting for the owner; told how it works."""
    if _fr(language):
        return (
            "C'est noté, ton inscription comme développeur web est enregistrée. L'équipe "
            "idia la valide, puis je t'envoie les demandes de site des clients. Le premier "
            "développeur qui envoie son devis prend la demande ; le client paie un acompte "
            "avant que tu commences et le reste quand le site est montré. Tout passe par idia."
        )
    return (
        "Noted, your registration as a web developer is recorded. The idia team approves "
        "it, then I send you the clients' website requests. The first developer to send a "
        "quote takes the request; the client pays a deposit before you start and the rest "
        "once the site is shown. Everything goes through idia."
    )


def waiting_approval(language: str) -> str:
    if _fr(language):
        return (
            "Ton inscription attend encore la validation de l'équipe idia. Je te "
            "préviens dès qu'elle est faite."
        )
    return (
        "Your registration is still waiting for the idia team's approval. I will "
        "tell you as soon as it is done."
    )
