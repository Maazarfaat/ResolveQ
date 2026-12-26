"""AI provider abstraction and exception hierarchy for ResolveQ.

Reused from TestQ backend/app/ai/base.py.
AI reasons; deterministic code executes. The AI layer has NO execution privileges.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any
from pydantic import BaseModel


class AIError(Exception):
    """Base exception for all AI errors."""


class AIUnavailableError(AIError):
    """Raised when the local AI service (Ollama) is unreachable."""


class AITimeoutError(AIError):
    """Raised when AI inference times out."""


class AIInvalidOutputError(AIError):
    """Raised when model output is not valid JSON."""


class AISchemaValidationError(AIError):
    """Raised when model output fails Pydantic schema validation."""


class AIGenerationLimitError(AIError):
    """Raised when model output exceeds configured byte limits."""


class AIProvider(ABC):
    """Abstract interface for local/offline AI model providers."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        response_schema: type[BaseModel] | None = None,
        timeout: float | None = None,
        temperature: float = 0.1,
    ) -> str | dict[str, Any]:
        ...

    @abstractmethod
    async def is_available(self) -> bool:
        ...

    async def preflight(self) -> dict[str, Any]:
        available = await self.is_available()
        return {
            "status": "READY" if available else "UNAVAILABLE",
            "ready": available,
            "message": "AI service is available" if available else "AI service is unavailable",
        }
