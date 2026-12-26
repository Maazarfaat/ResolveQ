"""Dynamic OpenAPI route discovery inside the isolated Docker sandbox (Phase 5C).

Reads /openapi.json over loopback inside the target container using the static
ResolveQ probe script. OpenAPI schemas describe API structure only — expected
business behavior always comes from user requirements or validated probe profiles.
"""
from __future__ import annotations

from typing import Any

from app.services.probe_engine import ProbeSpec, run_probe_spec_in_sandbox


def discover_openapi_in_sandbox(sandbox, container_id: str, port: int) -> dict[str, Any]:
    spec = ProbeSpec(
        probe_id="openapi_discovery",
        name="OpenAPI Schema Discovery",
        description="Read FastAPI /openapi.json inside the isolated sandbox.",
        role="metadata",
        method="GET",
        path="/openapi.json",
        expected_status=[200],
        assertions=[],
        tags=["discovery"],
    )
    res = run_probe_spec_in_sandbox(sandbox, container_id, port, spec, timeout=6.0)
    body = res.get("response_body")
    if res.get("outcome") != "PASS" or not isinstance(body, dict) or "paths" not in body:
        return {
            "available": False,
            "reason": f"OpenAPI unavailable ({res.get('outcome')}, HTTP {res.get('http_status')})",
            "title": None,
            "version": None,
            "routes": [],
            "paths": [],
        }

    schemas = (body.get("components") or {}).get("schemas") or {}

    def resolve_schema(s: Any) -> dict[str, Any]:
        if not isinstance(s, dict):
            return {}
        ref = s.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            return schemas.get(ref.split("/")[-1], {})
        return s

    routes: list[dict[str, Any]] = []
    for path, methods in sorted((body.get("paths") or {}).items()):
        if not isinstance(methods, dict):
            continue
        for method, meta in methods.items():
            m = method.upper()
            if m not in ("GET", "POST", "PUT", "PATCH", "DELETE") or not isinstance(meta, dict):
                continue
            req_props: dict[str, Any] = {}
            req_required: list[str] = []
            rb = (meta.get("requestBody") or {}).get("content") or {}
            json_media = rb.get("application/json") or {}
            if json_media.get("schema"):
                rs = resolve_schema(json_media["schema"])
                req_required = list(rs.get("required") or [])
                for prop_name, prop_meta in (rs.get("properties") or {}).items():
                    if isinstance(prop_meta, dict):
                        req_props[prop_name] = {
                            "type": prop_meta.get("type") or "any",
                            "required": prop_name in req_required,
                        }
            params = [
                {
                    "name": p.get("name"),
                    "in": p.get("in"),
                    "required": bool(p.get("required", False)),
                }
                for p in (meta.get("parameters") or [])
                if isinstance(p, dict)
            ]
            routes.append({
                "path": path,
                "method": m,
                "summary": meta.get("summary") or meta.get("operationId") or "",
                "request_properties": req_props,
                "required_fields": req_required,
                "parameters": params,
                "response_codes": sorted(str(k) for k in (meta.get("responses") or {}).keys()),
            })

    info = body.get("info") or {}
    return {
        "available": True,
        "title": info.get("title"),
        "version": info.get("version"),
        "routes": routes,
        "paths": sorted({r["path"] for r in routes}),
        "route_count": len(routes),
    }
