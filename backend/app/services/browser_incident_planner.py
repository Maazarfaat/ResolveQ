"""Requirement-driven, source-aware Mode B Frontend Browser Incident Planner.

Converts discrete user requirements + structured JS/TS/Python source index +
discovered ApplicationMap into validated, strictly allowlisted Playwright tests.

ZERO hardcoded repository names, selectors, or expected answers.
ZERO arbitrary LLM-generated JS, Python, or shell execution.
Generic baseline checks are explicitly tagged `is_generic=True` so they can
NEVER falsely satisfy unrelated business/calculation requirements.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.ai.base import AIProvider
from resolveq_browser.schemas import ApplicationMap
from resolveq_browser.test_schemas import (
    SelectorSpec,
    UIAssertion,
    UITestDefinition,
    UITestStep,
)

logger = logging.getLogger("resolveq.browser_incident_planner")

_WORD_RE = re.compile(r"[a-zA-Z0-9_-]{3,}")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "when", "after", "before",
    "does", "not", "may", "should", "will", "page", "site", "app", "application",
    "user", "correctly", "properly", "working", "broken", "error", "issue", "bug",
    "refresh", "refreshing", "reload", "reloading", "button", "click", "clicking",
    "entering", "new", "preserve", "retain", "stored", "storage", "update", "updated",
    "check", "verify", "test", "expected", "behaviour", "behavior",
})
_RESET_LABEL_RE = re.compile(r"\b(new game|restart|reset|try again|clear|start over)\b", re.I)


def _tokens(text: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(text or "") if w.lower() not in _STOPWORDS}


def _match_button(app_map: ApplicationMap, query_text: str, *, exclude_reset: bool = False) -> tuple[str, Any] | None:
    q_low = (query_text or "").lower()
    q_toks = _tokens(query_text)
    best: tuple[int, str, Any] | None = None
    for pg in app_map.pages:
        path = "/" + pg.url.split("/", 3)[-1] if "/" in pg.url[8:] else "/"
        if not path.startswith("/"):
            path = "/"
        for btn in pg.buttons:
            if btn.disabled or not btn.selectors:
                continue
            label = (btn.accessible_name or btn.text or btn.element_id or "").strip()
            if exclude_reset and _RESET_LABEL_RE.search(label):
                continue
            l_low = label.lower()
            score = 0
            if l_low and l_low in q_low:
                score += 10
            score += len(_tokens(label) & q_toks) * 2
            if score == 0 and len(pg.buttons) == 1 and ("button" in q_low or "prompt" in q_low or "dialog" in q_low):
                score = 1
            if score > 0 and (best is None or score > best[0]):
                best = (score, path, btn)
    return (best[1], best[2]) if best else None


def _find_reset_button(app_map: ApplicationMap) -> tuple[str, Any] | None:
    for pg in app_map.pages:
        path = "/" + pg.url.split("/", 3)[-1] if "/" in pg.url[8:] else "/"
        if not path.startswith("/"):
            path = "/"
        for btn in pg.buttons:
            if btn.disabled or not btn.selectors:
                continue
            label = (btn.accessible_name or btn.text or btn.element_id or "").strip()
            if _RESET_LABEL_RE.search(label):
                return path, btn
    return None


def _find_primary_numeric(app_map: ApplicationMap) -> dict[str, Any] | None:
    for pg in app_map.pages:
        ncs = list(getattr(pg, "numeric_containers", None) or [])
        # ALWAYS prefer leaf numeric elements (e.g. .score-container instead of wrapper .scores-container)
        leaves = [nc for nc in ncs if nc.get("is_leaf", True)]
        pool = leaves if leaves else ncs
        # Exclude 'best' / 'high' / 'max' when a current score/total/result exists
        non_best = [
            nc for nc in pool
            if not any(bw in str(nc.get("class_name") or "").lower() for bw in ("best", "high", "max", "record"))
        ]
        search_pool = non_best if non_best else pool
        for kw in ("score", "total", "result", "balance", "count"):
            for nc in search_pool:
                if kw in str(nc.get("class_name") or "").lower() or kw in str(nc.get("selector") or "").lower():
                    return nc
        if search_pool:
            return search_pool[0]
    return None


def _find_primary_heading(app_map: ApplicationMap) -> dict[str, Any] | None:
    for pg in app_map.pages:
        hs = getattr(pg, "headings", None) or []
        for h in hs:
            if h.get("tag") == "h1" and h.get("selector"):
                return h
        if hs:
            return hs[0]
    return None


def _has_keyboard_handler(source_index: list[dict[str, Any]]) -> bool:
    for entry in source_index or []:
        if "keyboard_handler" in (entry.get("behavior_tags") or []):
            return True
    return False


def _match_link(app_map: ApplicationMap, query_text: str) -> tuple[str, str] | None:
    q_low = (query_text or "").lower()
    q_toks = _tokens(query_text)
    for pg in app_map.pages:
        for lnk in pg.links:
            if not lnk.internal:
                continue
            txt = (lnk.text or "").lower()
            href_path = "/" + lnk.href.split("/", 3)[-1] if "/" in lnk.href[8:] else "/"
            if (txt and txt in q_low) or (_tokens(lnk.text) & q_toks):
                return href_path, lnk.text or href_path
    return None


def _parse_json_obj(raw: str) -> dict[str, Any] | None:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.I | re.S).strip()
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _req_ids(requirements: list[dict[str, Any]], *categories: str) -> list[str]:
    cats = set(categories)
    return [str(r["id"]) for r in requirements if r.get("category") in cats]


def _deterministic_browser_tests(
    app_map: ApplicationMap,
    incident_description: str,
    expected_behavior: str,
    requirements: list[dict[str, Any]],
    source_index: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build requirement-linked, source-aware allowlisted browser tests."""
    combined = f"{incident_description} {expected_behavior}"
    c_low = combined.lower()
    tests: list[dict[str, Any]] = []

    def _add(
        defn: UITestDefinition,
        *,
        role: str,
        provenance: str,
        rationale: str,
        requirement_ids: list[str] | None = None,
        target_mechanisms: list[str] | None = None,
        is_generic: bool = False,
        partial_coverage: bool = False,
    ) -> None:
        tests.append({
            "test_id": defn.id,
            "type": "ui",
            "title": defn.title,
            "priority": defn.priority,
            "role": role,
            "expected_provenance": provenance,
            "smoke_only": False,
            "is_generic": is_generic,
            "partial_coverage": partial_coverage,
            "requirement_ids": requirement_ids or [],
            "target_mechanisms": target_mechanisms or [],
            "rationale": rationale,
            "definition": defn.model_dump(mode="json"),
        })

    # Generic baseline checks (explicitly flagged is_generic=True!)
    _add(
        UITestDefinition(
            id="BRW-LOAD-001",
            type="ui",
            title="Target page loads cleanly without HTTP or JS runtime errors",
            priority="critical",
            steps=[UITestStep(action="goto", target="/", timeout_ms=8000)],
            expected=[
                UIAssertion(assertion="page_loaded"),
                UIAssertion(assertion="http_status", expected="200"),
                UIAssertion(assertion="no_page_errors"),
            ],
        ),
        role="baseline",
        provenance="http_specification",
        is_generic=True,
        target_mechanisms=["availability", "routing"],
        rationale="Generic baseline load check (does NOT satisfy specific business/calculation requirements).",
    )

    discovered_local_keys: list[str] = []
    discovered_session_keys: list[str] = []
    for pg in app_map.pages:
        sk = getattr(pg, "storage_keys", None) or {}
        discovered_local_keys.extend(list(sk.get("local") or []))
        discovered_session_keys.extend(list(sk.get("session") or []))
    primary_area = "local" if discovered_local_keys else ("session" if discovered_session_keys else None)
    primary_key = discovered_local_keys[0] if discovered_local_keys else (discovered_session_keys[0] if discovered_session_keys else None)
    primary_num = _find_primary_numeric(app_map)
    primary_heading = _find_primary_heading(app_map)
    has_kbd = _has_keyboard_handler(source_index) or bool(_req_ids(requirements, "keyboard_input"))
    reset_btn = _find_reset_button(app_map)
    matched_btn = _match_button(app_map, combined, exclude_reset=bool(reset_btn))

    mentions_dialog = any(d.get("type") == "prompt" for d in (getattr(app_map, "dialogs", None) or [])) or bool(
        _req_ids(requirements, "dialog_interaction")
    )
    mentions_reload = bool(_req_ids(requirements, "storage_persistence")) or any(
        w in c_low for w in ("refresh", "reload", "persist", "retain", "preserve", "stored", "localstorage", "sessionstorage")
    )

    # 1. Interactive Button / Dialog / Heading / Storage / Reload (distinct 2nd prompt input!)
    dialog_covered_reload = False
    if matched_btn:
        path, btn = matched_btn
        btn_cands = [SelectorSpec(strategy=c.strategy, value=c.value, role=c.role, exact=c.exact) for c in btn.selectors]
        sel = btn_cands[0]
        label = (btn.accessible_name or btn.text or btn.element_id or "button").strip()
        second_input = "ResolveQ Updated User"
        steps: list[UITestStep] = [
            UITestStep(action="goto", target=path, timeout_ms=8000),
            UITestStep(action="capture_dom_state", value="initial_loaded"),
        ]
        if primary_heading and primary_heading.get("selector"):
            steps.append(UITestStep(action="read_text", target=primary_heading["selector"], value="heading_before"))
        if primary_key and primary_area:
            steps.append(UITestStep(action="read_storage", target=f"{primary_area}:{primary_key}"))
        if mentions_dialog:
            steps.append(UITestStep(action="handle_dialog", value=second_input))
        steps.append(UITestStep(action="click", selector=sel, candidates=btn_cands, timeout_ms=5000))
        steps.append(UITestStep(action="capture_dom_state", value="after_button_click"))
        if primary_heading and primary_heading.get("selector"):
            steps.append(UITestStep(action="read_text", target=primary_heading["selector"], value="heading_after"))
        if primary_key and primary_area:
            steps.append(UITestStep(action="read_storage", target=f"{primary_area}:{primary_key}"))

        expected: list[UIAssertion] = [
            UIAssertion(assertion="no_page_errors"),
            UIAssertion(assertion="assert_state_change", expected="initial_loaded->after_button_click"),
        ]
        if mentions_dialog:
            expected.append(UIAssertion(assertion="text_visible", expected=second_input))
            expected.append(UIAssertion(assertion="dialog_seen", expected="prompt"))
        if mentions_dialog and primary_key and primary_area:
            expected.append(UIAssertion(assertion="storage_key_equals", expected=f"{primary_area}:{primary_key}={second_input}"))

        _add(
            UITestDefinition(
                id="BRW-REPRO-001",
                type="ui",
                title=f"Click '{label[:40]}', supply distinct input, and verify before/after DOM & storage",
                priority="critical",
                steps=steps,
                expected=expected,
            ),
            role="reproduction",
            provenance="user_provided" if expected_behavior.strip() else "dom_observation",
            requirement_ids=_req_ids(requirements, "dialog_interaction", "click_interaction"),
            target_mechanisms=["click", "dialog", "heading", "update", "ui", "input", "button", "storage"],
            rationale=f"Captures exact before/after heading & storage state around '{label}' interaction.",
        )

        if mentions_reload and primary_key and primary_area:
            dialog_covered_reload = True
            p_steps: list[UITestStep] = [
                UITestStep(action="goto", target=path, timeout_ms=8000),
                UITestStep(action="handle_dialog", value=second_input),
                UITestStep(action="click", selector=sel, candidates=btn_cands, timeout_ms=5000),
                UITestStep(action="capture_dom_state", value="before_reload"),
            ]
            if primary_heading and primary_heading.get("selector"):
                p_steps.append(UITestStep(action="read_text", target=primary_heading["selector"], value="heading_before_reload"))
            p_steps.extend([
                UITestStep(action="reload", timeout_ms=8000),
                UITestStep(action="capture_dom_state", value="after_reload"),
            ])
            if primary_heading and primary_heading.get("selector"):
                p_steps.append(UITestStep(action="read_text", target=primary_heading["selector"], value="heading_after_reload"))
            p_steps.append(UITestStep(action="read_storage", target=f"{primary_area}:{primary_key}"))
            p_expected = [
                UIAssertion(assertion="page_loaded"),
                UIAssertion(assertion="no_page_errors"),
                UIAssertion(assertion="storage_key_equals", expected=f"{primary_area}:{primary_key}={second_input}"),
                UIAssertion(assertion="assert_state_persistence", expected=f"{primary_area}:{primary_key}"),
            ]
            if mentions_dialog:
                p_expected.append(UIAssertion(assertion="text_visible", expected=second_input))
            _add(
                UITestDefinition(
                    id="BRW-PERSIST-001",
                    type="ui",
                    title=f"Reload preserves updated {primary_area}Storage '{primary_key}' and displayed heading",
                    priority="high",
                    steps=p_steps,
                    expected=p_expected,
                ),
                role="reproduction",
                provenance="runtime_observation",
                requirement_ids=_req_ids(requirements, "storage_persistence"),
                target_mechanisms=["storage", "localstorage", "reload", "persist", "heading"],
                rationale=f"Compares exact value before reload, after reload, and displayed UI text.",
            )

    # 2. Keyboard input & observable state change test (generic for ANY keyboard-driven app!)
    kbd_reqs = _req_ids(requirements, "keyboard_input")
    if has_kbd and kbd_reqs:
        k_steps = [
            UITestStep(action="goto", target="/", timeout_ms=8000),
            UITestStep(action="capture_dom_state", value="before_keys"),
            UITestStep(action="key_sequence", value="ArrowLeft,ArrowDown,ArrowRight,ArrowUp"),
            UITestStep(action="capture_dom_state", value="after_keys"),
        ]
        _add(
            UITestDefinition(
                id="BRW-KBD-001",
                type="ui",
                title="Keyboard arrow sequence produces observable application state change",
                priority="critical",
                steps=k_steps,
                expected=[
                    UIAssertion(assertion="no_page_errors"),
                    UIAssertion(assertion="assert_state_change", expected="before_keys->after_keys"),
                ],
            ),
            role="reproduction",
            provenance="source_analysis",
            requirement_ids=kbd_reqs,
            target_mechanisms=["keyboard", "arrow", "key", "move", "tile", "merge", "state"],
            rationale="Source index detected keyboard handler and incident requires directional key input verification.",
        )

    # 3. Exploratory Numeric / Score / Calculation verification (honestly tagged partial_coverage if randomized!)
    calc_reqs = _req_ids(requirements, "calculation")
    if calc_reqs and primary_num and primary_num.get("selector"):
        n_sel = str(primary_num["selector"])
        c_steps: list[UITestStep] = [
            UITestStep(action="goto", target="/", timeout_ms=8000),
            UITestStep(action="read_numeric_value", target=n_sel, value="score_before"),
            UITestStep(action="capture_dom_state", value="before_calc"),
        ]
        if has_kbd:
            c_steps.append(UITestStep(action="key_sequence", value="ArrowLeft,ArrowDown,ArrowRight,ArrowUp,ArrowLeft,ArrowDown,ArrowRight,ArrowUp"))
        elif matched_btn:
            sel_c = matched_btn[1].selectors[0]
            c_steps.append(UITestStep(action="click", selector=SelectorSpec(strategy=sel_c.strategy, value=sel_c.value, role=sel_c.role, exact=sel_c.exact)))
        c_steps.extend([
            UITestStep(action="read_numeric_value", target=n_sel, value="score_after"),
            UITestStep(action="capture_dom_state", value="after_calc"),
        ])
        _add(
            UITestDefinition(
                id="BRW-CALC-001",
                type="ui",
                title=f"Observe numeric state delta on '{n_sel}' after interactive sequence",
                priority="high",
                steps=c_steps,
                expected=[
                    UIAssertion(assertion="no_page_errors"),
                    UIAssertion(assertion="assert_numeric_delta", expected="score_before->score_after:>=0"),
                ],
            ),
            role="experiment",
            provenance="dom_observation",
            requirement_ids=calc_reqs,
            target_mechanisms=["score", "calc", "arithmetic", "merge", "total", "math"],
            partial_coverage=True,
            rationale=(
                "Executes real interactive moves and verifies non-negative numeric delta on discovered counter. "
                "Tagged partial_coverage=True because randomized starting states prevent deterministically forcing exact merge equations without seeded state control."
            ),
        )

    # 4. Reset / New Game / Restart button verification
    reset_reqs = _req_ids(requirements, "reset")
    if reset_btn and reset_reqs:
        r_path, r_btn = reset_btn
        # Prefer CSS selector first when tag is <a> without href; pass ALL candidates!
        r_cands = [SelectorSpec(strategy=c.strategy, value=c.value, role=c.role, exact=c.exact) for c in r_btn.selectors]
        css_first = sorted(r_cands, key=lambda c: 0 if c.strategy == "css" else 1)
        r_sel = css_first[0]
        r_label = (r_btn.accessible_name or r_btn.text or "reset").strip()
        r_steps: list[UITestStep] = [UITestStep(action="goto", target=r_path, timeout_ms=8000)]
        if has_kbd:
            r_steps.append(UITestStep(action="key_sequence", value="ArrowLeft,ArrowDown,ArrowRight,ArrowUp"))
        r_steps.append(UITestStep(action="capture_dom_state", value="before_reset"))
        if primary_num and primary_num.get("selector"):
            r_steps.append(UITestStep(action="read_numeric_value", target=primary_num["selector"], value="num_before_reset"))
        r_steps.append(UITestStep(action="click", selector=r_sel, candidates=css_first, timeout_ms=5000))
        r_steps.append(UITestStep(action="capture_dom_state", value="after_reset"))
        r_expected: list[UIAssertion] = [
            UIAssertion(assertion="no_page_errors"),
            UIAssertion(assertion="assert_state_change", expected="before_reset->after_reset"),
        ]
        if primary_num and primary_num.get("selector"):
            r_steps.append(UITestStep(action="read_numeric_value", target=primary_num["selector"], value="num_after_reset"))
            r_expected.append(UIAssertion(assertion="assert_number", selector=SelectorSpec(strategy="css", value=primary_num["selector"]), expected="==0"))
        _add(
            UITestDefinition(
                id="BRW-RESET-001",
                type="ui",
                title=f"Click '{r_label[:36]}' resets active state and counter to 0",
                priority="high",
                steps=r_steps,
                expected=r_expected,
            ),
            role="reproduction",
            provenance="dom_observation",
            requirement_ids=reset_reqs,
            target_mechanisms=["reset", "restart", "new game", "clear", "state"],
            rationale=f"Matched discovered interactive reset control '{r_label}' to verify clean state reset.",
        )

    # 5. Standalone storage persistence test (when not already covered by dialog+reload)
    if mentions_reload and primary_key and primary_area and not dialog_covered_reload:
        s_steps: list[UITestStep] = [UITestStep(action="goto", target="/", timeout_ms=8000)]
        if has_kbd:
            s_steps.append(UITestStep(action="key_sequence", value="ArrowLeft,ArrowDown"))
        s_steps.extend([
            UITestStep(action="capture_dom_state", value="before_reload"),
            UITestStep(action="read_storage", target=f"{primary_area}:{primary_key}"),
            UITestStep(action="reload", timeout_ms=8000),
            UITestStep(action="capture_dom_state", value="after_reload"),
            UITestStep(action="read_storage", target=f"{primary_area}:{primary_key}"),
        ])
        _add(
            UITestDefinition(
                id="BRW-PERSIST-001",
                type="ui",
                title=f"Reload preserves exact {primary_area}Storage '{primary_key}' state value",
                priority="high",
                steps=s_steps,
                expected=[
                    UIAssertion(assertion="page_loaded"),
                    UIAssertion(assertion="no_page_errors"),
                    UIAssertion(assertion="assert_state_persistence", expected=f"{primary_area}:{primary_key}"),
                ],
            ),
            role="reproduction",
            provenance="runtime_observation",
            requirement_ids=_req_ids(requirements, "storage_persistence"),
            target_mechanisms=["storage", "localstorage", "reload", "persist", "state"],
            rationale=f"Checks exact value equality of '{primary_key}' before and after page reload.",
        )

    # 6. Link navigation check
    matched_link = _match_link(app_map, combined)
    if matched_link:
        href_path, ltxt = matched_link
        _add(
            UITestDefinition(
                id="BRW-NAV-001",
                type="ui",
                title=f"Internal link '{ltxt[:40]}' ({href_path}) loads with HTTP 200",
                priority="high",
                steps=[UITestStep(action="goto", target=href_path, timeout_ms=8000)],
                expected=[
                    UIAssertion(assertion="page_loaded"),
                    UIAssertion(assertion="http_status", expected="200"),
                ],
            ),
            role="reproduction",
            provenance="dom_observation",
            requirement_ids=_req_ids(requirements, "navigation"),
            target_mechanisms=["link", "navigation", "route"],
            rationale=f"Matched discovered internal link '{ltxt}'.",
        )

    # Generic desktop layout check (explicitly flagged is_generic=True!)
    _add(
        UITestDefinition(
            id="BRW-REG-001",
            type="ui",
            title="Desktop layout renders without horizontal overflow",
            priority="low",
            steps=[UITestStep(action="goto", target="/", timeout_ms=8000)],
            expected=[UIAssertion(assertion="no_horizontal_overflow")],
        ),
        role="regression",
        provenance="dom_observation",
        is_generic=True,
        target_mechanisms=["layout", "overflow"],
        rationale="Generic visual layout check (does NOT satisfy unrelated business requirements).",
    )
    return tests


async def plan_browser_incident_tests(
    provider: AIProvider | None,
    *,
    app_map: ApplicationMap,
    incident_description: str,
    expected_behavior: str = "",
    source_snippets: list[dict[str, Any]] | None = None,
    requirements: list[dict[str, Any]] | None = None,
    source_index: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Plan requirement-linked, source-aware allowlisted browser tests."""
    reqs = requirements or []
    s_idx = source_index or []
    det_tests = _deterministic_browser_tests(app_map, incident_description, expected_behavior, reqs, s_idx)
    used_llm = False
    llm_tests: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    llm_error: str | None = None
    model_used = "deterministic-requirement-planner"

    if provider is not None:
        compact_pages = []
        for pg in app_map.pages[:3]:
            compact_pages.append({
                "url": pg.url,
                "buttons": [{"text": b.accessible_name or b.text, "selector": b.selectors[0].model_dump() if b.selectors else None} for b in pg.buttons[:8]],
                "numeric_containers": (getattr(pg, "numeric_containers", None) or [])[:6],
                "headings": (getattr(pg, "headings", None) or [])[:4],
                "storage_keys": getattr(pg, "storage_keys", {}),
            })
        compact_src = [
            {"file": s["file"], "symbol": s["symbol"], "tags": s.get("behavior_tags", []), "events": s.get("events", []), "selectors": s.get("selectors", [])}
            for s in s_idx[:10]
        ]
        prompt = (
            "Plan up to 2 additional structured Playwright UI tests targeting untested requirements.\n"
            "STRICT RULES:\n"
            "- Output JSON ONLY: {\"tests\": [{\"id\": \"LLM-UI-001\", \"title\": \"...\", \"steps\": [...], \"expected\": [...]}]}\n"
            "- Allowed actions: goto, click, double_click, fill, select, check, uncheck, wait, reload, handle_dialog, clear_storage, press_key, key_sequence, wait_for_element, wait_for_state_change, read_text, read_numeric_value, read_storage, capture_dom_state, compare_state.\n"
            "- Allowed assertions: page_loaded, url_matches, text_visible, element_visible, element_hidden, input_value, http_status, storage_key_equals, storage_key_present, image_src_changed, no_page_errors, no_horizontal_overflow, dialog_seen, assert_number, assert_attribute, assert_state_change, assert_element_count, assert_numeric_delta, assert_calculation, assert_state_persistence.\n"
            "- NEVER output JavaScript, Python, eval, or shell commands.\n"
            f"Incident: {incident_description[:600]}\n"
            f"Requirements: {json.dumps([{'id': r['id'], 'cat': r['category'], 'stmt': r['statement'][:80]} for r in reqs[:8]])}\n"
            f"Source Index: {json.dumps(compact_src)[:900]}\n"
            f"Discovered UI: {json.dumps(compact_pages)[:900]}\n"
        )
        try:
            res = await provider.complete(
                "You are ResolveQ's safe structured browser test planner. Return valid JSON only.",
                prompt,
                max_tokens=450,
            )
            used_llm = bool(res.ok)
            model_used = res.model or model_used
            if res.ok and res.text:
                parsed = _parse_json_obj(res.text)
                for raw in ((parsed or {}).get("tests") or [])[:2]:
                    try:
                        raw_d = dict(raw)
                        raw_d["type"] = "ui"
                        defn = UITestDefinition.model_validate(raw_d)
                        llm_tests.append({
                            "test_id": defn.id,
                            "type": "ui",
                            "title": defn.title,
                            "priority": defn.priority,
                            "role": "experiment",
                            "expected_provenance": "ai_inferred",
                            "smoke_only": False,
                            "is_generic": False,
                            "partial_coverage": False,
                            "requirement_ids": [],
                            "target_mechanisms": list(_tokens(defn.title))[:6],
                            "rationale": "LLM-suggested structured browser check validated against allowlist.",
                            "definition": defn.model_dump(mode="json"),
                        })
                    except Exception as exc:
                        rejected.append({"raw": str(raw)[:160], "reason": str(exc)[:160]})
            else:
                llm_error = res.error or "Empty LLM response"
        except Exception as exc:
            llm_error = str(exc)

    seen_ids = {t["test_id"] for t in det_tests}
    planned = list(det_tests)
    for lt in llm_tests:
        if lt["test_id"] not in seen_ids:
            seen_ids.add(lt["test_id"])
            planned.append(lt)

    repro_count = sum(1 for t in planned if t.get("role") == "reproduction")
    return {
        "planned": planned,
        "repro_count": repro_count,
        "used_llm": used_llm,
        "model_used": model_used,
        "llm_error": llm_error,
        "rejected": rejected,
        "planner_source": "llm_plus_requirement_engine" if (used_llm and llm_tests) else "requirement_engine",
    }
