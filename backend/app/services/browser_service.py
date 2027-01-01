"""Host orchestration for sandboxed Playwright discovery & functional test execution.

Runs strictly inside ResolveQ-owned containers as non-root browser user 10002:10002
against loopback 127.0.0.1 only. Persists screenshots, console/network logs, and results
through ResolveQ's SHA-256 EvidenceManager with full, collision-proof provenance so
candidate verification and post-recovery captures NEVER overwrite initial failure evidence.
"""
from __future__ import annotations

import base64
import json
import re
import shlex
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from app.services.evidence_manager import EvidenceManager
from resolveq_browser.policies import redact, same_origin
from resolveq_browser.schemas import ApplicationMap, DiscoveryLimits, DiscoveryRequest
from resolveq_browser.test_schemas import (
    APITestDefinition,
    TestExecutionResult,
    TestResultStatus,
    UITestDefinition,
)

_SAFE_SEG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _safe_seg(val: str | None, max_len: int = 16) -> str:
    if not val:
        return ""
    return _SAFE_SEG_RE.sub("-", str(val)).strip("-")[:max_len]


def _build_unique_artifact_name(
    *,
    phase: str,
    test_id: str,
    filename: str,
    execution_id: str | None = None,
    commit_sha: str | None = None,
    candidate_id: str | None = None,
) -> str:
    """Build a collision-proof filename scoped by phase, revision, candidate, and execution."""
    parts: list[str] = []
    if phase and phase != "functional_tests":
        parts.append(_safe_seg(phase, 14))
    if commit_sha:
        parts.append(_safe_seg(commit_sha[:8], 8))
    if candidate_id:
        parts.append(_safe_seg(candidate_id[:8], 8))
    if execution_id:
        parts.append(_safe_seg(execution_id, 10))
    tid = _safe_seg(test_id, 28)
    if tid and not filename.startswith(tid):
        parts.append(tid)
    clean_fn = re.sub(r"[^a-zA-Z0-9_.-]+", "_", filename)
    name = ("_".join(p for p in parts if p) + "_" + clean_fn) if parts else clean_fn
    if len(name) > 116:
        stem, dot, ext = name.rpartition(".")
        if dot:
            name = f"{stem[:110]}.{ext[:5]}"
        else:
            name = name[:116]
    return name


def _route_from_definition(item: dict[str, Any], defn: dict[str, Any]) -> str:
    if item.get("type") == "api":
        return str((defn.get("request") or {}).get("path") or "/")
    for step in (defn.get("steps") or []):
        if isinstance(step, dict) and step.get("action") == "goto" and step.get("target"):
            return str(step["target"])
    return "/"


async def run_sandbox_discovery(
    *,
    sandbox,
    container_id: str,
    base_url: str,
    investigation_id: str,
    evidence_mgr: EvidenceManager,
    blocking,
    limits: DiscoveryLimits | None = None,
    commit_sha: str | None = None,
    execution_id: str | None = None,
    execution_phase: str = "browser_discovery",
    candidate_id: str | None = None,
) -> tuple[ApplicationMap, list[str]]:
    """Run bounded BFS browser discovery inside the container and persist verified artifacts."""
    session_id = uuid.uuid4().hex[:16]
    exec_id = execution_id or session_id[:10]
    run_id = investigation_id.replace("-", "")[:24]
    lim = limits or DiscoveryLimits(max_pages=10, max_depth=2, discovery_timeout=45, trace_enabled=False)
    req = DiscoveryRequest(run_id=run_id, session_id=session_id, base_url=base_url, limits=lim)
    payload = base64.b64encode(req.model_dump_json().encode("utf-8")).decode("ascii")
    cmd = f"/opt/resolveq/venv/bin/python -I -m resolveq_browser.runner {shlex.quote(payload)}"

    await blocking(
        sandbox.execute,
        container_id,
        cmd,
        timeout=lim.discovery_timeout + 20,
        working_dir="/opt/resolveq",
        source="browser_discovery",
        user="10002:10002",
        environment={"HOME": "/home/browser", "PYTHONNOUSERSITE": "1", "PLAYWRIGHT_BROWSERS_PATH": "/opt/resolveq/browsers"},
    )

    ev_ids: list[str] = []
    app_map = ApplicationMap(run_id=run_id, session_id=session_id, base_url=req.base_url, limits=lim, status="failed")
    try:
        raw = await blocking(sandbox.read_artifact, container_id, session_id, "result.json", lim.max_artifact_bytes)
        app_map = ApplicationMap.model_validate_json(raw)
    except Exception as exc:
        app_map.error = f"Discovery result unavailable: {redact(str(exc))}"

    # Build URL -> PageRecord lookup so discovery screenshots store accurate HTTP status & navigation outcome
    pages_by_url: dict[str, Any] = {}
    for pg in app_map.pages:
        if pg.url:
            pages_by_url[pg.url] = pg
        if pg.final_url:
            pages_by_url[pg.final_url] = pg

    # Persist artifacts (screenshots, console, network, application_map) with SHA-256 verification
    for art in app_map.artifacts:
        try:
            data = await blocking(sandbox.read_artifact, container_id, session_id, art.filename, lim.max_artifact_bytes)
            pg_rec = pages_by_url.get(art.page_url or "")
            http_status = getattr(pg_rec, "status", None) if pg_rec is not None else None
            nav_status = getattr(pg_rec, "navigation", None) if pg_rec is not None else None
            shot_type = None
            test_result = None
            if art.kind == "screenshot":
                is_err = (http_status is not None and int(http_status) >= 400) or (nav_status in ("http_error", "failed", "timeout"))
                shot_type = "discovery_error" if is_err else "discovery_overview"
                test_result = "HTTP_ERROR" if (http_status is not None and int(http_status) >= 400) else (
                    "NAV_FAILED" if nav_status in ("failed", "timeout") else "OBSERVED"
                )
            ev = await evidence_mgr.store_bytes(
                investigation_id,
                execution_phase,
                f"browser_{art.kind}",
                f"Browser {art.kind}: {art.filename}" + (f" (HTTP {http_status})" if http_status is not None and int(http_status) >= 400 else ""),
                "resolveq_browser",
                art.filename,
                data,
                media_type=art.media_type,
                metadata={
                    "investigation_id": investigation_id,
                    "execution_id": exec_id,
                    "execution_phase": execution_phase,
                    "commit_sha": commit_sha,
                    "candidate_id": candidate_id,
                    "captured_at": datetime.now(timezone.utc).isoformat(),
                    "page_url": art.page_url,
                    "http_status": http_status,
                    "navigation": nav_status,
                    "test_result": test_result,
                    "screenshot_type": shot_type,
                    "original_filename": art.filename,
                },
            )
            ev_ids.append(ev.id)
        except Exception:
            continue

    map_ev = await evidence_mgr.store_json(
        investigation_id,
        execution_phase,
        "application_map",
        "Discovered Application Map",
        "resolveq_browser",
        "application_map.json",
        app_map.model_dump(mode="json"),
    )
    ev_ids.append(map_ev.id)
    return app_map, ev_ids


async def run_sandbox_functional_tests(
    *,
    sandbox,
    container_id: str,
    base_url: str,
    investigation_id: str,
    session_id: str,
    test_items: list[dict[str, Any]],
    evidence_mgr: EvidenceManager,
    blocking,
    timeout_sec: float = 25.0,
    phase: str = "functional_tests",
    execution_id: str | None = None,
    commit_sha: str | None = None,
    candidate_id: str | None = None,
    screenshot_type: str | None = None,
) -> list[dict[str, Any]]:
    """Execute generated UI & API tests inside the container as user 10002:10002.

    Uses collision-proof phase/revision/candidate/execution-scoped filenames and records
    complete provenance metadata on every screenshot artifact.
    """
    run_id = investigation_id.replace("-", "")[:24]
    exec_id = execution_id or uuid.uuid4().hex[:8]
    safe_phase = _safe_seg(phase or "functional_tests", 32) or "functional_tests"
    results: list[dict[str, Any]] = []

    for item in test_items:
        defn = item["definition"]
        is_api = item["type"] == "api"
        if is_api:
            parsed = APITestDefinition.model_validate(defn)
            if parsed.request.path.startswith(("http://", "https://", "//")):
                continue
            full = f"{base_url.rstrip('/')}/{parsed.request.path.lstrip('/')}"
            if not same_origin(full, base_url):
                continue
            module = "resolveq_browser.api_runner"
        else:
            parsed = UITestDefinition.model_validate(defn)
            module = "resolveq_browser.test_runner"

        payload_dict = {
            "base_url": base_url,
            "run_id": run_id,
            "session_id": session_id,
            "test_definition": parsed.model_dump(mode="json"),
            "output_dir": f"/discovery/{session_id}",
            "limits": {"test_timeout": timeout_sec, "action_timeout": 5.0, "navigation_timeout": 8.0},
        }
        payload_b64 = base64.b64encode(json.dumps(payload_dict).encode("utf-8")).decode("ascii")
        cmd = f"/opt/resolveq/venv/bin/python -I -m {module} {shlex.quote(payload_b64)}"

        t0 = time.monotonic()
        try:
            await blocking(
                sandbox.execute,
                container_id,
                cmd,
                timeout=timeout_sec + 15,
                working_dir="/opt/resolveq",
                source=f"func_{parsed.id}",
                user="10002:10002",
                environment={"HOME": "/home/browser", "PYTHONNOUSERSITE": "1", "PLAYWRIGHT_BROWSERS_PATH": "/opt/resolveq/browsers"},
            )
            raw = await blocking(sandbox.read_artifact, container_id, session_id, f"result_{parsed.id}.json", 4 * 1024 * 1024)
            res = TestExecutionResult.model_validate_json(raw)
        except Exception as exc:
            res = TestExecutionResult(
                test_id=parsed.id,
                run_id=run_id,
                status=TestResultStatus.ERROR,
                started_at=datetime.now(timezone.utc),
                finished_at=datetime.now(timezone.utc),
                duration_ms=round((time.monotonic() - t0) * 1000, 1),
                error=redact(str(exc)),
            )

        route = _route_from_definition(item, defn)
        result_status = str(getattr(res.status, "value", res.status) or "").upper()
        derived_shot_type = screenshot_type or (
            "post_recovery_verification" if safe_phase == "post_recovery"
            else "candidate_preview" if safe_phase == "candidate_verification"
            else "reproduction_capture" if safe_phase == "reproduction"
            else "failure_end_of_test" if result_status == "FAIL"
            else "automation_error_state" if result_status in ("ERROR", "TIMEOUT", "CANCELLED")
            else "test_end_of_test"
        )

        ev_ids: list[str] = []
        screenshot_evidence_id: str | None = None
        for fn in res.evidence_files:
            if not (fn.endswith(".png") or fn.endswith(".json")):
                continue
            try:
                data = await blocking(sandbox.read_artifact, container_id, session_id, fn, 4 * 1024 * 1024)
                is_png = fn.endswith(".png")
                media = "image/png" if is_png else "application/json"
                unique_fn = _build_unique_artifact_name(
                    phase=safe_phase,
                    test_id=parsed.id,
                    filename=fn,
                    execution_id=exec_id,
                    commit_sha=commit_sha,
                    candidate_id=candidate_id,
                )
                ev = await evidence_mgr.store_bytes(
                    investigation_id,
                    safe_phase,
                    "test_screenshot" if is_png else "test_artifact",
                    f"{parsed.id} [{safe_phase}]: {fn}",
                    "resolveq_browser",
                    unique_fn,
                    data,
                    media_type=media,
                    metadata={
                        "investigation_id": investigation_id,
                        "test_id": parsed.id,
                        "execution_id": exec_id,
                        "execution_phase": safe_phase,
                        "commit_sha": commit_sha,
                        "candidate_id": candidate_id,
                        "captured_at": datetime.now(timezone.utc).isoformat(),
                        "page_url": route,
                        "http_status": res.http_status,
                        "test_result": result_status,
                        "screenshot_type": derived_shot_type if is_png else None,
                        "original_filename": fn,
                    },
                )
                ev_ids.append(ev.id)
                if is_png and screenshot_evidence_id is None:
                    screenshot_evidence_id = ev.id
            except Exception:
                continue

        results.append({
            **item,
            "result": res.model_dump(mode="json"),
            "evidence_ids": ev_ids,
            "screenshot_evidence_id": screenshot_evidence_id,
            "execution_id": exec_id,
            "execution_phase": safe_phase,
            "commit_sha": commit_sha,
        })
    return results
