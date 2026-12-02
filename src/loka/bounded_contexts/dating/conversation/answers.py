"""Whether a message says yes or no to the person shown, read by rules.

Used when the model cannot be asked (see ``fallback_turn``) and by the rules
that remain for steps the agent does not lead yet.
"""

from __future__ import annotations

import re

from loka.bounded_contexts.conversation.application.plugs.turn import PlugTurn
from loka.bounded_contexts.conversation.application.services.privacy import fold

YES = ("oui", "yes", "ok", "d'accord", "dac", "volontiers", "bien sûr", "carrément")
NO = ("non", "no", "pas intéress", "bof", "suivant")

# « montre un autre », « une autre personne », « suivant »: a pass, not a yes
# (journal of 25 Nov 2026, 07:28: « Montre un autre » then « Ok » became a yes).
# « Propose autre chose » too (10:38 the same day).
NEXT = re.compile(
    r"\b(un|une|d) autres?\b|\bautres? (profils?|personnes?|chose)\b|\bsuivant|\bnext\b"
)

# « Je veux celui-ci », « c'est elle que je veux »: a yes to a profile shown.
# Read on the proposal the message replies to (WhatsApp « reply »), else on
# the last one passed on (decision of 26 Nov 2026; Milly, 25 Nov, 21:15).
WANT = re.compile(
    r"\bcelui\b|\bcelle\b|\bcelle ?(ci|la)\b|\bje (le|la) (veux|prends|choisis)\b|"
    r"\b(il|elle) m.?interesse|\bc.?est (lui|elle)\b"
)
# « Non non je ne veux pas celui ci »: « celui » made it a yes, and Serena's
# profile went to Evrad (journal of 26 Nov 2026, 10:29). A refusal wins.
REFUSE = re.compile(
    r"^\W*non\b|\bne?\b[\w\s'\u2019]{0,20}?(veux|aime|interesse|plait|prends|choisis)\w*.*\bpas\b|"
    r"\b(veux|aime) pas\b|\bpas (de )?(celui|celle|lui|elle)\b"
)


def read_answer(turn: PlugTurn) -> bool | None:
    if NEXT.search(fold(turn.text or "")) or REFUSE.search(fold(turn.text or "")):
        return False
    if WANT.search(fold(turn.text or "")):
        return True
    if turn.intent == "AFFIRMATIVE":
        return True
    if turn.intent == "NEGATIVE":
        return False
    folded = (turn.text or "").strip().casefold()
    if folded.startswith(NO):
        return False
    if folded.startswith(YES):
        return True
    return None
