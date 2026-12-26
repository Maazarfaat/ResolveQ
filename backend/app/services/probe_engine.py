"""Application-independent declarative HTTP probe engine for ResolveQ (Phase 5A/5B).

SECURITY INVARIANTS:
- Probes are pure validated JSON data (method, relative path, body, query, assertions).
- Zero arbitrary AI-generated Python, JavaScript, shell commands, or eval expressions.
- All requests execute strictly against loopback 127.0.0.1 inside the network-isolated
  Docker sandbox via a single static ResolveQ-authored runner script.
- Unexpected HTTP 404, connection errors, timeouts, and invalid responses are classified
  distinctly from ASSERTION_FAILED so unrelated probes never fabricate business diagnoses.
"""
from __future__ import annotations

import json
import re
import shlex
import time
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.config import APP_ROOT

PROFILES_DIR = APP_ROOT / "backend" / "app" / "profiles"
SAFE_PATH_RE = re.compile(r"^/[a-zA-Z0-9_./-]*$")
SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")


class ProbeOutcome(str, Enum):
    PASS = "PASS"
    ASSERTION_FAILED = "ASSERTION_FAILED"
    ENDPOINT_NOT_FOUND = "ENDPOINT_NOT_FOUND"
    CONNECTION_ERROR = "CONNECTION_ERROR"
    TIMEOUT = "TIMEOUT"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    UNSUPPORTED = "UNSUPPORTED"
    INCONCLUSIVE = "INCONCLUSIVE"


NON_LOGIC_FAILURES = {
    ProbeOutcome.ENDPOINT_NOT_FOUND.value,
    ProbeOutcome.CONNECTION_ERROR.value,
    ProbeOutcome.TIMEOUT.value,
    ProbeOutcome.INVALID_RESPONSE.value,
    ProbeOutcome.UNSUPPORTED.value,
    ProbeOutcome.INCONCLUSIVE.value,
}


class AssertionSpec(BaseModel):
    """Pure declarative assertion evaluated deterministically against HTTP response."""
    field: str = Field(..., min_length=1, max_length=120, description="Dot-path in JSON body or 'http_status'")
    op: Literal["eq", "neq", "approx", "in", "gt", "gte", "lt", "lte", "exists", "not_null", "contains", "is_bool"] = "eq"
    value: Any = None
    tolerance: float = Field(default=0.02, ge=0.0, le=10.0)


class ProbeSpec(BaseModel):
    """Validated declarative HTTP probe definition."""
    probe_id: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=160)
    description: str = Field(default="", max_length=500)
    role: Literal["health", "metadata", "reproduction", "diagnostic", "regression", "logs"] = "diagnostic"
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    path: str = Field(..., min_length=1, max_length=200)
    query: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] | None = None
    expected_status: list[int] = Field(default_factory=lambda: [200])
    assertions: list[AssertionSpec] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @field_validator("probe_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        if not SAFE_ID_RE.fullmatch(v):
            raise ValueError(f"Invalid probe_id: {v}")
        return v

    @field_validator("path")
    @classmethod
    def check_path(cls, v: str) -> str:
        if not SAFE_PATH_RE.fullmatch(v) or ".." in v or "//" in v:
            raise ValueError(f"Probe path must be a safe relative path starting with '/': {v}")
        return v

    @field_validator("expected_status")
    @classmethod
    def check_status_list(cls, v: list[int]) -> list[int]:
        if not v or any(s < 100 or s > 599 for s in v):
            raise ValueError("expected_status must contain valid HTTP status codes (100-599)")
        return v


class AppProfile(BaseModel):
    """Declarative application test profile (JSON)."""
    profile_id: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=140)
    description: str = Field(default="", max_length=500)
    framework: str = "fastapi"
    requires_database_health: bool = False
    match_paths: list[str] = Field(default_factory=list, description="OpenAPI paths indicating profile matches target app")
    match_repo_slugs: list[str] = Field(default_factory=list)
    health_path: str = "/health"
    version_path: str = "/version"
    diagnostics_path: str | None = None
    probes: list[ProbeSpec] = Field(default_factory=list)


# Static ResolveQ-owned runner placed at /tmp/resolveq/run_probe.py inside sandbox.
IN_SANDBOX_PROBE_SCRIPT = '''
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

def run():
    spec = json.loads(sys.argv[1])
    port = int(spec["port"])
    method = spec["method"].upper()
    path = spec["path"]
    query = spec.get("query") or {}
    payload = spec.get("payload")
    timeout = float(spec.get("timeout", 6.0))
    if not path.startswith("/") or ".." in path:
        print(json.dumps({"http_status": None, "duration_ms": 0.0, "error": "Invalid relative path", "error_kind": "invalid_path", "body": None}))
        return
    qs = urllib.parse.urlencode(query, doseq=True) if query else ""
    url = f"http://127.0.0.1:{port}{path}" + (f"?{qs}" if qs else "")
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(262144).decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as err:
        raw = err.read(262144).decode("utf-8", errors="replace")
        status = err.code
    except TimeoutError as exc:
        print(json.dumps({"http_status": None, "duration_ms": round((time.monotonic() - t0) * 1000, 2), "error": str(exc), "error_kind": "timeout", "body": None}))
        return
    except Exception as exc:
        kind = "timeout" if "timed out" in str(exc).lower() else "connection_error"
        print(json.dumps({"http_status": None, "duration_ms": round((time.monotonic() - t0) * 1000, 2), "error": f"{type(exc).__name__}: {exc}", "error_kind": kind, "body": None}))
        return
    elapsed = round((time.monotonic() - t0) * 1000, 2)
    json_ok = True
    try:
        body = json.loads(raw)
    except Exception:
        json_ok = False
        body = {"raw": raw[:4000]}
    print(json.dumps({
        "http_status": status,
        "duration_ms": elapsed,
        "error": None,
        "error_kind": None if json_ok else "non_json",
        "body": body,
    }))

if __name__ == "__main__":
    run()
'''.strip()


def _extract_field(body: Any, field_path: str, http_status: int | None) -> tuple[bool, Any]:
    if field_path == "http_status":
        return True, http_status
    cur = body
    for part in field_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False, None
    return True, cur


def _eval_assertion(a: AssertionSpec, body: Any, http_status: int | None) -> dict[str, Any]:
    found, actual = _extract_field(body, a.field, http_status)
    passed = False
    try:
        if a.op == "exists":
            passed = found
        elif a.op == "not_null":
            passed = found and actual is not None
        elif a.op == "eq":
            passed = found and actual == a.value
        elif a.op == "neq":
            passed = found and actual != a.value
        elif a.op == "approx":
            passed = found and abs(float(actual) - float(a.value)) <= a.tolerance
        elif a.op == "in":
            passed = found and isinstance(a.value, (list, tuple, set)) and actual in a.value
        elif a.op == "gt":
            passed = found and float(actual) > float(a.value)
        elif a.op == "gte":
            passed = found and float(actual) >= float(a.value)
        elif a.op == "lt":
            passed = found and float(actual) < float(a.value)
        elif a.op == "lte":
            passed = found and float(actual) <= float(a.value)
        elif a.op == "contains":
            passed = found and str(a.value) in str(actual)
        elif a.op == "is_bool":
            passed = found and isinstance(actual, bool)
    except (TypeError, ValueError):
        passed = False

    return {
        "check": f"{a.field} ({a.op})",
        "field": a.field,
        "op": a.op,
        "expected": a.value,
        "actual": actual if found else "<missing>",
        "passed": passed,
    }


def evaluate_probe_spec(
    spec: ProbeSpec,
    http_status: int | None,
    body: Any,
    error: str | None,
    error_kind: str | None = None,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Return (ProbeOutcome.value, summary, assertion_details).

    Strictly separates HTTP 404 (when unexpected), transport errors, timeouts,
    and invalid JSON responses from genuine ASSERTION_FAILED business logic defects.
    """
    if error_kind == "timeout":
        return ProbeOutcome.TIMEOUT.value, f"Request timed out: {error}", [{"check": "transport", "passed": False, "detail": str(error)}]
    if error is not None or http_status is None:
        return ProbeOutcome.CONNECTION_ERROR.value, f"Connection error: {error or 'no response'}", [{"check": "transport", "passed": False, "detail": str(error)}]

    # Unexpected 404 -> ENDPOINT_NOT_FOUND (never treat as a business logic bug!)
    if http_status == 404 and 404 not in spec.expected_status:
        return (
            ProbeOutcome.ENDPOINT_NOT_FOUND.value,
            f"HTTP 404 — endpoint {spec.path} does not exist on target application (not a business logic failure)",
            [{"check": "endpoint_exists", "expected": spec.expected_status, "actual": 404, "passed": False}],
        )

    # Unexpected non-JSON response when JSON assertions are required
    if error_kind == "non_json" and any(a.field != "http_status" for a in spec.assertions):
        return (
            ProbeOutcome.INVALID_RESPONSE.value,
            f"HTTP {http_status} — response was not valid JSON",
            [{"check": "json_response", "expected": "application/json", "actual": "non-json", "passed": False}],
        )

    checks: list[dict[str, Any]] = []
    status_ok = http_status in spec.expected_status
    checks.append({
        "check": "http_status",
        "field": "http_status",
        "op": "in",
        "expected": spec.expected_status,
        "actual": http_status,
        "passed": status_ok,
    })

    for assertion in spec.assertions:
        checks.append(_eval_assertion(assertion, body, http_status))

    passed = all(c["passed"] for c in checks)
    if passed:
        return ProbeOutcome.PASS.value, f"HTTP {http_status} — all {len(checks)} assertion(s) passed", checks

    failed = [c for c in checks if not c["passed"]]
    details = "; ".join(f"{c['check']}: expected {c.get('expected')}, got {c.get('actual')}" for c in failed)
    return (
        ProbeOutcome.ASSERTION_FAILED.value,
        f"HTTP {http_status} — {len(failed)}/{len(checks)} assertion(s) failed ({details})",
        checks,
    )


def generic_health_probe(health_path: str = "/health") -> ProbeSpec:
    """Generic FastAPI health probe — does NOT require database fields."""
    return ProbeSpec(
        probe_id="health_check",
        name="Application Health Check",
        description=f"Verify {health_path} responds with HTTP 200.",
        role="health",
        method="GET",
        path=health_path,
        expected_status=[200],
        assertions=[],
        tags=["health", "generic"],
    )


def generic_version_probe(version_path: str = "/version") -> ProbeSpec:
    return ProbeSpec(
        probe_id="version_check",
        name="Running Version Metadata",
        description=f"Inspect running application version at {version_path}.",
        role="metadata",
        method="GET",
        path=version_path,
        expected_status=[200],
        assertions=[AssertionSpec(field="version", op="not_null")],
        tags=["version", "generic"],
    )


def build_user_probe(
    *,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
    expected_status: int | list[int] = 200,
    expected_response: dict[str, Any] | None = None,
    role: Literal["reproduction", "diagnostic", "regression"] = "reproduction",
    name: str = "User-Specified Reproduction Probe",
) -> ProbeSpec:
    """Build a validated ProbeSpec from user-supplied example request & expected response."""
    statuses = expected_status if isinstance(expected_status, list) else [int(expected_status)]
    assertions: list[AssertionSpec] = []
    if expected_response:
        for key, val in expected_response.items():
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                assertions.append(AssertionSpec(field=key, op="approx", value=val, tolerance=0.02))
            elif isinstance(val, (str, bool)):
                assertions.append(AssertionSpec(field=key, op="eq", value=val))
            elif val is None:
                assertions.append(AssertionSpec(field=key, op="exists"))
    return ProbeSpec(
        probe_id="user_repro_probe",
        name=name,
        description=f"User-defined {method.upper()} {path} reproduction check",
        role=role,
        method=method.upper(),  # type: ignore[arg-type]
        path=path,
        query=query or {},
        payload=payload,
        expected_status=statuses,
        assertions=assertions,
        tags=["user_defined", role],
    )


def load_profiles() -> list[AppProfile]:
    """Load all declarative JSON application profiles from backend/app/profiles/."""
    profiles: list[AppProfile] = []
    if not PROFILES_DIR.exists():
        return profiles
    for file in sorted(PROFILES_DIR.glob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            profiles.append(AppProfile.model_validate(data))
        except Exception:
            continue
    return profiles


def select_profile(
    *,
    profile_id: str | None = None,
    repo_slug: str = "",
    discovered_paths: list[str] | None = None,
) -> AppProfile | None:
    """Match a declarative profile explicitly by ID, repo slug, or discovered OpenAPI paths."""
    profiles = load_profiles()
    if profile_id and profile_id != "auto":
        if profile_id == "none":
            return None
        return next((p for p in profiles if p.profile_id == profile_id), None)

    for p in profiles:
        if repo_slug and repo_slug in p.match_repo_slugs:
            return p

    path_set = set(discovered_paths or [])
    if path_set:
        best: tuple[int, AppProfile | None] = (0, None)
        for p in profiles:
            overlap = len(path_set.intersection(p.match_paths))
            if p.match_paths and overlap >= min(2, len(p.match_paths)) and overlap > best[0]:
                best = (overlap, p)
        if best[1] is not None:
            return best[1]
    return None


def ensure_probe_script(sandbox, container_id: str) -> None:
    sandbox.execute(container_id, "mkdir -p /tmp/resolveq", timeout=10, source="_setup")
    sandbox.put_bytes(
        container_id,
        "/tmp/resolveq",
        "run_probe.py",
        IN_SANDBOX_PROBE_SCRIPT.encode("utf-8"),
    )


def run_probe_spec_in_sandbox(
    sandbox,
    container_id: str,
    port: int,
    spec: ProbeSpec,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Execute a validated declarative ProbeSpec inside the isolated Docker sandbox."""
    req = json.dumps({
        "port": port,
        "method": spec.method,
        "path": spec.path,
        "query": spec.query,
        "payload": spec.payload,
        "timeout": min(timeout, 8.0),
    })
    t0 = time.monotonic()
    exec_res = sandbox.execute(
        container_id,
        f"python /tmp/resolveq/run_probe.py {shlex.quote(req)}",
        timeout=timeout + 4,
        source=f"_probe_{spec.probe_id}",
    )
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    raw = (exec_res.stdout or "").strip()
    try:
        parsed = json.loads(raw.splitlines()[-1]) if raw else {}
    except Exception:
        parsed = {
            "http_status": None,
            "body": None,
            "error": exec_res.stderr or raw or "Probe produced non-JSON output",
            "error_kind": "connection_error",
        }
    outcome, summary, checks = evaluate_probe_spec(
        spec,
        parsed.get("http_status"),
        parsed.get("body"),
        parsed.get("error"),
        parsed.get("error_kind"),
    )
    return {
        "probe_id": spec.probe_id,
        "name": spec.name,
        "role": spec.role,
        "method": spec.method,
        "endpoint": spec.path,
        "query": spec.query,
        "request_payload": spec.payload,
        "expected_summary": f"HTTP {spec.expected_status}" + (
            ", " + ", ".join(f"{a.field} {a.op} {a.value}" for a in spec.assertions)
            if spec.assertions else ""
        ),
        "actual_summary": summary,
        "status": "PASS" if outcome == ProbeOutcome.PASS.value else "FAIL",
        "outcome": outcome,
        "http_status": parsed.get("http_status"),
        "response_body": parsed.get("body"),
        "assertion_details": checks,
        "duration_ms": parsed.get("duration_ms") or elapsed_ms,
        "error": parsed.get("error"),
        "tags": list(spec.tags),
    }
