"""Whether the AI answers. While it does not, idia keeps every message in the
queue instead of answering it badly (owner, 29 Dec 2026).

On 29 Dec 2026 at 15:09 the ChatGPT subscription hit its limit, Groq its quota
and OpenRouter had no credit left. The agents were refused, a cheaper reading
took over, and Khalifa got the same fixed question three times, then « tu
cherches des hommes » although Rencontres only proposes the other sex.

Every model call reports here (``failed``/``answered``, one process: the
worker). ``OUTAGE_FAILURES`` failures of the provider within ``WINDOW_SECONDS``,
at least as many as the calls answered (it failed only half the time that day),
switch ``DOWN_KEY`` on: the maintenance desk then
keeps the messages without a word to the member (owner: « rien du tout »),
and the owner is told once. Only the dashboard's « IA rétablie » switches it
off, after a test call; the kept messages are then answered by themselves.

A turn whose leading call fails that way is not answered by a poorer reading
either: it is marked lost (``watch_turn``), nothing of it is saved, and the
analysis consumer tries it again a little later (audit of 29 Dec 2026: 11 of
the 13 model calls did not report here, the form agent among them).
"""

from __future__ import annotations

import time
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass

DOWN_KEY = "kora:ai_down"
RESTORED_KEY = "kora:ai_restored"
OUTAGE_FAILURES = 3
WINDOW_SECONDS = 120.0

# What says the provider could not answer, not that our request was wrong for
# it alone: a limit, a quota, an outage. Names, so that the domain errors of
# our own client and the agents' pydantic-ai errors are read alike.
_OUTAGE = frozenset(
    {
        "ModelQuotaExceededError",
        "ModelUnavailableError",
        "ModelOverloadedError",
        "ModelRateLimitedError",
        # 400/413 from a backup that cannot take the request (Groq, 29 Dec 2026).
        "ModelRequestRejectedError",
        "ModelHTTPError",
        "ModelAPIError",
        "RateLimited",
        "ExternalServiceUnavailable",
        "TransportError",
        "HTTPStatusError",
    }
)

# Refusals of the request itself: a poisoned message must not stop idia for all.
_REFUSED = frozenset({400, 404, 413, 422})

# (when, whether it was a refusal of the request itself)
_failures: deque[tuple[float, bool]] = deque(maxlen=50)
_answers: deque[float] = deque(maxlen=200)


@dataclass(slots=True)
class Turn:
    lost: bool = False


_turn: ContextVar[Turn | None] = ContextVar("ai_turn", default=None)


def watch_turn() -> Turn:
    """Follow the leading calls of the turn that starts in this task."""
    turn = Turn()
    _turn.set(turn)
    return turn


def lose_turn() -> None:
    """The call that leads the turn got no answer from the provider."""
    turn = _turn.get()
    if turn is not None:
        turn.lost = True


def _status(exc: BaseException) -> int | None:
    """The HTTP status, on a pydantic-ai error or an httpx one."""
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def is_outage(exc: BaseException) -> bool:
    return any(kind.__name__ in _OUTAGE for kind in type(exc).__mro__)


def failed(exc: BaseException | None = None, *, leads: bool = False) -> None:
    """A model call the provider could not answer (``None``: a retryable status).

    ``leads``: the member's reply depended on it, so the turn is lost."""
    if exc is not None and not is_outage(exc):
        return
    _failures.append((time.time(), exc is not None and _status(exc) in _REFUSED))
    if leads:
        lose_turn()


def answered() -> None:
    _answers.append(time.time())


def tripped(*, restored_at: float = 0.0, now: float | None = None) -> bool:
    """Enough failures lately, as many as answers, none from before a restore,
    and not refusals only."""
    moment = time.time() if now is None else now
    since = max(restored_at, moment - WINDOW_SECONDS)
    recent = [refused for at, refused in _failures if at > since]
    return (
        len(recent) >= OUTAGE_FAILURES
        and not all(recent)
        and len(recent) >= sum(1 for at in _answers if at > since)
    )
