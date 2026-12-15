"""The service agent's tools: each acts through the domain and reports facts.

A tool never writes idia's sentence: it answers what it did and ``a_dire``,
what idia must say now, for the agent to say in its own words. The rules no
model bends stay here: no price before a need, the amount read from
``pricing``, a payment only on the member's own words, nothing cancelled once
paid (decision of 4 Dec 2026).
"""

from __future__ import annotations

import re
from typing import Any

from loka.bounded_contexts.conversation.application.plugs.turn import PlugTurn
from loka.bounded_contexts.conversation.application.services.privacy import fold
from loka.bounded_contexts.payment.application.unlock_contact import UnlockContact
from loka.bounded_contexts.payment.domain.contact_unlock import SERVICE
from loka.bounded_contexts.services.domain.design import (
    ANSWER_HOURS,
    AWAITING_PAYMENT,
    BRIEFING,
    MAX_PROPOSALS,
    OPEN,
    DesignRequest,
    Proposal,
)
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.shared.domain.errors import DomainError
from loka.shared.domain.pricing import PROVIDER_SHARE_PERCENT, fcfa, service_price

DESIGN = "design"


class ServiceActions:
    def __init__(
        self,
        store: ServicesStore,
        unlock: UnlockContact | None,
        turn: PlugTurn,
        request: DesignRequest | None,
    ) -> None:
        self._store = store
        self._unlock = unlock
        self._turn = turn
        self.request = request
        self.done: list[str] = []
        self.refused: list[str] = []
        # The message is for another service: the pipeline reads it again.
        self.handed_back = False
        # The proposal he chose this turn: its original goes out after the reply.
        self.chosen: Proposal | None = None

    async def note_brief(self, brief: str) -> dict[str, Any]:
        brief = " ".join((brief or "").split())
        if not brief:
            return self._refuse("note_brief", "aucun besoin donné")
        request = await self._open()
        if request is None:
            return self._refuse("note_brief", "le design n'est pas proposé pour l'instant")
        if request.status not in (BRIEFING, AWAITING_PAYMENT):
            return self._refuse("note_brief", "la demande est déjà payée, le besoin est fixé")
        request.describe(brief)
        await self._store.save_request(request)
        return self._report(
            "note_brief",
            "besoin noté",
            "montre en une phrase que tu as compris ; s'il manque ce qu'un designer doit "
            "savoir (les textes à écrire, la date ou l'événement, le format, les photos "
            "à utiliser), demande-le, une ou deux choses à la fois ; sinon propose de "
            "passer au paiement",
        )

    async def ask_payment(self) -> dict[str, Any]:
        request = self.request
        if request is None or not request.brief:
            return self._refuse("ask_payment", "pas de prix avant de savoir ce qu'il veut")
        if request.status == BRIEFING:
            request.ask_payment()
            await self._store.save_request(request)
        elif request.status != AWAITING_PAYMENT:
            return self._refuse("ask_payment", "déjà payé")
        price = fcfa(request.price_xaf)
        return self._report(
            "ask_payment",
            f"prix : {price}, payé d'avance",
            f"annonce le prix, {price}, payé d'avance par Mobile Money ; explique en une "
            f"phrase : la demande part chez nos designers, il reçoit jusqu'à "
            f"{MAX_PROPOSALS} propositions en {ANSWER_HOURS} h et choisit celle qu'il "
            "veut ; demande s'il paie avec ce numéro WhatsApp ou un autre",
        )

    async def pay(self, member_words: str, phone: str | None) -> dict[str, Any]:
        request = self.request
        if request is None or request.status != AWAITING_PAYMENT:
            return self._refuse("pay", "le prix n'a pas encore été annoncé")
        if not said(member_words, self._turn.text):
            # A yes is taken only on his own words (the Rencontre rule).
            return self._refuse("pay", "ses mots ne sont pas dans son message")
        payer = phone_e164(phone) if phone else self._turn.session.phone.e164
        if payer is None:
            return self._refuse("pay", "numéro illisible : demande-lui un numéro à 9 chiffres")
        user = self._turn.session.user_id
        if self._unlock is None or user is None:
            return self._refuse("pay", "le paiement n'est pas disponible")
        asked = await self._unlock.request(
            payer_user_id=user,
            target_user_id=user,
            purpose=SERVICE,
            subject_id=request.request_id,
            payer_phone=payer,
            now=self._turn.now,
            amount_xaf=request.price_xaf,
            label=f"idia - {request.service_key}",
        )
        if not asked:
            return self._refuse("pay", "la demande de paiement n'est pas partie : il réessaie")
        request.payment_requested(payer)
        await self._store.save_request(request)
        price = fcfa(request.price_xaf)
        return self._report(
            "pay",
            f"paiement de {price} demandé sur {payer}",
            f"dis-lui de valider le paiement de {price} sur le {payer} (le code Mobile "
            "Money arrive sur ce téléphone) ; dès que c'est payé, sa demande part chez "
            "nos designers et il est prévenu",
        )

    async def other_service(self) -> dict[str, Any]:
        self.handed_back = True
        return self._report("other_service", "message rendu à idia", "ne réponds rien")

    async def cancel(self, member_words: str) -> dict[str, Any]:
        request = self.request
        if request is None:
            return self._refuse("cancel", "aucune demande en cours")
        if not said(member_words, self._turn.text):
            return self._refuse("cancel", "ses mots ne sont pas dans son message")
        try:
            request.cancel()
        except DomainError:
            return self._refuse("cancel", "déjà payée : les designers y travaillent")
        await self._store.save_request(request)
        return self._report("cancel", "demande annulée", "confirme que c'est annulé")

    async def choose(self, number: int, member_words: str) -> dict[str, Any]:
        request = self.request
        if request is None or request.status != OPEN:
            return self._refuse("choose", "aucune proposition à choisir")
        count = len(request.proposals)
        if count == 0:
            return self._refuse("choose", "aucune proposition reçue pour l'instant")
        if not 1 <= number <= count:
            return self._refuse("choose", f"il y a {count} proposition(s) : de 1 à {count}")
        if not said(member_words, self._turn.text):
            # His choice is taken only on his own words, as a payment.
            return self._refuse("choose", "ses mots ne sont pas dans son message")
        proposal = request.proposals[number - 1]
        earning = request.choose(
            proposal.proposal_id, share_percent=PROVIDER_SHARE_PERCENT, now=self._turn.now
        )
        await self._store.save_request(request)
        await self._store.record_earning(earning)
        self.chosen = proposal
        return self._report(
            "choose",
            f"proposition {number} choisie ; l'original part en fichier juste après ce message",
            "confirme son choix ; dis que le fichier en pleine qualité, sans filigrane, "
            "arrive juste après ce message ; remercie-le",
        )

    async def attach(self, media_key: str) -> int:
        """A photo for the designers, kept by the code; the count after it."""
        request = await self._open()
        if request is None or request.status not in (BRIEFING, AWAITING_PAYMENT):
            return 0
        try:
            request.attach(media_key)
        except DomainError:
            return len(request.attachments)
        await self._store.save_request(request)
        return len(request.attachments)

    async def _open(self) -> DesignRequest | None:
        """The member's request, started with its price when there is none."""
        if self.request is not None:
            return self.request
        user = self._turn.session.user_id
        price = service_price(DESIGN)
        service = await self._store.service(DESIGN)
        if user is None or price is None or service is None or not service.active:
            return None
        self.request = DesignRequest.start(user, DESIGN, price_xaf=price, now=self._turn.now)
        return self.request

    def _report(self, tool: str, done: str, say: str) -> dict[str, Any]:
        self.done.append(tool)
        return {"fait": True, "ce_qui_est_fait": done, "a_dire": say}

    def _refuse(self, tool: str, why: str) -> dict[str, Any]:
        self.refused.append(tool)
        return {"fait": False, "pourquoi": why}


def said(words: str, message: str | None) -> bool:
    words, message = fold(words or "").strip(), fold(message or "")
    return bool(words) and words in message


def phone_e164(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    return f"+237{digits[-9:]}" if len(digits) >= 9 else None


def _open_state(request: DesignRequest) -> str:
    count = len(request.proposals)
    if count == 0:
        return "payé : la demande est chez nos designers, aucune proposition reçue encore"
    return (
        f"payé ; {count} proposition(s) reçue(s) sur {MAX_PROPOSALS} au plus, ses aperçus "
        f"numérotés de 1 à {count} lui ont été envoyés ; il doit en choisir une pour "
        "recevoir l'original"
    )


def request_facts(request: DesignRequest | None, *, service_name: str) -> str:
    """The request as the agent is told it: facts, never a sentence."""
    if request is None:
        return "aucune demande en cours"
    state = {
        BRIEFING: "il décrit son besoin",
        AWAITING_PAYMENT: (
            f"paiement demandé sur {request.payer_phone}, en attente de validation"
            if request.payer_phone
            else "prix annoncé, attend son accord pour payer"
        ),
        OPEN: _open_state(request),
    }.get(request.status, "livrée")
    photos = f"{len(request.attachments)} photo(s) jointe(s)" if request.attachments else "aucune"
    return (
        f"service : {service_name} ; besoin : {request.brief or 'pas encore dit'} ; "
        f"photos : {photos} ; état : {state} ; prix : {fcfa(request.price_xaf)}"
    )
