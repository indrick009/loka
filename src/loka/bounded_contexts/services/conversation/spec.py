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
    "what they want, in their words. Their photos for it are COLLECT_MEDIA."
)

ENTITIES: dict[str, Any] = {"need": {"type": "string"}}


def validate(entities: dict[str, Any], flow: FlowName) -> ExtractedFacts:
    facts, rejected = common_facts(entities)
    need = text_of(entities.get("need"))
    if need:
        facts["need"] = need
    return ExtractedFacts(facts=facts, rejected=rejected)


SERVICES = DomainSpec(
    name="services",
    roles={
        FlowName.SERVICE_REQUEST: (
            "someone who wants work done by idia's providers: a design (flyer, poster, "
            "photo restored, wedding or funeral programme, logo…)"
        ),
    },
    # No form: the service agent asks what the need lacks, in its own words.
    forms={FlowName.SERVICE_REQUEST: ()},
    opening_intents={"SERVICE_REQUEST": FlowName.SERVICE_REQUEST},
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
    },
)
