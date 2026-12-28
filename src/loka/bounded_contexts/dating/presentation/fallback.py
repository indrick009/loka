"""One short sentence per result, only for when the model cannot be asked.

The research behind architecture v2 asks for a fallback in every state: when
ChatGPT hit its limit on 1 Dec 2026 (17:41), the rules answered with a card,
a « pourquoi », a card, « plus personne » in four minutes. These go out
through the voice (``notify``/``say`` voiced), which rewrites them when it can.
"""

from __future__ import annotations

from loka.bounded_contexts.dating.application.results import (
    AskTrait,
    BothSaidYes,
    NobodyLeft,
    Proposed,
    YesNoted,
    YesStopped,
)

_FR = {
    "proposed": (
        "Une personne pour toi : {name}. Tu aimerais faire sa connaissance ? Réponds OUI ou NON."
    ),
    "nobody": (
        "Pas de nouvelle personne pour l'instant. Je te préviens dès que quelqu'un qui te "
        "correspond s'inscrit."
    ),
    "trait": (
        "Avant de transmettre ton oui, voici ce que {name} préfère : {topic}. "
        "Tu veux toujours continuer ?"
    ),
    "yes": "C'est noté, je présente ton profil à {name}. Je te préviens si c'est réciproque.",
    "stopped": (
        "D'après ce que {name} recherche, ça ne collerait pas. Je te présente quelqu'un "
        "d'autre dès que possible."
    ),
    "both": "{name} et toi vous êtes dit oui : vous pouvez vous écrire à travers moi.",
    "pending": "Tu aimerais faire la connaissance de {name} ? Réponds OUI ou NON.",
    "unclear": "Je n'ai pas bien compris. Écris « rencontre » pour voir une personne.",
}
_EN = {
    "proposed": "Someone for you: {name}. Would you like to meet? Reply YES or NO.",
    "nobody": "Nobody new for now. I will let you know as soon as someone who fits you joins.",
    "trait": (
        "Before I pass on your yes, here is what {name} prefers: {topic}. "
        "Do you still want to go on?"
    ),
    "yes": "Noted, I am showing your profile to {name}. I will tell you if it is mutual.",
    "stopped": (
        "From what {name} is looking for, it would not fit. I will show you someone else soon."
    ),
    "both": "{name} and you both said yes: you can write to each other through me.",
    "pending": "Would you like to meet {name}? Reply YES or NO.",
    "unclear": "I did not quite get that. Write « rencontre » to see someone.",
}


def sentence(result: object, language: str, *, pending: str | None = None) -> str:
    """The fallback for ``result`` (an application result, or ``None`` when no
    tool acted); ``pending`` is the person still awaiting a yes or a no."""
    words = _EN if language.startswith("en") else _FR
    if isinstance(result, Proposed):
        return words["proposed"].format(name=result.person.first_name)
    if isinstance(result, NobodyLeft):
        return words["nobody"]
    if isinstance(result, AskTrait):
        return words["trait"].format(name=result.person.first_name, topic=result.topic)
    if isinstance(result, YesNoted):
        return words["yes"].format(name=result.person.first_name)
    if isinstance(result, YesStopped):
        return words["stopped"].format(name=result.person.first_name)
    if isinstance(result, BothSaidYes):
        return words["both"].format(name=result.person.first_name)
    if pending:
        return words["pending"].format(name=pending)
    return words["unclear"]
