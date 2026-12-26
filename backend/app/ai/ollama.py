"""Local Ollama provider implementation for ResolveQ.

Adapted from TestQ backend/app/ai/ollama.py.
Enhanced with:
- Generic balanced JSON extraction (instead of TestQ-specific ui_tests/api_tests recovery)
- Configurable temperature per agent call
- Exact model matching with qwen2.5-coder:3b default
- Proper Pydantic schema validation and token/latency telemetry
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.ai.base import (
    AIError,
    AIGenerationLimitError,
    AIInvalidOutputError,
    AIProvider,
    AISchemaValidationError,
    AITimeoutError,
    AIUnavailableError,
)
from app.config import settings

logger = logging.getLogger("resolveq.ai.ollama")


class OllamaProvider(AIProvider):
    """Local Ollama client communicating over HTTP loopback."""

    def __init__(
        self,
        host: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        max_output_bytes: int | None = None,
    ):
        self.host = (host or settings.ollama_host).rstrip("/")
        self.model = model or settings.ai_model
        self.timeout = timeout or settings.ai_request_timeout
        self.max_output_bytes = max_output_bytes or settings.ai_max_output_bytes
        self.last_telemetry: dict[str, Any] = {}

    async def is_available(self) -> bool:
        try:
            timeout_sec = getattr(settings, "ai_preflight_timeout", 15.0)
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                res = await client.get(f"{self.host}/api/tags")
                if res.status_code != 200:
                    return False
                models = res.json().get("models", [])
                model_names = [m.get("name", "") for m in models]
                target_base = self.model.split(":")[0]
                installed_bases = [m.split(":")[0] for m in model_names]
                return self.model in model_names or target_base in installed_bases
        except Exception:
            return False

    async def preflight(self, *, warm_up: bool = False) -> dict[str, Any]:
        """Lightweight readiness check via /api/tags & /api/ps.

        Only triggers a generate warm-up ping when `warm_up=True` (never on 10s UI status polls),
        eliminating unnecessary GPU contention during live investigations.
        """
        timeout_sec = getattr(settings, "ai_preflight_timeout", 15.0)
        try:
            async with httpx.AsyncClient(timeout=timeout_sec) as client:
                res = await client.get(f"{self.host}/api/tags")
                if res.status_code != 200:
                    return {
                        "status": "ERROR",
                        "ready": False,
                        "model": self.model,
                        "host": self.host,
                        "installed_models": [],
                        "message": f"Ollama returned HTTP {res.status_code}",
                    }
                models = res.json().get("models", [])
                model_names = [m.get("name", "") for m in models]
                loaded_models: list[str] = []
                try:
                    ps_res = await client.get(f"{self.host}/api/ps")
                    if ps_res.status_code == 200:
                        loaded_models = [m.get("name", "") for m in ps_res.json().get("models", [])]
                except Exception:
                    pass
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            return {
                "status": "UNAVAILABLE",
                "ready": False,
                "model": self.model,
                "host": self.host,
                "installed_models": [],
                "message": f"Ollama daemon unreachable at {self.host}: {exc}",
            }
        except Exception as exc:
            return {
                "status": "ERROR",
                "ready": False,
                "model": self.model,
                "host": self.host,
                "installed_models": [],
                "message": f"Ollama preflight failed: {exc}",
            }

        target_base = self.model.split(":")[0]
        installed_bases = [m.split(":")[0] for m in model_names]
        if self.model not in model_names and target_base not in installed_bases:
            return {
                "status": "UNAVAILABLE",
                "ready": False,
                "model": self.model,
                "host": self.host,
                "installed_models": model_names,
                "message": f"Configured model '{self.model}' not installed. Available: {model_names or ['none']}",
            }

        is_resident = self.model in loaded_models or target_base in [m.split(":")[0] for m in loaded_models]
        if not warm_up:
            return {
                "status": "READY",
                "ready": True,
                "model": self.model,
                "host": self.host,
                "installed_models": model_names,
                "resident": is_resident,
                "message": (
                    f"Model '{self.model}' is resident and ready"
                    if is_resident
                    else f"Model '{self.model}' is installed (will load on first agent call)"
                ),
            }

        try:
            async with httpx.AsyncClient(timeout=min(30.0, timeout_sec + 15)) as client:
                ping_res = await client.post(
                    f"{self.host}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": "ok",
                        "stream": False,
                        "keep_alive": settings.ai_keep_alive,
                        "options": {"num_predict": 1},
                    },
                )
                if ping_res.status_code == 200:
                    return {
                        "status": "READY",
                        "ready": True,
                        "model": self.model,
                        "host": self.host,
                        "installed_models": model_names,
                        "resident": True,
                        "message": f"Model '{self.model}' is warmed and resident",
                    }
                return {
                    "status": "WARMING",
                    "ready": True,
                    "model": self.model,
                    "host": self.host,
                    "installed_models": model_names,
                    "message": f"Model '{self.model}' installed (warm-up HTTP {ping_res.status_code})",
                }
        except (httpx.ReadTimeout, httpx.WriteTimeout, asyncio.TimeoutError):
            return {
                "status": "WARMING",
                "ready": True,
                "model": self.model,
                "host": self.host,
                "installed_models": model_names,
                "message": f"Model '{self.model}' is installed and warming into memory",
            }
        except Exception as exc:
            return {
                "status": "ERROR",
                "ready": False,
                "model": self.model,
                "host": self.host,
                "installed_models": model_names,
                "message": f"Warm-up ping failed: {exc}",
            }

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        response_schema: type[BaseModel] | None = None,
        timeout: float | None = None,
        temperature: float = 0.1,
        json_mode: bool = False,
    ) -> str | dict[str, Any]:
        req_timeout = timeout or self.timeout
        endpoint = f"{self.host}/api/generate"

        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": getattr(settings, "ai_keep_alive", "30m"),
            "options": {
                "temperature": temperature,
                "num_predict": getattr(settings, "ai_num_predict", 900),
                "num_ctx": 4096,
            },
        }
        if system_prompt:
            payload["system"] = system_prompt
        if response_schema is not None or json_mode:
            payload["format"] = "json"

        t0 = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=req_timeout) as client:
                response = await client.post(endpoint, json=payload)
                if response.status_code >= 400:
                    raise AIError(f"Ollama HTTP {response.status_code}: {response.text[:250]}")
                data = response.json()
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise AIUnavailableError(f"Ollama unavailable at {self.host}: {exc}") from exc
        except (httpx.ReadTimeout, httpx.WriteTimeout, asyncio.TimeoutError) as exc:
            raise AITimeoutError(f"Ollama timed out after {req_timeout:.1f}s") from exc
        except AIError:
            raise
        except Exception as exc:
            raise AIError(f"Ollama request failed: {exc}") from exc

        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        raw_text = data.get("response", "")
        self.last_telemetry = {
            "model": self.model,
            "duration_ms": elapsed_ms,
            "prompt_tokens": data.get("prompt_eval_count", 0),
            "output_tokens": data.get("eval_count", 0),
            "done_reason": data.get("done_reason", "unknown"),
            "output_bytes": len(raw_text.encode("utf-8")),
        }

        if not raw_text and not data.get("done", False):
            raise AIInvalidOutputError("Empty or incomplete response from Ollama")
        if len(raw_text.encode("utf-8")) > self.max_output_bytes:
            raise AIGenerationLimitError(
                f"Output size ({len(raw_text)} bytes) exceeded limit ({self.max_output_bytes} bytes)"
            )

        if response_schema is None:
            return raw_text

        cleaned = self._extract_json_text(raw_text)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise AIInvalidOutputError(f"Invalid JSON from Ollama: {exc}; preview={raw_text[:240]}") from exc

        try:
            validated = response_schema.model_validate(parsed)
            return validated.model_dump(mode="json")
        except ValidationError as exc:
            raise AISchemaValidationError(f"Schema validation failed: {exc}") from exc

    @staticmethod
    def _extract_json_text(raw_text: str) -> str:
        text = raw_text.strip()
        fenced = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", text, re.DOTALL)
        if fenced:
            text = fenced.group(1).strip()
        if text.startswith("{") and text.endswith("}"):
            return text
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            return text[start : end + 1]
        return text
