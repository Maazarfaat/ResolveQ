"""Host orchestration for sandboxed Playwright discovery & functional test execution (Iteration 1).

Adapted from TestQ discovery_service.py, playwright_runner.py, and api_tester.py.
Runs strictly inside ResolveQ-owned containers as non-root browser user 10002:10002
against loopback 127.0.0.1 only. Persists screenshots, console/network logs, and results
through ResolveQ's SHA-256 EvidenceManager.
"""
from __future__ import annotations

import base64
import json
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


async def run_sandbox_discovery(
    *,
    sandbox,
    container_id: str,
    base_url: str,
    investigation_id: str,
    evidence_mgr: EvidenceManager,
    blocking,
    limits: DiscoveryLimits | None = None,
) -> tuple[ApplicationMap, list[str]]:
    """Run bounded BFS browser discovery inside the container and persist verified artifacts."""
    session_id = uuid.uuid4().hex[:16]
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
        environment={"HOME": "/home/browser", "PYTHONNOUSERSITE": "1", "PLAYWRIGHT_BROWSERS_PATH": "/opt/testq/browsers"},
    )

    ev_ids: list[str] = []
    app_map = ApplicationMap(run_id=run_id, session_id=session_id, base_url=req.base_url, limits=lim, status="failed")
    try:
        raw = await blocking(sandbox.read_artifact, container_id, session_id, "result.json", lim.max_artifact_bytes)
        app_map = ApplicationMap.model_validate_json(raw)
    except Exception as exc:
        app_map.error = f"Discovery result unavailable: {redact(str(exc))}"

    # Persist artifacts (screenshots, console, network, application_map) with SHA-256 verification
    for art in app_map.artifacts:
        try:
            data = await blocking(sandbox.read_artifact, container_id, session_id, art.filename, lim.max_artifact_bytes)
            ev = await evidence_mgr.store_bytes(
                investigation_id,
                "browser_discovery",
                f"browser_{art.kind}",
                f"Browser {art.kind}: {art.filename}",
                "resolveq_browser",
                art.filename,
                data,
                media_type=art.media_type,
                metadata={"page_url": art.page_url},
            )
            ev_ids.append(ev.id)
        except Exception:
            continue

    map_ev = await evidence_mgr.store_json(
        investigation_id,
        "browser_discovery",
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
) -> list[dict[str, Any]]:
    """Execute generated UI & API tests inside the container as user 10002:10002."""
    run_id = investigation_id.replace("-", "")[:24]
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
                environment={"HOME": "/home/browser", "PYTHONNOUSERSITE": "1", "PLAYWRIGHT_BROWSERS_PATH": "/opt/testq/browsers"},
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

        ev_ids: list[str] = []
        for fn in res.evidence_files:
            if not (fn.endswith(".png") or fn.endswith(".json")):
                continue
            try:
                data = await blocking(sandbox.read_artifact, container_id, session_id, fn, 4 * 1024 * 1024)
                media = "image/png" if fn.endswith(".png") else "application/json"
                ev = await evidence_mgr.store_bytes(
                    investigation_id,
                    "functional_tests",
                    "test_screenshot" if fn.endswith(".png") else "test_artifact",
                    f"{parsed.id}: {fn}",
                    "resolveq_browser",
                    f"{parsed.id}_{fn}" if not fn.startswith(parsed.id) else fn,
                    data,
                    media_type=media,
                )
                ev_ids.append(ev.id)
            except Exception:
                continue

        results.append({
            **item,
            "result": res.model_dump(mode="json"),
            "evidence_ids": ev_ids,
        })
    return results
