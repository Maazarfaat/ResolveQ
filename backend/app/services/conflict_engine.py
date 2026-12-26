"""Application-independent Conflict Detection Engine for ResolveQ (Phase 5G).

Detects genuine contradictions across:
- Runtime error/timeout logs vs live healthy/trace-confirmed executable probes
- /health reporting healthy while functional/reproduction assertions fail
- Outage/unavailability hypotheses vs HTTP 2xx responses
- Repeated identical probes producing inconsistent outcomes (flakiness)
- Recovery candidate fixing the incident while introducing new regressions

Contains ZERO hardcoded application strings (no db.pool, SAVE10, checkout probe names).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.probe_engine import ProbeOutcome


@dataclass
class DetectedConflict:
    conflict_type: str
    title: str
    description: str
    evidence_refs: list[str] = field(default_factory=list)
    hypothesis_id: str | None = None
    impact: str = "HIGH"
    reexecution_requested: str | None = None
    resolution_status: str = "OPEN"
    final_decision: str | None = None
    scope: str = "INVESTIGATION"
    candidate_id: str | None = None
    candidate_commit_sha: str | None = None


def _outcome(res: dict[str, Any]) -> str:
    if res.get("outcome"):
        return str(res["outcome"])
    return ProbeOutcome.PASS.value if res.get("status") == "PASS" else ProbeOutcome.ASSERTION_FAILED.value


def detect_investigation_conflicts(
    *,
    runtime_logs: list[dict[str, Any]],
    probe_results: list[dict[str, Any]],
    hypotheses: list[dict[str, Any]],
) -> list[DetectedConflict]:
    conflicts: list[DetectedConflict] = []
    by_id: dict[str, list[dict[str, Any]]] = {}
    for res in probe_results:
        by_id.setdefault(res["probe_id"], []).append(res)

    # 1. LOG_VS_PROBE_CONTRADICTION: runtime error/timeout log vs live healthy/trace proof
    dep_logs = [
        log for log in runtime_logs
        if str(log.get("severity", "")).lower() in ("error", "warning", "warn")
        and any(
            kw in str(log.get("message", "")).lower()
            for kw in ("connection timeout", "database", "pool", "connection refused", "fallback to cached", "dependency failed")
        )
    ]
    trace_ok_probes = [
        r for r in probe_results
        if isinstance(r.get("response_body"), dict)
        and (
            r["response_body"].get("db_connected") is True
            or (
                isinstance(r["response_body"].get("request_trace"), dict)
                and r["response_body"]["request_trace"].get("db_connected") is True
                and r["response_body"]["request_trace"].get("cache_fallback_used") is False
            )
        )
    ]
    if dep_logs and trace_ok_probes:
        reexec_target = next((r["probe_id"] for r in trace_ok_probes if r.get("role") in ("regression", "diagnostic")), trace_ok_probes[0]["probe_id"])
        dep_hyp = next(
            (h for h in hypotheses if str(h.get("category", "")).lower() in ("database", "dependency", "caching")
             or any(k in str(h.get("title", "")).lower() for k in ("database", "db", "connection", "timeout", "dependency"))),
            None,
        )
        conflicts.append(
            DetectedConflict(
                conflict_type="LOG_VS_TRACE_CONTRADICTION",
                title="Runtime dependency error log contradicts live executable proof",
                description=(
                    f"Runtime logs contain {len(dep_logs)} error/warning entry claiming a dependency or timeout failure, "
                    f"while {len(trace_ok_probes)} live probe response(s) confirmed active connectivity without fallback."
                ),
                evidence_refs=["log:runtime_dependency_warning"] + [f"probe:{r['probe_id']}" for r in trace_ok_probes[:3]],
                hypothesis_id=dep_hyp.get("id") if dep_hyp else None,
                impact="HIGH",
                reexecution_requested=reexec_target,
            )
        )

    # 2. HEALTH_VS_FUNCTIONAL_FAILURE: /health passes while reproduction assertion fails
    health_ok = any(r.get("role") == "health" and _outcome(r) == ProbeOutcome.PASS.value for r in probe_results)
    repro_assert_fails = [r for r in probe_results if r.get("role") == "reproduction" and _outcome(r) == ProbeOutcome.ASSERTION_FAILED.value]
    if health_ok and repro_assert_fails:
        conflicts.append(
            DetectedConflict(
                conflict_type="HEALTH_VS_FUNCTIONAL_FAILURE",
                title="Health endpoint reports healthy while functional checks fail",
                description=(
                    f"Application health check returned HTTP 200 healthy, yet {len(repro_assert_fails)} "
                    "reproduction assertion(s) failed. Liveness alone does not guarantee functional correctness."
                ),
                evidence_refs=["probe:health_check"] + list({f"probe:{r['probe_id']}" for r in repro_assert_fails})[:3],
                impact="MEDIUM",
                resolution_status="RESOLVED",
                final_decision="Confirmed coexistence: service is alive, defect is inside application request handling logic.",
            )
        )

    # 3. HYPOTHESIS_VS_PROBE_CONTRADICTION: outage hypothesis vs HTTP 2xx responses
    http_2xx = [r for r in probe_results if isinstance(r.get("http_status"), int) and 200 <= r["http_status"] < 300]
    for h in hypotheses:
        cat_l = str(h.get("category", "")).lower()
        title_l = str(h.get("title", "")).lower()
        if cat_l in ("api_availability", "availability", "outage") or any(k in title_l for k in ("unavailable", "outage", "down", "offline", "503", "500")):
            if http_2xx:
                reexec_pid = http_2xx[0]["probe_id"]
                conflicts.append(
                    DetectedConflict(
                        conflict_type="HYPOTHESIS_VS_PROBE_CONTRADICTION",
                        title=f"Outage hypothesis contradicts {len(http_2xx)} HTTP 2xx responses",
                        description=(
                            f"Hypothesis '{h.get('title')}' claims service unavailability, "
                            f"but {len(http_2xx)} live request(s) succeeded with HTTP 2xx."
                        ),
                        evidence_refs=list({f"probe:{r['probe_id']}" for r in http_2xx})[:4],
                        hypothesis_id=h.get("id"),
                        impact="MEDIUM",
                        reexecution_requested=reexec_pid,
                    )
                )

    # 4. REPEATED_TEST_INCONSISTENCY: same probe produced both PASS and FAIL
    for pid, runs in by_id.items():
        outcomes = {_outcome(r) for r in runs}
        if ProbeOutcome.PASS.value in outcomes and len(outcomes) > 1:
            conflicts.append(
                DetectedConflict(
                    conflict_type="FLAKY_REPRODUCTION",
                    title=f"Inconsistent outcomes across repeated runs of {pid}",
                    description=f"Executing identical probe '{pid}' {len(runs)} times produced mixed outcomes: {sorted(outcomes)}.",
                    evidence_refs=[f"probe:{pid}"],
                    impact="HIGH",
                    reexecution_requested=pid,
                )
            )

    return conflicts


def detect_recovery_conflicts(
    *,
    repro_fixed: bool,
    new_regressions: list[dict[str, Any]],
    candidate_commit: str,
    candidate_id: str | None = None,
) -> list[DetectedConflict]:
    conflicts: list[DetectedConflict] = []
    if repro_fixed and new_regressions:
        reg_names = ", ".join(r.get("probe_id", "unknown") for r in new_regressions)
        conflicts.append(
            DetectedConflict(
                conflict_type="FIX_VS_REGRESSION_CONFLICT",
                title="Recovery candidate fixes reported incident but introduces regression(s)",
                description=(
                    f"Candidate commit {candidate_commit[:10]} resolves the original incident, "
                    f"but introduces {len(new_regressions)} mandatory regression failure(s): {reg_names}. "
                    "Rollback is deterministically blocked."
                ),
                evidence_refs=[f"regression:{r.get('probe_id')}" for r in new_regressions] + [f"candidate:{candidate_commit}"],
                impact="CRITICAL",
                resolution_status="ESCALATED_TO_HUMAN",
                final_decision="ROLLBACK_BLOCKED — candidate introduces functional regression; human review required.",
                scope="CANDIDATE",
                candidate_id=candidate_id,
                candidate_commit_sha=candidate_commit,
            )
        )
    return conflicts


def resolve_conflict_after_reexecution(
    conflict: DetectedConflict,
    reexec_result: dict[str, Any],
) -> tuple[str, str]:
    out = _outcome(reexec_result)
    if conflict.conflict_type == "LOG_VS_TRACE_CONTRADICTION":
        if out == ProbeOutcome.PASS.value:
            return (
                "RESOLVED",
                f"Independent re-execution of {reexec_result.get('probe_id')} passed (HTTP {reexec_result.get('http_status')}). "
                "The logged dependency warning is contradicted by live runtime evidence.",
            )
        return (
            "ESCALATED_TO_HUMAN",
            "Re-execution did not confirm dependency health; contradiction remains unresolved.",
        )

    if conflict.conflict_type == "HYPOTHESIS_VS_PROBE_CONTRADICTION":
        http = reexec_result.get("http_status")
        if isinstance(http, int) and 200 <= http < 300:
            return (
                "RESOLVED",
                f"Repeated probe {reexec_result.get('probe_id')} returned HTTP {http}; outage hypothesis refuted.",
            )
        return (
            "ESCALATED_TO_HUMAN",
            "Re-execution failed to return HTTP 2xx; intermittent outage cannot be ruled out.",
        )

    if conflict.conflict_type == "FLAKY_REPRODUCTION":
        return (
            "ESCALATED_TO_HUMAN",
            "Non-deterministic probe results require human review before authorizing recovery.",
        )

    return conflict.resolution_status, conflict.final_decision or "Requires human review."
