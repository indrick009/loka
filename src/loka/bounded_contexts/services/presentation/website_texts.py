"""What idia says around a website request (decision of 13 Dec 2026).

The developer's request card and the words relayed between the developer and
the client are exact copy (skill ``kora-ai-decides``: a ticket, an amount,
someone's own words). Every other function is content for the voice, which
says it in the reader's language and register.
"""

from __future__ import annotations

from loka.bounded_contexts.services.domain.website import WebsiteRequest
from loka.shared.domain.pricing import (
    WEBSITE_DEPOSIT_PERCENT,
    WEBSITE_DEV_SHARE_PERCENT,
    fcfa,
)


def dev_card(request: WebsiteRequest) -> str:
    """The request as every developer receives it, without the client's number."""
    files = len(request.attachments)
    shown = f"{files} fichier(s) du client, juste en dessous" if files else "aucun"
    ref = request.reference
    return (
        f"💻 *Nouvelle demande de site idia {ref}*\n"
        f"Besoin : {request.brief}\n"
        f"Fichiers : {shown}\n\n"
        f"Pour la prendre, envoie ton devis ici : {ref} puis ton prix en FCFA, par "
        f"exemple « {ref} 150000 ». Le premier devis prend la demande. Le client paie "
        f"{WEBSITE_DEPOSIT_PERCENT} % avant que tu commences et le reste quand le site "
        f"est montré ; tu touches {WEBSITE_DEV_SHARE_PERCENT} % de ton prix. Tout passe "
        "par idia : écris ici tes questions pour le client, il répond ici."
    )


def dev_said(request: WebsiteRequest, words: str) -> str:
    """The developer's own words, relayed to the client as written."""
    return f"💬 Le développeur, pour ton site ({request.reference}) :\n{words}"


def client_said(request: WebsiteRequest, words: str) -> str:
    """The client's words, relayed to the developer as the agent passed them."""
    return f"💬 Le client ({request.reference}) :\n{words}"


# Content for the voice, to the client.


def quote_ready(request: WebsiteRequest) -> str:
    quote = request.quote_xaf or 0
    deposit = fcfa(request.deposit_xaf(WEBSITE_DEPOSIT_PERCENT))
    rest = fcfa(request.balance_xaf(WEBSITE_DEPOSIT_PERCENT))
    return (
        f"Le développeur d'idia a étudié ta demande de site : son devis est de "
        f"{fcfa(quote)}. Si tu l'acceptes, tu paies {deposit} pour qu'il commence, et "
        f"{rest} quand il te montre le site. Tu l'acceptes ?"
    )


def site_ready(request: WebsiteRequest) -> str:
    rest = fcfa(request.balance_xaf(WEBSITE_DEPOSIT_PERCENT))
    return (
        f"Ton site est prêt, regarde-le ici : {request.site_url} . Si quelque chose est à "
        f"changer, dis-le-moi, je transmets. Quand il te convient, il reste {rest} à "
        "payer et il est à toi."
    )


def deposit_received(request: WebsiteRequest) -> str:
    return (
        f"Acompte de {fcfa(request.deposit_xaf(WEBSITE_DEPOSIT_PERCENT))} reçu ✅ Le "
        "développeur commence ton site ; ses questions arriveront ici, et je te montre le "
        "site dès qu'il est prêt."
    )


def balance_received(request: WebsiteRequest) -> str:
    return (
        "Paiement reçu ✅ Ton site est à toi. Le développeur finalise la mise en ligne et "
        "t'envoie les accès ici."
    )


def payment_failed() -> str:
    return "Le paiement n'a pas abouti. Dis-moi si tu veux réessayer, avec ce numéro ou un autre."


# Content for the voice, to the developer.


def quote_sent(request: WebsiteRequest) -> str:
    return (
        f"Devis de {fcfa(request.quote_xaf or 0)} envoyé au client pour {request.reference} "
        "✅ La demande est à toi. Je te préviens dès qu'il accepte et paie l'acompte ; "
        "d'ici là, tes questions pour lui passent ici."
    )


def taken(reference: str) -> str:
    return f"La demande {reference} est déjà prise par un autre développeur, ou elle est fermée."


def quote_needed(reference: str) -> str:
    return (
        f"Pour prendre {reference}, envoie ton prix en FCFA avec la référence, par exemple "
        f"« {reference} 150000 »."
    )


def quote_too_low(minimum: int) -> str:
    return (
        f"Ce prix paraît trop bas pour un site : le minimum est {fcfa(minimum)}. "
        "Renvoie ton devis."
    )


def relayed(reference: str) -> str:
    return f"Transmis au client ({reference}) ✅ Sa réponse arrivera ici."


def link_sent(reference: str) -> str:
    return (
        f"Lien envoyé au client pour {reference} ✅ Je lui demande le reste du paiement ; ses "
        "demandes de changement arriveront ici."
    )


def deposit_paid(request: WebsiteRequest) -> str:
    return (
        f"Le client a payé l'acompte pour {request.reference} ✅ Tu peux commencer. Écris ici "
        "tes questions pour lui ; quand le site est prêt, envoie son lien ici, je le lui montre."
    )


def balance_paid(request: WebsiteRequest, share_xaf: int) -> str:
    return (
        f"Le client a payé le reste pour {request.reference} ✅ Ta part, {fcfa(share_xaf)}, "
        "est enregistrée. Finalise la mise en ligne et envoie ici les accès pour lui."
    )


def not_yet_building(reference: str) -> str:
    return (
        f"Le client n'a pas encore payé l'acompte de {reference} : garde le lien pour quand "
        "le site sera construit. Tes questions pour lui passent ici."
    )


def which_site(references: list[str]) -> str:
    listed = ", ".join(references)
    return f"Pour quel site est ton message ? Écris sa référence au début : {listed}."


def open_sites(references: list[str]) -> str:
    return (
        f"Demandes de site ouvertes pour toi : {', '.join(references)}. Écris la référence "
        "au début de ton message."
    )


def nothing_open() -> str:
    return (
        "Aucune demande de site ouverte pour toi en ce moment. Je t'envoie la prochaine dès "
        "qu'un client en fait une."
    )


# Without a model, to the client.


def tell_more() -> str:
    return (
        "C'est noté. Dis-m'en un peu plus : ton activité, à quoi doit servir le site et les "
        "pages que tu veux, et je l'envoie à notre développeur pour un devis."
    )


def waiting(request: WebsiteRequest) -> str:
    return f"Ta demande de site {request.reference} suit son cours, je te préviens à chaque étape."


def file_kept(count: int) -> str:
    return f"Fichier gardé pour le développeur ({count} au total)."
