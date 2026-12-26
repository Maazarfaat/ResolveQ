"""Runtime observation collector.

Reused from TestQ backend/app/services/runtime_monitor.py with ResolveQ naming.
Captures stdout/stderr and HTTP probe events strictly as observations.
"""
from __future__ import annotations

import time
from typing import Any
from pydantic import BaseModel, Field


class RuntimeObservation(BaseModel):
    id: str
    kind: str
    source: str
    severity: str
    message: str
    timestamp: float = Field(default_factory=time.time)


class RuntimeMonitor:
    def __init__(self, investigation_id: str):
        self.investigation_id = investigation_id
        self.observations: list[RuntimeObservation] = []
        self._counter = 1

    def observe(self, kind: str, message: str, *, source: str = "server", severity: str = "info") -> RuntimeObservation:
        obs = RuntimeObservation(
            id=f"OBS-{self._counter:04d}",
            kind=kind,
            source=source,
            severity=severity,
            message=str(message)[:2000],
        )
        self._counter += 1
        self.observations.append(obs)
        return obs

    def ingest_server_logs(self, log_stream: list[tuple[str, str, str]]) -> None:
        for source, stream, value in log_stream:
            if not value.strip():
                continue
            for line in value.splitlines()[:100]:
                stripped = line.strip()
                if not stripped:
                    continue
                lower = stripped.lower()
                severity = "error" if ("error" in lower or "timeout" in lower or "exception" in lower) else (
                    "warning" if "warn" in lower else "info"
                )
                self.observe(
                    kind=f"server_{stream}",
                    source=source,
                    severity=severity,
                    message=stripped,
                )

    def to_dict_list(self) -> list[dict[str, Any]]:
        return [o.model_dump() for o in self.observations]
