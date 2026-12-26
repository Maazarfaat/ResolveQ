"""Base runner for ResolveQ's five specialized, tool-scoped AI agents."""
from __future__ import annotations

import logging
import time
from typing import Any, Type, TypeVar

from pydantic import BaseModel

from app.ai.base import (
    AIError,
    AIInvalidOutputError,
    AIProvider,
    AISchemaValidationError,
    AITimeoutError,
    AIUnavailableError,
)
from app.config import settings

logger = logging.getLogger("resolveq.agents")
T = TypeVar("T", bound=BaseModel)


class AgentRunEnvelope(BaseModel):
    agent_name: str
    agent_role: str
    status: str  # COMPLETED | DEGRADED | FAILED
    used_real_llm: bool
    model_used: str | None = None
    permitted_tools: list[str]
    output: dict[str, Any]
    decision_summary: str
    duration_ms: float
    prompt_tokens: int = 0
    output_tokens: int = 0
    error_message: str | None = None


async def invoke_structured_agent(
    provider: AIProvider | None,
    *,
    system_prompt: str,
    user_prompt: str,
    schema: Type[T],
    max_retries: int | None = None,
    timeout: float | None = None,
    temperature: float = 0.15,
) -> tuple[T | None, dict[str, Any]]:
    """Call local Ollama with strict Pydantic schema validation and retries.

    Returns (validated_model_or_None, telemetry_dict).
    Never fabricates or claims LLM usage if the call fails.
    """
    telemetry: dict[str, Any] = {
        "used_real_llm": False,
        "model_used": getattr(provider, "model", None) if provider else None,
        "prompt_tokens": 0,
        "output_tokens": 0,
        "error": None,
        "duration_ms": 0.0,
    }
    if not provider or not settings.ai_enabled:
        telemetry["error"] = "AI provider disabled or unavailable"
        return None, telemetry

    retries = settings.ai_max_retries if max_retries is None else max_retries
    req_timeout = timeout or settings.ai_agent_timeout
    t0 = time.monotonic()
    last_err: Exception | None = None

    for attempt in range(retries + 1):
        prompt = user_prompt
        if attempt > 0 and last_err is not None:
            prompt = (
                f"{user_prompt}\n\n"
                f"RETRY NOTICE: Your previous response failed validation ({str(last_err)[:300]}). "
                "Respond ONLY with a single valid JSON object matching every required field and enum value."
            )
        try:
            res = await provider.generate(
                prompt,
                system_prompt=system_prompt,
                response_schema=schema,
                timeout=req_timeout,
                temperature=temperature,
            )
            validated = schema.model_validate(res)
            p_tel = getattr(provider, "last_telemetry", {}) or {}
            telemetry.update({
                "used_real_llm": True,
                "model_used": p_tel.get("model") or getattr(provider, "model", None),
                "prompt_tokens": int(p_tel.get("prompt_tokens", 0)),
                "output_tokens": int(p_tel.get("output_tokens", 0)),
                "duration_ms": round((time.monotonic() - t0) * 1000, 1),
                "error": None,
            })
            return validated, telemetry
        except (AIUnavailableError, AITimeoutError) as exc:
            telemetry["error"] = str(exc)
            telemetry["duration_ms"] = round((time.monotonic() - t0) * 1000, 1)
            logger.warning("Agent LLM unreachable/timed out: %s", exc)
            return None, telemetry
        except (AIInvalidOutputError, AISchemaValidationError, AIError) as exc:
            last_err = exc
            telemetry["error"] = str(exc)
            logger.warning("Agent LLM attempt %d/%d failed: %s", attempt + 1, retries + 1, exc)

    telemetry["duration_ms"] = round((time.monotonic() - t0) * 1000, 1)
    return None, telemetry
