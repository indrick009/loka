"""The website agent's tools: each acts through the domain and reports facts.

A tool never writes idia's sentence: it answers what it did and ``a_dire``,
for the agent to say in its own words. The rules no model bends stay here: no
quote asked before a need, the amounts from the developer's quote and
``pricing``, a yes or a payment only on the client's own words, nothing
cancelled once the deposit is paid (decision of 13 Dec 2026). What goes to the
developer is sent by the turns after the reply (``submitted``, ``relayed``).
"""

from __future__ import annotations

from typing import Any

from loka.bounded_contexts.conversation.application.plugs.turn import PlugTurn
from loka.bounded_contexts.payment.application.unlock_contact import UnlockContact
from loka.bounded_contexts.payment.domain.contact_unlock import SERVICE
from loka.bounded_contexts.services.conversation.actions import phone_e164, said
from loka.bounded_contexts.services.domain.store import ServicesStore
from loka.bounded_contexts.services.domain.website import (
    BRIEFING,
    BUILDING,
    CANCELLABLE,
    DEPOSIT_DUE,
    QUOTED,
    QUOTING,
    READY,
    WEBSITE,
    WebsiteRequest,
)
from loka.bounded_contexts.services.domain.website_store import WebsiteStore
from loka.shared.domain.errors import DomainError
from loka.shared.domain.pricing import WEBSITE_DEPOSIT_PERCENT, fcfa

# Where the client may still write to his developer through idia.
TALKING = (QUOTED, DEPOSIT_DUE, BUILDING, READY)


class WebsiteActions:
    def __init__(
        self,
        store: WebsiteStore,
        services: ServicesStore,
        unlock: UnlockContact | None,
        turn: PlugTurn,
        request: WebsiteRequest | None,
    ) -> None:
        self._store = store
        self._services = services
        self._unlock = unlock
        self._turn = turn
        self.request = request
        self.done: list[str] = []
        self.refused: list[str] = []
        # The message is for another service: the pipeline reads it again.
        self.handed_back = False
        # Sent to the developers once this turn's reply is out.
        self.submitted = False
        self.relayed: list[str] = []

    async def note_brief(self, brief: str) -> dict[str, Any]:
        brief = " ".join((brief or "").split())
        if not brief:
            return self._refuse("note_brief", "aucun besoin donné")
        request = await self._open()
        if request is None:
            return self._refuse("note_brief", "les sites web ne sont pas proposés pour l'instant")
        if request.status != BRIEFING:
            return self._refuse("note_brief", "le besoin est déjà chez le développeur")
        request.describe(brief)
        await self._store.save_website(request)
        return self._report(
            "note_brief",
            "besoin noté",
            "montre en une phrase que tu as compris ; s'il manque ce qu'un développeur "
            "doit savoir — le nom et l'activité, à quoi sert le site (se faire connaître, "
            "vendre en ligne, prendre des réservations), les pages ou fonctions voulues, "
            "s'il a un logo, des photos et des textes, un nom de domaine, un exemple de "
            "site qu'il aime, pour quand —, demande-le, une ou deux choses à la fois ; "
            "s'il ne sait pas, ce n'est pas bloquant ; sinon propose d'envoyer la "
            "demande au développeur pour un devis",
        )

    async def submit(self) -> dict[str, Any]:
        request = self.request
        if request is None or not request.brief:
            return self._refuse("submit", "pas de devis avant de savoir ce qu'il veut")
        if request.status != BRIEFING:
            return self._refuse("submit", "la demande est déjà chez le développeur")
        request.submit()
        await self._store.save_website(request)
        self.submitted = True
        return self._report(
            "submit",
            "demande envoyée aux développeurs d'idia pour un devis",
            "dis que sa demande part chez notre développeur, qui l'étudie et propose un "
            "prix ; il est prévenu dès que le devis arrive ; il pourra l'accepter ou "
            "non, rien n'est à payer avant",
        )

    async def accept_quote(self, member_words: str) -> dict[str, Any]:
        request = self.request
        if request is None or request.status != QUOTED:
            return self._refuse("accept_quote", "aucun devis à accepter")
        if not said(member_words, self._turn.text):
            return self._refuse("accept_quote", "ses mots ne sont pas dans son message")
        request.accept()
        await self._store.save_website(request)
        deposit = fcfa(request.deposit_xaf(WEBSITE_DEPOSIT_PERCENT))
        rest = fcfa(request.balance_xaf(WEBSITE_DEPOSIT_PERCENT))
        return self._report(
            "accept_quote",
            f"devis accepté ; acompte {deposit}, reste {rest} à la livraison",
            f"confirme ; annonce l'acompte de {deposit}, payé par Mobile Money avant que "
            f"le développeur commence, et le reste, {rest}, quand on lui montre son site ; "
            "demande s'il paie avec ce numéro WhatsApp ou un autre",
        )

    async def pay(self, member_words: str, phone: str | None) -> dict[str, Any]:
        request = self.request
        due = request.due_xaf(WEBSITE_DEPOSIT_PERCENT) if request else None
        if request is None or not due:
            return self._refuse("pay", "rien à payer maintenant")
        if not said(member_words, self._turn.text):
            return self._refuse("pay", "ses mots ne sont pas dans son message")
        payer = phone_e164(phone) if phone else self._turn.session.phone.e164
        if payer is None:
            return self._refuse("pay", "numéro illisible : demande-lui un numéro à 9 chiffres")
        user = self._turn.session.user_id
        if self._unlock is None or user is None:
            return self._refuse("pay", "le paiement n'est pas disponible")
        what = "acompte" if request.status == DEPOSIT_DUE else "solde"
        asked = await self._unlock.request(
            payer_user_id=user,
            target_user_id=user,
            purpose=SERVICE,
            subject_id=request.request_id,
            payer_phone=payer,
            now=self._turn.now,
            amount_xaf=due,
            label=f"idia - site web {what}",
        )
        if not asked:
            return self._refuse("pay", "la demande de paiement n'est pas partie : il réessaie")
        request.payment_requested(payer)
        await self._store.save_website(request)
        then = (
            "dès que c'est payé, le développeur commence et il est prévenu"
            if what == "acompte"
            else "dès que c'est payé, le site est à lui et le développeur finalise"
        )
        return self._report(
            "pay",
            f"paiement du {what}, {fcfa(due)}, demandé sur {payer}",
            f"dis-lui de valider le paiement de {fcfa(due)} sur le {payer} (le code Mobile "
            f"Money arrive sur ce téléphone) ; {then}",
        )

    async def tell_developer(self, message: str) -> dict[str, Any]:
        message = " ".join((message or "").split())
        request = self.request
        if request is None or request.status not in TALKING or request.dev_id is None:
            return self._refuse("tell_developer", "aucun développeur sur sa demande")
        if not message:
            return self._refuse("tell_developer", "rien à transmettre")
        self.relayed.append(message)
        return self._report(
            "tell_developer",
            "message transmis au développeur",
            "dis que c'est transmis au développeur et que sa réponse arrivera ici",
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
        if request.status not in CANCELLABLE:
            return self._refuse("cancel", "l'acompte est payé : le site est en construction")
        request.cancel()
        await self._store.save_website(request)
        return self._report("cancel", "demande annulée", "confirme que c'est annulé")

    async def attach(self, media_key: str) -> int:
        """A logo or a photo for the site, kept by the code; the count after it."""
        request = await self._open()
        if request is None:
            return 0
        try:
            request.attach(media_key)
        except DomainError:
            return len(request.attachments)
        await self._store.save_website(request)
        return len(request.attachments)

    async def _open(self) -> WebsiteRequest | None:
        """The client's request, started when there is none."""
        if self.request is not None:
            return self.request
        user = self._turn.session.user_id
        service = await self._services.service(WEBSITE)
        if user is None or service is None or not service.active:
            return None
        self.request = WebsiteRequest.start(user, now=self._turn.now)
        return self.request

    def _report(self, tool: str, done: str, say: str) -> dict[str, Any]:
        self.done.append(tool)
        return {"fait": True, "ce_qui_est_fait": done, "a_dire": say}

    def _refuse(self, tool: str, why: str) -> dict[str, Any]:
        self.refused.append(tool)
        return {"fait": False, "pourquoi": why}


def website_facts(request: WebsiteRequest | None) -> str:
    """The request as the agent is told it: facts, never a sentence."""
    if request is None:
        return "aucune demande de site en cours"
    deposit = fcfa(request.deposit_xaf(WEBSITE_DEPOSIT_PERCENT))
    rest = fcfa(request.balance_xaf(WEBSITE_DEPOSIT_PERCENT))
    quote = fcfa(request.quote_xaf) if request.quote_xaf else "pas encore"
    paying = f", paiement demandé sur {request.payer_phone}" if request.payer_phone else ""
    state = {
        BRIEFING: "il décrit le site voulu",
        QUOTING: "chez le développeur, qui prépare un devis",
        QUOTED: f"devis reçu : {quote} (acompte {deposit}, reste {rest}) ; il l'accepte ou non",
        DEPOSIT_DUE: f"devis accepté, acompte de {deposit} à payer{paying}",
        BUILDING: "acompte payé, le développeur construit le site",
        READY: (
            f"site prêt, montré ici : {request.site_url} ; reste {rest} à payer pour "
            f"qu'il soit à lui{paying}"
        ),
    }.get(request.status, "terminée")
    files = len(request.attachments)
    return (
        f"référence {request.reference} ; besoin : {request.brief or 'pas encore dit'} ; "
        f"fichiers joints : {files} ; état : {state}"
    )
