"""The form of any plugged domain, filled by the model with the domain's rules as a tool.

Food, Dating, Found and Booking each declare a ``DomainSpec``: who the user is,
the rules, the fields in order and how a fact is validated. The agent reads
the message, records what it understood through ``record_facts`` — validated
by the domain, a refusal reported back so it asks again in other words — and
writes the reply asking the next field. What the domain then does with the
facts (search, propose, book, pay) stays in its own turns.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits

from loka.bounded_contexts.ai.infrastructure.agent.models import cached
from loka.bounded_contexts.conversation.application.plugs.spec import DomainSpec
from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowName
from loka.shared.domain.knowledge.how_idia_works import GUIDE_TEXT
from loka.shared.domain.knowledge.voice import REGISTER
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.logging import get_logger

_log = get_logger(__name__)

DOUALA = timezone(timedelta(hours=1))
# A turn that needs more model requests than this is looping: it fails, and
# the pipeline answers instead (replay of 7 Nov 2026: 50 calls on one menu).
TURN_LIMITS = UsageLimits(request_limit=6)
# Where a place is given, in every domain: the spec reads them through
# ``common_facts``.
PLACE_KEYS = ("city", "neighbourhood")


class FormReply(BaseModel):
    act: Literal["answer", "question", "social", "other_service", "unclear"] = Field(
        description=(
            "answer: the message gives facts for the form; question: the user asks "
            "something; social: greeting, thanks, small talk; other_service: the user "
            "wants another idia service; unclear: you cannot tell."
        )
    )
    language: Literal["fr", "en"] = Field(
        description="The user's language; fewer than three words keeps the session language."
    )
    reply: str = Field(
        description="The WhatsApp message idia sends: short, warm, one question at most."
    )
    asking: str | None = Field(
        default=None,
        description="The name of the form field your reply asks for, or null.",
    )


@dataclass(slots=True)
class FormDeps:
    spec: DomainSpec
    flow: FlowName
    facts: dict[str, Any]
    open_field: str | None
    language: str
    # The last place the user gave, in an earlier task or before any (a pin).
    known_place: dict[str, Any] | None = None
    # Every entity a record_facts call passed, validated again by the pipeline.
    entities: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FormTurn:
    act: str
    reply: str
    asking: str | None
    language: str
    entities: dict[str, Any]
    input_tokens: int
    output_tokens: int


_INSTRUCTIONS = """\
You are idia, a WhatsApp assistant in Cameroon: housing, food, dating, found \
documents and bus tickets. Talk like a person, never like a form.
- Read what the user really says: a greeting gets a greeting, a remark or a \
complaint gets a real answer, a question about how the service works gets a \
short honest answer, then come back to the form.
- Every fact you understand goes through record_facts, all at once when one \
message gives several, with the field names given below. Only facts the tool \
accepted are known. When it answers "not kept: give it as …", call it again \
at once in that format (a dish list is a list of objects with name and \
price). Any other refusal ("too short", "inappropriate", an unknown place) is \
the user's to fix: never call the tool again with the same value, ask him.
- Ask only for the next missing field, in your own words, one question per \
message, and set asking to its name. A field marked "notice appended" gets a \
warning added automatically after your reply: never write it, never mention it.
- When he asks you to work a field out from what he said ("devine mon sexe \
avec mon prénom"), give your best guess as a question to confirm ("Indrick, \
c'est un prénom d'homme : je note homme ?"), and record it once he says yes. \
Never refuse twice with the same words.
- Never invent a fact, a price, a place or a person. Never claim to have no \
memory: the stored facts are your memory. Never repeat a sentence already sent.
- A message about something already done (an order already passed, a choice \
already made, "je reste sur ma commande") records nothing: set act to \
question and answer it from the conversation.
- When the user wants another idia service, set act to other_service and \
leave reply empty.
- Plain WhatsApp text, no markdown, at most one emoji.
- """ + REGISTER + """ Eatn'smile's automatic greeting was answered \
« proposez-vous » (journal of 26 Nov 2026, 07:29).
"""


class FormAgent:
    def __init__(self, model: Model | str, *, retries: int = 2) -> None:
        self._agent: Agent[FormDeps, FormReply] = Agent(
            model,
            model_settings=cached("form"),
            deps_type=FormDeps,
            output_type=FormReply,
            instructions=_INSTRUCTIONS,
            retries=retries,
        )
        self._register(self._agent)

    async def reply(
        self,
        text: str,
        *,
        spec: DomainSpec,
        flow: FlowName,
        facts: dict[str, Any],
        open_field: str | None,
        language: str,
        history: list[ModelMessage],
        known_place: dict[str, Any] | None = None,
    ) -> FormTurn:
        deps = FormDeps(
            spec=spec,
            flow=flow,
            facts=dict(facts),
            open_field=open_field,
            language=language,
            known_place=known_place,
        )
        try:
            result = await self._agent.run(
                text, deps=deps, message_history=history, usage_limits=TURN_LIMITS
            )
        except Exception as exc:
            ai_health.failed(exc, leads=True)
            raise
        ai_health.answered()
        usage = result.usage
        _log.info(
            "agent_usage",
            agent="form",
            input_tokens=usage.input_tokens or 0,
            cached_tokens=usage.cache_read_tokens or 0,
        )
        return FormTurn(
            act=result.output.act,
            reply=result.output.reply.strip(),
            asking=result.output.asking,
            language=result.output.language,
            entities=deps.entities,
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
        )

    @staticmethod
    def _register(agent: Agent[FormDeps, FormReply]) -> None:
        @agent.instructions
        def state(ctx: RunContext[FormDeps]) -> str:
            deps = ctx.deps
            known = {**deps.facts, **deps.spec.validate(dict(deps.entities), deps.flow).facts}
            fields = []
            for item in deps.spec.form(deps.flow):
                line = f"- {item.name}: {item.topic}"
                schema = deps.spec.entities.get(item.name)
                if schema:
                    line += f" — given as {_format(schema)}"
                if item.notice and known.get(item.name) in (None, "", []):
                    line += " (notice appended)"
                fields.append(line)
            missing = [item.name for item in deps.spec.missing(deps.flow, known)]
            names = sorted({*deps.spec.entities, *PLACE_KEYS})
            language = "English" if deps.language == "en" else "French"
            return "\n".join(
                [
                    f"The user is {deps.spec.roles[deps.flow]}.",
                    f"Today: {datetime.now(DOUALA).date().isoformat()}.",
                    f"Session language: {language}.",
                    "Domain rules:" + deps.spec.rules,
                    GUIDE_TEXT,
                    "The form, in order:",
                    *fields,
                    f"Field names record_facts accepts: {', '.join(names)}. A place is "
                    "given as city and neighbourhood.",
                    f"Stored facts: {known or 'none yet'}.",
                    f"The question open before this message: {deps.open_field or 'none'}.",
                    f"Still missing, in order: {', '.join(missing) or 'nothing'}.",
                    *_earlier_place(deps.known_place),
                ]
            )

        @agent.tool
        def record_facts(ctx: RunContext[FormDeps], facts: dict[str, Any]) -> dict[str, Any]:
            """Store what the user said, under the field names listed. Only facts he gave.

            Args:
                facts: field name to value, e.g. {"first_name": "Indrick", "age": 26}.
            """
            deps = ctx.deps
            entities = deps.spec.entities
            given = {name: _shaped(entities.get(name), value) for name, value in facts.items()}
            merged = {**deps.entities, **given}
            checked = deps.spec.validate(dict(merged), deps.flow)
            deps.entities = merged
            known = {**deps.facts, **checked.facts}
            missing = [item.name for item in deps.spec.missing(deps.flow, known)]
            rejected = dict(checked.rejected)
            for name in given:
                schema = entities.get(name)
                kept = name in checked.facts or name in rejected
                if schema and facts.get(name) is not None and not kept:
                    # Dropped in silence by the domain, so the model believed it
                    # kept « looking: PEU_IMPORTE » given as a string (replay of
                    # 7 Nov 2026) and moved on.
                    rejected[name] = f"not kept: give it as {_format(schema)}"
            return {
                "accepted": sorted(name for name in checked.facts if name not in deps.facts),
                "rejected": rejected,
                "still_missing": missing,
                "next_field": missing[0] if missing else None,
            }


def _earlier_place(place: dict[str, Any] | None) -> list[str]:
    """The place given before this task, which the user may point back to."""
    if not place:
        return []
    # Journal of 7 Nov 2026, 11:00: « fait la recherche avec la localisation
    # que j'ai envoyé » got « je ne peux pas utiliser une localisation GPS ».
    return [
        f"Earlier the user shared this place: {json.dumps(place, ensure_ascii=False)}. "
        "When he refers to it ('ma localisation', 'tu connais déjà', 'même endroit'), "
        "record it at once through record_facts with the form's field names (its city, "
        "its neighbourhood, and the country it is in), never ask him to type it again."
    ]


_SCALARS = {
    "integer": "a whole number (30, not text)",
    "number": "a number",
    "string": "text",
    "boolean": "true or false",
}


def _format(schema: dict[str, Any]) -> str:
    """How a field is given, in words for a plain value.

    Shown « format {"type": "integer"} », the model recorded age_min as that
    very object for « 30 a 33ans », so the ages were asked twice more
    (journal of 1 Dec 2026, 06:59 Douala)."""
    kind = schema.get("type")
    if isinstance(kind, str) and kind in _SCALARS:
        return _SCALARS[kind]
    return json.dumps(schema, ensure_ascii=False)


def _shaped(schema: dict[str, Any] | None, value: Any) -> Any:
    """A single value where the domain wants a list becomes a list of one.

    A list sent as a JSON string — what Gemini does with nested objects — is
    read as the list it spells.
    """
    if schema and schema.get("type") in _SCALARS and isinstance(value, dict):
        # The format copied as the value: nothing was said.
        return None
    if schema and schema.get("type") in ("array", "object") and isinstance(value, str):
        with contextlib.suppress(ValueError):
            value = json.loads(value)
    if not schema or schema.get("type") != "array" or value is None or isinstance(value, list):
        return value
    items = schema.get("items") or {}
    if items.get("type") == "object" and not isinstance(value, dict):
        # A sentence is not a list of dishes: left as it is, to be refused.
        return value
    return [value]
