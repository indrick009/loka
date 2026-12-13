"""What « Prestation de service » tells the conversation engine about itself."""

from __future__ import annotations

from typing import Any

from loka.bounded_contexts.conversation.application.plugs.forms import common_facts, text_of
from loka.bounded_contexts.conversation.application.plugs.spec import DomainSpec
from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowName
from loka.bounded_contexts.conversation.domain.services.extracted_facts import ExtractedFacts

RULES = (
    " Prestation de service: someone who wants graphic work done by idia's "
    "designers — a flyer, a poster, a photo restored or retouched, a wedding or "
    "funeral programme, an invitation card, a logo — is SERVICE_REQUEST; 'need' is "
    "what they want, in their words. Someone who wants a website or an online shop "
    "built (site vitrine, site internet, boutique en ligne, page de réservation) is "
    "WEBSITE_REQUEST; 'need' is the site wanted. Their photos for it are "
    "COLLECT_MEDIA. A graphic designer or a web developer who wants to work for "
    "idia, or a provider sending or asking about a proposal, a quote or a site for "
    "a request (a reference such as D-3F9A or W-3F9A), is SERVICE_PROVIDER; "
    "'provider_name' is the name he gives for himself or his studio; "
    "'provider_service' is 'website' for a web developer, 'design' for a designer. "
    "Someone looking for a place to go — a quiet spot to work, a chic lounge, a bar, a "
    "hotel, a hall for an event, a place to go out — is PLACE_SEARCH (FOOD_SEARCH is a "
    "dish cooking today); 'place_need' is the place wanted, in their words."
)

ENTITIES: dict[str, Any] = {
    "need": {"type": "string"},
    "provider_name": {"type": "string"},
    "provider_service": {"type": "string", "enum": ["design", "website"]},
    "place_need": {"type": "string"},
}


def validate(entities: dict[str, Any], flow: FlowName) -> ExtractedFacts:
    facts, rejected = common_facts(entities)
    need = text_of(entities.get("need"))
    if need:
        facts["need"] = need
    name = text_of(entities.get("provider_name"))
    if name:
        facts["provider_name"] = name
    if entities.get("provider_service") in ("design", "website"):
        facts["provider_service"] = entities["provider_service"]
    place_need = text_of(entities.get("place_need"))
    if place_need:
        facts["place_need"] = place_need
    return ExtractedFacts(facts=facts, rejected=rejected)


SERVICES = DomainSpec(
    name="services",
    roles={
        FlowName.SERVICE_REQUEST: (
            "someone who wants work done by idia's providers: a design (flyer, poster, "
            "photo restored, wedding or funeral programme, logo…)"
        ),
        FlowName.SERVICE_PROVIDER: (
            "a graphic designer or a web developer joining idia's providers, or "
            "answering a client's request (a proposal, a quote, a site)"
        ),
        FlowName.WEBSITE_REQUEST: (
            "someone who wants a website built by idia's developer: a site for an "
            "activity, an online shop, a booking page, a portfolio"
        ),
        FlowName.PLACE_SEARCH: (
            "someone looking for a place to go: a café to work, a lounge, a bar, a "
            "hotel, a hall"
        ),
    },
    # No form: the service agent asks what the need lacks, in its own words.
    forms={
        FlowName.SERVICE_REQUEST: (),
        FlowName.SERVICE_PROVIDER: (),
        FlowName.PLACE_SEARCH: (),
        FlowName.WEBSITE_REQUEST: (),
    },
    opening_intents={
        "SERVICE_REQUEST": FlowName.SERVICE_REQUEST,
        "SERVICE_PROVIDER": FlowName.SERVICE_PROVIDER,
        "PLACE_SEARCH": FlowName.PLACE_SEARCH,
        "WEBSITE_REQUEST": FlowName.WEBSITE_REQUEST,
    },
    intents=frozenset({"COLLECT_MEDIA"}),
    rules=RULES,
    entities=ENTITIES,
    validate=validate,
    cues={
        # Read only without a model: the words that name a design need for sure.
        "SERVICE_REQUEST": (
            r"\b(flyers?|affiches?|logo|carte d invitation|faire part|"
            r"programme (de |du |d )?(mariage|deuil|obseques|funerailles)|"
            r"(restaurer|retoucher|renover) (une |ma |la |cette )?photo)\b"
        ),
        "SERVICE_PROVIDER": (
            r"\b(je suis (un |une )?(graphiste|designer|infographiste|"
            r"developpeur web|developpeuse web|dev web)|"
            r"devenir prestataire|travailler (avec|pour) idia comme "
            r"(graphiste|designer|developpeur)|"
            r"[dw] (?=[a-f]*[0-9])[0-9a-f]{4})\b"
        ),
        "WEBSITE_REQUEST": r"\b(site (web|internet|vitrine|e commerce)|boutique en ligne)\b",
        "PLACE_SEARCH": (
            r"\b(un (endroit|lieu|coin) (sympa|chic|calme|tranquille|pour)|ou sortir|"
            r"coworking|un lounge|une boite de nuit|une salle (de fete|des fetes|pour))\b"
        ),
    },
)
