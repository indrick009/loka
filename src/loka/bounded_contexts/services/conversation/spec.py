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
    "what they want, in their words. Their photos for it are COLLECT_MEDIA. A "
    "graphic designer who wants to work for idia, or a provider sending or asking "
    "about a proposal for a request (a reference such as D-3F9A), is "
    "SERVICE_PROVIDER; 'provider_name' is the name he gives for himself or his studio. "
    "Someone looking for a place to go — a quiet spot to work, a chic lounge, a bar, a "
    "hotel, a hall for an event, a place to go out — is PLACE_SEARCH (FOOD_SEARCH is a "
    "dish cooking today); 'place_need' is the place wanted, in their words."
)

ENTITIES: dict[str, Any] = {
    "need": {"type": "string"},
    "provider_name": {"type": "string"},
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
            "a graphic designer joining idia's providers, or sending his proposal "
            "for a client's request"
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
    },
    opening_intents={
        "SERVICE_REQUEST": FlowName.SERVICE_REQUEST,
        "SERVICE_PROVIDER": FlowName.SERVICE_PROVIDER,
        "PLACE_SEARCH": FlowName.PLACE_SEARCH,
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
            r"\b(je suis (un |une )?(graphiste|designer|infographiste)|"
            r"devenir prestataire|travailler (avec|pour) idia comme (graphiste|designer)|"
            r"d (?=[a-f]*[0-9])[0-9a-f]{4})\b"
        ),
        "PLACE_SEARCH": (
            r"\b(un (endroit|lieu|coin) (sympa|chic|calme|tranquille|pour)|ou sortir|"
            r"coworking|un lounge|une boite de nuit|une salle (de fete|des fetes|pour))\b"
        ),
    },
)
