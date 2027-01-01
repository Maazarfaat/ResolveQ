"""Autonomous Repository Analysis pipeline (Iteration 1 — Mode A).

Ingests a public GitHub HTTPS URL or approved local repository (FULL Git history),
runs automatic inspection + read-only static analysis, launches a hardened isolated
Docker sandbox (Python-Browser / Node-Browser), performs browser discovery & OpenAPI
route discovery, generates & executes deterministic functional tests (UI + API),
persists unified Finding records & SHA-256 evidence, and cleans up safely.

NEVER claims a health-check-only run is a complete functional investigation.
NEVER injects demo_showcase or predefined demonstration tests.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import APP_ROOT, settings
from app.models.investigation import (
    AuditEvent,
    Finding,
    Investigation,
    InvestigationStatus,
    RecoveryStatus,
    TestResult,
)
from app.schemas.common import ProjectConfig, SandboxConfig
from app.services.api_discovery import discover_openapi_in_sandbox
from app.services.browser_service import run_sandbox_discovery, run_sandbox_functional_tests
from app.services.build_manager import BuildError, BuildManager
from app.services.deduplicator import deduplicate_findings
from app.services.event_bus import event_bus
from app.services.evidence_manager import EvidenceManager
from app.services.functional_test_generator import generate_functional_tests
from app.services.git_service import GitService
from app.services.health_checker import HealthChecker
from app.services.probe_engine import ensure_probe_script
from app.services.project_detector import detect_project
from app.services.repo_inspector import inspect_repository
from app.services.sandbox_manager import SandboxError, SandboxManager
from app.services.static_analyzer import analyze_repository_static
from app.worker.control import RunControl

logger = logging.getLogger("resolveq.repo_analysis")


def _select_sandbox_image(framework: str) -> tuple[str, bool]:
    """Select ResolveQ-owned hardened image and whether browser discovery is available."""
    if framework in ("nextjs", "vite-react", "express", "nodejs"):
        return settings.sandbox_node_image, True
    if framework in ("fastapi", "static-web"):
        return settings.sandbox_python_browser_image, True
    return settings.sandbox_python_image, False


class RepoAnalysisPipeline:
    def __init__(self, db: AsyncSession, control: RunControl | None = None):
        self.db = db
        self.control = control or RunControl(settings.investigation_timeout)
        self.evidence = EvidenceManager(db)
        self.git = GitService(control=self.control)
        self.sandbox: SandboxManager | None = None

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
            raise

    async def _emit(self, inv: Investigation, event_type: str, message: str, *, level: str = "INFO", details: dict | None = None) -> None:
        self.db.add(AuditEvent(
            investigation_id=inv.id,
            source="repo_analysis",
            level=level,
            event_type=event_type,
            message=message,
            details=details or {},
        ))
        await self.db.commit()
        sse_channel = "done" if event_type in ("analysis_completed", "analysis_failed") else "stage"
        await event_bus.publish(inv.id, sse_channel, {
            "type": event_type,
            "level": level,
            "status": inv.status,
            "message": message,
            "action": inv.current_action,
            "details": details or {},
        })

    async def run(self, inv: Investigation) -> Investigation:
        t0 = datetime.now(timezone.utc)
        t_mono = time.monotonic()
        stage_timings_ms: dict[str, float] = {}

        def _mark(key: str, start_m: float) -> float:
            ms = round(max(0.0, (time.monotonic() - start_m) * 1000.0), 1)
            stage_timings_ms[key] = ms
            return ms

        inv.started_at = t0
        inv.status = InvestigationStatus.INITIALIZING_SANDBOX
        inv.ai_status = "NOT_REQUIRED"
        inv.progress = {k: "pending" for k in ("clone", "inspect", "static", "sandbox", "discovery", "functional_tests", "findings")}
        inv.current_action = "Cloning repository with full Git history"
        await self.db.commit()

        workspace_path: Path | None = None
        container_id: str | None = None
        raw_findings: list[dict[str, Any]] = []
        active_stage = "clone"

        try:
            # 1. Full-history clone/copy into isolated workspace
            ts = time.monotonic()
            inv.progress = {**inv.progress, "clone": "in_progress"}
            target_key = (
                inv.source_url
                if (inv.source_url or "").startswith(("http://", "https://"))
                else inv.repo_slug
            )
            clone_info = await self._blocking(
                self.git.create_workspace_copy,
                target_key,
                target_name=f"ra-{inv.id[:12]}",
                branch=inv.selected_branch or None,
            )
            workspace_path = Path(clone_info["repo_path"])
            inv.source_url = clone_info.get("source_url") or inv.source_url
            inv.repository_identifier = clone_info.get("repository_identifier")
            inv.repository_owner = clone_info.get("repository_owner")
            inv.repository_name = clone_info.get("repository_name")
            inv.selected_branch = clone_info.get("selected_branch") or inv.selected_branch
            inv.branch = inv.selected_branch or "main"
            inv.current_commit_sha = clone_info.get("commit_sha")
            inv.commit_count = int(clone_info.get("commit_count") or 0)
            if clone_info.get("source_type") == "github":
                await self._blocking(self.git.save_immutable_snapshot, inv.repo_slug, workspace_path)
            _mark("clone_ms", ts)
            inv.progress = {**inv.progress, "clone": "done"}
            await self._emit(
                inv,
                "repository_cloned",
                f"Cloned {inv.repository_identifier} ({inv.branch} @ {(inv.current_commit_sha or '')[:8]}, {inv.commit_count} commits) in {stage_timings_ms['clone_ms']}ms",
                details={k: v for k, v in clone_info.items() if k != "commits"},
            )

            # 2. Automatic repository inspection
            active_stage = "inspect"
            ts = time.monotonic()
            inv.progress = {**inv.progress, "inspect": "in_progress"}
            inv.current_action = "Inspecting repository structure, languages, frameworks, and routes"
            summary = await self._blocking(inspect_repository, workspace_path, repo_meta=clone_info)
            inv.repo_summary = summary
            _mark("inspect_ms", ts)
            inv.progress = {**inv.progress, "inspect": "done"}
            await self.evidence.store_json(
                inv.id, "inspection", "repo_summary", "Repository Inspection Summary",
                "repo_inspector", "repo_summary.json", summary,
            )
            await self._emit(
                inv,
                "repository_inspected",
                f"Detected {', '.join(summary['frameworks']) or 'unknown stack'} — execution_support={summary['execution_support']} ({stage_timings_ms['inspect_ms']}ms)",
                details={"execution_support": summary["execution_support"], "frameworks": summary["frameworks"]},
            )

            # 3. Read-only static pattern scan (strictly separated from runtime bugs)
            active_stage = "static"
            ts = time.monotonic()
            inv.progress = {**inv.progress, "static": "in_progress"}
            inv.current_action = "Running read-only static code scan"
            static_res = await self._blocking(analyze_repository_static, workspace_path)
            inv.static_findings = static_res
            _mark("static_ms", ts)
            inv.progress = {**inv.progress, "static": "done"}
            for sf in static_res.get("findings", []):
                raw_findings.append({
                    "title": sf["title"],
                    "source": "static_analysis",
                    "severity": sf["severity"],
                    "category": sf["category"],
                    "affected_target": sf["file"],
                    "affected_file": sf["file"],
                    "observed_behavior": sf["message"],
                    "expected_behavior": "Follow secure coding and configuration best practices.",
                    "expected_provenance": "static_rule",
                    "functional_impact": "Static risk indicator (not a confirmed runtime failure).",
                    "reproduction_status": "static_only",
                    "evidence_refs": [],
                    "verification_status": "static_finding",
                })
            await self._emit(inv, "static_scan_done", static_res["summary"])

            # Handle unsupported / non-executable repositories honestly
            if summary["execution_support"] != "executably_supported" or not summary.get("project_config"):
                inv.analysis_scope = "static_only" if static_res.get("total", 0) > 0 else "unsupported"
                inv.scope_warning = summary.get("compatibility_note") or "Repository framework cannot be executed in the isolated sandbox."
                inv.clarification_prompt = "ResolveQ executes FastAPI, Express/Node.js, React+Vite, Next.js, and static HTML/CSS/JS repositories. Provide a supported layout or resolveq.json project_dir."
                inv.diagnosis_summary = f"Static inspection completed ({static_res.get('total', 0)} static finding(s)). Sandbox execution skipped: {inv.scope_warning}"
                inv.current_action = f"Static inspection completed. Sandbox execution skipped ({summary.get('execution_support')})."
                inv.ai_status = "NOT_REQUIRED"
                inv.progress = {**inv.progress, "sandbox": "skipped", "discovery": "skipped", "functional_tests": "skipped", "findings": "done"}
                inv.status = InvestigationStatus.COMPLETED
                inv.recovery_status = RecoveryStatus.NOT_REQUIRED
                inv.sandbox_status = "SKIPPED"
                await self._persist_findings(inv, raw_findings)
                return inv

            config = ProjectConfig.model_validate(summary["project_config"])
            image, browser_available = _select_sandbox_image(config.framework)
            inv.sandbox_image = image

            # 4. Create isolated Docker sandbox
            active_stage = "sandbox"
            ts_sb = time.monotonic()
            inv.progress = {**inv.progress, "sandbox": "in_progress"}
            inv.current_action = f"Starting isolated sandbox ({image})"
            self.sandbox = await self._blocking(SandboxManager, self.control, inv.id)
            if not await self._blocking(self.sandbox.image_exists, image):
                # Fall back to lightweight Python image for FastAPI if browser image unavailable
                if config.framework == "fastapi" and await self._blocking(self.sandbox.image_exists, settings.sandbox_python_image):
                    image = settings.sandbox_python_image
                    browser_available = False
                    inv.sandbox_image = image
                else:
                    raise SandboxError(f"Hardened sandbox image '{image}' is not available locally.")

            seccomp_path = None
            sp = (APP_ROOT / "backend" / settings.seccomp_browser_path).resolve()
            if browser_available and sp.is_file():
                seccomp_path = str(sp)

            info = await self._blocking(
                self.sandbox.create,
                SandboxConfig(
                    image=image,
                    cpu_limit=settings.docker_cpu_limit,
                    memory_limit="1536m" if browser_available else settings.docker_memory_limit,
                    pids_limit=512 if browser_available else settings.docker_pids_limit,
                    timeout=min(300.0, self.control.remaining),
                    browser_enabled=browser_available,
                    seccomp_profile=seccomp_path,
                ),
                workspace_path,
                role="analysis",
            )
            container_id = info["container_id"]
            inv.sandbox_container_id = container_id
            inv.sandbox_status = "RUNNING"
            _mark("sandbox_create_ms", ts_sb)
            await self._emit(inv, "sandbox_ready", f"Created hardened sandbox {info['short_id']} (browser={browser_available}, {stage_timings_ms['sandbox_create_ms']}ms)")

            # 5. Install dependencies & build inside sandbox (before disconnecting network)
            builder = BuildManager(self.sandbox)
            ts_inst = time.monotonic()
            inv.current_action = f"Preparing dependencies ({config.package_manager})"
            await self._blocking(builder.install_dependencies, container_id, config)
            _mark("install_deps_ms", ts_inst)
            await self._emit(inv, "deps_ready", f"Dependencies prepared ({config.package_manager}) in {stage_timings_ms['install_deps_ms']}ms")

            if config.build_command:
                ts_bld = time.monotonic()
                inv.current_action = f"Building application ({config.build_command})"
                await self._blocking(builder.build_project, container_id, config)
                _mark("build_ms", ts_bld)

            # Enforce loopback-only runtime isolation before executing untrusted app code
            await self._blocking(self.sandbox.restrict_network, container_id)
            ts_st = time.monotonic()
            inv.current_action = f"Starting {config.framework} server on 127.0.0.1:{config.expected_port}"
            exec_id = await self._blocking(builder.start_application, container_id, config)
            _mark("app_start_ms", ts_st)

            # Readiness probe (supports both /health JSON APIs and apps exposing only / or /openapi.json)
            ts_rd = time.monotonic()
            checker = HealthChecker(max_retries=30, retry_interval=0.6)
            health = await checker.check_sandbox(
                self.sandbox,
                container_id,
                config.expected_port,
                self.control,
                self._blocking,
                exec_id=exec_id,
                fallback_paths=("/", "/openapi.json"),
            )
            _mark("readiness_ms", ts_rd)

            if not health.is_healthy:
                logs = await self._blocking(self.sandbox.collect_logs, container_id)
                log_text = "\n".join(f"[{s}/{st}] {val[-800:]}" for s, st, val in logs[-4:])
                await self.evidence.store_text(
                    inv.id, "startup", "startup_logs", "Application Startup Logs",
                    "sandbox", "startup_logs.txt", log_text or (health.error or "No logs captured"),
                )
                raw_findings.append({
                    "title": f"Application failed to start ({config.framework})",
                    "source": "sandbox_startup",
                    "severity": "critical",
                    "category": "startup_failure",
                    "affected_target": f"127.0.0.1:{config.expected_port}",
                    "affected_file": (config.detected_files[0] if config.detected_files else None),
                    "observed_behavior": health.error or "Server did not become healthy before timeout.",
                    "expected_behavior": f"Application should listen and respond on port {config.expected_port}.",
                    "expected_provenance": "runtime_observation",
                    "functional_impact": "Application unavailable; browser and functional tests could not run.",
                    "reproduction_status": "reproduced",
                    "evidence_refs": ["startup_logs.txt"],
                    "verification_status": "verified",
                })
                inv.analysis_scope = "startup_failed"
                inv.scope_warning = "Application startup failed inside the sandbox; functional tests were skipped."
                inv.current_action = "Application startup failed inside sandbox. Functional tests skipped."
                inv.ai_status = "NOT_REQUIRED"
                inv.progress = {**inv.progress, "sandbox": "failed", "discovery": "skipped", "functional_tests": "skipped", "findings": "done"}
                inv.diagnosis_summary = f"Sandbox startup failed: {health.error or 'unhealthy'}."
                inv.status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                inv.sandbox_status = "FAILED"
                await self._persist_findings(inv, raw_findings)
                return inv

            inv.progress = {**inv.progress, "sandbox": "done"}
            await self._emit(inv, "application_ready", f"Application responding on 127.0.0.1:{config.expected_port}")

            # 6. OpenAPI discovery (FastAPI) + Browser discovery (when browser image is active)
            active_stage = "discovery"
            inv.progress = {**inv.progress, "discovery": "in_progress"}
            openapi_routes: list[dict[str, Any]] = []
            if config.framework == "fastapi":
                try:
                    ts_oa = time.monotonic()
                    await self._blocking(ensure_probe_script, self.sandbox, container_id)
                    oa = await self._blocking(discover_openapi_in_sandbox, self.sandbox, container_id, config.expected_port)
                    _mark("openapi_discovery_ms", ts_oa)
                    if oa.get("available"):
                        inv.discovered_routes = oa
                        openapi_routes = oa.get("routes", [])
                except Exception as exc:
                    logger.warning("OpenAPI discovery failed for %s: %s", inv.id, exc)

            base_url = f"http://127.0.0.1:{config.expected_port}"
            browser_ev_ids: list[str] = []
            app_map = None
            if browser_available:
                ts_bd = time.monotonic()
                inv.current_action = "Running headless Chromium discovery (pages, controls, console, network)"
                app_map, browser_ev_ids = await run_sandbox_discovery(
                    sandbox=self.sandbox,
                    container_id=container_id,
                    base_url=base_url,
                    investigation_id=inv.id,
                    evidence_mgr=self.evidence,
                    blocking=self._blocking,
                    commit_sha=inv.current_commit_sha,
                    execution_phase="browser_discovery",
                )
                _mark("browser_discovery_ms", ts_bd)
                inv.browser_map = app_map.model_dump(mode="json")
                inv.progress = {**inv.progress, "discovery": "done"}
                await self._emit(
                    inv,
                    "browser_discovery_done",
                    f"Discovered {len(app_map.pages)} page(s), {len(app_map.api_endpoints)} API call(s), {len(app_map.observations)} observation(s) in {stage_timings_ms['browser_discovery_ms']}ms",
                    details={"pages": len(app_map.pages), "observations": len(app_map.observations), "status": app_map.status},
                )

                # Turn browser observations into unified Findings while strictly distinguishing:
                # - Sandbox-blocked external resources (ERR_BLOCKED_BY_CLIENT / non-loopback CDN/fonts) -> SANDBOX_RESTRICTION
                # - Accepted JS dialogs (dialog_handled) -> EXPECTED_BEHAVIOUR / informational (never defect!)
                # - API-only FastAPI root 404 -> EXPECTED_BEHAVIOUR
                # - Real internal navigation errors / uncaught JS runtime errors -> CONFIRMED / SUSPECTED
                def _is_sandbox_blocked(msg: str) -> bool:
                    ml = (msg or "").lower()
                    return (
                        "err_blocked_by_client" in ml
                        or "blockedbyclient" in ml
                        or ("blocked " in ml and "127.0.0.1" not in ml)
                    )

                for obs in app_map.observations:
                    if obs.kind in ("dialog_handled",):
                        continue
                    if obs.kind == "external_blocked" or (
                        obs.kind in ("request_failed", "console_error") and _is_sandbox_blocked(obs.message)
                    ):
                        raw_findings.append({
                            "title": f"External resource blocked by sandbox isolation ({obs.kind})",
                            "source": "browser_discovery",
                            "severity": "low",
                            "category": "SANDBOX_RESTRICTION",
                            "affected_target": obs.page_url,
                            "affected_file": None,
                            "observed_behavior": obs.message[:400],
                            "expected_behavior": "External network requests are intentionally blocked inside the loopback-only sandbox.",
                            "expected_provenance": "runtime_observation",
                            "functional_impact": "Sandbox isolation restriction — NOT an application defect.",
                            "reproduction_status": "not_applicable",
                            "evidence_refs": browser_ev_ids[:2],
                            "verification_status": "SANDBOX_RESTRICTION",
                            "root_cause_status": "SANDBOX_RESTRICTION",
                        })
                        continue
                    if obs.kind in ("automation_dialog_limit",):
                        raw_findings.append({
                            "title": "Bounded JavaScript dialog limit reached during discovery",
                            "source": "browser_discovery",
                            "severity": "medium",
                            "category": "BROWSER_AUTOMATION_ERROR",
                            "affected_target": obs.page_url,
                            "affected_file": None,
                            "observed_behavior": obs.message[:400],
                            "expected_behavior": "Pages should not trigger unbounded repeated synchronous JS dialogs.",
                            "expected_provenance": "runtime_observation",
                            "functional_impact": "Repeated dialogs were dismissed safely after hitting the automation limit.",
                            "reproduction_status": "reproduced",
                            "evidence_refs": browser_ev_ids[:2],
                            "verification_status": "INCONCLUSIVE",
                            "root_cause_status": "BROWSER_AUTOMATION_ERROR",
                        })
                        continue
                    if obs.kind in ("console_error", "browser_error", "request_failed", "navigation_error"):
                        if obs.kind == "console_error" and "failed to load resource" in obs.message.lower() and _is_sandbox_blocked(obs.message):
                            continue
                        is_api_root_404 = (
                            config.framework == "fastapi"
                            and not any(r.get("path") == "/" for r in openapi_routes)
                            and obs.page_url.rstrip("/") == f"http://127.0.0.1:{config.expected_port}"
                            and "404" in obs.message
                        )
                        if is_api_root_404:
                            continue
                        from app.services.failure_taxonomy import classify_browser_failure as _cbf
                        ocat = _cbf(obs.message, obs_kind=obs.kind)
                        raw_findings.append({
                            "title": f"Browser {obs.kind.replace('_', ' ')} on {obs.page_url}",
                            "source": "browser_discovery",
                            "severity": "high" if ocat == "APPLICATION_DEFECT" else "medium",
                            "category": ocat,
                            "affected_target": obs.page_url,
                            "affected_file": None,
                            "observed_behavior": obs.message[:600],
                            "expected_behavior": "No unhandled browser errors, failed requests, or navigation errors.",
                            "expected_provenance": "runtime_observation",
                            "functional_impact": (
                                "Automation/navigation timeout prevented complete page inspection."
                                if ocat in ("NAVIGATION_TIMEOUT", "BROWSER_AUTOMATION_ERROR")
                                else "May degrade or break user flows on this route."
                            ),
                            "reproduction_status": "inconclusive" if ocat in ("NAVIGATION_TIMEOUT", "BROWSER_AUTOMATION_ERROR") else "reproduced",
                            "evidence_refs": browser_ev_ids[:3],
                            "verification_status": (
                                "CONFIRMED" if ocat == "APPLICATION_DEFECT" and obs.kind in ("navigation_error", "browser_error")
                                else "INCONCLUSIVE" if ocat in ("NAVIGATION_TIMEOUT", "BROWSER_AUTOMATION_ERROR")
                                else "SUSPECTED"
                            ),
                            "root_cause_status": ocat,
                        })
            else:
                inv.progress = {**inv.progress, "discovery": "done" if openapi_routes else "skipped"}

            # 7. Deterministic functional test generation & execution (strictly from discovered elements!)
            generated_tests = []
            test_exec_results: list[dict[str, Any]] = []
            has_root_route = (
                config.framework != "fastapi"
                or any(r.get("path") == "/" for r in openapi_routes)
            )
            if not has_root_route:
                raw_findings.append({
                    "title": "Root endpoint '/' is not defined (API-only service)",
                    "source": "openapi_discovery",
                    "severity": "low",
                    "category": "unconfigured_route",
                    "affected_target": "/",
                    "affected_file": None,
                    "observed_behavior": "No '/' route is declared in OpenAPI; API routes serve JSON directly.",
                    "expected_behavior": "No root HTML page is required unless documentation or UI navigation expects '/'.",
                    "expected_provenance": "schema_constraint",
                    "functional_impact": "Expected behavior for API-only services (not a defect).",
                    "reproduction_status": "not_applicable",
                    "evidence_refs": [],
                    "verification_status": "EXPECTED_BEHAVIOUR",
                })
            if app_map is not None and browser_available:
                active_stage = "functional_tests"
                ts_ft = time.monotonic()
                inv.progress = {**inv.progress, "functional_tests": "in_progress"}
                inv.current_action = "Generating and executing automated functional tests"
                generated_tests = generate_functional_tests(
                    app_map, extra_api_routes=openapi_routes, has_root_route=has_root_route
                )
                await self._emit(
                    inv,
                    "functional_tests_started",
                    f"Generated {len(generated_tests)} functional test(s) (pages, buttons, storage, images, layout, APIs); executing in isolated sandbox",
                    details={"test_count": len(generated_tests), "test_ids": [t["test_id"] for t in generated_tests]},
                )
                test_exec_results = await run_sandbox_functional_tests(
                    sandbox=self.sandbox,
                    container_id=container_id,
                    base_url=base_url,
                    investigation_id=inv.id,
                    session_id=app_map.session_id,
                    test_items=generated_tests,
                    evidence_mgr=self.evidence,
                    blocking=self._blocking,
                    phase="functional_tests",
                    commit_sha=inv.current_commit_sha,
                )
                _mark("functional_tests_ms", ts_ft)
                inv.progress = {**inv.progress, "functional_tests": "done"}
            else:
                inv.progress = {**inv.progress, "functional_tests": "skipped"}

            from app.services.failure_taxonomy import classify_browser_failure

            # Report broken local images discovered during crawl
            if app_map is not None:
                for pg in app_map.pages:
                    for im in (getattr(pg, "images", None) or []):
                        if im.broken and im.src and "127.0.0.1" in im.src:
                            raw_findings.append({
                                "title": f"Broken local image asset: {im.src}",
                                "source": "browser_discovery",
                                "severity": "medium",
                                "category": "APPLICATION_DEFECT",
                                "affected_target": im.src,
                                "affected_file": None,
                                "observed_behavior": f"Image failed to load (naturalWidth={im.natural_width}, alt='{im.alt}').",
                                "expected_behavior": "Local image assets should load with non-zero dimensions.",
                                "expected_provenance": "dom_observation",
                                "functional_impact": "Missing or broken visual asset on page.",
                                "reproduction_status": "reproduced",
                                "evidence_refs": browser_ev_ids[:2],
                                "verification_status": "CONFIRMED",
                                "root_cause_status": "APPLICATION_DEFECT",
                            })

            for tr in test_exec_results:
                res = tr["result"]
                passed = str(res["status"]).upper() == "PASS"
                err_txt = res.get("error") or ""
                is_smoke = bool(tr.get("smoke_only"))
                is_img_probe = tr["test_id"] == "UI-IMG-001"
                fcat = None if passed else classify_browser_failure(err_txt)
                # Image interaction smoke probes that didn't toggle src are NOT defects — log as unverified observation!
                if not passed and is_img_probe and "image_src_changed" in err_txt.lower():
                    fcat = "INCONCLUSIVE"
                self.db.add(TestResult(
                    investigation_id=inv.id,
                    phase="functional_test",
                    probe_id=tr["test_id"],
                    name=tr["title"],
                    status="PASS" if passed else "FAIL",
                    outcome="PASS" if passed else (
                        "INCONCLUSIVE" if (is_smoke and is_img_probe) else
                        "TIMEOUT" if fcat == "NAVIGATION_TIMEOUT" else "ASSERTION_FAILED"
                    ),
                    commit_sha=inv.current_commit_sha,
                    http_method=tr["definition"].get("request", {}).get("method", "UI"),
                    endpoint=(tr["definition"].get("request", {}).get("path") or
                              next((s.get("target") for s in tr["definition"].get("steps", []) if s.get("action") == "goto"), "/")),
                    expected_summary=f"provenance={tr['expected_provenance']}" + (" [smoke-only]" if is_smoke else ""),
                    actual_summary=err_txt or f"status={res['status']}",
                    assertion_details=res.get("assertions", []),
                    duration_ms=float(res.get("duration_ms") or 0.0),
                    evidence_id=tr.get("screenshot_evidence_id"),
                ))
                if not passed:
                    if is_smoke and is_img_probe and "image_src_changed" in err_txt.lower():
                        # Image simply isn't an interactive toggle — honest non-defect observation
                        continue
                    is_app_defect = (fcat == "APPLICATION_DEFECT") and (not is_smoke)
                    raw_findings.append({
                        "title": f"Failed test: {tr['title']}",
                        "source": "browser_functional_test" if tr["type"] == "ui" else "api_test",
                        "severity": "high" if (is_app_defect and tr["priority"] in ("critical", "high")) else "medium",
                        "category": fcat or tr["type"],
                        "affected_target": (tr["definition"].get("request", {}).get("path") or
                                            next((s.get("target") for s in tr["definition"].get("steps", []) if s.get("action") == "goto"), "/")),
                        "affected_file": None,
                        "observed_behavior": err_txt or f"Test finished with status={res['status']}",
                        "expected_behavior": tr["title"],
                        "expected_provenance": tr["expected_provenance"],
                        "functional_impact": (
                            "Browser automation or timeout prevented verification (NOT confirmed as an app defect)."
                            if fcat in ("BROWSER_AUTOMATION_ERROR", "NAVIGATION_TIMEOUT")
                            else "Discovered functional flow failed inside isolated sandbox."
                        ),
                        "reproduction_status": "inconclusive" if fcat in ("BROWSER_AUTOMATION_ERROR", "NAVIGATION_TIMEOUT") else "reproduced",
                        "evidence_refs": tr.get("evidence_ids", []),
                        "verification_status": (
                            "CONFIRMED" if (is_app_defect and tr["expected_provenance"] in ("http_specification", "dom_observation", "runtime_observation", "user_provided", "existing_test", "documented_requirement"))
                            else "INCONCLUSIVE" if fcat in ("BROWSER_AUTOMATION_ERROR", "NAVIGATION_TIMEOUT")
                            else "SUSPECTED"
                        ),
                        "root_cause_status": fcat,
                    })

            # 8. Honesty guard: prevent misleading health-check-only completion claims (Section 10!)
            non_health_tests = [
                tr for tr in test_exec_results
                if tr["type"] == "ui" or (
                    tr["type"] == "api" and tr["definition"].get("request", {}).get("path") not in ("/health", "/api/health")
                )
            ]
            if not non_health_tests:
                inv.analysis_scope = "limited_health_only"
                inv.scope_warning = (
                    "Limited investigation: only health checks were executed. No business API endpoints or UI functional flows "
                    "were verified, so this run cannot establish that the application is bug-free."
                )
                inv.clarification_prompt = (
                    "Describe the specific workflow, endpoint, or expected behavior you want ResolveQ to test "
                    "(for example: 'POST /orders with quantity -1 should return HTTP 400')."
                )
            else:
                inv.analysis_scope = "full"

            # 8b. Unified Mode A -> Complete 5-agent lifecycle + Browser Recovery Evaluation!
            confirmed_defects = [f for f in raw_findings if f.get("verification_status") == "CONFIRMED"]
            failed_exec_items = [tr for tr in test_exec_results if str(tr["result"]["status"]).upper() != "PASS"]
            recovery_status_final = RecoveryStatus.NOT_REQUIRED
            recovery_note = ""
            final_inv_status = InvestigationStatus.COMPLETED

            if confirmed_defects and workspace_path:
                ts_ag = time.monotonic()
                try:
                    from app.agents.hypothesis_agent import run_hypothesis_agent
                    from app.agents.recovery_agent import run_recovery_agent
                    from app.agents.verification_agent import run_verification_agent
                    from app.ai import get_ai_provider
                    from app.models.investigation import AgentExecution, Hypothesis
                    from app.services.browser_recovery import evaluate_browser_recovery_candidates
                    from app.services.source_code_inspector import extract_source_snippets

                    # Independent reproduction attempt in a fresh browser context for failing tests
                    repro_test_ids: list[str] = []
                    repro_attempts = 0
                    repro_failures = 0
                    repro_dur_ms = 0.0
                    if failed_exec_items and container_id and browser_available and app_map is not None:
                        ts_rep = time.monotonic()
                        repro_attempts = len(failed_exec_items)
                        replay_out = await run_sandbox_functional_tests(
                            sandbox=self.sandbox,
                            container_id=container_id,
                            base_url=base_url,
                            investigation_id=inv.id,
                            session_id=f"{app_map.session_id}-repro",
                            test_items=[
                                {k: v for k, v in it.items() if k not in ("result", "evidence_ids", "screenshot_evidence_id")}
                                for it in failed_exec_items[:4]
                            ],
                            evidence_mgr=self.evidence,
                            blocking=self._blocking,
                            phase="reproduction",
                            commit_sha=inv.current_commit_sha,
                            screenshot_type="reproduction_capture",
                        )
                        repro_dur_ms = round(max(0.0, (time.monotonic() - ts_rep) * 1000.0), 1)
                        for rp in replay_out:
                            if str(rp["result"]["status"]).upper() != "PASS":
                                repro_failures += 1
                                repro_test_ids.append(str(rp["test_id"]))
                    inv.reproduction_attempts = repro_attempts
                    inv.reproduction_failures = repro_failures
                    inv.reproduced = repro_failures > 0

                    snippets = await self._blocking(
                        extract_source_snippets,
                        workspace_path,
                        query_text=" ".join(f["title"] + " " + f["observed_behavior"] for f in confirmed_defects[:3]),
                        target_paths=[f["affected_target"] for f in confirmed_defects[:4]],
                    )
                    prov = get_ai_provider() if settings.ai_enabled else None

                    # Agent 1 — Reproduction Agent (grounded directly in fresh-context browser/API reproduction)
                    self.db.add(AgentExecution(
                        investigation_id=inv.id,
                        agent_name="reproduction_agent",
                        agent_role="Incident Reproduction Coordinator",
                        status="COMPLETED",
                        model_used="deterministic-browser-runner",
                        used_real_llm=False,
                        permitted_tools=["resolveq_browser.runner", "resolveq_browser.test_runner"],
                        output_payload={
                            "reproduced": inv.reproduced,
                            "reproduction_failures": repro_failures,
                            "reproduction_attempts": repro_attempts,
                            "repro_test_ids": repro_test_ids,
                            "confirmed_defects": [f["title"] for f in confirmed_defects[:5]],
                            "evidence_count": len(browser_ev_ids),
                        },
                        decision_summary=(
                            f"Reproduced {repro_failures}/{repro_attempts} failing check(s) in fresh browser context(s)."
                            if repro_attempts > 0
                            else f"Observed {len(confirmed_defects)} discovery finding(s); no executable failing UI/API test reproduced it."
                        ),
                        evidence_references=browser_ev_ids[:5],
                        duration_ms=repro_dur_ms,
                    ))
                    h_env = await run_hypothesis_agent(
                        prov,
                        incident_description="; ".join(f["title"] for f in confirmed_defects[:3]),
                        expected_behavior="Discovered routes and browser views load without runtime/navigation errors.",
                        available_probes={},
                        discovered_routes=openapi_routes,
                        repro_results=[
                            {"probe_id": f["source"], "outcome": "ASSERTION_FAILED", "http_status": None, "endpoint": f["affected_target"], "actual_summary": f["observed_behavior"][:200]}
                            for f in confirmed_defects[:4]
                        ],
                        diff_summary="",
                        runtime_logs=[],
                        source_snippets=snippets,
                        browser_observations=[{"title": f["title"], "target": f["affected_target"]} for f in confirmed_defects[:5]],
                    )
                    self.db.add(AgentExecution(
                        investigation_id=inv.id,
                        agent_name=h_env.agent_name,
                        agent_role=h_env.agent_role,
                        status=h_env.status,
                        model_used=h_env.model_used,
                        used_real_llm=h_env.used_real_llm,
                        permitted_tools=h_env.permitted_tools,
                        output_payload=h_env.output,
                        decision_summary=h_env.decision_summary,
                        duration_ms=h_env.duration_ms,
                        prompt_tokens=h_env.prompt_tokens,
                        output_tokens=h_env.output_tokens,
                    ))
                    hyp_rows: list[Hypothesis] = []
                    for i, h_item in enumerate(h_env.output.get("hypotheses", [])[:4], start=1):
                        hr = Hypothesis(
                            investigation_id=inv.id,
                            code=f"H{i}",
                            title=h_item["title"],
                            causal_claim=h_item.get("causal_claim") or h_item["title"],
                            predicted_behavior=h_item.get("predicted_behavior") or h_item["explanation"],
                            explanation=h_item["explanation"],
                            category=h_item.get("category", "functional"),
                            status="PROPOSED",
                            supporting_evidence=[],
                            contradicting_evidence=[],
                            required_experiments=[],
                            status_history=[],
                        )
                        self.db.add(hr)
                        hyp_rows.append(hr)
                    await self.db.flush()

                    # Agent 3 — Experiment Agent (grounded in executed automated UI/API test suite)
                    passed_c = sum(1 for tr in test_exec_results if str(tr["result"]["status"]).upper() == "PASS")
                    failed_c = len(test_exec_results) - passed_c
                    self.db.add(AgentExecution(
                        investigation_id=inv.id,
                        agent_name="experiment_agent",
                        agent_role="Diagnostic Experiment Executor",
                        status="COMPLETED",
                        model_used="deterministic-test-suite",
                        used_real_llm=False,
                        permitted_tools=["resolveq_browser.test_runner", "resolveq_browser.api_runner"],
                        output_payload={
                            "tests_executed": len(test_exec_results),
                            "tests_passed": passed_c,
                            "tests_failed": failed_c,
                        },
                        decision_summary=f"Executed {len(test_exec_results)} discovered UI/API functional check(s) ({passed_c} passed, {failed_c} failed).",
                        evidence_references=browser_ev_ids[:5],
                        duration_ms=round(float(stage_timings_ms.get("functional_tests_ms") or 0.0), 1),
                    ))

                    # Agent 4 — Verification Agent (independent verdict grounded in executed findings)
                    v_env = await run_verification_agent(
                        prov,
                        hypotheses=[
                            {"code": h.code, "title": h.title, "status": h.status, "supporting_count": 0, "contradicting_count": 0, "rationale": h.explanation[:200]}
                            for h in hyp_rows
                        ],
                        probe_results=[
                            {"probe_id": tr["test_id"], "outcome": "PASS" if str(tr["result"]["status"]).upper() == "PASS" else "ASSERTION_FAILED", "actual_summary": tr["result"].get("error") or tr["result"]["status"]}
                            for tr in test_exec_results[:8]
                        ],
                        conflicts=[],
                        reproduction_summary=f"Reproduced {repro_failures}/{repro_attempts} failing browser/API check(s) in isolated fresh contexts.",
                    )
                    self.db.add(AgentExecution(
                        investigation_id=inv.id,
                        agent_name=v_env.agent_name,
                        agent_role=v_env.agent_role,
                        status=v_env.status,
                        model_used=v_env.model_used,
                        used_real_llm=v_env.used_real_llm,
                        permitted_tools=v_env.permitted_tools,
                        output_payload=v_env.output,
                        decision_summary=v_env.decision_summary,
                        duration_ms=v_env.duration_ms,
                        prompt_tokens=v_env.prompt_tokens,
                        output_tokens=v_env.output_tokens,
                    ))

                    # Clean primary sandbox before launching candidate browser containers
                    if self.sandbox and container_id:
                        ts_cl = time.monotonic()
                        try:
                            await self._blocking(self.sandbox.destroy, container_id)
                        except Exception:
                            pass
                        container_id = None
                        inv.sandbox_status = "CLEANED"
                        _mark("cleanup_ms", ts_cl)

                    # Agent 5 — Unified Recovery Candidate Evaluation (immutable local snapshots + frozen browser tests!)
                    commits_list = clone_info.get("commits") or []
                    if not inv.reproduced or not repro_test_ids:
                        recovery_status_final = RecoveryStatus.INSUFFICIENT_EVIDENCE
                        recovery_note = "Confirmed discovery finding(s) could not be independently reproduced via executable browser/API checks."
                        final_inv_status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                        self.db.add(AgentExecution(
                            investigation_id=inv.id,
                            agent_name="recovery_agent",
                            agent_role="Verified Rollback Coordinator",
                            status="SKIPPED",
                            model_used="none",
                            used_real_llm=False,
                            permitted_tools=[],
                            output_payload={"reason": recovery_note},
                            decision_summary=f"SKIPPED ({recovery_status_final}): {recovery_note}",
                        ))
                    elif len(commits_list) < 2:
                        recovery_status_final = RecoveryStatus.RECOVERY_UNSUPPORTED
                        recovery_note = f"Repository has only {len(commits_list)} commit(s) in local history; no previous revision exists to evaluate."
                        final_inv_status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                        self.db.add(AgentExecution(
                            investigation_id=inv.id,
                            agent_name="recovery_agent",
                            agent_role="Verified Rollback Coordinator",
                            status="SKIPPED",
                            model_used="none",
                            used_real_llm=False,
                            permitted_tools=[],
                            output_payload={"reason": recovery_note},
                            decision_summary=f"SKIPPED ({recovery_status_final}): {recovery_note}",
                        ))
                    else:
                        frozen_tests = [
                            {k: v for k, v in tr.items() if k not in ("result", "evidence_ids")}
                            for tr in test_exec_results
                        ]
                        inv.custom_probe_spec = {"browser_tests": frozen_tests, "repro_test_ids": repro_test_ids}
                        before_results = {
                            str(tr["test_id"]): {
                                "probe_id": str(tr["test_id"]),
                                "name": tr.get("title") or str(tr["test_id"]),
                                "status": "PASS" if str(tr["result"]["status"]).upper() == "PASS" else "FAIL",
                                "outcome": "PASS" if str(tr["result"]["status"]).upper() == "PASS" else "ASSERTION_FAILED",
                                "http_status": 200 if str(tr["result"]["status"]).upper() == "PASS" else None,
                                "actual_summary": tr["result"].get("error") or f"status={tr['result']['status']}",
                            }
                            for tr in test_exec_results
                        }
                        rec_t0 = time.monotonic()
                        evaluated, nearest_safe = await evaluate_browser_recovery_candidates(
                            self.db,
                            investigation=inv,
                            source_repo_slug=inv.repo_slug,
                            current_commit=inv.current_commit_sha,
                            ancestor_commits=commits_list[1:],
                            before_results=before_results,
                            control=self.control,
                            evidence_mgr=self.evidence,
                            browser_tests=frozen_tests,
                            repro_test_ids=repro_test_ids,
                            max_candidates=inv.max_recovery_candidates or 5,
                            min_independent_checks=1,
                        )
                        inv.recovery_verify_duration_ms = round((time.monotonic() - rec_t0) * 1000.0, 1)
                        primary_cand = nearest_safe or (evaluated[0] if evaluated else None)
                        if primary_cand is not None:
                            rec_env = await run_recovery_agent(
                                prov,
                                current_commit=inv.current_commit_sha,
                                candidate_commit=primary_cand.candidate_commit_sha,
                                repro_fixed=primary_cand.repro_fixed,
                                health_ok=primary_cand.health_ok,
                                regression_passed=primary_cand.regression_passed,
                                regression_failed=primary_cand.regression_failed,
                                regression_total=primary_cand.regression_total,
                                new_regressions=primary_cand.new_regressions or [],
                            )
                            self.db.add(AgentExecution(
                                investigation_id=inv.id,
                                agent_name=rec_env.agent_name,
                                agent_role=rec_env.agent_role,
                                status=rec_env.status,
                                model_used=rec_env.model_used,
                                used_real_llm=rec_env.used_real_llm,
                                permitted_tools=rec_env.permitted_tools,
                                output_payload=rec_env.output,
                                decision_summary=rec_env.decision_summary,
                                duration_ms=rec_env.duration_ms,
                                prompt_tokens=rec_env.prompt_tokens,
                                output_tokens=rec_env.output_tokens,
                            ))
                        recovery_status_final = inv.recovery_status
                        if nearest_safe is not None:
                            # Initialize isolated per-investigation managed deployment strictly at faulty commit
                            try:
                                _, snap_src = self.git.resolve_source_path(inv.repo_slug)
                                if snap_src is not None and (snap_src / ".git").exists():
                                    dep_info = await self._blocking(
                                        self.git.initialize_managed_deployment,
                                        inv.repo_slug,
                                        inv.id,
                                        snap_src,
                                        inv.current_commit_sha,
                                    )
                                    await self._emit(
                                        inv,
                                        "managed_deploy_init",
                                        f"Initialized isolated managed deployment at faulty commit {dep_info['head_commit'][:10]}",
                                    )
                            except Exception as derr:
                                logger.warning("Mode A managed deploy init warning: %s", derr)
                            final_inv_status = InvestigationStatus.AWAITING_APPROVAL
                            inv.approval_wait_started_at = datetime.now(timezone.utc)
                            recovery_note = f"Verified safe candidate {nearest_safe.candidate_short_sha} awaiting explicit human approval."
                        else:
                            final_inv_status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
                            recovery_note = (
                                primary_cand.block_reason
                                if primary_cand and primary_cand.block_reason
                                else f"Evaluated {len(evaluated)} ancestor commit(s); none qualified for safe recovery."
                            )

                    await self.db.flush()
                    inv.ai_status = "REAL_OLLAMA_ACTIVE" if (h_env.used_real_llm or v_env.used_real_llm) else "DEGRADED"
                    inv.ai_inference_duration_ms = round((h_env.duration_ms or 0.0) + (v_env.duration_ms or 0.0), 1)
                    _mark("agent_handoff_ms", ts_ag)
                    await self._emit(inv, "agent_handoff", f"Completed unified Mode A 5-agent investigation & recovery check (status={recovery_status_final}).")
                except Exception as exc:
                    logger.warning("Mode A agent handoff warning: %s", exc)
                    recovery_status_final = RecoveryStatus.INSUFFICIENT_EVIDENCE
                    recovery_note = f"Recovery evaluation could not complete: {exc}"
                    final_inv_status = InvestigationStatus.HUMAN_INTERVENTION_REQUIRED
            else:
                inv.ai_status = "NOT_REQUIRED"
                inv.ai_inference_duration_ms = 0.0

            # 9. Persist unified deduplicated findings & stage timing evidence
            active_stage = "findings"
            ts_ev = time.monotonic()
            await self._persist_findings(inv, raw_findings)

            # Destroy sandbox before emitting terminal status so observers immediately see CLEANED
            if self.sandbox and container_id:
                ts_cl = time.monotonic()
                try:
                    await self._blocking(self.sandbox.destroy, container_id)
                except Exception:
                    pass
                container_id = None
                inv.sandbox_status = "CLEANED"
                _mark("cleanup_ms", ts_cl)

            _mark("evidence_finalize_ms", ts_ev)
            stage_timings_ms["total_ms"] = round(max(0.0, (time.monotonic() - t_mono) * 1000.0), 1)
            await self.evidence.store_json(
                inv.id, "timing", "stage_timings", "Per-Stage Execution Timing Breakdown",
                "repo_analysis", "stage_timings.json", stage_timings_ms,
            )
            inv.progress = {**inv.progress, "findings": "done"}

            passed_cnt = sum(1 for tr in test_exec_results if str(tr["result"]["status"]).upper() == "PASS")
            failed_cnt = len(test_exec_results) - passed_cnt
            confirmed_cnt = len(confirmed_defects)
            if confirmed_cnt == 0:
                test_word = "test" if passed_cnt == 1 else "tests"
                inv.current_action = (
                    f"Repository analysis completed. {passed_cnt} {test_word} passed. No confirmed defects detected."
                    if test_exec_results
                    else "Repository analysis completed. No confirmed defects detected."
                )
            elif recovery_status_final == RecoveryStatus.AWAITING_APPROVAL:
                inv.current_action = recovery_note
            else:
                defect_word = "defect" if confirmed_cnt == 1 else "defects"
                inv.current_action = (
                    f"Repository analysis finished ({passed_cnt} passed, {failed_cnt} failed; {confirmed_cnt} confirmed {defect_word}). "
                    f"Recovery: {recovery_status_final}."
                )
            inv.diagnosis_summary = (
                f"Repository analysis ({config.framework}): executed {len(test_exec_results)} automated test(s) "
                f"({passed_cnt} passed, {failed_cnt} failed); recorded {len(raw_findings)} finding(s) incl. "
                f"{static_res.get('total', 0)} static indicator(s)."
                + (f" Recovery status: {recovery_status_final} — {recovery_note}" if recovery_note else "")
                + (f" WARNING: {inv.scope_warning}" if inv.scope_warning else "")
            )
            inv.status = final_inv_status
            inv.recovery_status = recovery_status_final
            await self._emit(inv, "analysis_completed", inv.current_action, details={"stage_timings_ms": stage_timings_ms})
            return inv

        except BuildError as exc:
            inv.status = InvestigationStatus.FAILED
            inv.ai_status = "NOT_REQUIRED"
            inv.progress = {**inv.progress, active_stage: "failed"}
            inv.current_action = f"Repository analysis failed during {exc.stage} stage."
            inv.error_message = str(exc)
            inv.analysis_scope = "startup_failed"
            inv.scope_warning = f"Build/install failed at stage '{exc.stage}'."
            inv.sandbox_status = "FAILED"
            await self._persist_findings(inv, raw_findings + [{
                "title": f"Dependency/build failure ({exc.stage})",
                "source": "sandbox_build",
                "severity": "critical",
                "category": "build_failure",
                "affected_target": exc.stage,
                "affected_file": None,
                "observed_behavior": str(exc)[:1000],
                "expected_behavior": "Application dependencies install and build cleanly inside sandbox.",
                "expected_provenance": "runtime_observation",
                "functional_impact": "Application could not be built or started.",
                "reproduction_status": "reproduced",
                "evidence_refs": [],
                "verification_status": "CONFIRMED",
            }])
            await self._emit(inv, "analysis_failed", str(exc), level="ERROR")
            return inv
        except Exception as exc:
            logger.exception("RepoAnalysisPipeline failed for %s", inv.id)
            inv.status = InvestigationStatus.FAILED
            inv.ai_status = "NOT_REQUIRED"
            inv.progress = {**inv.progress, active_stage: "failed"}
            inv.current_action = f"Repository analysis failed at '{active_stage}' stage."
            inv.error_message = str(exc)
            inv.sandbox_status = "FAILED" if container_id else "NOT_STARTED"
            await self._emit(inv, "analysis_failed", str(exc), level="ERROR")
            return inv
        finally:
            if self.sandbox and container_id:
                try:
                    await self._blocking(self.sandbox.destroy, container_id)
                except Exception:
                    pass
                inv.sandbox_status = "FAILED_CLEANED" if inv.sandbox_status == "FAILED" else "CLEANED"
            if workspace_path:
                try:
                    await self._blocking(self.git.cleanup_workspace, workspace_path)
                except Exception:
                    pass
            fin = datetime.now(timezone.utc)
            inv.finished_at = fin
            inv.active_duration_ms = round(max(0.0, (fin - t0).total_seconds() * 1000.0), 1)
            await self.db.commit()

    async def _persist_findings(self, inv: Investigation, raw_findings: list[dict[str, Any]]) -> None:
        deduped = deduplicate_findings(raw_findings)
        for item in deduped:
            self.db.add(Finding(
                investigation_id=inv.id,
                title=str(item.get("title") or "Finding")[:250],
                source=str(item.get("source") or "unknown"),
                severity=str(item.get("severity") or "medium"),
                category=str(item.get("category") or "functional"),
                affected_target=str(item.get("affected_target") or "/")[:300],
                affected_file=item.get("affected_file"),
                observed_behavior=str(item.get("observed_behavior") or ""),
                expected_behavior=str(item.get("expected_behavior") or ""),
                expected_provenance=str(item.get("expected_provenance") or "runtime_observation"),
                functional_impact=str(item.get("functional_impact") or "Review recommended")[:200],
                reproduction_status=str(item.get("reproduction_status") or "inconclusive"),
                reproduction_count=int(item.get("reproduction_count") or 1),
                reproduction_total=int(item.get("reproduction_total") or 1),
                evidence_refs=list(item.get("evidence_refs") or []),
                verification_status=str(item.get("verification_status") or "unverified"),
                signature=item.get("signature"),
                test_count=int(item.get("test_count") or 1),
            ))
        await self.db.commit()
