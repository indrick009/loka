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
"""

from __future__ import annotations

import time
from collections import deque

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
        "TimeoutException",
        "ConnectError",
    }
)

_failures: deque[float] = deque(maxlen=50)
_answers: deque[float] = deque(maxlen=200)


def is_outage(exc: BaseException) -> bool:
    return any(kind.__name__ in _OUTAGE for kind in type(exc).__mro__)


def failed(exc: BaseException | None = None) -> None:
    """A model call the provider could not answer (``None``: a retryable status)."""
    if exc is None or is_outage(exc):
        _failures.append(time.time())


def answered() -> None:
    _answers.append(time.time())


def tripped(*, restored_at: float = 0.0, now: float | None = None) -> bool:
    """Enough failures lately, as many as answers, none from before a restore."""
    moment = time.time() if now is None else now
    since = max(restored_at, moment - WINDOW_SECONDS)
    failures = sum(1 for at in _failures if at > since)
    return failures >= OUTAGE_FAILURES and failures >= sum(1 for at in _answers if at > since)
