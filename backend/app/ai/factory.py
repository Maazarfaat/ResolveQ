"""AI provider factory. Reused from TestQ backend/app/ai/factory.py."""
from __future__ import annotations

from app.ai.base import AIProvider
from app.ai.ollama import OllamaProvider
from app.config import settings


def get_ai_provider() -> AIProvider:
    provider_name = (settings.ai_provider or "ollama").lower()
    if provider_name == "ollama":
        return OllamaProvider(
            host=settings.ollama_host,
            model=settings.ai_model,
            timeout=settings.ai_request_timeout,
            max_output_bytes=settings.ai_max_output_bytes,
        )
    raise ValueError(f"Unsupported AI provider: {provider_name}. ResolveQ supports local 'ollama'.")
