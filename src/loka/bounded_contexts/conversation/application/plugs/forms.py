"""Small helpers every plugged domain uses: shared facts, choices, outcomes."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from loka.bounded_contexts.conversation.domain.entities.conversation_session import FlowStep
from loka.shared.domain.knowledge.where import place_from

if TYPE_CHECKING:
    from loka.bounded_contexts.conversation.application.plugs.spec import DomainSpec, FormField
    from loka.bounded_contexts.conversation.application.plugs.turn import PlugTurn
    from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
        TurnOutcome,
    )

MEDIA_KEYS = ("media_key", "media_kind")


def common_facts(entities: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """The place, a picked line and a photo: read the same way by every domain."""
    facts: dict[str, Any] = {}
    rejected: dict[str, str] = {}
    if any(entities.get(name) is not None for name in ("city", "neighbourhood", "latitude")):
        place = place_from(entities)
        if place is not None:
            facts["place"] = place
        else:
            rejected["place"] = "unknown place"
    choice = entities.get("choice")
    if isinstance(choice, int) and not isinstance(choice, bool) and 1 <= choice <= 9:
        facts["choice"] = choice
    picks = entities.get("choices")
    if isinstance(picks, list):
        kept = [p for p in picks if isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 9]
        if kept:
            facts["choices"] = sorted(set(kept))
    for name in MEDIA_KEYS:
        if isinstance(entities.get(name), str):
            facts[name] = entities[name]
    return facts, rejected


def text_of(raw: Any, *, longest: int = 600) -> str | None:
    cleaned = " ".join(str(raw or "").split())[:longest]
    return cleaned or None


def chosen(turn: PlugTurn) -> int | None:
    """The line number picked, from the model or from a bare digit."""
    if isinstance(turn.facts.get("choice"), int):
        return int(turn.facts["choice"])
    match = re.fullmatch(r"\s*(?:le\s+|n°\s*|numero\s+|numéro\s+)?(\d)\s*\.?\s*", turn.text or "")
    return int(match.group(1)) if match else None


_SEVERAL = re.compile(r"\s*(?:le\s+|les\s+)?\d(?:\s*(?:,|et|and|&|\+|/)\s*(?:le\s+)?\d)+\s*\.?\s*")


def chosen_all(turn: PlugTurn) -> list[int]:
    """Every line number picked: « 1 et 2 », « 1, 3 », or a single one."""
    picks = turn.facts.get("choices")
    if isinstance(picks, list) and picks:
        return [int(p) for p in picks]
    if _SEVERAL.fullmatch(turn.text or ""):
        return sorted({int(d) for d in re.findall(r"\d", turn.text or "")})
    one = chosen(turn)
    return [one] if one is not None else []


def stored(known: Mapping[str, Any]) -> dict[str, Any]:
    """What a task keeps in its session: its facts, never a photo in transit."""
    return {name: value for name, value in known.items() if name not in MEDIA_KEYS}


def say(
    text: str,
    *,
    question: str | None = None,
    step: FlowStep | None = None,
    voiced: bool = True,
    media: str | None = None,
) -> TurnOutcome:
    """The turn's answer. A voiced text is rewritten in the user's own tone;
    a list or a recap goes out exactly as written. ``media``: a stored image
    sent with it, the text as its caption."""
    from loka.bounded_contexts.conversation.application.use_cases.analyse_conversation_message.turn import (  # noqa: E501
        TurnOutcome,
    )

    return TurnOutcome(
        question=question,
        next_step=step,
        reply_text=text,
        platform_text=text if voiced else None,
        media_object_key=media,
    )


def ask_field(
    turn: PlugTurn,
    spec: DomainSpec,
    field: FormField,
    *,
    prefix: str = "",
    step: FlowStep = FlowStep.COLLECT_FIELD,
    missing: Sequence[FormField] | None = None,
) -> TurnOutcome:
    """Ask for one form field: a goal, not a sentence — or, when others of its
    group are missing too, all of them in one sentence (``FormField.together``).

    The model's reply takes the place of ``field.ask`` when it asks the same
    field (see ``TurnApplier``); the copy is only the fallback. The notice is
    said once: asked again, the field gets the short question alone, never the
    same paragraph twice (journal of 5 Nov 2026, « Je veux une belle »).
    """
    lang, key = turn.language, spec.question_key(field.name)
    # From the turn, not the session: ``desk.settle`` has already recorded the
    # new question there.
    again = not turn.fresh and turn.open_field == field.name
    pending = missing if missing is not None else spec.missing(turn.flow, turn.known)
    group = _together(field, pending)
    if len(group) >= 2:
        notices = [] if again else [n for n in (item.warn(lang) for item in group) if n]
        asked = _TOGETHER.get(lang, _TOGETHER["fr"]).format(
            items=_listed([item.named(lang) for item in group], lang)
        )
        if again and not prefix:
            # Asked again: never the same welcome paragraph twice. « 30 a
            # 33ans » to the name question got « Bienvenue… dis-moi ton
            # prénom… » twice, then a hold (replay of 3 Dec 2026). The model's
            # sentence, which took the ages and asked the name, may answer.
            # Not the first sentence again either, even when the voice cannot
            # restate it: Khalifa got « Dis-moi l'âge… » three times in an AI
            # outage (journal of 29 Dec 2026, 15:13 to 15:18).
            asked = _STILL.get(lang, _STILL["fr"]).format(
                items=_listed([item.named(lang) for item in group], lang)
            )
            outcome = say(asked, question=key, step=step)
            return replace(outcome, asks=field.name)
        lead = (field.lead or {}).get(lang) or (field.lead or {}).get("fr") or ""
        if lead:
            # « Pour créer ton profil, dis-moi … »: the lead opens the sentence.
            asked = asked[:1].lower() + asked[1:]
        text = "\n".join(part for part in (prefix, f"{lead} {asked}".strip(), *notices) if part)
        # Exact: a rewrite asked for one field of the four.
        return replace(say(text, question=key, step=step, voiced=False), asks=None)
    notice = None if again else field.warn(lang)
    text = "\n".join(part for part in (prefix, field.ask(lang), notice) if part)
    # Exact when it carries a prefix or a notice: a rewrite dropped « le plus
    # important » once. Otherwise said in the user's voice.
    outcome = say(text, question=key, step=step, voiced=not (prefix or notice))
    return replace(outcome, asks=None if prefix else field.name, notice=notice)


_TOGETHER = {"fr": "Dis-moi {items} 🙂", "en": "Tell me {items} 🙂"}
_STILL = {
    "fr": "Il me manque encore {items} 🙂",
    "en": "I still need {items} 🙂",
}
_AND = {"fr": "et", "en": "and"}


def _together(field: FormField, missing: Sequence[FormField]) -> list[FormField]:
    """The missing fields asked with ``field``, in form order, ``field`` first."""
    if not field.together:
        return []
    group = [item for item in missing if item.together == field.together]
    return [field, *(item for item in group if item.name != field.name)] if field in group else []


def _listed(items: list[str], language: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {_AND.get(language, _AND['fr'])} {items[-1]}"


def xaf(amount: int) -> str:
    return f"{amount:,}".replace(",", " ") + " FCFA"
