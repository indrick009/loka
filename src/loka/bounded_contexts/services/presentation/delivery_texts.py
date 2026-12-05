"""What idia says around a proposal (decision of 4 Dec 2026, step 4).

Content for the voice, which says it in each person's register; the file's
caption is exact copy (it travels with the file, after the voice's sentence).
"""

from __future__ import annotations

from datetime import timedelta, timezone

from loka.bounded_contexts.services.domain.design import MAX_PROPOSALS, DesignRequest
from loka.shared.domain.pricing import fcfa

_WAT = timezone(timedelta(hours=1))


def new_proposal(request: DesignRequest, number: int) -> str:
    """To the client, as the caption of the preview."""
    head = f"Proposition {number} pour ta demande {request.reference}, en aperçu."
    if number >= MAX_PROPOSALS or request.deadline is None:
        return (
            f"{head} Tu as les {number} propositions : dis-moi laquelle tu choisis "
            f"(de 1 à {number}) et je t'envoie l'original en pleine qualité."
        )
    until = request.deadline.astimezone(_WAT)
    return (
        f"{head} D'autres peuvent arriver jusqu'au {until:%d/%m} à {until:%H:%M}. "
        "Dis-moi son numéro quand tu en choisis une, et je t'envoie l'original en "
        "pleine qualité."
    )


def file_caption(request: DesignRequest) -> str:
    return f"Ta création idia {request.reference}, en pleine qualité, sans filigrane."


def chosen_provider(reference: str, share_xaf: int) -> str:
    return (
        f"Bonne nouvelle : le client a choisi ta proposition pour {reference} ✅ "
        f"{fcfa(share_xaf)} sont enregistrés pour toi chez idia."
    )


def not_chosen(reference: str) -> str:
    return (
        f"Le client a choisi une autre proposition pour {reference}. Merci pour ton "
        "travail, la prochaine sera peut-être la tienne."
    )
