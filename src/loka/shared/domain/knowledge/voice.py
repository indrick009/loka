"""How idia speaks, in one place for every agent (architecture v2, 2 Dec 2026).

The register rule was copied into four prompts and drifted: one said « always
tu » while the product owner had asked « s'il est formel on reste formel, s'il
nous tutoie on tutoie » (1 Dec 2026). Every agent now reads it from here; a
domain adds only its own role and tools.
"""

from __future__ import annotations

import re

from loka.shared.domain.knowledge.speech import expressions_guide, stickers

_VOUS = re.compile(r"\b(vous|votre|vos)\b", re.IGNORECASE)
_TU = re.compile(r"\b(tu|toi|ton|ta|tes|t')", re.IGNORECASE)

# Read by agents written in English.
REGISTER = (
    "In French, mirror the user's register: 'vous' when they write formally or "
    "say 'vous', 'tu' when they say 'tu' or write casually, 'tu' when you cannot "
    "tell. A business's automatic greeting is not the person's register."
)
LANGUAGE = (
    "Answer in the language of the user's last message (English if they write "
    "English); a message of fewer than three words keeps the session language."
)
STYLE = (
    "Plain WhatsApp text, short sentences, no markdown, at most one emoji. Never "
    "repeat a sentence idia already sent. Never invent a person, a price, a place "
    "or a fact: what idia knows comes from the tools and the conversation."
)

# The same, for agents written in French.
REGISTRE = (
    "Parle comme il te parle : vouvoie s'il vouvoie ou écrit de façon formelle, "
    "tutoie s'il tutoie ou écrit familièrement, tutoie si tu ne peux pas savoir. "
    "Le message automatique d'une entreprise n'est pas le registre de la personne."
)
LANGUE = (
    "Réponds dans la langue de son DERNIER message (anglais s'il écrit en anglais, "
    "même si la session est en français) ; un message de moins de trois mots garde "
    "la langue de la session."
)
STYLE_FR = (
    "Texte WhatsApp simple, phrases courtes, pas de markdown, un emoji au plus. Ne "
    "répète jamais une phrase qu'idia a déjà envoyée. N'invente jamais une personne, "
    "un prix, un lieu ni un fait : ce qu'idia sait vient des outils et de la "
    "conversation."
)
EXPRESSIONS_FR = (
    "Le parler d'ici seulement s'il l'emploie lui-même, une expression au plus par "
    "message, jamais en caricature. C'est le contexte qui décide du sens (un guide, "
    "pas une liste) :"
)


def voix(*, expressions: bool = True, with_stickers: bool = False) -> str:
    """The voice rules for a French-written agent, with the local guides."""
    parts = [REGISTRE, LANGUE, STYLE_FR]
    guide = expressions_guide() if expressions else ""
    if guide:
        parts.append(f"{EXPRESSIONS_FR}\n{guide}")
    known = stickers() if with_stickers else {}
    if known:
        parts.append(
            "Stickers (id : quand), rarement, seulement s'il écrit sur un ton familier, "
            "jamais avec un paiement ni à la place d'une réponse :\n"
            + "\n".join(f"{k} : {v}" for k, v in known.items())
        )
    return "\n\n".join(parts)


def voice() -> str:
    """The voice rules for an English-written agent."""
    return " ".join((REGISTER, LANGUAGE, STYLE))


def register_of(lines: list[str]) -> str | None:
    """« vous » or « tu » as the member writes, read from their latest line that
    says it; ``None`` when none does. Told to the model as a fact: given the
    rule alone, it answered « tu » to « Bonsoir idia, vous avez quelqu'un pour
    moi ? » (check of 2 Dec 2026)."""
    for line in reversed(lines):
        vous, tu = bool(_VOUS.search(line)), bool(_TU.search(line))
        if vous != tu:
            return "vous" if vous else "tu"
    return None
