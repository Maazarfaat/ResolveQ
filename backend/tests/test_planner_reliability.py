"""Regression tests for autonomous test planning & incident reproduction reliability."""
from __future__ import annotations

import json
import pytest

from app.ai.base import AIInvalidOutputError, AIProvider, AIUnavailableError
from app.agents.reproduction_agent import run_reproduction_agent
from app.services.autonomous_test_planner import (
    extract_incident_expectations,
    is_relevant_business_probe,
    plan_autonomous_probes,
)
from app.services.probe_engine import AssertionSpec, ProbeOutcome, ProbeSpec
from app.services.report_generator import _sanitize_text
from app.services.rollback_engine import compute_regression_coverage


class _StubProvider(AIProvider):
    def __init__(self, responses: list[object]):
        self.responses = list(responses)
        self.calls = 0

    async def is_available(self) -> bool:
        return True

    async def generate(self, prompt: str, **kwargs):
        idx = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        item = self.responses[idx]
        if isinstance(item, Exception):
            raise item
        return item


_GENERIC_ROUTES = [
    {"method": "GET", "path": "/health", "summary": "Health", "request_properties": {}, "required_fields": [], "parameters": []},
    {"method": "GET", "path": "/items", "summary": "List items", "request_properties": {}, "required_fields": [], "parameters": []},
    {
        "method": "POST",
        "path": "/reserve",
        "summary": "Reserve stock",
        "request_properties": {
            "item_code": {"type": "string", "required": True},
            "quantity": {"type": "integer", "required": True},
        },
        "required_fields": ["item_code", "quantity"],
        "parameters": [],
    },
]

_GENERIC_SNIPPETS = [
    {
        "file": "app.py",
        "line_start": 10,
        "line_end": 28,
        "symbol": "reserve_item",
        "decorators": ['app.post("/reserve")'],
        "snippet": (
            '@app.post("/reserve")\n'
            'def reserve_item(req: ReserveReq):\n'
            '    return {"reserved_quantity": req.quantity * 2, "remaining_balance": 30}\n'
        ),
    }
]


@pytest.mark.asyncio
async def test_operator_alias_ne_and_per_probe_salvage_prevents_d10c8816_failure():
    # Exact failure pattern from d10c8816: auxiliary probe uses "ne" and one invalid path.
    raw = json.dumps({
        "probes": [
            {
                "probe_id": "repro_1",
                "name": "Verify reserve quantity",
                "role": "reproduction",
                "method": "POST",
                "path": "/reserve",
                "payload": {"item_code": "ITEM-X", "quantity": 10},
                "expected_status": 200,
                "assertions": [{"field": "reserved_quantity", "op": "eq", "value": 10}],
                "expected_provenance": "user_provided",
                "rationale": "Matches reported mismatch.",
            },
            {
                "probe_id": "aux_bad_path",
                "name": "Nonexistent route",
                "role": "diagnostic",
                "method": "GET",
                "path": "/does-not-exist",
                "assertions": [{"field": "status", "op": "ne", "value": "error"}],
            },
            {
                "probe_id": "aux_ne_op",
                "name": "Check items non-empty",
                "role": "diagnostic",
                "method": "GET",
                "path": "/items",
                "assertions": [{"field": "items", "op": "ne", "value": None}],
            },
        ],
        "needs_clarification": False,
        "reasoning_summary": "Checks reserve endpoint.",
    })
    stub = _StubProvider([raw])
    res = await plan_autonomous_probes(
        stub,
        incident_description="Reserving 10 units of ITEM-X from a pool of 50 reserves 20 units instead of 10.",
        expected_behavior="",
        routes=_GENERIC_ROUTES,
        source_snippets=_GENERIC_SNIPPETS,
    )
    assert res["used_llm"] is True
    assert res["needs_clarification"] is False
    repro = [p for p in res["planned"] if p["spec"].role == "reproduction"]
    assert len(repro) == 1
    assert repro[0]["spec"].path == "/reserve"
    aux = [p for p in res["planned"] if p["spec"].probe_id == "aux_ne_op"]
    assert aux and aux[0]["spec"].assertions[0].op == "neq"
    assert any("does-not-exist" in r["reason"] for r in res["rejected_probes"])


@pytest.mark.asyncio
async def test_bounded_retry_recovers_from_invalid_json():
    good = json.dumps({
        "probes": [{
            "probe_id": "repro_retry",
            "name": "Retry reserve check",
            "role": "reproduction",
            "method": "POST",
            "path": "/reserve",
            "payload": {"item_code": "ITEM-X", "quantity": 10},
            "expected_status": 200,
            "assertions": [{"field": "reserved_quantity", "op": "eq", "value": 10}],
            "expected_provenance": "user_provided",
        }],
        "needs_clarification": False,
    })
    stub = _StubProvider([AIInvalidOutputError("truncated json"), good])
    res = await plan_autonomous_probes(
        stub,
        incident_description="Reserving 10 units of ITEM-X reserves 20 instead of 10.",
        expected_behavior="",
        routes=_GENERIC_ROUTES,
        source_snippets=_GENERIC_SNIPPETS,
        max_retries=2,
    )
    assert res["llm_attempts"] == 2
    assert res["used_llm"] is True
    assert any(p["spec"].path == "/reserve" for p in res["planned"])


@pytest.mark.asyncio
async def test_unavailable_llm_uses_deterministic_fallback_when_unambiguous():
    stub = _StubProvider([AIUnavailableError("Ollama offline")])
    res = await plan_autonomous_probes(
        stub,
        incident_description="Reserving 10 units of ITEM-X from a pool of 50 deducts 20 units instead of 10.",
        expected_behavior="",
        routes=_GENERIC_ROUTES,
        source_snippets=_GENERIC_SNIPPETS,
    )
    assert res["used_llm"] is False
    assert res["ai_unavailable"] is True
    assert res["planner_source"] == "deterministic_fallback"
    assert res["needs_clarification"] is False
    repro = [p["spec"] for p in res["planned"] if p["spec"].role == "reproduction"]
    assert len(repro) == 1
    assert repro[0].method == "POST" and repro[0].path == "/reserve"
    assert repro[0].payload == {"item_code": "ITEM-X", "quantity": 10}
    assert any(a.field == "reserved_quantity" and a.value == 10 for a in repro[0].assertions)


@pytest.mark.asyncio
async def test_unavailable_llm_ambiguous_incident_requests_clarification():
    stub = _StubProvider([AIUnavailableError("Ollama offline")])
    res = await plan_autonomous_probes(
        stub,
        incident_description="Something seems wrong when using the app.",
        expected_behavior="",
        routes=_GENERIC_ROUTES,
        source_snippets=_GENERIC_SNIPPETS,
    )
    assert res["needs_clarification"] is True
    assert res["ai_unavailable"] is True or not any(p["spec"].role == "reproduction" for p in res["planned"])
    assert not any(p["spec"].path == "/health" and p["spec"].role == "reproduction" for p in res["planned"])


@pytest.mark.asyncio
async def test_health_only_app_never_substitutes_health_for_reproduction():
    health_only = [{"method": "GET", "path": "/health", "summary": "Health", "request_properties": {}, "required_fields": [], "parameters": []}]
    stub = _StubProvider([])
    res = await plan_autonomous_probes(
        stub,
        incident_description="Submitting order 5 deducts 10 instead of 5.",
        expected_behavior="",
        routes=health_only,
        source_snippets=[],
    )
    assert res["needs_clarification"] is True
    assert res["discovered_operations"] == []
    assert not any(p["spec"].role == "reproduction" for p in res["planned"])


@pytest.mark.asyncio
async def test_reproduction_agent_refuses_health_check_fallback():
    probes = {
        "health_check": ProbeSpec(probe_id="health_check", name="Health", role="health", method="GET", path="/health"),
    }
    env = await run_reproduction_agent(
        None,
        incident_description="Calculating fee for 10 returns 20 instead of 10.",
        expected_behavior="",
        available_probes=probes,
    )
    assert env.status == "SKIPPED"
    assert env.output["selected_probe_ids"] == []


def test_extract_expectations_never_invents_mode_a_default():
    info = extract_incident_expectations("Reserving 10 units of ITEM-X deducts 20 instead of 10.", "")
    assert info["expectation_provenance"] == "user_provided"
    assert info["expected_numbers"] == [10.0]
    assert info["observed_numbers"] == [20.0]
    assert "builds, loads cleanly" not in info["extracted_expected_behavior"].lower()

    blank = extract_incident_expectations("Page looks weird sometimes", "")
    assert blank["expectation_provenance"] == "unspecified"
    assert blank["has_explicit_expectation"] is False


def test_compute_regression_coverage_rejects_assertion_free_get_200():
    shallow_get = ProbeSpec(probe_id="get_list", name="List items", role="regression", method="GET", path="/items", expected_status=[200], assertions=[])
    val_guard = ProbeSpec(
        probe_id="neg_qty",
        name="Rejects zero qty",
        role="regression",
        method="POST",
        path="/reserve",
        payload={"item_code": "ITEM-X", "quantity": 0},
        expected_status=[400, 422],
        tags=["validation_regression"],
    )
    # Assertion-free GET 200 MUST NOT satisfy regression coverage!
    cnt, missing = compute_regression_coverage([shallow_get], ["repro_1"], {"get_list": {"outcome": ProbeOutcome.PASS.value}})
    assert cnt == 0
    assert missing and "assertion-free GET 200" in missing[0]

    # Validation guard MUST satisfy regression coverage when it passes!
    cnt2, missing2 = compute_regression_coverage([shallow_get, val_guard], ["repro_1"], {
        "get_list": {"outcome": ProbeOutcome.PASS.value},
        "neg_qty": {"outcome": ProbeOutcome.PASS.value},
    })
    assert cnt2 == 1
    assert missing2 == []


def test_is_relevant_business_probe_rejects_health_and_bare_get():
    h = ProbeSpec(probe_id="h", name="Health", role="health", method="GET", path="/health")
    g = ProbeSpec(probe_id="g", name="Items", role="reproduction", method="GET", path="/items", expected_status=[200], assertions=[])
    b = ProbeSpec(
        probe_id="b",
        name="Reserve",
        role="reproduction",
        method="POST",
        path="/reserve",
        payload={"item_code": "ITEM-X", "quantity": 10},
        assertions=[AssertionSpec(field="reserved_quantity", op="eq", value=10)],
    )
    assert is_relevant_business_probe(h) is False
    assert is_relevant_business_probe(g) is False
    assert is_relevant_business_probe(b) is True


def test_windows_path_redaction_handles_spaces():
    sample = r"Failed reading C:\Users\MOHAMMED MAAZ ARFAAT\OneDrive\Desktop\AICUXORA\ResolveQ\backend\app\main.py in handler"
    sanitized = _sanitize_text(sample)
    assert "MOHAMMED" not in sanitized
    assert "MAAZ" not in sanitized
    assert "ARFAAT" not in sanitized
    assert "OneDrive" not in sanitized
    assert "<local-path-redacted>" in sanitized
    assert "in handler" in sanitized
