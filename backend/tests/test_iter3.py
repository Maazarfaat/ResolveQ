"""Iteration 3 automated tests: generic AST validation regression generation & strict coverage policy."""
from __future__ import annotations

from pathlib import Path

from app.services.autonomous_test_planner import build_validation_regression_probes
from app.services.probe_engine import ProbeOutcome, ProbeSpec
from app.services.rollback_engine import compute_regression_coverage
from app.services.source_code_inspector import extract_validation_constraints


def test_generic_ast_validation_extractor_and_negative_probe_builder(tmp_path: Path):
    # Completely unrelated domain (coupon / transfer calculator) — zero inventory terms!
    (tmp_path / "service.py").write_text(
        "from fastapi import FastAPI, HTTPException\n"
        "from pydantic import BaseModel\n\n"
        "app = FastAPI()\n"
        "ACCOUNTS = {'ACC-1': 500}\n\n"
        "class TransferReq(BaseModel):\n"
        "    account: str\n"
        "    amount: float\n\n"
        "@app.post('/transfer')\n"
        "def transfer(req: TransferReq):\n"
        "    if req.account not in ACCOUNTS:\n"
        "        raise HTTPException(status_code=404, detail='Account missing')\n"
        "    if req.amount <= 0:\n"
        "        raise HTTPException(status_code=400, detail='Amount must be positive')\n"
        "    return {'remaining': ACCOUNTS[req.account] - req.amount}\n",
        encoding="utf-8",
    )

    constraints = extract_validation_constraints(tmp_path, target_paths=["/transfer"])
    kinds = {c["kind"] for c in constraints}
    assert "numeric_lower_bound" in kinds
    assert "unknown_key" in kinds

    base = ProbeSpec(
        probe_id="repro_1",
        name="Transfer check",
        role="reproduction",
        method="POST",
        path="/transfer",
        payload={"account": "ACC-1", "amount": 50},
        expected_status=[200],
    )
    probes = build_validation_regression_probes(constraints, base_repro_specs=[base])
    assert len(probes) >= 2
    assert any(p["spec"].payload["amount"] == 0 and 400 in p["spec"].expected_status for p in probes)
    assert any(p["spec"].payload["account"] == "__resolveq_nonexistent__" and p["spec"].expected_status == [404] for p in probes)
    assert any(p["provenance"] == "source_validation_constraint" for p in probes)


def test_metadata_endpoints_do_not_satisfy_regression_coverage():
    health = ProbeSpec(probe_id="health_check", name="Health", role="health", method="GET", path="/health")
    ver = ProbeSpec(probe_id="r_ver", name="Version", role="regression", method="GET", path="/version")
    logs = ProbeSpec(probe_id="r_logs", name="Logs", role="regression", method="GET", path="/diagnostics/logs")
    repro = ProbeSpec(probe_id="repro_1", name="Repro", role="reproduction", method="POST", path="/transfer")

    all_pass = {
        pid: {"outcome": ProbeOutcome.PASS.value}
        for pid in ("health_check", "r_ver", "r_logs", "repro_1")
    }
    count, missing = compute_regression_coverage([health, ver, logs, repro], ["repro_1"], all_pass)
    assert count == 0
    assert len(missing) == 1
    assert "non-metadata" in missing[0].lower()

    # Now add a genuine validation regression check -> coverage passes!
    val_reg = ProbeSpec(
        probe_id="auto_val_reg_1",
        name="Zero amount guard",
        role="regression",
        method="POST",
        path="/transfer",
        payload={"amount": 0},
        expected_status=[400, 422],
        tags=["validation_regression"],
    )
    all_pass["auto_val_reg_1"] = {"outcome": ProbeOutcome.PASS.value}
    count2, missing2 = compute_regression_coverage([health, ver, logs, repro, val_reg], ["repro_1"], all_pass)
    assert count2 == 1
    assert missing2 == []
