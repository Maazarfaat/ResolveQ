"""Application-independent ResolveQ Investigation & Multi-Candidate Recovery Pipeline (Phase 5).

Contains ZERO storefront-specific logic or hardcoded probe IDs:
  1. Full-history Git workspace setup
  2. Hardened Docker sandbox (non-root, cap_drop=ALL, loopback-only)
  3. Dynamic OpenAPI /openapi.json route discovery inside sandbox
  4. Application profile selection (explicit / slug / discovered routes) + optional user ProbeSpec
  5. Generic health & version check
  6. Agent 1 (Reproduction Agent) + up to 3 replay attempts (structured ProbeOutcome tracking)
  7. Runtime logs & Git diff collection
  8. Agent 2 (Hypothesis Agent) -> dynamic competing hypotheses
  9. Agent 3 (Experiment Agent) -> relevant profile/user probe execution
 10. Generic Hypothesis Evaluation + Generic Conflict Detection + bounded re-execution
 11. Agent 4 (Verification Agent) -> independent audit & INCONCLUSIVE handling
 12. Multi-commit Recovery Candidate evaluation (up to 5 ancestor commits, nearest safe ancestor)
 13. Agent 5 (Recovery Agent) -> advisory recommendation guarded by deterministic safety gates
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import (
    AgentRunEnvelope,
    run_experiment_agent,
    run_hypothesis_agent,
    run_recovery_agent,
    run_reproduction_agent,
    run_verification_agent,
)
from app.agents.verification_agent import run_independent_verification_audit
from app.ai import get_ai_provider
from app.config import settings
from app.models.investigation import (
    AgentExecution,
    AuditEvent,
    Conflict,
    Evidence,
    Experiment,
    Finding,
    Hypothesis,
    Investigation,
    InvestigationStatus,
    RecoveryStatus,
    TestResult,
)
from app.schemas.common import SandboxConfig
from app.services.api_discovery import discover_openapi_in_sandbox
from app.services.build_manager import BuildManager
from app.services.conflict_engine import (
    detect_investigation_conflicts,
    resolve_conflict_after_reexecution,
)
from app.services.event_bus import event_bus
from app.services.evidence_manager import EvidenceManager
from app.services.git_service import GitService
from app.services.health_checker import HealthChecker
from app.services.hypothesis_engine import (
    SCORE_METHOD,
    evaluate_hypothesis_against_probes,
    refine_overlapping_hypotheses,
    transition_hypothesis,
)
from app.services.probe_engine import (
    NON_LOGIC_FAILURES,
    ProbeOutcome,
    ProbeSpec,
    ensure_probe_script,
    generic_health_probe,
    generic_version_probe,
    run_probe_spec_in_sandbox,
    select_profile,
)
from app.services.project_detector import detect_project
from app.services.rollback_engine import evaluate_multiple_candidates
from app.services.runtime_monitor import RuntimeMonitor
from app.services.sandbox_manager import SandboxError, SandboxManager
from app.worker.control import InvestigationCancelled, InvestigationDeadlineExceeded, RunControl, controls
from sqlalchemy import select

logger = logging.getLogger("resolveq.pipeline")

PIPELINE_STEPS = [
    "sandbox",
    "reproduction",
    "hypotheses",
    "experiments",
    "verification",
    "recovery_eval",
]


class InvestigationPipeline:
    def __init__(self, db: AsyncSession, control: RunControl | None = None):
        self.db = db
        self.control = control or RunControl(settings.investigation_timeout)
        self.git = GitService(control=self.control)
        self.evidence_mgr = EvidenceManager(db)
        self.sandbox: SandboxManager | None = None
        self.provider = get_ai_provider() if settings.ai_enabled else None

    async def _blocking(self, fn, *args, **kwargs):
        task = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            self.control.cancel()
            try:
                await task
            except Exception:
                pass
            raise InvestigationCancelled("Investigation task cancelled")

    async def _audit(
        self,
        inv: Investigation,
        source: str,
        message: str,
        level: str = "INFO",
        event_type: str = "log",
        details: dict | None = None,
    ):
        ev = AuditEvent(
            investigation_id=inv.id,
            source=source,
            level=level,
            event_type=event_type,
            message=message,
            details=details or {},
        )
        self.db.add(ev)
        await self.db.flush()
        await event_bus.publish(inv.id, "audit", {
            "source": source,
            "level": level,
            "event_type": event_type,
            "message": message,
            "details": details or {},
        })

    async def _set_stage(
        self,
        inv: Investigation,
        status: str,
        active_agent: str | None,
        action: str,
        step_updates: dict[str, str] | None = None,
    ):
        inv.status = status
        inv.active_agent = active_agent
        inv.current_action = action
        progress = dict(inv.progress or {k: "pending" for k in PIPELINE_STEPS})
        if step_updates:
            progress.update(step_updates)
        inv.progress = progress
        await self.db.commit()
        await event_bus.publish(inv.id, "stage", {
            "status": status,
            "active_agent": active_agent,
            "current_action": action,
            "progress": progress,
        })

    async def _persist_agent(
        self,
        inv: Investigation,
        env: AgentRunEnvelope,
        evidence_refs: list[str] | None = None,
        input_summary: dict[str, Any] | None = None,
    ) -> AgentExecution:
        row = AgentExecution(
            investigation_id=inv.id,
            agent_name=env.agent_name,
            agent_role=env.agent_role,
            status=env.status,
            model_used=env.model_used,
            used_real_llm=env.used_real_llm,
            permitted_tools=env.permitted_tools,
            input_summary=input_summary or {
                "repo_slug": inv.repo_slug,
                "commit": (inv.current_commit_sha or "")[:10],
                "app_version": inv.app_version,
                "reproduced": inv.reproduced,
            },
            output_payload=env.output,
            decision_summary=env.decision_summary,
            evidence_references=evidence_refs or [],
            duration_ms=env.duration_ms,
            prompt_tokens=env.prompt_tokens,
            output_tokens=env.output_tokens,
            error_message=env.error_message,
            started_at=datetime.now(timezone.utc),
            finished_at=datetime.now(timezone.utc),
        )
        self.db.add(row)
        if env.used_real_llm:
            inv.ai_status = "REAL_OLLAMA_ACTIVE"
            inv.ai_inference_duration_ms = round((inv.ai_inference_duration_ms or 0.0) + (env.duration_ms or 0.0), 1)
        elif env.status == "DEGRADED" and inv.ai_status != "REAL_OLLAMA_ACTIVE":
            inv.ai_status = "DEGRADED"
            inv.ai_warning = env.error_message
        await self.db.commit()
        await event_bus.publish(inv.id, "agent", {
            "agent_name": env.agent_name,
            "status": env.status,
            "used_real_llm": env.used_real_llm,
            "model_used": env.model_used,
            "decision_summary": env.decision_summary,
            "duration_ms": env.duration_ms,
        })
        return row

    def _assemble_active_probes(
        self,
        inv: Investigation,
        discovered_paths: list[str],
    ) -> tuple[dict[str, ProbeSpec], str, str | None]:
        """Resolve declarative JSON profile + optional user-provided ProbeSpec."""
        profile = select_profile(
            profile_id=inv.profile_id,
            repo_slug=inv.repo_slug,
            discovered_paths=discovered_paths,
        )
        active: dict[str, ProbeSpec] = {}
        version_path = "/version"
        diagnostics_path: str | None = None

        if profile is not None:
            inv.profile_id = profile.profile_id
            version_path = profile.version_path or "/version"
            diagnostics_path = profile.diagnostics_path
            for p in profile.probes:
                active[p.probe_id] = p
        else:
            health_p = "/health" if "/health" in discovered_paths else (discovered_paths[0] if discovered_paths else "/health")
            active["health_check"] = generic_health_probe(health_p)

        if inv.custom_probe_spec:
            try:
                raw_spec = inv.custom_probe_spec
                if isinstance(raw_spec, dict) and "probes" in raw_spec and isinstance(raw_spec["probes"], list):
                    for sp in raw_spec["probes"]:
                        p = ProbeSpec.model_validate(sp)
                        active[p.probe_id] = p
                else:
                    user_spec = ProbeSpec.model_validate(raw_spec)
                    active[user_spec.probe_id] = user_spec
            except Exception as exc:
                logger.warning("Ignoring invalid custom_probe_spec: %s", exc)

        return active, version_path, diagnostics_path

    async def run(self, inv: Investigation) -> None:
        controls[inv.id] = self.control
        workspace_path: Path | None = None
        container_id: str | None = None
        monitor = RuntimeMonitor(inv.id)
        before_latest_by_probe: dict[str, dict[str, Any]] = {}
        all_probe_results: list[dict[str, Any]] = []
        commits: list[dict[str, Any]] = []

        try:
            active_t0 = datetime.now(timezone.utc)
            inv.started_at = active_t0
            inv.ai_inference_duration_ms = 0.0
            inv.recovery_verify_duration_ms = 0.0
            inv.progress = {k: "pending" for k in PIPELINE_STEPS}
            await self._set_stage(
                inv,
                InvestigationStatus.INITIALIZING_SANDBOX,
                None,
                "Preparing isolated Git workspace",
                {"sandbox": "in_progress"},
            )

            ws_key = (
                inv.source_url
                if (inv.source_url or "").startswith(("http://", "https://"))
                else inv.repo_slug
            )
            ws = await self._blocking(
                self.git.create_workspace_copy,
                ws_key,
                inv.id,
                inv.current_commit_sha,
                inv.selected_branch or None,
            )
            workspace_path = Path(ws["repo_path"])
            inv.current_commit_sha = ws["commit_sha"]
            inv.branch = ws["branch"]
            inv.commit_count = int(ws.get("commit_count") or len(ws.get("commits") or []))
            commits = ws["commits"]
            if ws.get("source_type") == "github":
                await self._blocking(self.git.save_immutable_snapshot, inv.repo_slug, workspace_path)
                await self._audit(inv, "git", f"Saved immutable local snapshot for remote GitHub recovery ({inv.commit_count} commits)")
            await self._audit(inv, "git", f"Workspace prepared at commit {ws['commit_sha'][:10]} ({len(commits)} commits in history)")

            # Iteration 2: Inspect repository & extract bounded file:line source snippets for shared context
            from app.services.investigation_context import InvestigationContext
            from app.services.repo_inspector import inspect_repository
            from app.services.source_code_inspector import extract_existing_test_refs, extract_source_snippets

            repo_summary = await self._blocking(inspect_repository, workspace_path, repo_meta=ws)
            inv.repo_summary = repo_summary
            source_snippets = await self._blocking(
                extract_source_snippets,
                workspace_path,
                query_text=f"{inv.incident_description} {inv.expected_behavior}",
                target_paths=[r["path"] for r in (repo_summary.get("discovered_routes") or [])[:15]],
            )
            existing_tests = await self._blocking(extract_existing_test_refs, workspace_path)
            inv_ctx = InvestigationContext(
                investigation_id=inv.id,
                mode=inv.mode or "report_incident",
                repository_identifier=inv.repository_identifier or inv.repo_slug,
                repository_owner=inv.repository_owner or "local",
                repository_name=inv.repository_name or inv.repo_slug,
                source_url=inv.source_url,
                source_type=ws.get("source_type", "approved_local"),
                branch=inv.branch,
                commit_sha=inv.current_commit_sha,
                commit_count=inv.commit_count,
                framework=repo_summary.get("project_config", {}).get("framework", "unknown") if repo_summary.get("project_config") else "unknown",
                repo_summary=repo_summary,
                api_routes=repo_summary.get("discovered_routes") or [],
                existing_tests=existing_tests,
                source_snippets=source_snippets,
                incident_description=inv.incident_description,
                expected_behavior=inv.expected_behavior,
            )
            await self.evidence_mgr.store_json(
                inv.id, "context", "investigation_context",
                "Shared Investigation Context", "investigation_context",
                "investigation_context.json", inv_ctx.to_compact_dict(),
            )

            config = await self._blocking(detect_project, workspace_path)

            # Mode B Frontend Browser Incident route:
            # Static HTML/CSS/JS, React/Vite, and Next.js apps do NOT have OpenAPI business APIs.
            # Route directly through the allowlisted hardened browser 5-agent investigation runner!
            if (
                config.framework in ("static-web", "vite-react", "nextjs")
                and not inv.profile_id
                and not inv.custom_probe_spec
            ):
                from app.worker.browser_incident_runner import run_browser_incident_investigation
                await run_browser_incident_investigation(
                    self,
                    self.db,
                    inv,
                    workspace_path,
                    config,
                    commits,
                    source_snippets,
                    active_t0,
                )
                return

            image = settings.sandbox_python_image
            self.sandbox = await self._blocking(SandboxManager, self.control, inv.id)
            if not await self._blocking(self.sandbox.image_exists, image):
                raise SandboxError(f"Hardened image '{image}' missing. Build sandbox/Dockerfile.python first.")

            info = await self._blocking(
                self.sandbox.create,
                SandboxConfig(
                    image=image,
                    cpu_limit=settings.docker_cpu_limit,
                    memory_limit=settings.docker_memory_limit,
                    pids_limit=settings.docker_pids_limit,
                    timeout=self.control.remaining,
                ),
                workspace_path,
                role="primary",
            )
            container_id = info["container_id"]
            inv.sandbox_container_id = info["short_id"]
            inv.sandbox_image = image
            inv.sandbox_status = "RUNNING"
            await self._audit(inv, "sandbox", f"Started hardened non-root container {info['short_id']} (cap_drop=ALL, pids_limit={settings.docker_pids_limit})")

            builder = BuildManager(self.sandbox)
            await self._blocking(builder.install_dependencies, container_id, config)
            await self._blocking(self.sandbox.restrict_network, container_id)
            await self._audit(inv, "sandbox", "Disconnected external networks — loopback-only isolation active")

            exec_id = await self._blocking(builder.start_application, container_id, config)
            health = await HealthChecker(max_retries=25, retry_interval=0.5).check_sandbox(
                self.sandbox,
                container_id,
                config.expected_port,
                self.control,
                self._blocking,
                exec_id=exec_id,
                fallback_paths=("/", "/openapi.json"),
            )
            if not health.is_healthy:
                raise SandboxError(f"Application failed health check inside sandbox: {health.error}")

            await self._blocking(ensure_probe_script, self.sandbox, container_id)

            # Dynamic OpenAPI Discovery inside sandbox
            discovery = await self._blocking(discover_openapi_in_sandbox, self.sandbox, container_id, config.expected_port)
            inv.discovered_routes = discovery
            await self.evidence_mgr.store_json(
                inv.id, "context", "openapi_discovery",
                "Discovered OpenAPI routes & schemas", "api_discovery", "openapi_discovery.json", discovery,
            )
            if discovery.get("available"):
                await self._audit(inv, "discovery", f"Discovered {discovery.get('route_count', 0)} API route(s) via /openapi.json")
            else:
                await self._audit(inv, "discovery", f"OpenAPI unavailable ({discovery.get('reason')}); using declarative probe profile", level="WARN")

            # Assemble active declarative probes (zero hardcoded storefront fallback!)
            active_probes, version_path, diagnostics_path = self._assemble_active_probes(inv, discovery.get("paths", []))

            # Iteration 2/3+: Autonomous NL-to-probe planner with bounded retries, per-probe salvage,
            # deterministic unambiguous fallback, AST validation regression probes, and strict relevance gate!
            auto_planned_provenance: dict[str, str] = {}
            plan_res: dict[str, Any] | None = None
            from app.services.autonomous_test_planner import (
                analyze_numeric_variation_results,
                build_numeric_variation_probes,
                build_validation_regression_probes,
                extract_incident_expectations,
                is_relevant_business_probe,
                plan_autonomous_probes,
            )
            from app.services.source_code_inspector import extract_validation_constraints

            extracted_exp = extract_incident_expectations(inv.incident_description, inv.expected_behavior)
            effective_expected_for_agents = (
                inv.expected_behavior.strip()
                or extracted_exp.get("extracted_expected_behavior")
                or "(not explicitly specified)"
            )

            if not inv.profile_id and not inv.custom_probe_spec and discovery.get("available"):
                plan_res = await plan_autonomous_probes(
                    self.provider,
                    incident_description=inv.incident_description,
                    expected_behavior=inv.expected_behavior,
                    routes=discovery.get("routes") or [],
                    source_snippets=source_snippets,
                    readme_excerpt=str(repo_summary.get("readme_excerpt") or ""),
                    existing_tests=existing_tests,
                )
                planned_items = list(plan_res.get("planned") or [])
                repro_specs = [
                    p["spec"] for p in planned_items
                    if p["spec"].role == "reproduction" and is_relevant_business_probe(p["spec"], inv.incident_description)
                ]
                if repro_specs and workspace_path:
                    val_constraints = await self._blocking(
                        extract_validation_constraints,
                        workspace_path,
                        target_paths=[sp.path for sp in repro_specs],
                    )
                    if val_constraints:
                        val_probes = build_validation_regression_probes(
                            val_constraints,
                            base_repro_specs=repro_specs,
                            existing_ids={p["spec"].probe_id for p in planned_items},
                            max_probes=4,
                        )
                        planned_items.extend(val_probes)
                        await self._audit(
                            inv, "validation_coverage",
                            f"Added {len(val_probes)} evidence-backed negative/boundary regression probe(s) from AST validation guards",
                        )

                persisted_auto: list[dict[str, Any]] = []
                for item in planned_items:
                    sp = item["spec"]
                    # Filter out trivial /health, /version, /diagnostics/logs LLM regressions so coverage stays meaningful
                    if sp.role == "regression" and sp.path in ("/health", "/api/health", "/version", "/diagnostics/logs"):
                        continue
                    active_probes[sp.probe_id] = sp
                    auto_planned_provenance[sp.probe_id] = item["provenance"]
                    if sp.role in ("reproduction", "regression"):
                        persisted_auto.append(sp.model_dump(mode="json"))
                if persisted_auto:
                    inv.custom_probe_spec = {"probes": persisted_auto}
                if plan_res.get("needs_clarification") and plan_res.get("clarification_prompt"):
                    inv.clarification_prompt = plan_res["clarification_prompt"]
                if plan_res.get("ai_unavailable"):
                    inv.ai_status = "UNAVAILABLE"
                    inv.ai_warning = plan_res.get("llm_error") or "Local AI planner unavailable."
                await self._audit(
                    inv, "autonomous_planner",
                    f"Autonomous planner produced {len(persisted_auto)} validated probe(s) "
                    f"(source={plan_res.get('planner_source')}, used_llm={plan_res.get('used_llm')}, "
                    f"attempts={plan_res.get('llm_attempts')}, rejected={len(plan_res.get('rejected_probes') or [])}, "
                    f"needs_clarification={plan_res.get('needs_clarification')})",
                )
                await self.evidence_mgr.store_json(
                    inv.id, "context", "autonomous_test_plan",
                    "Autonomous Test Plan & Expectation Provenance", "autonomous_test_planner",
                    "autonomous_test_plan.json",
                    {
                        "summary": plan_res.get("summary"),
                        "used_llm": plan_res.get("used_llm"),
                        "planner_source": plan_res.get("planner_source"),
                        "llm_attempts": plan_res.get("llm_attempts"),
                        "llm_error": plan_res.get("llm_error"),
                        "ai_unavailable": plan_res.get("ai_unavailable"),
                        "needs_clarification": plan_res.get("needs_clarification"),
                        "clarification_prompt": plan_res.get("clarification_prompt"),
                        "discovered_operations": plan_res.get("discovered_operations") or [],
                        "rejected_probes": plan_res.get("rejected_probes") or [],
                        "extracted_expectations": plan_res.get("extracted_expectations") or extracted_exp,
                        "probes": [
                            {
                                "probe_id": p["spec"].probe_id,
                                "name": p["spec"].name,
                                "role": p["spec"].role,
                                "method": p["spec"].method,
                                "path": p["spec"].path,
                                "query": p["spec"].query,
                                "payload": p["spec"].payload,
                                "expected_status": p["spec"].expected_status,
                                "assertions": [a.model_dump(mode="json") for a in p["spec"].assertions],
                                "provenance": p["provenance"],
                                "planner_source": p.get("planner_source", plan_res.get("planner_source")),
                                "rationale": p["rationale"],
                            }
                            for p in planned_items
                            if not (p["spec"].role == "regression" and p["spec"].path in ("/health", "/api/health", "/version", "/diagnostics/logs"))
                        ],
                    },
                )

            non_health_probes = [
                s for s in active_probes.values()
                if s.role not in ("health", "metadata", "logs") and s.path not in ("/health", "/api/health", "/version", "/diagnostics/logs")
            ]
            relevant_repro_probes = [
                s for s in active_probes.values()
                if s.role == "reproduction" and is_relevant_business_probe(s, inv.incident_description)
            ]

            if inv.profile_id:
                await self._audit(inv, "profile", f"Loaded declarative profile '{inv.profile_id}' ({len(active_probes)} probes)")
            elif inv.custom_probe_spec:
                await self._audit(inv, "profile", f"Active validated probe set ({len(active_probes)} total, {len(relevant_repro_probes)} relevant business reproduction)")
            else:
                await self._audit(inv, "profile", "No matching profile or custom probe provided — running generic checks only", level="WARN")

            # STRICT REPRODUCTION RELEVANCE GATE:
            # Never substitute /health or unrelated GET 200 checks for a business-logic incident!
            if not relevant_repro_probes and (plan_res is not None or not non_health_probes):
                only_health = not (plan_res or {}).get("discovered_operations") and not non_health_probes
                ai_down = bool((plan_res or {}).get("ai_unavailable"))
                inv.reproduction_attempts = 0
                inv.reproduction_failures = 0
                inv.reproduced = False
                if ai_down:
                    inv.analysis_scope = "ai_planner_unavailable"
                    inv.scope_warning = (
                        "AI test planner was unavailable and ResolveQ could not unambiguously derive a "
                        "reproduction test from OpenAPI/AST alone. The business defect was NOT tested."
                    )
                elif only_health:
                    inv.analysis_scope = "limited_health_only"
                    inv.scope_warning = (
                        f"Limited investigation: only health/metadata endpoint(s) were discovered ({discovery.get('route_count', 0)} route(s)). "
                        "No business endpoint exists to test the reported incident."
                    )
                else:
                    inv.analysis_scope = "insufficient_reproduction_coverage"
                    inv.scope_warning = (
                        f"Incident not tested: {discovery.get('route_count', 0)} API route(s) were discovered, "
                        "but no relevant business-logic reproduction test could be verified automatically. "
                        "Health checks were NOT substituted."
                    )
                inv.clarification_prompt = inv.clarification_prompt or (
                    "Please select the affected operation and describe the expected result so ResolveQ can reproduce the issue."
                )
                inv.observed_behavior = "Incident not tested — insufficient reproduction specification."
                inv.diagnosis_summary = inv.scope_warning
                inv.status = InvestigationStatus.NEEDS_CLARIFICATION
                inv.recovery_status = RecoveryStatus.NOT_REQUIRED
                now_end = datetime.now(timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now_end - active_t0).total_seconds() * 1000.0), 1)
                inv.finished_at = now_end
                await self._audit(inv, "scope_guard", inv.scope_warning, level="WARN")
                # Persist honest SKIPPED Reproduction Agent envelope (zero fabricated 0/3 attempts!)
                await self._persist_agent(
                    inv,
                    AgentRunEnvelope(
                        agent_name="reproduction_agent",
                        agent_role="Incident Reproduction & Replay Specialist",
                        status="SKIPPED",
                        used_real_llm=False,
                        model_used="none",
                        permitted_tools=["openapi_discovery.read", "active_probes.read"],
                        output={
                            "extracted_expected": effective_expected_for_agents[:400],
                            "extracted_actual_symptom": inv.incident_description[:400],
                            "selected_probe_ids": [],
                            "rationale": inv.scope_warning,
                        },
                        decision_summary=f"SKIPPED: {inv.scope_warning}",
                        duration_ms=0.0,
                    ),
                    ["autonomous_test_plan.json"],
                )
                await self._set_stage(
                    inv,
                    InvestigationStatus.NEEDS_CLARIFICATION,
                    None,
                    "Clarification required — incident was not tested with a relevant business probe",
                    {
                        "sandbox": "done",
                        "reproduction": "skipped",
                        "hypotheses": "skipped",
                        "experiments": "skipped",
                        "verification": "skipped",
                        "recovery_eval": "skipped",
                    },
                )
                return

            if not non_health_probes:
                inv.analysis_scope = "limited_health_only"
                inv.scope_warning = (
                    f"Limited investigation: {discovery.get('route_count', 0)} API route(s) were discovered, "
                    "but only health/metadata checks were executed."
                )
            else:
                inv.analysis_scope = "full"

            ver_res = await self._blocking(
                run_probe_spec_in_sandbox, self.sandbox, container_id, config.expected_port, generic_version_probe(version_path)
            )
            if isinstance(ver_res.get("response_body"), dict) and ver_res["response_body"].get("version"):
                inv.app_version = str(ver_res["response_body"]["version"])
            elif discovery.get("version"):
                inv.app_version = str(discovery["version"])
            await self._audit(inv, "health", f"Target app healthy (HTTP {health.status_code}, version={inv.app_version or 'unknown'})")

            # Git diff against immediate parent commit
            diff_summary = ""
            if len(commits) >= 2:
                diff_summary = await self._blocking(
                    self.git.get_diff, workspace_path, commits[1]["commit_sha"], commits[0]["commit_sha"]
                )
                inv.diff_summary = diff_summary
                await self.evidence_mgr.store_text(
                    inv.id, "context", "git_diff",
                    f"Git diff {commits[1]['short_sha']}..{commits[0]['short_sha']}",
                    "git_service", "commit_diff.patch", diff_summary,
                )

            # ── AGENT 1: REPRODUCTION AGENT ──
            await self._set_stage(
                inv, InvestigationStatus.REPRODUCING, "reproduction_agent",
                "Reproduction Agent planning & executing isolated replays",
                {"sandbox": "done", "reproduction": "in_progress"},
            )
            repro_env = await run_reproduction_agent(
                self.provider,
                incident_description=inv.incident_description,
                expected_behavior=effective_expected_for_agents,
                available_probes=active_probes,
                discovered_routes=discovery.get("routes"),
                app_version=inv.app_version,
            )
            repro_probe_ids = [
                pid for pid in repro_env.output.get("selected_probe_ids", [])
                if pid in active_probes and active_probes[pid].path not in ("/health", "/api/health", "/version", "/diagnostics/logs")
            ]
            declared_repro_ids = [s.probe_id for s in relevant_repro_probes]
            target_repro_ids = declared_repro_ids or repro_probe_ids
            if not repro_probe_ids:
                repro_probe_ids = list(target_repro_ids)

            repro_attempts = 0
            repro_failures = 0
            repro_results: list[dict[str, Any]] = []
            max_attempts = settings.max_reproduction_attempts

            for attempt in range(1, max_attempts + 1):
                self.control.check()
                repro_attempts += 1
                attempt_failed = False
                for pid in repro_probe_ids:
                    spec = active_probes[pid]
                    res = await self._blocking(run_probe_spec_in_sandbox, self.sandbox, container_id, config.expected_port, spec)
                    res["attempt"] = attempt
                    repro_results.append(res)
                    all_probe_results.append(res)
                    before_latest_by_probe[pid] = res
                    # ONLY genuine ASSERTION_FAILED on reproduction probes confirms reproduction!
                    if pid in target_repro_ids and res.get("outcome") == ProbeOutcome.ASSERTION_FAILED.value:
                        attempt_failed = True
                    ev_row = await self.evidence_mgr.store_json(
                        inv.id, "reproduction", "probe_result",
                        f"Repro attempt {attempt}: {res['name']}",
                        "reproduction_agent", f"repro_a{attempt}_{pid}.json", res,
                    )
                    self.db.add(TestResult(
                        investigation_id=inv.id,
                        phase="reproduction",
                        probe_id=pid,
                        name=res["name"],
                        status=res["status"],
                        outcome=res.get("outcome"),
                        commit_sha=inv.current_commit_sha,
                        http_method=res["method"],
                        endpoint=res["endpoint"],
                        http_status=res.get("http_status"),
                        request_payload=res.get("request_payload"),
                        expected_summary=res.get("expected_summary", ""),
                        actual_summary=res.get("actual_summary", ""),
                        response_body=res.get("response_body"),
                        assertion_details=res.get("assertion_details", []),
                        duration_ms=res.get("duration_ms", 0.0),
                        evidence_id=ev_row.id,
                    ))
                if attempt_failed:
                    repro_failures += 1

            inv.reproduction_attempts = repro_attempts
            inv.reproduction_failures = repro_failures
            inv.reproduced = repro_failures > 0
            assert_fail_res = next((r for r in repro_results if r.get("outcome") == ProbeOutcome.ASSERTION_FAILED.value), None)
            non_logic_res = next((r for r in repro_results if r.get("outcome") in NON_LOGIC_FAILURES), None)
            if assert_fail_res:
                inv.observed_behavior = assert_fail_res["actual_summary"]
            elif non_logic_res:
                inv.observed_behavior = f"Non-business error ({non_logic_res.get('outcome')}): {non_logic_res['actual_summary']}"
            else:
                inv.observed_behavior = "Reported incident did not reproduce with the active probe set."

            await self._persist_agent(inv, repro_env, [f"repro:{p}" for p in repro_probe_ids])
            await self._audit(inv, "reproduction_agent", f"Reproduced: {inv.reproduced} ({repro_failures}/{repro_attempts} assertion-failed replays)")

            # Collect runtime logs (container stdout/stderr + optional profile diagnostics endpoint)
            diag_spec = next((s for s in active_probes.values() if s.role == "logs"), None)
            if diag_spec is not None:
                diag_res = await self._blocking(run_probe_spec_in_sandbox, self.sandbox, container_id, config.expected_port, diag_spec)
                all_probe_results.append(diag_res)
                before_latest_by_probe[diag_spec.probe_id] = diag_res
                if isinstance(diag_res.get("response_body"), dict):
                    for entry in diag_res["response_body"].get("logs", []):
                        if isinstance(entry, dict):
                            monitor.observe(
                                kind="app_diagnostic_log",
                                source=str(entry.get("source", "app")),
                                severity=str(entry.get("level", "info")).lower(),
                                message=str(entry.get("message", "")),
                            )

            server_logs = await self._blocking(self.sandbox.collect_logs, container_id)
            monitor.ingest_server_logs(server_logs)
            obs_list = monitor.to_dict_list()
            inv.runtime_observations = obs_list
            await self.evidence_mgr.store_json(
                inv.id, "reproduction", "runtime_logs",
                "Collected runtime logs and diagnostics snapshot",
                "runtime_monitor", "runtime_logs.json", obs_list,
            )

            # ── AGENT 2: HYPOTHESIS AGENT ──
            await self._set_stage(
                inv, InvestigationStatus.HYPOTHESIZING, "hypothesis_agent",
                "Hypothesis Agent generating competing root-cause hypotheses",
                {"reproduction": "done", "hypotheses": "in_progress"},
            )
            hyp_env = await run_hypothesis_agent(
                self.provider,
                incident_description=inv.incident_description,
                expected_behavior=effective_expected_for_agents,
                available_probes=active_probes,
                discovered_routes=discovery.get("routes"),
                repro_results=repro_results,
                diff_summary=diff_summary,
                runtime_logs=obs_list,
                source_snippets=source_snippets,
            )
            hypothesis_rows: list[Hypothesis] = []
            for idx, item in enumerate(hyp_env.output.get("hypotheses", []), start=1):
                h_row = Hypothesis(
                    investigation_id=inv.id,
                    code=f"H{idx}",
                    title=item["title"],
                    causal_claim=item.get("causal_claim") or item["title"],
                    predicted_behavior=item.get("predicted_behavior") or item["explanation"],
                    explanation=item["explanation"],
                    category=item.get("category", "logic"),
                    status="PROPOSED",
                    expected_supporting=item.get("supporting_signals") or [],
                    expected_contradicting=item.get("refuting_signals") or [],
                    supporting_evidence=[],
                    contradicting_evidence=[],
                    required_experiments=item.get("recommended_probe_ids", []),
                    experiment_outcomes=[],
                    score_method=SCORE_METHOD,
                    status_history=[],
                )
                self.db.add(h_row)
                hypothesis_rows.append(h_row)
            await self.db.flush()
            await self._persist_agent(inv, hyp_env, ["git:diff", "openapi_discovery.json", "runtime_logs.json"])
            await self._audit(inv, "hypothesis_agent", f"Formulated {len(hypothesis_rows)} competing hypotheses")

            # ── AGENT 3: EXPERIMENT AGENT ──
            await self._set_stage(
                inv, InvestigationStatus.EXPERIMENTING, "experiment_agent",
                "Experiment Agent executing validated diagnostic probes",
                {"hypotheses": "done", "experiments": "in_progress"},
            )
            exp_env = await run_experiment_agent(
                self.provider,
                hypotheses=[
                    {
                        "code": h.code,
                        "title": h.title,
                        "category": h.category,
                        "required_experiments": h.required_experiments or [],
                    }
                    for h in hypothesis_rows
                ],
                available_probes=active_probes,
            )
            selected_probes = [pid for pid in exp_env.output.get("selected_probe_ids", []) if pid in active_probes]
            # Guarantee evidence-backed validation regression probes AND discoverable unaffected
            # read-only GET diagnostic checks execute consistently alongside LLM selections.
            for pid, sp in active_probes.items():
                tags_set = set(sp.tags or [])
                if ("validation_regression" in tags_set or "auxiliary_readonly" in tags_set) and pid not in selected_probes:
                    selected_probes.append(pid)

            for h in hypothesis_rows:
                transition_hypothesis(h, "TESTING", "Diagnostic experiments queued and executing.")

            for pid in selected_probes:
                self.control.check()
                spec = active_probes[pid]
                exp_row = Experiment(
                    investigation_id=inv.id,
                    probe_id=pid,
                    name=spec.name,
                    experiment_type="api_probe",
                    target_endpoint=f"{spec.method} {spec.path}",
                    purpose=spec.description,
                    status="RUNNING",
                )
                self.db.add(exp_row)
                await self.db.flush()

                res = await self._blocking(run_probe_spec_in_sandbox, self.sandbox, container_id, config.expected_port, spec)
                all_probe_results.append(res)
                before_latest_by_probe[pid] = res
                exp_row.status = res.get("outcome") or res["status"]

                ev_row = await self.evidence_mgr.store_json(
                    inv.id, "experiments", "probe_result",
                    f"Experiment: {res['name']}",
                    "experiment_agent", f"exp_{pid}.json", res,
                )
                self.db.add(TestResult(
                    investigation_id=inv.id,
                    experiment_id=exp_row.id,
                    phase="experiment",
                    probe_id=pid,
                    name=res["name"],
                    status=res["status"],
                    outcome=res.get("outcome"),
                    commit_sha=inv.current_commit_sha,
                    http_method=res["method"],
                    endpoint=res["endpoint"],
                    http_status=res.get("http_status"),
                    request_payload=res.get("request_payload"),
                    expected_summary=res.get("expected_summary", ""),
                    actual_summary=res.get("actual_summary", ""),
                    response_body=res.get("response_body"),
                    assertion_details=res.get("assertion_details", []),
                    duration_ms=res.get("duration_ms", 0.0),
                    evidence_id=ev_row.id,
                ))

            await self._persist_agent(inv, exp_env, [f"exp:{p}" for p in selected_probes])
            await self._audit(inv, "experiment_agent", f"Executed {len(selected_probes)} diagnostic probe(s) inside isolated container")

            # ── Generic bounded numeric variation diagnostics (only on HTTP 2xx numeric mismatches) ──
            numeric_var_analysis: dict[str, Any] | None = None
            var_specs = build_numeric_variation_probes(
                repro_results,
                active_probes,
                existing_ids=set(selected_probes),
                max_probes=2,
            )
            if var_specs:
                var_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
                for vmeta in var_specs:
                    self.control.check()
                    vspec = vmeta["spec"]
                    vres = await self._blocking(run_probe_spec_in_sandbox, self.sandbox, container_id, config.expected_port, vspec)
                    var_pairs.append((vmeta, vres))
                    await self.evidence_mgr.store_json(
                        inv.id, "experiments", "diagnostic_variation",
                        f"Numeric variation: {vspec.name}",
                        "experiment_agent", f"exp_{vspec.probe_id}.json", vres,
                    )
                base_res = next((r for r in repro_results if r.get("probe_id") == var_specs[0]["base_probe_id"] and r.get("outcome") == ProbeOutcome.ASSERTION_FAILED.value), None)
                if base_res is not None:
                    numeric_var_analysis = analyze_numeric_variation_results(base_res, var_pairs)
                    await self.evidence_mgr.store_json(
                        inv.id, "experiments", "numeric_variation_analysis",
                        "Numeric Scaling vs. Offset Diagnostic Analysis",
                        "experiment_agent", "numeric_variation_analysis.json",
                        numeric_var_analysis,
                    )
                    await self._audit(inv, "experiment_agent", f"Numeric variation analysis ({numeric_var_analysis['verdict']}): {numeric_var_analysis['summary']}")

            # ── HYPOTHESIS EVALUATION & GENERIC CONFLICT DETECTION ──
            await self._set_stage(
                inv, InvestigationStatus.VERIFYING, "verification_agent",
                "Evaluating hypotheses and checking for contradictory evidence",
                {"experiments": "done", "verification": "in_progress"},
            )
            for h in hypothesis_rows:
                new_status, sup, con, rationale = evaluate_hypothesis_against_probes(
                    h, all_probe_results, diff_summary, obs_list
                )
                transition_hypothesis(h, new_status, rationale, supporting=sup, contradicting=con)
            overlap_notes = refine_overlapping_hypotheses(hypothesis_rows, diff_summary)
            for note in overlap_notes:
                await self._audit(inv, "hypothesis_engine", note, level="INFO")
            await self.db.flush()

            detected = detect_investigation_conflicts(
                runtime_logs=obs_list,
                probe_results=all_probe_results,
                hypotheses=[
                    {"id": h.id, "code": h.code, "title": h.title, "explanation": h.explanation, "category": h.category}
                    for h in hypothesis_rows
                ],
            )
            conflict_rows: list[Conflict] = []
            for dc in detected:
                reexec_count = 0
                final_status = dc.resolution_status
                final_decision = dc.final_decision
                if dc.reexecution_requested and dc.reexecution_requested in active_probes and dc.resolution_status == "OPEN":
                    reexec_pid = dc.reexecution_requested
                    reexec_count = 1
                    reexec_res = await self._blocking(
                        run_probe_spec_in_sandbox, self.sandbox, container_id, config.expected_port, active_probes[reexec_pid]
                    )
                    all_probe_results.append(reexec_res)
                    reexec_exp = Experiment(
                        investigation_id=inv.id,
                        hypothesis_id=dc.hypothesis_id,
                        probe_id=reexec_pid,
                        name=f"Conflict Re-execution: {active_probes[reexec_pid].name}",
                        experiment_type="conflict_reexecution",
                        target_endpoint=active_probes[reexec_pid].path,
                        purpose=f"Verify contradiction: {dc.title}",
                        status=reexec_res.get("outcome") or reexec_res["status"],
                        attempt_number=2,
                        is_reexecution=True,
                    )
                    self.db.add(reexec_exp)
                    await self.db.flush()
                    ev_row = await self.evidence_mgr.store_json(
                        inv.id, "verification", "conflict_reexecution",
                        f"Conflict re-execution: {reexec_pid}",
                        "conflict_engine", f"conflict_reexec_{reexec_pid}.json", reexec_res,
                    )
                    self.db.add(TestResult(
                        investigation_id=inv.id,
                        experiment_id=reexec_exp.id,
                        phase="conflict_reexecution",
                        probe_id=reexec_pid,
                        name=reexec_exp.name,
                        status=reexec_res["status"],
                        outcome=reexec_res.get("outcome"),
                        commit_sha=inv.current_commit_sha,
                        http_method=reexec_res["method"],
                        endpoint=reexec_res["endpoint"],
                        http_status=reexec_res.get("http_status"),
                        expected_summary=reexec_res.get("expected_summary", ""),
                        actual_summary=reexec_res.get("actual_summary", ""),
                        response_body=reexec_res.get("response_body"),
                        assertion_details=reexec_res.get("assertion_details", []),
                        duration_ms=reexec_res.get("duration_ms", 0.0),
                        evidence_id=ev_row.id,
                    ))
                    final_status, final_decision = resolve_conflict_after_reexecution(dc, reexec_res)

                    if final_status == "RESOLVED" and dc.hypothesis_id:
                        target_h = next((h for h in hypothesis_rows if h.id == dc.hypothesis_id), None)
                        if target_h and target_h.status == "CONFLICTING":
                            transition_hypothesis(
                                target_h,
                                "REJECTED",
                                f"Conflict resolved via independent re-execution ({reexec_pid}): {final_decision}",
                                contradicting=[{"ref": f"reexec:{reexec_pid}", "summary": reexec_res["actual_summary"]}],
                            )

                c_row = Conflict(
                    investigation_id=inv.id,
                    conflict_type=dc.conflict_type,
                    title=dc.title,
                    description=dc.description,
                    evidence_refs=dc.evidence_refs,
                    hypothesis_id=dc.hypothesis_id,
                    impact=dc.impact,
                    reexecution_requested=dc.reexecution_requested,
                    reexecution_count=reexec_count,
                    resolution_status=final_status,
                    final_decision=final_decision,
                    resolved_at=datetime.now(timezone.utc) if final_status == "RESOLVED" else None,
                )
                self.db.add(c_row)
                conflict_rows.append(c_row)

            inv.conflict_count = len(conflict_rows)
            inv.unresolved_conflicts = sum(1 for c in conflict_rows if c.resolution_status != "RESOLVED")
            await self.db.flush()

            # ── PHASE 6C: INDEPENDENT VERIFICATION AUDIT + AGENT 4 ──
            ev_rows = (
                await self.db.execute(select(Evidence).where(Evidence.investigation_id == inv.id))
            ).scalars().all()
            ev_checks = [
                {**self.evidence_mgr.verify_row(er), "title": er.title, "rel_path": er.rel_path}
                for er in ev_rows
            ]
            ver_audit = run_independent_verification_audit(
                hypotheses=[
                    {
                        "code": h.code,
                        "title": h.title,
                        "status": h.status,
                        "evidence_matrix_row": h.evidence_matrix_row or {},
                    }
                    for h in hypothesis_rows
                ],
                probe_results=all_probe_results,
                conflicts=[
                    {"title": c.title, "type": c.conflict_type, "impact": c.impact, "resolution_status": c.resolution_status}
                    for c in conflict_rows
                ],
                evidence_integrity_checks=ev_checks,
                overlap_notes=overlap_notes,
            )
            inv.verification_audit = ver_audit

            ver_env = await run_verification_agent(
                self.provider,
                hypotheses=[
                    {
                        "code": h.code,
                        "title": h.title,
                        "status": h.status,
                        "supporting_evidence": h.supporting_evidence,
                        "contradicting_evidence": h.contradicting_evidence,
                        "decision_rationale": h.decision_rationale,
                    }
                    for h in hypothesis_rows
                ],
                probe_results=all_probe_results,
                conflicts=[
                    {"title": c.title, "type": c.conflict_type, "resolution_status": c.resolution_status, "final_decision": c.final_decision}
                    for c in conflict_rows
                ],
                reproduction_summary=f"Reproduced={inv.reproduced} ({inv.reproduction_failures}/{inv.reproduction_attempts}). {inv.observed_behavior}",
                verification_audit=ver_audit,
            )
            supported_h = next((h for h in hypothesis_rows if h.status == "SUPPORTED"), None)
            if supported_h:
                inv.supported_hypothesis_id = supported_h.id
            inv.diagnosis_summary = ver_env.output.get("diagnosis_summary") or ver_env.decision_summary
            await self._persist_agent(inv, ver_env, [f"conflict:{c.id[:8]}" for c in conflict_rows])
            await self._audit(inv, "verification_agent", inv.diagnosis_summary)

            # Separate observable functional defect from underlying root-cause certainty!
            top_src = source_snippets[0] if source_snippets else None
            any_user_prov = bool(inv.custom_probe_spec or inv.profile_id) and any(
                v != "ai_inferred" for v in auto_planned_provenance.values()
            ) if auto_planned_provenance else True
            # A reproducible business assertion failure grounded in a user-provided expectation
            # confirms an OBSERVABLE functional defect independently of root-cause certainty.
            finding_status = (
                "CONFIRMED" if (inv.reproduced and any_user_prov)
                else "SUSPECTED" if inv.reproduced
                else "INCONCLUSIVE"
            )
            root_cause_status = (
                "SUPPORTED_ROOT_CAUSE" if supported_h
                else "INCONCLUSIVE_ROOT_CAUSE" if inv.reproduced
                else "NOT_APPLICABLE"
            )
            self.db.add(Finding(
                investigation_id=inv.id,
                title=inv.title,
                source="multi_agent_investigation",
                severity="high" if finding_status == "CONFIRMED" else "medium",
                category=(supported_h.category if supported_h else "functional"),
                affected_target=(
                    next((r.get("endpoint") for r in repro_results if r.get("outcome") == "ASSERTION_FAILED"), None)
                    or (target_repro_ids[0] if target_repro_ids else "/")
                ),
                affected_file=(f"{top_src['file']}:{top_src['line_start']}" if top_src else None),
                observed_behavior=inv.observed_behavior or "See executed probe results.",
                expected_behavior=effective_expected_for_agents if not inv.expected_behavior else inv.expected_behavior,
                expected_provenance=("user_provided" if any_user_prov else "ai_inferred"),
                functional_impact=inv.diagnosis_summary or "Investigation completed.",
                reproduction_status="reproduced" if inv.reproduced else "not_reproduced",
                reproduction_count=inv.reproduction_failures,
                reproduction_total=inv.reproduction_attempts or 1,
                evidence_refs=["investigation_context.json", "openapi_discovery.json"],
                verification_status=finding_status,
                root_cause_status=root_cause_status,
            ))

            # Shut down primary sandbox before candidate evaluation
            await self._blocking(self.sandbox.cleanup)
            inv.sandbox_status = "CLEANED_UP"
            container_id = None

            # ── MULTI-COMMIT RECOVERY CANDIDATE EVALUATION & AGENT 5 ──
            regression_specs = [
                s for s in active_probes.values()
                if s.role in ("health", "reproduction", "regression")
            ]
            if inv.auto_evaluate_recovery and inv.reproduced and len(commits) >= 2 and regression_specs:
                await self._set_stage(
                    inv, InvestigationStatus.EVALUATING_RECOVERY, "recovery_agent",
                    f"Evaluating up to {min(len(commits) - 1, inv.max_recovery_candidates or 5)} previous Git commit(s)",
                    {"verification": "done", "recovery_eval": "in_progress"},
                )
                ancestors = commits[1:]
                rec_t0 = datetime.now(timezone.utc)
                evaluated, nearest_safe = await evaluate_multiple_candidates(
                    self.db,
                    investigation=inv,
                    source_repo_slug=inv.repo_slug,
                    current_commit=inv.current_commit_sha,
                    ancestor_commits=ancestors,
                    before_results=before_latest_by_probe,
                    control=self.control,
                    evidence_mgr=self.evidence_mgr,
                    regression_specs=regression_specs,
                    repro_probe_ids=target_repro_ids,
                    version_path=version_path,
                    max_candidates=inv.max_recovery_candidates or 5,
                    has_unresolved_conflicts=bool(ver_audit.get("has_material_unresolved_conflict")),
                    evidence_integrity_ok=bool(ver_audit.get("evidence_integrity_ok", True)),
                    min_independent_checks=1,
                )
                inv.recovery_verify_duration_ms = round(max(0.0, (datetime.now(timezone.utc) - rec_t0).total_seconds() * 1000.0), 1)
                primary_cand = nearest_safe or (evaluated[0] if evaluated else None)
                if primary_cand is not None:
                    rec_env = await run_recovery_agent(
                        self.provider,
                        current_commit=inv.current_commit_sha,
                        candidate_commit=primary_cand.candidate_commit_sha,
                        repro_fixed=primary_cand.repro_fixed,
                        health_ok=primary_cand.health_ok,
                        regression_passed=primary_cand.regression_passed,
                        regression_failed=primary_cand.regression_failed,
                        regression_total=primary_cand.regression_total,
                        new_regressions=primary_cand.new_regressions or [],
                    )
                    await self._persist_agent(inv, rec_env, [f"candidate:{c.candidate_short_sha}" for c in evaluated])
                    await self._audit(
                        inv, "recovery_agent",
                        f"Evaluated {len(evaluated)} ancestor commit(s). {rec_env.decision_summary}",
                    )

                now_end = datetime.now(timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now_end - active_t0).total_seconds() * 1000.0), 1)

                if nearest_safe is not None:
                    # Initialize isolated per-investigation managed deployment strictly at the faulty commit
                    # so human-approved rollback executes a genuine commit transition without touching legacy deploys.
                    try:
                        _, src_repo_path = self.git.resolve_source_path(inv.repo_slug)
                        if src_repo_path is not None and (src_repo_path / ".git").exists():
                            dep_info = await self._blocking(
                                self.git.initialize_managed_deployment,
                                inv.repo_slug,
                                inv.id,
                                src_repo_path,
                                inv.current_commit_sha,
                            )
                            await self._audit(
                                inv,
                                "managed_deploy",
                                f"Initialized isolated managed deployment at faulty commit {dep_info['head_commit'][:10]}",
                                details={"deploy_folder": Path(dep_info["deploy_path"]).name, "head_commit": dep_info["head_commit"]},
                            )
                    except Exception as derr:
                        logger.warning("Managed deployment pre-init warning for %s: %s", inv.id, derr)
                    inv.status = InvestigationStatus.AWAITING_APPROVAL
                    inv.recovery_status = RecoveryStatus.AWAITING_APPROVAL
                    inv.approval_wait_started_at = now_end
                    inv.current_action = f"Verified safe candidate {nearest_safe.candidate_short_sha} ({nearest_safe.candidate_tag or 'ancestor'}) awaiting approval"
                elif evaluated and any(c.status == RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE for c in evaluated):
                    inv.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                    inv.recovery_status = RecoveryStatus.INSUFFICIENT_REGRESSION_COVERAGE
                    inv.current_action = "Insufficient regression coverage — add independent regression checks before approving rollback"
                    inv.finished_at = now_end
                else:
                    inv.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                    inv.recovery_status = RecoveryStatus.ROLLBACK_BLOCKED
                    inv.current_action = f"All {len(evaluated)} evaluated candidate(s) blocked — human intervention required"
                    inv.finished_at = now_end
                await self._set_stage(inv, inv.status, None, inv.current_action, {"recovery_eval": "done"})
            else:
                if not inv.reproduced:
                    if not non_logic_res:
                        inv.analysis_scope = "tested_not_reproduced"
                    final_st = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED if non_logic_res else InvestigationStatus.COMPLETED
                    action_msg = (
                        "Investigation inconclusive — matching application probes required"
                        if non_logic_res
                        else "Incident tested with business probe(s) — did not reproduce"
                    )
                else:
                    final_st = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                    action_msg = "No eligible recovery candidates available"
                now_end = datetime.now(timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now_end - active_t0).total_seconds() * 1000.0), 1)
                inv.finished_at = now_end
                await self._set_stage(inv, final_st, None, action_msg, {"verification": "done", "recovery_eval": "skipped"})

        except InvestigationDeadlineExceeded as exc:
            now_end = datetime.now(timezone.utc)
            inv.status = InvestigationStatus.FAILED
            inv.error_message = f"Execution deadline exceeded: {exc}"
            if inv.started_at:
                st = inv.started_at if inv.started_at.tzinfo else inv.started_at.replace(tzinfo=timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now_end - st).total_seconds() * 1000.0), 1)
            inv.finished_at = now_end
            await self._audit(inv, "system", inv.error_message, level="ERROR")
            await self.db.commit()
        except InvestigationCancelled:
            now_end = datetime.now(timezone.utc)
            inv.status = InvestigationStatus.CANCELLED
            inv.error_message = "Cancelled by user"
            if inv.started_at:
                st = inv.started_at if inv.started_at.tzinfo else inv.started_at.replace(tzinfo=timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now_end - st).total_seconds() * 1000.0), 1)
            inv.finished_at = now_end
            await self._audit(inv, "system", "Investigation cancelled by user", level="WARN")
            await self.db.commit()
        except Exception as exc:
            now_end = datetime.now(timezone.utc)
            logger.exception("Investigation %s failed", inv.id)
            inv.status = InvestigationStatus.FAILED
            inv.error_message = str(exc)[:2000]
            if inv.started_at:
                st = inv.started_at if inv.started_at.tzinfo else inv.started_at.replace(tzinfo=timezone.utc)
                inv.active_duration_ms = round(max(0.0, (now_end - st).total_seconds() * 1000.0), 1)
            inv.finished_at = now_end
            await self._audit(inv, "system", f"Investigation failed: {exc}", level="ERROR")
            await self.db.commit()
        finally:
            if self.sandbox:
                try:
                    await self._blocking(self.sandbox.cleanup)
                    inv.sandbox_status = "CLEANED_UP"
                except Exception as cerr:
                    logger.warning("Sandbox cleanup error: %s", cerr)
            if workspace_path:
                try:
                    await self._blocking(self.git.cleanup_workspace, workspace_path)
                except Exception:
                    pass
            try:
                await self.db.commit()
            except Exception:
                pass
            await event_bus.publish(inv.id, "done", {"status": inv.status, "recovery_status": inv.recovery_status})
            controls.pop(inv.id, None)
