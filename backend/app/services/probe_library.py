"""Backwards-compatible storefront probe facade over the generic declarative probe_engine.

Existing unit tests import PROBE_REGISTRY, evaluate_probe, ensure_probe_script,
and run_probe_in_sandbox. Core pipeline code now uses probe_engine.py + JSON profiles.
"""
from __future__ import annotations

from typing import Any

from app.services.probe_engine import (
    IN_SANDBOX_PROBE_SCRIPT,
    ProbeOutcome,
    ProbeSpec,
    ensure_probe_script,
    evaluate_probe_spec,
    run_probe_spec_in_sandbox,
    select_profile,
)

_STOREFRONT = select_profile(profile_id="storefront_ecommerce")
PROBE_REGISTRY: dict[str, ProbeSpec] = {p.probe_id: p for p in (_STOREFRONT.probes if _STOREFRONT else [])}

REPRODUCTION_PROBES = [p.probe_id for p in (_STOREFRONT.probes if _STOREFRONT else []) if p.role == "reproduction"]
MANDATORY_REGRESSION_SUITE = [
    p.probe_id for p in (_STOREFRONT.probes if _STOREFRONT else []) if p.role in ("health", "regression", "reproduction")
]


def evaluate_probe(probe_id: str, http_status: int | None, body: Any, error: str | None) -> tuple[bool, str, list[dict[str, Any]]]:
    spec = PROBE_REGISTRY.get(probe_id)
    if not spec:
        return False, f"Unknown probe_id: {probe_id}", []
    outcome, summary, checks = evaluate_probe_spec(spec, http_status, body, error)
    return (outcome == ProbeOutcome.PASS.value), summary, checks


def run_probe_in_sandbox(sandbox, container_id: str, port: int, probe_id: str, timeout: float = 10.0) -> dict[str, Any]:
    spec = PROBE_REGISTRY.get(probe_id)
    if not spec:
        raise ValueError(f"Unregistered probe_id rejected: {probe_id}")
    return run_probe_spec_in_sandbox(sandbox, container_id, port, spec, timeout=timeout)


__all__ = [
    "IN_SANDBOX_PROBE_SCRIPT",
    "MANDATORY_REGRESSION_SUITE",
    "PROBE_REGISTRY",
    "REPRODUCTION_PROBES",
    "ensure_probe_script",
    "evaluate_probe",
    "run_probe_in_sandbox",
]
