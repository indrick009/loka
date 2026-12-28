"""Say the platform's sentence in the user's own voice.

The state machine decides *what* idia says — a demand recorded, a lodging being
checked, criteria waiting for a match. Those sentences used to go out as stock
copy, in formal French, whatever the user had just written. Observed live:
"c'est combien d'avance ?", "tu me comprends même ?" and "rappelle-moi mon
budget" all received the identical "Votre demande est enregistrée".

Here the model rewrites that copy: it reacts to what the user said, keeps every
fact, and matches his register. It may add no fact, and a rewrite that loses or
invents a number is thrown away — the stock sentence is always the fallback.
"""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher

from loka.bounded_contexts.ai.domain.ai_provider import Prompt
from loka.bounded_contexts.conversation.application.ports import Exchange
from loka.bounded_contexts.conversation.application.services.prompts import (
    DIGRESSION_RULE,
    PERSONA,
    exchanges_as_json,
)
from loka.shared.domain.knowledge.voice import register_of

# Stands for the user's message when idia writes first (a reminder, a notice):
# the code decided what to say, the model says it in the member's voice.
WRITES_FIRST = "(nothing new from the user: idia writes first)"

VOICE_SYSTEM_PROMPT = (
    f"{PERSONA} You receive the user's last message, the recent messages of the "
    "thread, and 'platform_message': what the platform has decided to tell the user, "
    "written as stock copy. It is idia speaking to the user: its questions are "
    "idia's questions to the user, never questions to you. Rewrite it as idia's "
    "next WhatsApp message, in your own "
    "words and in the user's language and register (French, English or Cameroonian "
    "Pidgin; 'member_says', when given, is how the user addresses idia: answer "
    "with that same 'vous' or 'tu'. Else 'vous' to someone formal, 'tu' when the "
    "user says 'tu' or writes casually) — never copy its "
    "formal sentences. Keep its facts: every number exactly as written, every place "
    "and property type, and its offer or question, last — numbers stay in "
    "digits ('2 photos', never 'deux photos'). Add no number, price, "
    "delay, listing or promise of your own. Start with what the user just said "
    "when platform_message does not answer it: a question gets an honest answer "
    "from the recent messages — entry conditions such as the advance or the "
    "caution are set by each landlord and come with each lodging — and a "
    f"digression gets one warm sentence. Answer only what the user said: a "
    "greeting gets a greeting, never an answer to a question nobody asked "
    "('je vais bien' to a plain 'hello'). The user's language wins over "
    "platform_message's. A photo, a document or a position the user sent is "
    "received: thank them for it, never say you cannot see it. "
    f"{DIGRESSION_RULE} When user_message is {WRITES_FIRST!r}, idia writes "
    "on its own and platform_message is only WHAT to say: write it fresh, in your "
    "own words, in the register and language of the user's own lines in "
    "recent_messages ('vous' to someone formal), react to nothing, never repeat a "
    "line idia already sent. "
    "When 'already_asked_times' is given, idia has asked this same thing that many "
    "times without getting it: do not ask it the same way again. Say in one "
    "sentence why it is needed, then offer a way out (do it later, skip it, or ask "
    "how idia can help) — the question still comes last, once. "
    "Plain text, no markdown, "
    "at most four short sentences."
)

# Room for one sentence of reaction on top of the platform's own.
_MAX_GROWTH_CHARS = 320

# A number as people write it here: "150 000", "150.000", "150000".
_NUMBER = re.compile(r"\d(?:[\d\s\u202f.]*\d)?")


def build_voice_prompt(
    *,
    message: str,
    platform_text: str,
    exchanges: list[Exchange],
    keep_numbers: tuple[str, ...] = (),
    asked_before: int = 0,
) -> Prompt:
    payload: dict[str, object] = {
        "user_message": message,
        "platform_message": platform_text,
        "recent_messages": exchanges_as_json(exchanges),
    }
    # The platform's own sentence counted as well: rewritten each time in other
    # words, « réessayer plus tard ou un plat précis ? » went four times unseen
    # (Touboro, 27 Dec 2026).
    asked = max(times_already_asked(platform_text, exchanges), asked_before)
    # Told as a fact, not left to the rule: « Vous êtes qui ? » was answered
    # « ton assistant » (bench, 17 Dec 2026).
    register = register_of(
        [*(line.text for line in exchanges if line.speaker == "user"), message]
    )
    if register is not None:
        payload["member_says"] = register
    if asked >= REPEAT_LIMIT - 1:
        # The third time the same thing is asked, idia changes its approach:
        # a restaurant was asked for the same photo three times, a member three
        # times to « élargir » (journal of 15 Dec 2026).
        payload["already_asked_times"] = asked
    if keep_numbers:
        # The retry after a rewrite that lost or invented a number.
        payload["numbers_to_keep_in_digits"] = list(keep_numbers)
    return Prompt(
        system=VOICE_SYSTEM_PROMPT,
        user=json.dumps(payload, ensure_ascii=False),
        temperature=0.5,
        max_output_tokens=300,
    )


# How close to one of idia's recent lines a reply may come before it counts as
# the same sentence sent again.
PARROT_RATIO = 0.85
# A question asked this many times changes its approach (see the system prompt).
REPEAT_LIMIT = 3
# Close enough to count as the same request in other words.
_SAME_ASK_RATIO = 0.6


def times_already_asked(platform_text: str, thread: list[Exchange]) -> int:
    """How many of idia's recent lines asked what ``platform_text`` asks."""
    folded = platform_text.casefold().strip()
    return sum(
        1
        for line in thread
        if line.speaker == "idia"
        and SequenceMatcher(None, folded, line.text.casefold().strip()).ratio()
        >= _SAME_ASK_RATIO
    )


def parrots(reply: str, thread: list[Exchange], *, lines: int = 3) -> bool:
    """Whether the reply repeats one of idia's last lines."""
    said = [line.text for line in thread if line.speaker == "idia"][-lines:]
    folded = reply.casefold().strip()
    return any(
        SequenceMatcher(None, folded, line.casefold().strip()).ratio() >= PARROT_RATIO
        for line in said
    )



def keeps_the_facts(
    platform_text: str, rewritten: str, *, already_said: tuple[str, ...] = ()
) -> bool:
    """Whether a rewrite keeps every number and invents none.

    Numbers are what a user acts on — a rent, a line to pick, a count of months
    — so they are the line a rewrite may not cross. A number may be added only
    when it was already said in the thread: "ton budget c'est 150 000 FCFA"
    repeats the user's own "150 mil", it does not invent it. Places and types
    are left to the prompt: checking them would need every domain's vocabulary.
    """
    if not rewritten.strip() or len(rewritten) > len(platform_text) + _MAX_GROWTH_CHARS:
        return False
    # A question asked is a fact too: dropped, the thread stops on a remark
    # (journal of 5 Nov 2026, after a shared position).
    if "?" in platform_text and "?" not in rewritten:
        return False
    required = _numbers(platform_text)
    said = _numbers(rewritten)
    known = required.union(*(_numbers(line) for line in already_said))
    return required <= said <= known


# "150 mil" is 150 000 here (see ``market``): the thread says it both ways.
_THOUSANDS = re.compile(r"(\d+)\s*mil(?:le)?\b", re.IGNORECASE)


def numbers_in(text: str) -> tuple[str, ...]:
    """The numbers a sentence states, as written, in order."""
    return tuple(match.strip() for match in _NUMBER.findall(text))


def _numbers(text: str) -> set[str]:
    found = {re.sub(r"[\s\u202f.]", "", match) for match in _NUMBER.findall(text)}
    return found | {f"{amount}000" for amount in _THOUSANDS.findall(text)}
