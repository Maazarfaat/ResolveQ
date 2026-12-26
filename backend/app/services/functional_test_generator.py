"""Deterministic functional test generator from discovered ApplicationMap (Iteration 1).

Adapted from TestQ backend/app/services/baseline_generator.py with strict honesty guarantees:
- NO predefined demo tests, NO demo_showcase injection.
- Tests are derived strictly from actually discovered pages, routes, forms, inputs, controls, and APIs.
- Buttons are NEVER marked functionally verified merely because a click completed; without an
  observable expected outcome (URL change / DOM state / network assertion), button checks are
  tagged as smoke-only observations.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from resolveq_browser.schemas import ApplicationMap
from resolveq_browser.test_schemas import (
    APIAssertion,
    APIRequestSpec,
    APITestDefinition,
    SelectorSpec,
    UIAssertion,
    UITestDefinition,
    UITestStep,
    validate_test_definition,
)


def _relative_path(url: str) -> str:
    try:
        parsed = urlparse(url)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        return path
    except Exception:
        return "/"


def _sel_from_candidate(c: Any) -> SelectorSpec:
    return SelectorSpec(strategy=c.strategy, value=c.value, role=c.role, exact=c.exact)


def generate_functional_tests(
    app_map: ApplicationMap,
    *,
    extra_api_routes: list[dict[str, Any]] | None = None,
    has_root_route: bool = True,
    max_nav_tests: int = 6,
    max_ui_tests: int = 8,
    max_api_tests: int = 8,
) -> list[dict[str, Any]]:
    """Return list of validated test records: {test_id, type, title, priority, expected_provenance, smoke_only, definition}."""
    tests: list[dict[str, Any]] = []

    def _add(defn: UITestDefinition | APITestDefinition, provenance: str, *, smoke_only: bool = False) -> None:
        raw = defn.model_dump(mode="json")
        validate_test_definition(raw)
        tests.append({
            "test_id": defn.id,
            "type": defn.type,
            "title": defn.title,
            "priority": defn.priority,
            "expected_provenance": provenance,
            "smoke_only": smoke_only,
            "definition": raw,
        })

    # 1. Homepage load check — ONLY when root route '/' is expected to exist
    #    (prevents false-positive defects on pure JSON FastAPI APIs without a '/' route!)
    if has_root_route:
        _add(
            UITestDefinition(
                id="HOME-001",
                type="ui",
                title="Homepage loads with HTTP 200 and no uncaught JS errors",
                priority="critical",
                steps=[UITestStep(action="goto", target="/", timeout_ms=8000)],
                expected=[
                    UIAssertion(assertion="page_loaded"),
                    UIAssertion(assertion="http_status", expected="200"),
                    UIAssertion(assertion="no_page_errors"),
                ],
            ),
            provenance="http_specification",
        )

    # 2. Internal navigation routes discovered via BFS crawl
    seen_paths = {"/"}
    nav_idx = 0
    for page in app_map.pages:
        path = _relative_path(page.url)
        if path in seen_paths or not path.startswith("/"):
            continue
        seen_paths.add(path)
        nav_idx += 1
        _add(
            UITestDefinition(
                id=f"NAV-{nav_idx:03d}",
                type="ui",
                title=f"Internal route {path} renders without HTTP error",
                priority="high",
                steps=[UITestStep(action="goto", target=path, timeout_ms=8000)],
                expected=[
                    UIAssertion(assertion="page_loaded"),
                    UIAssertion(assertion="http_status", expected="200"),
                    UIAssertion(assertion="url_matches", expected=re.escape(path)),
                ],
            ),
            provenance="dom_observation",
        )
        if nav_idx >= max_nav_tests:
            break

    # 3. Form rendering & input validation/visibility checks
    ui_idx = 0
    for page in app_map.pages:
        path = _relative_path(page.url)
        for form in page.forms:
            if ui_idx >= max_ui_tests:
                break
            ui_idx += 1
            if form.identifier:
                sel = SelectorSpec(strategy="id", value=form.identifier)
            elif form.action:
                sel = SelectorSpec(strategy="css", value=f'form[action="{form.action}"]')
            else:
                sel = SelectorSpec(strategy="css", value="form")
            _add(
                UITestDefinition(
                    id=f"UI-FORM-{ui_idx:03d}",
                    type="ui",
                    title=f"Form renders visibly on {path}",
                    priority="medium",
                    steps=[UITestStep(action="goto", target=path, timeout_ms=6000)],
                    expected=[UIAssertion(assertion="element_visible", selector=sel)],
                ),
                provenance="dom_observation",
            )

        for inp in page.inputs:
            if ui_idx >= max_ui_tests or not inp.selectors:
                break
            ui_idx += 1
            sel = _sel_from_candidate(inp.selectors[0])
            label = inp.label or inp.placeholder or inp.name or inp.input_type or "input"
            _add(
                UITestDefinition(
                    id=f"UI-INP-{ui_idx:03d}",
                    type="ui",
                    title=f"Input '{label[:40]}' renders on {path}",
                    priority="medium",
                    steps=[UITestStep(action="goto", target=path, timeout_ms=6000)],
                    expected=[UIAssertion(assertion="element_visible", selector=sel)],
                ),
                provenance="dom_observation",
            )

    # 4. Safe input/control interaction check (observable input value assertion required;
    #    pure button clicks WITHOUT an observable expected outcome are marked smoke_only!)
    for page in app_map.pages:
        path = _relative_path(page.url)
        steps: list[UITestStep] = [UITestStep(action="goto", target=path, timeout_ms=6000)]
        expected: list[UIAssertion] = [UIAssertion(assertion="page_loaded")]
        has_observable_assertion = False
        seen_sel = set()

        all_inputs = list(page.inputs)
        for form in page.forms:
            all_inputs.extend(form.controls)

        for inp in all_inputs:
            if not inp.selectors:
                continue
            cand = inp.selectors[0]
            if cand.value in seen_sel:
                continue
            seen_sel.add(cand.value)
            sel = _sel_from_candidate(cand)
            itype = (inp.input_type or "").lower()
            tag = (inp.tag or "").lower()
            if tag == "select" and inp.options:
                steps.append(UITestStep(action="select", selector=sel, value=inp.options[0], timeout_ms=3000))
                expected.append(UIAssertion(assertion="input_value", selector=sel, expected=inp.options[0]))
                has_observable_assertion = True
                break
            if itype in ("text", "email", "search", "") and tag == "input" and not inp.disabled:
                val = "test@example.com" if itype == "email" else "resolveq-check"
                steps.append(UITestStep(action="fill", selector=sel, value=val, timeout_ms=3000))
                expected.append(UIAssertion(assertion="input_value", selector=sel, expected=val))
                has_observable_assertion = True
                break

        if len(steps) > 1 and has_observable_assertion:
            _add(
                UITestDefinition(
                    id="UI-CTRL-001",
                    type="ui",
                    title=f"Control accepts input on {path} (observable value check)",
                    priority="high",
                    steps=steps,
                    expected=expected,
                ),
                provenance="dom_observation",
                smoke_only=False,
            )
            break

    # 4b. Safe button interaction smoke checks (never mark no-DOM-change button as defective!)
    btn_idx = 0
    for page in app_map.pages:
        path = _relative_path(page.url)
        for btn in page.buttons:
            if btn_idx >= 4 or btn.disabled or not btn.selectors:
                continue
            label = (btn.accessible_name or btn.text or btn.element_id or "button").strip()
            # Skip destructive button labels automatically
            if re.search(r"\b(delete|remove|destroy|drop|logout|sign out|purchase|buy|pay|checkout)\b", label, re.I):
                continue
            btn_idx += 1
            sel = _sel_from_candidate(btn.selectors[0])
            _add(
                UITestDefinition(
                    id=f"UI-BTN-{btn_idx:03d}",
                    type="ui",
                    title=f"Button '{label[:36]}' responds without uncaught JS errors on {path}",
                    priority="medium",
                    steps=[
                        UITestStep(action="goto", target=path, timeout_ms=6000),
                        UITestStep(action="click", selector=sel, timeout_ms=4000),
                    ],
                    expected=[
                        UIAssertion(assertion="page_loaded"),
                        UIAssertion(assertion="no_page_errors"),
                    ],
                ),
                provenance="dom_observation",
                smoke_only=True,
            )

    # 4c. Dynamic storage persistence across reload (uses ONLY keys actually discovered on the page!)
    for page in app_map.pages:
        path = _relative_path(page.url)
        sk = getattr(page, "storage_keys", None) or {}
        local_keys = list(sk.get("local") or [])
        session_keys = list(sk.get("session") or [])
        if local_keys:
            key = local_keys[0]
            _add(
                UITestDefinition(
                    id="UI-PERSIST-001",
                    type="ui",
                    title=f"Browser localStorage key '{key[:32]}' persists across page reload",
                    priority="medium",
                    steps=[
                        UITestStep(action="goto", target=path, timeout_ms=6000),
                        UITestStep(action="reload", timeout_ms=6000),
                    ],
                    expected=[
                        UIAssertion(assertion="page_loaded"),
                        UIAssertion(assertion="storage_key_present", expected=f"local:{key}"),
                    ],
                ),
                provenance="runtime_observation",
                smoke_only=False,
            )
            break
        if session_keys:
            key = session_keys[0]
            _add(
                UITestDefinition(
                    id="UI-PERSIST-001",
                    type="ui",
                    title=f"Browser sessionStorage key '{key[:32]}' persists across page reload",
                    priority="medium",
                    steps=[
                        UITestStep(action="goto", target=path, timeout_ms=6000),
                        UITestStep(action="reload", timeout_ms=6000),
                    ],
                    expected=[
                        UIAssertion(assertion="page_loaded"),
                        UIAssertion(assertion="storage_key_present", expected=f"session:{key}"),
                    ],
                ),
                provenance="runtime_observation",
                smoke_only=False,
            )
            break

    # 4d. Broken image & interactive image switch checks (derived strictly from discovered <img> metadata!)
    for page in app_map.pages:
        path = _relative_path(page.url)
        imgs = list(getattr(page, "images", None) or [])
        interactive_imgs = [im for im in imgs if getattr(im, "interactive", False) and getattr(im, "selector", "")]
        # Also allow a smoke-only click probe on the first loaded non-broken image when no interactive flag was inline
        # (because addEventListener('click', ...) cannot be inspected directly from DOM attributes).
        probe_img = interactive_imgs[0] if interactive_imgs else (imgs[0] if (imgs and not imgs[0].broken and imgs[0].selector) else None)
        if probe_img:
            sel = SelectorSpec(strategy="css", value=probe_img.selector)
            _add(
                UITestDefinition(
                    id="UI-IMG-001",
                    type="ui",
                    title=f"Image interaction check on {path} (observe src change after click)",
                    priority="low",
                    steps=[
                        UITestStep(action="goto", target=path, timeout_ms=6000),
                        UITestStep(action="click", selector=sel, timeout_ms=4000),
                    ],
                    expected=[
                        UIAssertion(assertion="no_page_errors"),
                        UIAssertion(assertion="image_src_changed"),
                    ],
                ),
                provenance="dom_observation",
                smoke_only=True,
            )
            break

    # 4e. Responsive desktop viewport overflow check
    for page in app_map.pages:
        path = _relative_path(page.url)
        ov = getattr(page, "viewport_overflow", None) or {}
        if ov.get("desktop") is False:
            _add(
                UITestDefinition(
                    id="UI-RESP-001",
                    type="ui",
                    title=f"Desktop layout fits viewport without horizontal overflow on {path}",
                    priority="low",
                    steps=[UITestStep(action="goto", target=path, timeout_ms=6000)],
                    expected=[UIAssertion(assertion="no_horizontal_overflow")],
                ),
                provenance="dom_observation",
                smoke_only=True,
            )
            break

    # 5. API tests from discovered endpoints + optional OpenAPI GET routes
    seen_api: set[tuple[str, str]] = set()
    api_idx = 0
    candidate_eps: list[tuple[str, str, str]] = []
    for ep in app_map.api_endpoints:
        candidate_eps.append((ep.method.upper(), ep.path if ep.path.startswith("/") else f"/{ep.path}", "runtime_observation"))
    for ep in (extra_api_routes or []):
        m = str(ep.get("method", "GET")).upper()
        p = str(ep.get("path", "/"))
        if "{" not in p:  # Skip templated path params requiring unknown IDs
            candidate_eps.append((m, p if p.startswith("/") else f"/{p}", "openapi_schema"))

    for method, path, prov in candidate_eps:
        if method not in ("GET", "HEAD", "OPTIONS"):
            continue
        if (method, path) in seen_api:
            continue
        seen_api.add((method, path))
        api_idx += 1
        assertions = [
            APIAssertion(assertion="status_code", expected=200),
            APIAssertion(assertion="response_time", expected=5000),
        ]
        if path.startswith("/api/"):
            assertions.append(APIAssertion(assertion="content_type", expected="application/json"))
        _add(
            APITestDefinition(
                id=f"API-{api_idx:03d}",
                type="api",
                title=f"API {method} {path} returns HTTP 200",
                priority="high" if path not in ("/health", "/api/health") else "medium",
                request=APIRequestSpec(method=method, path=path, timeout_ms=5000),
                expected=assertions,
            ),
            provenance=prov,
        )
        if api_idx >= max_api_tests:
            break

    return tests
