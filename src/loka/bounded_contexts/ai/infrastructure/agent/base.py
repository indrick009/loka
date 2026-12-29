"""The base every idia agent is built on (architecture v2, 2 Dec 2026).

One model, one cache key per agent, one way to run a turn: tokens logged and
recorded, a failure returned as ``None`` so the caller answers with its
fallback instead of leaving the member without a reply. A domain brings only
its role, its tools and its output type; the voice comes from
``shared/domain/knowledge/voice``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits

from loka.bounded_contexts.ai.infrastructure.agent.models import cached, openrouter_model
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.ai_usage import RecordUsage
from loka.shared.infrastructure.config.settings import AISettings
from loka.shared.infrastructure.logging import get_logger

_logger = get_logger(__name__)

DepsT = TypeVar("DepsT")
OutT = TypeVar("OutT")

# A turn is a few tool calls and the reply; more is a loop.
TURN_LIMITS = UsageLimits(request_limit=6)


@dataclass(frozen=True, slots=True)
class AgentRun(Generic[OutT]):
    output: OutT
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    latency_ms: int


def build_agent(
    settings: AISettings,
    *,
    name: str,
    instructions: str,
    deps_type: type[DepsT],
    output_type: Any,
    retries: int = 1,
) -> Agent[DepsT, Any]:
    """An agent on the configured model, its fixed instructions cached under ``name``."""
    return Agent(
        openrouter_model(settings),
        model_settings=cached(name),
        deps_type=deps_type,
        output_type=output_type,
        instructions=instructions,
        retries=retries,
    )


async def run_agent(
    agent: Agent[DepsT, OutT],
    prompt: str,
    *,
    deps: DepsT,
    name: str,
    model: str,
    record: RecordUsage | None = None,
    limits: UsageLimits = TURN_LIMITS,
) -> AgentRun[OutT] | None:
    """One turn; ``None`` when the model could not be asked or failed."""
    started = time.monotonic()
    try:
        result = await agent.run(prompt, deps=deps, usage_limits=limits)
    except Exception as exc:  # the caller answers with its fallback
        _logger.warning(f"{name}_agent_failed", error=type(exc).__name__, detail=str(exc)[:200])
        ai_health.failed(exc, leads=True)
        return None
    ai_health.answered()
    usage = result.usage() if callable(result.usage) else result.usage
    latency = int((time.monotonic() - started) * 1000)
    run = AgentRun(
        output=result.output,
        input_tokens=usage.input_tokens or 0,
        cached_tokens=usage.cache_read_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        latency_ms=latency,
    )
    _logger.info(
        "agent_usage", agent=name, input_tokens=run.input_tokens,
        cached_tokens=run.cached_tokens, latency_ms=latency,
    )
    if record is not None:
        await record(f"{name}_agent", model, run.input_tokens, run.output_tokens, latency)
    return run
