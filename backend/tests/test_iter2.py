"""Iteration 2 automated tests: source inspection, autonomous test planning & provenance,
false-positive API root-404 suppression, canonical suite digest approval binding, and
shared InvestigationContext.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.services.autonomous_test_planner import (
    build_readonly_regression_probes,
    has_substantive_business_expectation,
    plan_autonomous_probes,
)
from app.services.functional_test_generator import generate_functional_tests
from app.services.investigation_context import InvestigationContext
from app.services.probe_engine import AssertionSpec, ProbeSpec
from app.services.rollback_engine import compute_canonical_suite_digest
from app.services.source_code_inspector import extract_existing_test_refs, extract_source_snippets
from resolveq_browser.schemas import ApplicationMap, PageRecord


def test_source_inspector_extracts_exact_lines_and_ranks_relevance(tmp_path: Path):
    (tmp_path / "app.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n\n"
        "@app.get('/ping')\n"
        "def ping():\n"
        "    return {'ok': True}\n\n"
        "@app.post('/orders')\n"
        "def create_order(sku: str, quantity: int):\n"
        "    stock = 50\n"
        "    remaining = stock - (quantity * 2)\n"
        "    return {'sku': sku, 'remaining': remaining}\n",
        encoding="utf-8",
    )
    (tmp_path / "test_app.py").write_text("def test_order(): assert True\n", encoding="utf-8")

    snips = extract_source_snippets(
        tmp_path,
        query_text="Ordering 10 units deducts 20 instead of 10",
        target_paths=["/orders"],
    )
    assert snips
    assert snips[0]["symbol"] == "create_order"
    assert snips[0]["line_start"] == 8
    assert "quantity * 2" in snips[0]["snippet"]

    tests = extract_existing_test_refs(tmp_path)
    assert any(t["file"] == "test_app.py" for t in tests)


def test_missing_business_spec_requests_clarification():
    assert has_substantive_business_expectation("check app", "") is False
    assert has_substantive_business_expectation("Ordering 10 units deducts 20 instead of 10.", "") is True

    res = asyncio.run(
        plan_autonomous_probes(
            None,
            incident_description="broken",
            expected_behavior="",
            routes=[
                {"method": "GET", "path": "/health"},
                {"method": "GET", "path": "/items"},
            ],
            source_snippets=[],
        )
    )
    assert res["needs_clarification"] is True
    assert res["clarification_prompt"]
    assert any(p["spec"].path == "/items" and p["provenance"] == "schema_constraint" for p in res["planned"])


def test_api_only_fastapi_skips_false_positive_root_home_test():
    amap = ApplicationMap(
        run_id="r",
        session_id="s",
        base_url="http://127.0.0.1:8000",
        status="completed",
        pages=[PageRecord(url="http://127.0.0.1:8000/", depth=0, navigation="http_error", status=404)],
    )
    tests = generate_functional_tests(
        amap,
        extra_api_routes=[{"method": "GET", "path": "/items"}],
        has_root_route=False,
    )
    ids = {t["test_id"] for t in tests}
    assert "HOME-001" not in ids
    assert "API-001" in ids


def test_canonical_suite_digest_detects_assertion_or_payload_mutation():
    s1 = ProbeSpec(
        probe_id="repro_1",
        name="Order check",
        role="reproduction",
        method="POST",
        path="/orders",
        payload={"sku": "SKU-A", "quantity": 10},
        expected_status=[200],
        assertions=[AssertionSpec(field="remaining", op="eq", value=40)],
    )
    s2 = s1.model_copy(update={"assertions": [AssertionSpec(field="remaining", op="eq", value=30)]})
    assert compute_canonical_suite_digest([s1]) != compute_canonical_suite_digest([s2])

    s3 = s1.model_copy(update={"payload": {"sku": "SKU-A", "quantity": 5}})
    assert compute_canonical_suite_digest([s1]) != compute_canonical_suite_digest([s3])


def test_investigation_context_compact_dict():
    ctx = InvestigationContext(
        investigation_id="inv-1",
        mode="report_incident",
        repository_identifier="org/repo",
        commit_count=4,
        source_snippets=[{"file": "main.py", "line_start": 10, "line_end": 22}],
    )
    d = ctx.to_compact_dict()
    assert d["repository"]["identifier"] == "org/repo"
    assert d["source_files_cited"] == ["main.py:10-22"]


def test_readonly_regression_skips_health_and_templated_paths():
    regs = build_readonly_regression_probes([
        {"method": "GET", "path": "/health"},
        {"method": "GET", "path": "/items/{item_id}"},
        {"method": "GET", "path": "/catalog"},
        {"method": "POST", "path": "/orders"},
    ])
    assert [r["spec"].path for r in regs] == ["/catalog"]


def test_generic_instead_of_inversion_guard():
    from app.services.autonomous_test_planner import _correct_inverted_instead_of_assertions
    a = [AssertionSpec(field="allocated", op="eq", value=20)]
    fixed, changed = _correct_inverted_instead_of_assertions(a, "Request returns 20 units instead of 10.")
    assert changed is True
    assert fixed[0].value == 10

    b = [AssertionSpec(field="total", op="approx", value=172.80)]
    fixed2, changed2 = _correct_inverted_instead_of_assertions(b, "Total charged $172.80 instead of $194.40.")
    assert changed2 is True
    assert fixed2[0].value == 194.40

    c = [AssertionSpec(field="allocated", op="eq", value=10)]
    fixed3, changed3 = _correct_inverted_instead_of_assertions(c, "Request returns 20 units instead of 10.")
    assert changed3 is False
    assert fixed3[0].value == 10
