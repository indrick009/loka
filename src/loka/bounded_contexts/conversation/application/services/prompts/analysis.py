"""The prompt that reads one message."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from loka.bounded_contexts.ai.domain.ai_provider import (
    SUPPORTED_LANGUAGES,
    Prompt,
)
from loka.bounded_contexts.conversation.application.plugs.registry import spec_for
from loka.bounded_contexts.conversation.application.plugs.spec import DomainSpec, FormField
from loka.bounded_contexts.conversation.application.ports import Exchange, TurnSummary
from loka.bounded_contexts.conversation.application.services.prompts.persona import (
    PRICE_REFERENCES_XAF,
)
from loka.bounded_contexts.conversation.application.services.prompts.schema import (
    RESPONSE_SCHEMA,
)
from loka.bounded_contexts.conversation.application.services.prompts.state import (
    _missing_fields,
    _turns_as_json,
    exchanges_as_json,
    public_known_facts,
)
from loka.bounded_contexts.conversation.application.services.prompts.system import (
    SYSTEM_PROMPT,
)
from loka.bounded_contexts.conversation.domain.entities.conversation_session import (
    FlowName,
    FlowStep,
)
from loka.bounded_contexts.housing.conversation.texts.question_topics import (
    _FLOW_ROLES,
    fields_for_question,
    question_topic,
)

DOUALA = timezone(timedelta(hours=1))


def _asked(
    spec: DomainSpec, flow: FlowName, key: str | None, known: Mapping[str, Any]
) -> list[FormField]:
    """The field asked, with the others of its group still missing (asked in
    one sentence, see ``FormField.together``)."""
    name = spec.field_of(key)
    field = next((item for item in spec.form(flow) if item.name == name), None)
    if field is None:
        return []
    if not field.together:
        return [field]
    missing = spec.missing(flow, known)
    return [field, *(f for f in missing if f.together == field.together and f.name != name)]


def _plug_topic(
    spec: DomainSpec, flow: FlowName, key: str | None, known: Mapping[str, Any]
) -> str | None:
    asked = _asked(spec, flow, key, known)
    if not asked:
        return spec.field_of(key)
    if len(asked) > 1:
        return "all of: " + "; ".join(f.topic for f in asked)
    return asked[0].topic


def _plug_fields(
    spec: DomainSpec, flow: FlowName, key: str | None, known: Mapping[str, Any]
) -> str | None:
    asked = _asked(spec, flow, key, known)
    return ", ".join(f.name for f in asked) or spec.field_of(key)


def _earlier_tasks(known_facts: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The tasks the member finished before, newest last: what a message that
    names none of them may still continue.

    The memory is a private key, so the reading model never saw it: Kerane, a
    published dating member, asked « vous ne m'avez plus envoyé les photos »
    and was read SUPPORT, then told idia had no photos (journal of 1 Dec 2026,
    05:12 Douala)."""
    memory = known_facts.get("_memory")
    tasks = memory.get("tasks") if isinstance(memory, Mapping) else None
    if not isinstance(tasks, list):
        return []
    return [
        {"task": item.get("task"), "ended_at": item.get("ended_at_step"), "on": item.get("at")}
        for item in tasks[-3:]
        if isinstance(item, Mapping) and item.get("task")
    ]


def build_analysis_prompt(
    *,
    text: str | None,
    default_language: str,
    history: list[TurnSummary],
    flow: FlowName,
    step: FlowStep,
    pending_question: str | None,
    known_facts: dict[str, Any],
    exchanges: list[Exchange] | None = None,
) -> Prompt:
    """Assemble the request, with the state of the conversation as context.

    The context is what turns "Bastos" from noise into an answer: the model can
    see that it is replying to the location question of an open listing, and
    fill the matching entity instead of guessing an intent from three words.

    The phone number is never part of the prompt: the model has no business
    knowing who it is talking to, and prompts end up in vendor logs.
    """
    public_known = public_known_facts(known_facts)
    spec = spec_for(flow)
    payload: dict[str, Any] = {
        "message": text or "",
        # "Demain", "samedi": a date said relatively needs today's date.
        "today": datetime.now(DOUALA).date().isoformat(),
        # The language of the *message* is the model's to read; this is only the
        # stand-in it keeps when the message is too short to tell.
        "default_language": (
            default_language if default_language in SUPPORTED_LANGUAGES else "fr"
        ),
        "you_are_helping": (
            spec.roles[flow] if spec else _FLOW_ROLES.get(flow, _FLOW_ROLES[FlowName.SUPPORT])
        ),
        "conversation": {
            "flow": flow.value,
            "step": step.value,
            "awaiting_answer_to": pending_question,
            "awaiting_question": (
                _plug_topic(spec, flow, pending_question, known_facts)
                if spec
                else question_topic(pending_question, flow, known_facts)
            ),
            "awaiting_field": (
                _plug_fields(spec, flow, pending_question, known_facts)
                if spec
                else fields_for_question(pending_question, known_facts)
            ),
            "known_facts": public_known,
        },
        # Only what is still missing, in order, so the model asks the next real
        # question without re-reading fields already collected. The schema closes
        # the intent enum, so a second copy of the allowlist would be dead bytes.
        # No task yet, no form: shown the landlord's fields, a "bonjour"
        # was answered "quel type de propriété tu veux proposer ?".
        "required_fields": (
            [
                {"field": item.name, "ask": item.topic}
                # What idia says itself after the reply: not to be said twice.
                | ({"idia_adds": item.warn(default_language)} if item.notice else {})
                for item in spec.missing(flow, public_known)
            ]
            # A finished task asks nothing: told the profile's fields were
            # « missing », the model asked Ismaël his profession again after
            # his profile was done (journal of 25 Nov 2026, 16:46).
            if spec and step is not FlowStep.PUBLISHED
            else [] if flow is FlowName.SUPPORT else _missing_fields(flow, public_known)
        ),
        "schema": RESPONSE_SCHEMA,
    }
    # The price band anchors the magnitude of a bare number; once the rent is
    # known it is context that can never be used again, so it is dropped.
    if spec is None and not public_known.get("rent"):
        payload["price_reference_monthly_xaf"] = {
            name: {"min": low, "max": high}
            for name, (low, high) in PRICE_REFERENCES_XAF.items()
        }
    earlier = _earlier_tasks(known_facts)
    if earlier:
        payload["earlier_tasks"] = earlier
    turns = _turns_as_json(history)
    if turns:
        payload["recent_turns"] = turns
    if exchanges:
        payload["recent_messages"] = exchanges_as_json(exchanges)
    return Prompt(
        system=SYSTEM_PROMPT,
        user=json.dumps(payload, ensure_ascii=False),
        response_schema=RESPONSE_SCHEMA,
    )
