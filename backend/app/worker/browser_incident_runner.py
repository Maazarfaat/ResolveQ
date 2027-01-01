"""Mode B Frontend Browser Incident Investigation runner (requirement-driven).

Handles natural-language incident reports against static HTML/CSS/JS, Vite/React,
and Next.js repositories WITHOUT requiring OpenAPI business endpoints:
1. Builds structured JS/TS/Python `source_index` (no target code execution!).
2. Extracts discrete testable requirements (R1..Rn).
3. Runs hardened browser discovery (controls, headings, numeric containers, storage, dialogs).
4. Plans requirement-linked, source-aware allowlisted browser tests.
5. Executes tests & captures exact before/after `state_trace`, `captured_values`, and `dialogs`.
6. Evaluates per-requirement coverage & honest verdict (never hides untested requirements!).
7. Populates genuine `Hypothesis.evidence_matrix_row` cells with real evidence references.
8. Evaluates multi-commit recovery candidates only when a relevant defect is genuinely reproduced.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import (
    AgentRunEnvelope,
    run_hypothesis_agent,
    run_recovery_agent,
    run_verification_agent,
)
from app.config import APP_ROOT, settings
from app.models.investigation import (
    Finding,
    Hypothesis,
    Investigation,
    InvestigationStatus,
    RecoveryStatus,
    TestResult,
)
from app.schemas.common import ProjectConfig, SandboxConfig
from app.services.browser_incident_planner import plan_browser_incident_tests
from app.services.browser_recovery import evaluate_browser_recovery_candidates
from app.services.browser_service import run_sandbox_discovery, run_sandbox_functional_tests
from app.services.build_manager import BuildManager
from app.services.failure_taxonomy import classify_browser_failure
from app.services.health_checker import HealthChecker
from app.services.requirement_engine import (
    compute_requirement_coverage,
    evaluate_requirements_from_tests,
    extract_requirements,
)
from app.services.sandbox_manager import SandboxError, SandboxManager
from app.services.source_code_inspector import build_source_index

logger = logging.getLogger("resolveq.browser_incident")

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{3,}")
_HYP_STOP = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "issue", "error", "bug",
    "logic", "handling", "incorrect", "wrong", "invalid", "state", "page", "app",
    "may", "not", "could", "should", "update", "updated", "after", "before",
})


def _toks(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "") if t.lower() not in _HYP_STOP}


def _select_browser_image(framework: str) -> str:
    if framework in ("nextjs", "vite-react", "express", "nodejs"):
        return settings.sandbox_node_image
    return settings.sandbox_python_browser_image


def _is_automation_error(res: dict[str, Any]) -> bool:
    """Return True for selector ambiguity, element-not-found, timeouts, or safe-key errors.

    Automation/selector errors MUST NEVER establish a reproduced application defect
    or initiate recovery candidate evaluation!
    """
    st = str(res.get("status") or "").upper()
    err = str(res.get("error") or "").lower()
    if st in ("ERROR", "TIMEOUT", "CANCELLED"):
        return True
    return any(
        tok in err
        for tok in (
            "element not found",
            "ambiguous selector",
            "no selector candidates",
            "not in the safe",
            "step timed out",
            "navigation timeout",
            "browser disconnected",
            "target closed",
        )
    )


def _populate_hypothesis_matrix(
    hyp_rows: list[Hypothesis],
    exec_results: list[dict[str, Any]],
    reproduced: bool,
    requirements: list[dict[str, Any]] | None = None,
) -> None:
    """Populate genuine Hypothesis-vs-Experiment matrix cells strictly from executed results.

    Evidence relevance safeguards:
    - Any test linked to a PARTIALLY_VERIFIED, NOT_EXECUTED, UNSUPPORTED, or INCONCLUSIVE
      requirement MUST remain INCONCLUSIVE (never CONTRADICTING a broad hypothesis).
    - Passing persistence/reload/layout tests MUST NOT contradict unrelated calculation,
      tile-merging, scoring, initialization, or directional-movement hypotheses.
    """
    test_req_statuses: dict[str, set[str]] = {}
    for req in (requirements or []):
        r_st = str(req.get("status") or "").upper()
        for tid in (req.get("linked_test_ids") or []):
            test_req_statuses.setdefault(str(tid), set()).add(r_st)

    _PERSIST_TOKS = {"persist", "persistence", "reload", "refresh", "storage", "localstorage", "saved"}
    _LOGIC_HYP_TOKS = {"merge", "merging", "score", "scoring", "tile", "tiles", "calculation", "calculate", "math", "direction", "directional", "move", "movement", "spawn", "init", "initialize", "initialization", "arrow"}
    _INCOMPLETE_REQ_STATES = {"PARTIALLY_VERIFIED", "NOT_EXECUTED", "UNSUPPORTED", "INCONCLUSIVE"}

    for h in hyp_rows:
        h_text = f"{h.title or ''} {h.causal_claim or ''} {h.explanation or ''} {h.category or ''}"
        h_toks = _toks(h_text)
        h_is_logic_or_move = bool(h_toks & _LOGIC_HYP_TOKS)
        h_mentions_persist = bool(h_toks & _PERSIST_TOKS)
        row: dict[str, dict[str, Any]] = {}
        sup: list[dict[str, Any]] = []
        con: list[dict[str, Any]] = []
        inc_cnt = 0

        for tr in exec_results:
            pid = str(tr["test_id"])
            res = tr.get("result") or {}
            status_raw = str(res.get("status") or "").upper()
            is_auto_err = _is_automation_error(res)
            is_generic = bool(tr.get("is_generic"))
            is_partial = bool(tr.get("partial_coverage"))
            linked_req_sts = test_req_statuses.get(pid, set())
            has_incomplete_req = bool(linked_req_sts & _INCOMPLETE_REQ_STATES)
            t_mechs = {m.lower() for m in (tr.get("target_mechanisms") or [])}
            t_label_text = f"{pid} {tr.get('title', '')} {' '.join(t_mechs)}"
            t_toks = _toks(t_label_text)
            t_is_persist = bool(t_toks & _PERSIST_TOKS)
            overlap = sorted(h_toks & t_toks)
            relevant = bool(overlap) or any(m in (h.title or "").lower() or m in (h.causal_claim or "").lower() for m in t_mechs if len(m) >= 4)

            # A persistence/reload check cannot confirm or refute an unrelated calculation/merge/movement hypothesis!
            if t_is_persist and h_is_logic_or_move and not h_mentions_persist:
                relevant = False

            endpoint = next((s.get("target") for s in (tr.get("definition") or {}).get("steps", []) if s.get("action") == "goto"), "/")
            asts = res.get("assertions") or []
            actual_txt = res.get("error") or "; ".join(f"{a.get('assertion')}={a.get('actual')}" for a in asts[:3] if isinstance(a, dict)) or status_raw
            expected_txt = "; ".join(f"{a.get('assertion')}={a.get('expected')}" for a in asts[:3] if isinstance(a, dict)) or tr.get("title", "")

            if is_generic and not relevant:
                cell_status = "NEUTRAL"
                rationale = f"Generic baseline check '{pid}' executed ({status_raw}) but does not test hypothesis mechanism {h.code}."
            elif not relevant:
                cell_status = "NEUTRAL"
                rationale = f"Executed experiment '{pid}' ({status_raw}) targets a different component/mechanism than {h.code}."
            elif is_auto_err:
                cell_status = "INCONCLUSIVE"
                inc_cnt += 1
                rationale = f"Automation/selector error in '{pid}' ({status_raw}): NOT evidence of an application defect."
            elif status_raw == "FAIL":
                cell_status = "SUPPORTING"
                rationale = f"Targeted experiment '{pid}' FAILED matching {h.code} ({', '.join(overlap[:4]) or 'mechanism match'})."
                sup.append({"ref": f"test:{pid}", "summary": actual_txt[:180]})
            elif is_partial or has_incomplete_req:
                cell_status = "INCONCLUSIVE"
                inc_cnt += 1
                rationale = (
                    f"Experiment '{pid}' ran ({status_raw}) with partial requirement coverage "
                    f"(linked requirement not fully verified); cannot conclusively refute {h.code}."
                )
            elif status_raw == "PASS":
                cell_status = "CONTRADICTING"
                rationale = f"Targeted experiment '{pid}' PASSED against {h.code} ({', '.join(overlap[:4]) or 'mechanism match'})."
                con.append({"ref": f"test:{pid}", "summary": actual_txt[:180]})
            else:
                cell_status = "NOT_EXECUTED"
                rationale = f"Experiment '{pid}' did not produce executable evidence."

            row[pid] = {
                "status": cell_status,
                "rationale": rationale,
                "probe_id": pid,
                "probe_name": tr.get("title") or pid,
                "endpoint": endpoint,
                "http_method": "UI",
                "http_status": res.get("http_status"),
                "outcome": "AUTOMATION_ERROR" if is_auto_err else (status_raw or "NOT_EXECUTED"),
                "expected": expected_txt[:220],
                "actual": actual_txt[:220],
                "evidence_refs": list(tr.get("evidence_ids") or [])[:3],
            }

        h.evidence_matrix_row = row
        h.supporting_evidence = sup
        h.contradicting_evidence = con
        if sup and not con:
            h.status = "SUPPORTED" if reproduced else "INCONCLUSIVE"
            h.decision_rationale = f"Supported by {len(sup)} failing targeted browser assertion(s)."
        elif con and not sup and inc_cnt == 0:
            h.status = "REJECTED"
            h.decision_rationale = f"Contradicted by {len(con)} passing targeted browser experiment(s) with no unresolved inconclusive checks."
        elif con and not sup and inc_cnt > 0:
            h.status = "INCONCLUSIVE"
            h.decision_rationale = (
                f"Remains INCONCLUSIVE: {len(con)} related check(s) passed, "
                f"but {inc_cnt} targeted check(s) were partial or hit automation errors."
            )
        else:
            h.status = "INCONCLUSIVE"
            h.decision_rationale = "Insufficient discriminating browser evidence to confirm or eliminate this hypothesis."


async def run_browser_incident_investigation(
    pipeline,
    db: AsyncSession,
    inv: Investigation,
    workspace_path: Path,
    config: ProjectConfig,
    commits: list[dict[str, Any]],
    source_snippets: list[dict[str, Any]],
    active_t0: datetime,
) -> None:
    """Execute full Mode B requirement-driven browser investigation inside hardened Docker sandbox."""
    container_id: str | None = None
    image = _select_browser_image(config.framework)
    pipeline.sandbox = await pipeline._blocking(SandboxManager, pipeline.control, inv.id)
    if not await pipeline._blocking(pipeline.sandbox.image_exists, image):
        raise SandboxError(f"Hardened browser image '{image}' is not available locally.")

    seccomp_path = None
    sp = (APP_ROOT / "backend" / settings.seccomp_browser_path).resolve()
    if sp.is_file():
        seccomp_path = str(sp)

    # 1. Build structured JS/TS/Python source index (never executes target code!)
    source_index = await pipeline._blocking(
        build_source_index,
        workspace_path,
        query_text=f"{inv.incident_description} {inv.expected_behavior}",
        max_entries=24,
    )
    await pipeline.evidence_mgr.store_json(
        inv.id, "context", "source_index",
        "Structured Source Code Index", "source_code_inspector",
        "source_index.json", {"entries": source_index},
    )

    try:
        info = await pipeline._blocking(
            pipeline.sandbox.create,
            SandboxConfig(
                image=image,
                cpu_limit=settings.docker_cpu_limit,
                memory_limit="1536m",
                pids_limit=512,
                timeout=min(300.0, pipeline.control.remaining),
                browser_enabled=True,
                seccomp_profile=seccomp_path,
            ),
            workspace_path,
            role="primary-browser",
        )
        container_id = info["container_id"]
        inv.sandbox_container_id = info["short_id"]
        inv.sandbox_image = image
        inv.sandbox_status = "RUNNING"
        await pipeline._audit(inv, "sandbox", f"Started hardened browser sandbox {info['short_id']} ({image})")

        builder = BuildManager(pipeline.sandbox)
        await pipeline._blocking(builder.install_dependencies, container_id, config)
        if config.build_command:
            await pipeline._blocking(builder.build_project, container_id, config)
        await pipeline._blocking(pipeline.sandbox.restrict_network, container_id)
        exec_id = await pipeline._blocking(builder.start_application, container_id, config)

        health = await HealthChecker(max_retries=25, retry_interval=0.5).check_sandbox(
            pipeline.sandbox,
            container_id,
            config.expected_port,
            pipeline.control,
            pipeline._blocking,
            exec_id=exec_id,
            fallback_paths=("/",),
        )
        if not health.is_healthy:
            raise SandboxError(f"Frontend application failed startup check: {health.error}")

        base_url = f"http://127.0.0.1:{config.expected_port}"
        await pipeline._set_stage(
            inv, InvestigationStatus.REPRODUCING, "reproduction_agent",
            "Extracting requirements, discovering DOM/state, and planning targeted browser tests",
            {"sandbox": "done", "reproduction": "in_progress"},
        )
        app_map, browser_ev_ids = await run_sandbox_discovery(
            sandbox=pipeline.sandbox,
            container_id=container_id,
            base_url=base_url,
            investigation_id=inv.id,
            evidence_mgr=pipeline.evidence_mgr,
            blocking=pipeline._blocking,
            commit_sha=inv.current_commit_sha,
            execution_phase="browser_discovery",
        )

        # 2. Extract discrete testable requirements (R1..Rn)
        requirements = extract_requirements(
            inv.incident_description,
            inv.expected_behavior,
            source_index=source_index,
            app_map=app_map,
        )

        await pipeline._audit(
            inv, "browser_discovery",
            f"Discovered {len(app_map.pages)} page(s), {len(getattr(app_map, 'dialogs', []) or [])} initial dialog(s), "
            f"{len(requirements)} testable requirement(s), {len(source_index)} indexed source symbol(s)",
        )

        # Record sandbox-blocked external resources accurately (NOT app defects!)
        for obs in app_map.observations:
            if obs.kind == "external_blocked" or (
                obs.kind in ("request_failed", "console_error")
                and ("err_blocked_by_client" in obs.message.lower() or "blockedbyclient" in obs.message.lower())
            ):
                db.add(Finding(
                    investigation_id=inv.id,
                    title=f"External resource blocked by sandbox isolation ({obs.kind})",
                    source="browser_discovery",
                    severity="low",
                    category="SANDBOX_RESTRICTION",
                    affected_target=obs.page_url,
                    observed_behavior=obs.message[:400],
                    expected_behavior="External network requests are blocked inside the loopback-only sandbox.",
                    expected_provenance="runtime_observation",
                    functional_impact="Sandbox isolation restriction — NOT an application defect.",
                    reproduction_status="not_applicable",
                    evidence_refs=browser_ev_ids[:2],
                    verification_status="SANDBOX_RESTRICTION",
                    root_cause_status="SANDBOX_RESTRICTION",
                ))

        # 3. Requirement-driven, source-aware allowlisted test planning
        plan = await plan_browser_incident_tests(
            pipeline.provider,
            app_map=app_map,
            incident_description=inv.incident_description,
            expected_behavior=inv.expected_behavior,
            source_snippets=source_snippets,
            requirements=requirements,
            source_index=source_index,
        )
        planned_tests = plan["planned"]
        await pipeline.evidence_mgr.store_json(
            inv.id, "context", "browser_incident_plan",
            "Mode B Requirement-Driven Browser Test Plan", "browser_incident_planner",
            "browser_incident_plan.json",
            {
                "planner_source": plan["planner_source"],
                "used_llm": plan["used_llm"],
                "model_used": plan["model_used"],
                "rejected": plan["rejected"],
                "requirements_count": len(requirements),
                "tests": [
                    {
                        "test_id": t["test_id"],
                        "title": t["title"],
                        "role": t["role"],
                        "is_generic": t.get("is_generic", False),
                        "partial_coverage": t.get("partial_coverage", False),
                        "requirement_ids": t.get("requirement_ids", []),
                        "expected_provenance": t["expected_provenance"],
                        "rationale": t["rationale"],
                    }
                    for t in planned_tests
                ],
            },
        )
        await pipeline._audit(
            inv, "browser_planner",
            f"Planned {len(planned_tests)} allowlisted browser test(s) covering {len(requirements)} requirement(s) "
            f"(source={plan['planner_source']}, repro={plan['repro_count']})",
        )

        # 4. Execute tests & capture exact state_trace + dialogs + captured_values
        session_id = uuid.uuid4().hex[:16]
        t_exec = time.monotonic()
        exec_results = await run_sandbox_functional_tests(
            sandbox=pipeline.sandbox,
            container_id=container_id,
            base_url=base_url,
            investigation_id=inv.id,
            session_id=session_id,
            test_items=planned_tests,
            evidence_mgr=pipeline.evidence_mgr,
            blocking=pipeline._blocking,
            phase="functional_tests",
            commit_sha=inv.current_commit_sha,
        )

        # Collect ALL dialogs (initial page-load + user-triggered inside test runs) & state traces!
        all_dialogs: list[dict[str, Any]] = [
            {**d, "source_phase": "discovery"}
            for d in (getattr(app_map, "dialogs", None) or [])
        ]
        state_evidence: list[dict[str, Any]] = []
        for tr in exec_results:
            res = tr.get("result") or {}
            for d in (res.get("dialogs") or []):
                all_dialogs.append({**d, "source_phase": tr["test_id"]})
            if res.get("state_trace") or res.get("captured_values"):
                state_evidence.append({
                    "test_id": tr["test_id"],
                    "title": tr.get("title"),
                    "status": res.get("status"),
                    "captured_values": res.get("captured_values") or {},
                    "state_trace": res.get("state_trace") or [],
                    "dialogs": res.get("dialogs") or [],
                })

        bmap_dict = app_map.model_dump(mode="json")
        bmap_dict["dialogs"] = all_dialogs[:60]
        inv.browser_map = bmap_dict

        await pipeline.evidence_mgr.store_json(
            inv.id, "browser_state", "browser_state_evidence",
            "Before/After Browser State, Values & Dialog Trace", "resolveq_browser",
            "browser_state_evidence.json",
            {"state_evidence": state_evidence, "dialogs": all_dialogs[:60]},
        )

        # Evaluate per-requirement status & coverage honestly
        requirements = evaluate_requirements_from_tests(requirements, exec_results)
        coverage = compute_requirement_coverage(requirements, exec_results)

        # STRICT AUTOMATION-ERROR GATE:
        # Only genuine assertion failures (status == "FAIL", NOT selector/automation ERROR or TIMEOUT)
        # may establish a reproduced application defect or trigger recovery candidate evaluation!
        repro_items = [r for r in exec_results if r.get("role") == "reproduction"]
        genuine_failed_repro = [
            r for r in repro_items
            if str((r.get("result") or {}).get("status") or "").upper() == "FAIL"
            and not _is_automation_error(r.get("result") or {})
        ]
        automation_error_items = [
            r for r in exec_results
            if _is_automation_error(r.get("result") or {})
        ]
        repro_attempts = len(repro_items)
        repro_failures = len(genuine_failed_repro)
        repro_test_ids: list[str] = []

        if genuine_failed_repro:
            replay_out = await run_sandbox_functional_tests(
                sandbox=pipeline.sandbox,
                container_id=container_id,
                base_url=base_url,
                investigation_id=inv.id,
                session_id=f"{session_id}-repro",
                test_items=[
                    {k: v for k, v in it.items() if k not in ("result", "evidence_ids", "screenshot_evidence_id")}
                    for it in genuine_failed_repro[:3]
                ],
                evidence_mgr=pipeline.evidence_mgr,
                blocking=pipeline._blocking,
                phase="reproduction",
                commit_sha=inv.current_commit_sha,
                screenshot_type="reproduction_capture",
            )
            repro_test_ids = [
                str(rp["test_id"]) for rp in replay_out
                if str((rp.get("result") or {}).get("status") or "").upper() == "FAIL"
                and not _is_automation_error(rp.get("result") or {})
            ]
            repro_failures = len(repro_test_ids)

        inv.reproduction_attempts = repro_attempts
        inv.reproduction_failures = repro_failures
        inv.reproduced = len(repro_test_ids) > 0

        for tr in exec_results:
            res = tr["result"]
            st_up = str(res["status"]).upper()
            passed = st_up == "PASS"
            is_auto = _is_automation_error(res)
            err_txt = res.get("error") or ""
            fcat = None if passed else ("BROWSER_AUTOMATION_ERROR" if is_auto else classify_browser_failure(err_txt))
            db.add(TestResult(
                investigation_id=inv.id,
                phase="reproduction" if tr.get("role") == "reproduction" else "experiment",
                probe_id=tr["test_id"],
                name=tr["title"],
                status="PASS" if passed else ("ERROR" if is_auto else "FAIL"),
                outcome="PASS" if passed else ("AUTOMATION_ERROR" if is_auto else ("TIMEOUT" if fcat == "NAVIGATION_TIMEOUT" else "ASSERTION_FAILED")),
                commit_sha=inv.current_commit_sha,
                http_method="UI",
                endpoint=next((s.get("target") for s in tr["definition"].get("steps", []) if s.get("action") == "goto"), "/"),
                expected_summary=f"provenance={tr['expected_provenance']} role={tr.get('role')} reqs={','.join(tr.get('requirement_ids') or []) or 'generic'}",
                actual_summary=err_txt or f"status={res['status']}",
                assertion_details=res.get("assertions", []),
                duration_ms=float(res.get("duration_ms") or 0.0),
                evidence_id=tr.get("screenshot_evidence_id"),
            ))
        await db.flush()

        passed_total = sum(1 for r in exec_results if str(r["result"]["status"]).upper() == "PASS")
        await pipeline._persist_agent(
            inv,
            AgentRunEnvelope(
                agent_name="reproduction_agent",
                agent_role="Requirement-Driven Browser Reproduction Specialist",
                status="COMPLETED",
                used_real_llm=bool(plan["used_llm"]),
                model_used=plan["model_used"],
                permitted_tools=["resolveq_browser.runner", "resolveq_browser.test_runner", "source_code_inspector"],
                output={
                    "verdict": coverage["verdict"],
                    "reproduced": inv.reproduced,
                    "reproduction_attempts": repro_attempts,
                    "reproduction_failures": repro_failures,
                    "tests_passed": passed_total,
                    "tests_total": len(exec_results),
                    "requirement_coverage_pct": coverage["coverage_pct"],
                    "dialogs_handled": len(all_dialogs),
                },
                decision_summary=(
                    f"Reproduced {repro_failures}/{repro_attempts} browser reproduction test(s); "
                    f"requirement coverage {coverage['verified_requirements']}/{coverage['total_requirements']} ({coverage['coverage_pct']}%)."
                ),
                duration_ms=round((time.monotonic() - t_exec) * 1000.0, 1),
            ),
            ["browser_incident_plan.json", "browser_state_evidence.json"],
        )

        # Agent 2 — Hypothesis Agent citing actual source_index snippets & browser evidence
        await pipeline._set_stage(
            inv, InvestigationStatus.HYPOTHESIZING, "hypothesis_agent",
            "Hypothesis Agent analyzing source index and requirement-driven evidence",
            {"reproduction": "done", "hypotheses": "in_progress"},
        )
        merged_snippets = list(source_snippets or [])
        if not merged_snippets and source_index:
            merged_snippets = [
                {"file": s["file"], "line_start": s["line_start"], "line_end": s["line_end"], "symbol": s["symbol"], "snippet": s["snippet"]}
                for s in source_index[:6]
            ]
        h_env = await run_hypothesis_agent(
            pipeline.provider,
            incident_description=inv.incident_description,
            expected_behavior=inv.expected_behavior or "(extract from incident)",
            available_probes={},
            discovered_routes=[],
            repro_results=[
                {
                    "probe_id": r["test_id"],
                    "outcome": "PASS" if str(r["result"]["status"]).upper() == "PASS" else "ASSERTION_FAILED",
                    "http_status": r["result"].get("http_status"),
                    "endpoint": "/",
                    "actual_summary": r["result"].get("error") or r["result"]["status"],
                }
                for r in exec_results
            ],
            diff_summary=inv.diff_summary or "",
            runtime_logs=[
                {"severity": o.kind, "source": "browser_discovery", "message": o.message[:220]}
                for o in app_map.observations[:8]
            ],
            source_snippets=merged_snippets,
            browser_observations=[{"title": d.get("type"), "detail": f"{d.get('trigger')}: {d.get('message')}"} for d in all_dialogs[:6]],
        )
        await pipeline._persist_agent(inv, h_env, browser_ev_ids[:3] + ["source_index.json"])
        hyp_rows: list[Hypothesis] = []
        for i, h_item in enumerate(h_env.output.get("hypotheses", [])[:4], start=1):
            hr = Hypothesis(
                investigation_id=inv.id,
                code=f"H{i}",
                title=h_item["title"],
                causal_claim=h_item.get("causal_claim") or h_item["title"],
                predicted_behavior=h_item.get("predicted_behavior") or h_item["explanation"],
                explanation=h_item["explanation"],
                category=h_item.get("category", "frontend"),
                status="PROPOSED",
                decision_rationale="Evaluating against executed browser experiments.",
                supporting_evidence=[],
                contradicting_evidence=[],
                required_experiments=[],
                status_history=[],
            )
            db.add(hr)
            hyp_rows.append(hr)
        await db.flush()

        # Populate GENUINE Hypothesis-vs-Evidence Matrix rows from real test results!
        t_matrix = time.monotonic()
        _populate_hypothesis_matrix(hyp_rows, exec_results, inv.reproduced, requirements=requirements)
        await db.flush()
        # Measure matrix aggregation time only (browser execution time is recorded on reproduction_agent)
        exp_dur_ms = round(max(0.1, (time.monotonic() - t_matrix) * 1000.0), 1)

        # Agent 3 — Experiment Agent summary
        await pipeline._set_stage(
            inv, InvestigationStatus.EXPERIMENTING, "experiment_agent",
            "Recording requirement-linked browser experiment evidence & matrix",
            {"hypotheses": "done", "experiments": "done"},
        )
        await pipeline._persist_agent(
            inv,
            AgentRunEnvelope(
                agent_name="experiment_agent",
                agent_role="Diagnostic Browser Experiment Executor",
                status="COMPLETED",
                used_real_llm=False,
                model_used="deterministic-browser-runner",
                permitted_tools=["resolveq_browser.test_runner"],
                output={
                    "tests_executed": len(exec_results),
                    "tests_passed": passed_total,
                    "tests_failed": len(exec_results) - passed_total,
                    "matrix_hypotheses_populated": len(hyp_rows),
                },
                decision_summary=f"Executed {len(exec_results)} browser check(s) ({passed_total} passed, {len(exec_results) - passed_total} failed) and mapped evidence to {len(hyp_rows)} hypothesis rows.",
                duration_ms=exp_dur_ms,
            ),
            ["browser_state_evidence.json"],
        )

        # Agent 4 — Verification Agent
        await pipeline._set_stage(
            inv, InvestigationStatus.VERIFYING, "verification_agent",
            "Verification Agent auditing requirement coverage & evidence matrix",
            {"verification": "in_progress"},
        )
        v_env = await run_verification_agent(
            pipeline.provider,
            hypotheses=[
                {
                    "code": h.code,
                    "title": h.title,
                    "status": h.status,
                    "supporting_count": len(h.supporting_evidence or []),
                    "contradicting_count": len(h.contradicting_evidence or []),
                    "rationale": (h.decision_rationale or "")[:200],
                }
                for h in hyp_rows
            ],
            probe_results=[
                {"probe_id": r["test_id"], "outcome": "PASS" if str(r["result"]["status"]).upper() == "PASS" else "ASSERTION_FAILED", "actual_summary": r["result"].get("error") or r["result"]["status"]}
                for r in exec_results
            ],
            conflicts=[],
            reproduction_summary=(
                f"Verdict={coverage['verdict']}. Requirements verified: "
                f"{coverage['verified_requirements']}/{coverage['total_requirements']} ({coverage['coverage_pct']}%). "
                f"Generic checks: {coverage['generic_checks_passed']}/{coverage['generic_checks_total']}."
            ),
        )
        await pipeline._persist_agent(inv, v_env, browser_ev_ids[:3])

        # Persist complete requirement coverage & state audit on Investigation.verification_audit
        inv.verification_audit = {
            "verdict": coverage["verdict"],
            "requirement_coverage": coverage,
            "requirements": requirements,
            "state_evidence": state_evidence,
            "dialogs_audit": all_dialogs[:60],
            "source_index_count": len(source_index),
            "automation_error_count": len(automation_error_items),
            "automation_error_ids": [str(it["test_id"]) for it in automation_error_items],
            "duplicate_observations_filtered": 0,
            "unresolved_conflict_count": 0,
        }
        await pipeline.evidence_mgr.store_json(
            inv.id, "verification", "requirement_coverage",
            "Requirement Coverage & Honest Verdict", "requirement_engine",
            "requirement_coverage.json",
            inv.verification_audit,
        )

        # Clean primary sandbox before recovery candidate evaluation
        if pipeline.sandbox and container_id:
            await pipeline._blocking(pipeline.sandbox.destroy, container_id)
            container_id = None
            inv.sandbox_status = "CLEANED"

        # Agent 5 — Recovery Agent (ONLY when a relevant defect is genuinely reproduced!)
        verdict = coverage["verdict"]
        if not inv.reproduced:
            inv.recovery_status = (
                RecoveryStatus.INSUFFICIENT_EVIDENCE
                if verdict in ("INSUFFICIENT_INVESTIGATION_COVERAGE", "INCONCLUSIVE")
                else RecoveryStatus.NOT_REQUIRED
            )
            inv.analysis_scope = (
                "insufficient_coverage"
                if verdict == "INSUFFICIENT_INVESTIGATION_COVERAGE"
                else "full"
            )
            if verdict == "INSUFFICIENT_INVESTIGATION_COVERAGE":
                auto_note = (
                    f" ({len(automation_error_items)} automation/selector error(s) excluded from defect count.)"
                    if automation_error_items else ""
                )
                inv.scope_warning = (
                    f"INSUFFICIENT_INVESTIGATION_COVERAGE: Only {coverage['verified_requirements']}/{coverage['total_requirements']} "
                    f"incident requirement(s) were fully verified ({coverage['coverage_pct']}%). "
                    f"Generic checks passed ({coverage['generic_checks_passed']}/{coverage['generic_checks_total']}), "
                    f"which does NOT establish that untested/unsupported requirements work correctly.{auto_note}"
                )
                inv.diagnosis_summary = (
                    f"INSUFFICIENT_INVESTIGATION_COVERAGE ({config.framework}): "
                    f"{coverage['verified_requirements']}/{coverage['total_requirements']} requirements fully verified "
                    f"({coverage['coverage_pct']}%), {coverage['partially_verified']} partially verified, "
                    f"{coverage['not_executed']} untested, {coverage['unsupported']} unsupported, "
                    f"{coverage['inconclusive']} inconclusive.{auto_note} Cannot declare NOT_REPRODUCED or initiate recovery."
                )
            else:
                inv.diagnosis_summary = (
                    f"NOT_REPRODUCED ({config.framework}): All {coverage['total_requirements']}/{coverage['total_requirements']} "
                    f"extracted requirement(s) passed ({passed_total}/{len(exec_results)} browser checks; "
                    f"{len(all_dialogs)} handled JS dialog(s)). No rollback is recommended."
                )
            inv.status = InvestigationStatus.COMPLETED
            await pipeline._persist_agent(
                inv,
                AgentRunEnvelope(
                    agent_name="recovery_agent",
                    agent_role="Verified Rollback Coordinator",
                    status="SKIPPED",
                    used_real_llm=False,
                    model_used="none",
                    permitted_tools=[],
                    output={"reason": f"verdict={verdict}", "recovery_status": inv.recovery_status},
                    decision_summary=f"SKIPPED ({inv.recovery_status}): {verdict} — rollback not applicable.",
                    duration_ms=0.0,
                ),
            )
            await pipeline._set_stage(
                inv, InvestigationStatus.COMPLETED, None,
                inv.diagnosis_summary,
                {"verification": "done", "recovery_eval": "skipped"},
            )
        elif len(commits) < 2:
            inv.recovery_status = RecoveryStatus.RECOVERY_UNSUPPORTED
            inv.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
            inv.diagnosis_summary = f"REPRODUCED: Frontend defect reproduced ({repro_failures}/{repro_attempts}), but repository has fewer than 2 commits for rollback evaluation."
            await pipeline._set_stage(
                inv, InvestigationStatus.HUMAN_INTERVENTION_REQUIRED, None,
                inv.diagnosis_summary,
                {"verification": "done", "recovery_eval": "skipped"},
            )
        else:
            await pipeline._set_stage(
                inv, InvestigationStatus.EVALUATING_RECOVERY, "recovery_agent",
                "Evaluating ancestor commits with frozen browser incident suite",
                {"verification": "done", "recovery_eval": "in_progress"},
            )
            before_results = {
                str(tr["test_id"]): {
                    "probe_id": str(tr["test_id"]),
                    "name": tr.get("title") or str(tr["test_id"]),
                    "status": "PASS" if str(tr["result"]["status"]).upper() == "PASS" else "FAIL",
                    "outcome": "PASS" if str(tr["result"]["status"]).upper() == "PASS" else "ASSERTION_FAILED",
                    "http_status": tr["result"].get("http_status"),
                    "actual_summary": tr["result"].get("error") or f"status={tr['result']['status']}",
                }
                for tr in exec_results
            }
            frozen_tests = [{k: v for k, v in tr.items() if k not in ("result", "evidence_ids")} for tr in exec_results]
            inv.custom_probe_spec = {"browser_tests": frozen_tests, "repro_test_ids": repro_test_ids}
            evaluated, nearest_safe = await evaluate_browser_recovery_candidates(
                db,
                investigation=inv,
                source_repo_slug=inv.repo_slug,
                current_commit=inv.current_commit_sha,
                ancestor_commits=commits[1:],
                before_results=before_results,
                control=pipeline.control,
                evidence_mgr=pipeline.evidence_mgr,
                browser_tests=frozen_tests,
                repro_test_ids=repro_test_ids,
                max_candidates=inv.max_recovery_candidates or 5,
                min_independent_checks=1,
            )
            prim = nearest_safe or (evaluated[0] if evaluated else None)
            if prim:
                rec_env = await run_recovery_agent(
                    pipeline.provider,
                    current_commit=inv.current_commit_sha,
                    candidate_commit=prim.candidate_commit_sha,
                    repro_fixed=prim.repro_fixed,
                    health_ok=prim.health_ok,
                    regression_passed=prim.regression_passed,
                    regression_failed=prim.regression_failed,
                    regression_total=prim.regression_total,
                    new_regressions=prim.new_regressions or [],
                )
                await pipeline._persist_agent(inv, rec_env)
            if nearest_safe is not None:
                inv.status = InvestigationStatus.AWAITING_APPROVAL
                inv.approval_wait_started_at = datetime.now(timezone.utc)
                inv.diagnosis_summary = f"REPRODUCED: Verified candidate {nearest_safe.candidate_short_sha} awaiting human approval."
            else:
                inv.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                inv.diagnosis_summary = f"REPRODUCED: No safe rollback candidate qualified across {len(evaluated)} evaluated revision(s)."
            await pipeline._set_stage(inv, inv.status, None, inv.diagnosis_summary, {"recovery_eval": "done"})

        fin = datetime.now(timezone.utc)
        inv.finished_at = fin
        inv.active_duration_ms = round(max(0.0, (fin - active_t0).total_seconds() * 1000.0), 1)
        await db.commit()
    finally:
        if pipeline.sandbox and container_id:
            try:
                await pipeline._blocking(pipeline.sandbox.destroy, container_id)
            except Exception:
                pass
            inv.sandbox_status = "CLEANED"
            await db.commit()
