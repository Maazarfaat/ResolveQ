"""In-sandbox Playwright test runner.
Runs inside the TestQ sandbox container, executing deterministic UI tests.
"""
from __future__ import annotations

import asyncio
import base64
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from playwright.async_api import async_playwright, Page, Locator, Error as PlaywrightError, TimeoutError as PlaywrightTimeout

from resolveq_browser.test_schemas import (
    UITestDefinition,
    UITestStep,
    UIAssertion,
    SelectorSpec,
    StepResult,
    AssertionResult,
    TestExecutionResult,
    TestResultStatus,
)
from resolveq_browser.dialogs import DialogController
from resolveq_browser.policies import same_origin, safe_url, redact


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def resolve_unique_locator(page: Page, spec_provider: UITestStep | UIAssertion) -> Locator:
    """Resolve a single unique locator using candidate priority order.
    
    Priority order:
    1. test_id
    2. role / accessible_name
    3. id
    4. name
    5. stable attribute
    6. css
    
    Strict rule: locator.count() must equal 1.
    If none matches uniquely, raises ValueError (with clear error for ambiguous match or not found).
    """
    candidates: list[SelectorSpec] = []
    if getattr(spec_provider, "candidates", None):
        candidates.extend(spec_provider.candidates)
    if getattr(spec_provider, "selector", None) and spec_provider.selector:
        if spec_provider.selector not in candidates:
            candidates.append(spec_provider.selector)
    if getattr(spec_provider, "target", None) and spec_provider.target:
        candidates.append(SelectorSpec(strategy="css", value=spec_provider.target))
    if getattr(spec_provider, "expected", None) and not candidates and getattr(spec_provider, "assertion", None) in ("element_visible", "element_hidden"):
        candidates.append(SelectorSpec(strategy="css", value=spec_provider.expected))

    if not candidates:
        raise ValueError("No selector candidates provided for element resolution")

    # Sort candidates by preferred priority
    strategy_priority = {"test_id": 0, "role": 1, "id": 2, "name": 3, "attribute": 4, "css": 5}
    candidates.sort(key=lambda c: strategy_priority.get(c.strategy, 99))

    ambiguous_count = 0
    last_ambiguous_strategy = None

    for cand in candidates:
        try:
            if cand.strategy == "test_id":
                loc = page.get_by_test_id(cand.value)
            elif cand.strategy == "role":
                loc = page.get_by_role(cand.role or "button", name=cand.value, exact=cand.exact)
            elif cand.strategy == "id":
                loc = page.locator(f"#{cand.value}")
            elif cand.strategy == "name":
                loc = page.locator(f'[name="{cand.value}"]')
            elif cand.strategy == "attribute":
                if "=" in cand.value:
                    attr_name, attr_val = cand.value.split("=", 1)
                    loc = page.locator(f'[{attr_name}="{attr_val}"]')
                else:
                    loc = page.locator(f'[{cand.value}]')
            elif cand.strategy == "css":
                try:
                    loc = page.locator(cand.value)
                    count = await loc.count()
                except Exception:
                    count = 0
                if count != 1:
                    text_loc = page.get_by_text(cand.value, exact=False)
                    try:
                        if await text_loc.count() == 1:
                            loc = text_loc
                        else:
                            btn_loc = page.get_by_role("button", name=cand.value, exact=False)
                            if await btn_loc.count() == 1:
                                loc = btn_loc
                    except Exception:
                        pass
            else:
                continue

            count = await loc.count()
            if count == 1:
                return loc
            elif count > 1:
                ambiguous_count = count
                last_ambiguous_strategy = cand.strategy
        except Exception:
            continue

    if ambiguous_count > 1:
        raise ValueError(
            f"Ambiguous selector match: found {ambiguous_count} matching elements using {last_ambiguous_strategy}"
        )
    raise ValueError(f"Element not found: tried {len(candidates)} selector candidates without a unique match")


_SAFE_KEYS = frozenset({
    "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
    "Enter", "Escape", "Tab", "Space", "Backspace", "Delete",
    "Home", "End", "PageUp", "PageDown",
})
_SENSITIVE_KEY_RE = re.compile(r"(token|secret|password|passwd|auth|jwt|session_id|api_key|apikey|cookie)", re.I)


def _extract_first_number(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"-?\d+(?:,\d{3})*(?:\.\d+)?", str(text))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _safe_calc(spec: dict) -> tuple[bool, str, str]:
    """Structured arithmetic formula evaluator — ZERO eval() / exec()!"""
    op = str(spec.get("op") or "").lower()
    raw_inputs = spec.get("inputs") or []
    try:
        nums = [float(x) for x in raw_inputs]
    except (TypeError, ValueError):
        return False, str(spec.get("expected")), "non-numeric inputs"
    want = spec.get("expected")
    tol = float(spec.get("tolerance", 1e-4))
    if op == "add" and len(nums) >= 2:
        got = sum(nums)
    elif op == "sub" and len(nums) == 2:
        got = nums[0] - nums[1]
    elif op == "mul" and len(nums) >= 2:
        got = 1.0
        for n in nums:
            got *= n
    elif op == "div" and len(nums) == 2 and nums[1] != 0:
        got = nums[0] / nums[1]
    elif op == "pct_discount" and len(nums) == 2:
        got = nums[0] * (1.0 - nums[1] / 100.0)
    elif op == "pct_add" and len(nums) == 2:
        got = nums[0] * (1.0 + nums[1] / 100.0)
    else:
        return False, str(want), f"unsupported op={op}"
    try:
        want_f = float(want)
    except (TypeError, ValueError):
        return False, str(want), f"computed={got}"
    return abs(got - want_f) <= tol, f"{want_f:g}", f"{got:g}"


def _is_safe_key(k: str) -> bool:
    if k in _SAFE_KEYS:
        return True
    if len(k) == 1 and k.isalnum():
        return True
    return False


class PlaywrightTestRunner:
    """Executes a single UITestDefinition deterministically in Playwright."""

    def __init__(self, base_url: str, run_id: str, session_id: str, test_def: UITestDefinition,
                 output_dir: Path, limits: dict | None = None):
        self.base_url = base_url.rstrip("/")
        self.run_id = run_id
        self.session_id = session_id
        self.test_def = test_def
        self.output_dir = output_dir
        self.limits = limits or {}
        self.action_timeout_ms = int(self.limits.get("action_timeout", 10) * 1000)
        self.nav_timeout_ms = int(self.limits.get("navigation_timeout", 15) * 1000)
        self.test_timeout_ms = int(self.limits.get("test_timeout", 60) * 1000)

        self.console_logs: list[dict] = []
        self.network_events: list[dict] = []
        self.page_errors: list[str] = []
        self.evidence_files: list[str] = []
        self.last_http_status: int | None = None
        self.initial_image_srcs: dict[str, str] = {}
        self.dialog_ctrl: DialogController | None = None
        self.state_trace: list[dict] = []
        self.captured_values: dict = {}

    async def _capture_state(self, page: Page, label: str) -> dict:
        """Capture compact, secret-safe DOM + storage + numeric snapshot."""
        try:
            snap = await page.evaluate("""() => {
                const headings = Array.from(document.querySelectorAll('h1,h2')).slice(0, 6).map(e => (e.innerText || e.textContent || '').trim().slice(0, 140));
                const numericEls = Array.from(document.querySelectorAll(
                    '[class*="score"],[class*="total"],[class*="count"],[class*="result"],[class*="balance"],[class*="best"],[id*="score"],[id*="total"],[id*="result"],output'
                )).slice(0, 10).map(e => ({
                    sel: e.id ? '#' + e.id : (e.className ? '.' + String(e.className).trim().split(/\\s+/)[0] : e.tagName.toLowerCase()),
                    text: (e.innerText || e.textContent || '').trim().slice(0, 80)
                }));
                const local = {};
                const session = {};
                try { for (const k of Object.keys(localStorage).slice(0, 20)) local[k] = String(localStorage.getItem(k) || '').slice(0, 400); } catch (_) {}
                try { for (const k of Object.keys(sessionStorage).slice(0, 20)) session[k] = String(sessionStorage.getItem(k) || '').slice(0, 400); } catch (_) {}
                const bodyText = (document.body ? (document.body.innerText || '') : '').replace(/\\s+/g, ' ').trim().slice(0, 500);
                const tileCount = document.querySelectorAll('.tile, [class*="tile-"], [data-tile], [class*="item"], li, tr').length;
                return { url: location.href, headings, numericEls, local, session, bodyText, tileCount };
            }""")
        except Exception as exc:
            snap = {"error": redact(str(exc)), "headings": [], "numericEls": [], "local": {}, "session": {}, "bodyText": "", "tileCount": 0}
        # Redact potentially sensitive storage keys
        for area in ("local", "session"):
            clean_map = {}
            for k, v in (snap.get(area) or {}).items():
                clean_map[k] = "<redacted>" if _SENSITIVE_KEY_RE.search(k) else redact(str(v), 400)
            snap[area] = clean_map
        entry = {"label": label, "timestamp": time.time(), **snap}
        self.state_trace.append(entry)
        return entry

    async def run(self) -> TestExecutionResult:
        started_at = _utc_now()
        t0 = time.monotonic()
        step_results: list[StepResult] = []
        assertion_results: list[AssertionResult] = []
        status = TestResultStatus.PASS
        error_msg: str | None = None

        self.output_dir.mkdir(parents=True, exist_ok=True)

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                headless=True,
                chromium_sandbox=True,
                args=[
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--disable-background-networking",
                    "--disable-component-update",
                    "--disable-sync",
                ],
            )
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                device_scale_factor=1,
                locale="en-US",
                timezone_id="UTC",
                reduced_motion="reduce",
                service_workers="block",
                accept_downloads=False,
                permissions=[],
            )
            context.set_default_navigation_timeout(self.nav_timeout_ms)
            context.set_default_timeout(self.action_timeout_ms)

            # Block external navigation
            await context.route("**/*", self._handle_route)
            await context.route_web_socket("**/*", lambda ws: ws.close())

            page = await context.new_page()
            self._attach_page_observers(page)
            dialog_ctrl = DialogController(
                on_observe=lambda kind, msg: self.console_logs.append({"type": kind, "text": msg, "timestamp": time.time()}),
                max_dialogs=5,
                trigger="page_load",
            )
            self.dialog_ctrl = dialog_ctrl
            # Direct async handler registered BEFORE any step/navigation.
            page.on("dialog", dialog_ctrl.handle)

            try:
                # 1. Execute Steps
                for step in self.test_def.steps:
                    st_time = time.monotonic()
                    step_status = "ok"
                    step_err = None
                    try:
                        await self._execute_step(page, step)
                    except PlaywrightTimeout as te:
                        step_status = "timeout"
                        step_err = f"Step timed out: {te}"
                        status = TestResultStatus.TIMEOUT
                        error_msg = step_err
                        step_results.append(StepResult(
                            action=step.action, target=step.target or (step.selector.value if step.selector else None),
                            status=step_status, duration_ms=(time.monotonic() - st_time) * 1000, error=step_err
                        ))
                        break
                    except Exception as exc:
                        step_status = "error"
                        step_err = redact(str(exc))
                        status = TestResultStatus.ERROR
                        error_msg = step_err
                        step_results.append(StepResult(
                            action=step.action, target=step.target or (step.selector.value if step.selector else None),
                            status=step_status, duration_ms=(time.monotonic() - st_time) * 1000, error=step_err
                        ))
                        break

                    step_results.append(StepResult(
                        action=step.action, target=step.target or (step.selector.value if step.selector else None),
                        status=step_status, duration_ms=(time.monotonic() - st_time) * 1000, error=None
                    ))

                # 2. Evaluate Assertions if steps succeeded
                if status == TestResultStatus.PASS:
                    for assertion in self.test_def.expected:
                        ast_res = await self._evaluate_assertion(page, assertion)
                        assertion_results.append(ast_res)
                        if not ast_res.passed:
                            status = TestResultStatus.FAIL
                            if not error_msg:
                                error_msg = ast_res.error or f"Assertion failed: {ast_res.assertion} (expected {ast_res.expected!r}, got {ast_res.actual!r})"

                # 3. Capture evidence (bounded timeout so hung renderer never stalls)
                screenshot_filename = f"screenshot_{self.test_def.id}.png"
                screenshot_path = self.output_dir / screenshot_filename
                try:
                    await asyncio.wait_for(page.screenshot(path=str(screenshot_path), full_page=False), timeout=5.0)
                    self.evidence_files.append(screenshot_filename)
                except Exception:
                    pass

            except asyncio.CancelledError:
                status = TestResultStatus.CANCELLED
                error_msg = "Test execution cancelled"
            except Exception as e:
                status = TestResultStatus.ERROR
                error_msg = redact(str(e))
            finally:
                await context.close()
                await browser.close()

        # Save console logs
        console_filename = f"console_{self.test_def.id}.json"
        try:
            (self.output_dir / console_filename).write_text(
                json.dumps(self.console_logs, indent=2), encoding="utf-8"
            )
            self.evidence_files.append(console_filename)
        except Exception:
            pass

        # Save network events
        network_filename = f"network_{self.test_def.id}.json"
        try:
            (self.output_dir / network_filename).write_text(
                json.dumps(self.network_events, indent=2), encoding="utf-8"
            )
            self.evidence_files.append(network_filename)
        except Exception:
            pass

        duration_ms = (time.monotonic() - t0) * 1000
        finished_at = _utc_now()

        result = TestExecutionResult(
            test_id=self.test_def.id,
            run_id=self.run_id,
            status=status,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=round(duration_ms, 2),
            steps=step_results,
            assertions=assertion_results,
            error=error_msg,
            evidence_files=self.evidence_files,
            http_status=self.last_http_status,
            state_trace=self.state_trace,
            dialogs=list(self.dialog_ctrl.handled) if self.dialog_ctrl else [],
            captured_values=self.captured_values,
        )

        # Write result json
        result_filename = f"result_{self.test_def.id}.json"
        try:
            (self.output_dir / result_filename).write_text(
                result.model_dump_json(indent=2), encoding="utf-8"
            )
            self.evidence_files.append(result_filename)
        except Exception:
            pass

        return result

    async def _handle_route(self, route):
        url = route.request.url
        if same_origin(url, self.base_url):
            await route.continue_()
        else:
            self.network_events.append({
                "url": safe_url(url), "method": route.request.method, "blocked": True
            })
            await route.abort("blockedbyclient")

    def _attach_page_observers(self, page: Page):
        page.on("console", lambda msg: self.console_logs.append({
            "type": msg.type, "text": redact(msg.text, 2000), "timestamp": time.time()
        }))
        page.on("pageerror", lambda err: self.page_errors.append(redact(str(err), 2000)))
        page.on("requestfailed", lambda req: self.network_events.append({
            "url": safe_url(req.url), "method": req.method, "failure": str(req.failure),
        }))
        def _handle_response(resp):
            try:
                if resp.request.is_navigation_request() or resp.url == page.url:
                    self.last_http_status = resp.status
            except Exception:
                pass
        page.on("response", _handle_response)
        page.on("popup", lambda popup: asyncio.create_task(popup.close()))

    async def _execute_step(self, page: Page, step: UITestStep):
        timeout = step.timeout_ms or self.action_timeout_ms
        if self.dialog_ctrl:
            self.dialog_ctrl.set_trigger(f"{step.action}:{step.target or (step.selector.value if step.selector else '')}")
        if step.action == "goto":
            target_path = step.target if step.target.startswith("/") else f"/{step.target}"
            full_url = f"{self.base_url}{target_path}"
            response = await page.goto(full_url, wait_until="commit", timeout=timeout)
            if response:
                self.last_http_status = response.status
            await page.wait_for_load_state("domcontentloaded", timeout=timeout)
            if not same_origin(page.url, self.base_url):
                raise ValueError("Navigation left target application origin")
            await page.wait_for_timeout(min(250, self.action_timeout_ms))
            # Snapshot image srcs right after navigation for before/after image switch checks.
            try:
                srcs = await page.evaluate(
                    "() => Array.from(document.querySelectorAll('img')).slice(0, 30).map((e, i) => [e.id ? '#'+e.id : (e.getAttribute('src') || 'img-'+i), e.getAttribute('src') || e.currentSrc || ''])"
                )
                self.initial_image_srcs = {str(k): str(v) for k, v in srcs}
            except Exception:
                pass

        elif step.action == "handle_dialog":
            if self.dialog_ctrl and step.value is not None:
                self.dialog_ctrl.set_next_prompt_inputs([step.value])

        elif step.action == "clear_storage":
            await page.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (_) {} }")

        elif step.action == "reload":
            resp = await page.reload(wait_until="commit", timeout=timeout)
            if resp:
                self.last_http_status = resp.status
            await page.wait_for_load_state("domcontentloaded", timeout=timeout)
            await page.wait_for_timeout(min(250, self.action_timeout_ms))

        elif step.action == "click":
            loc = await resolve_unique_locator(page, step)
            # Capture pre-click image srcs if clicking an image or container
            try:
                srcs = await page.evaluate(
                    "() => Array.from(document.querySelectorAll('img')).slice(0, 30).map((e, i) => [String(i), e.getAttribute('src') || e.currentSrc || ''])"
                )
                if not self.initial_image_srcs:
                    self.initial_image_srcs = {str(k): str(v) for k, v in srcs}
                else:
                    for k, v in srcs:
                        self.initial_image_srcs.setdefault(f"idx:{k}", str(v))
            except Exception:
                pass
            await loc.click(timeout=timeout)
            await page.wait_for_timeout(150)

        elif step.action == "fill":
            loc = await resolve_unique_locator(page, step)
            await loc.fill(step.value or "", timeout=timeout)

        elif step.action == "select":
            loc = await resolve_unique_locator(page, step)
            await loc.select_option(step.value or "", timeout=timeout)

        elif step.action == "check":
            loc = await resolve_unique_locator(page, step)
            await loc.check(timeout=timeout)

        elif step.action == "uncheck":
            loc = await resolve_unique_locator(page, step)
            await loc.uncheck(timeout=timeout)

        elif step.action == "wait":
            await page.wait_for_timeout(step.timeout_ms or 1000)

        elif step.action == "double_click":
            loc = await resolve_unique_locator(page, step)
            await loc.dblclick(timeout=timeout)
            await page.wait_for_timeout(150)

        elif step.action == "wait_for_element":
            loc = await resolve_unique_locator(page, step)
            await loc.wait_for(state="visible", timeout=timeout)

        elif step.action == "wait_for_state_change":
            prev = self.state_trace[-1] if self.state_trace else await self._capture_state(page, "wait_baseline")
            deadline = time.monotonic() + (step.timeout_ms or 2500) / 1000.0
            while time.monotonic() < deadline:
                cur = await self._capture_state(page, "wait_poll")
                if cur.get("bodyText") != prev.get("bodyText") or cur.get("local") != prev.get("local"):
                    break
                self.state_trace.pop()
                await page.wait_for_timeout(150)

        elif step.action == "press_key":
            key = str(step.value or step.target or "").strip()
            if not _is_safe_key(key):
                raise ValueError(f"Key '{key}' is not in the safe keyboard allowlist")
            await page.keyboard.press(key)
            await page.wait_for_timeout(180)

        elif step.action == "key_sequence":
            raw = str(step.value or step.target or "").strip()
            keys = [k.strip() for k in re.split(r"[,;\s]+", raw) if k.strip()][:24]
            if not keys:
                raise ValueError("key_sequence requires at least one key")
            for k in keys:
                if not _is_safe_key(k):
                    raise ValueError(f"Key '{k}' is not in the safe keyboard allowlist")
                await page.keyboard.press(k)
                await page.wait_for_timeout(140)

        elif step.action == "read_text":
            key_name = (step.value or step.target or "text")[:60]
            if step.selector or step.candidates:
                loc = await resolve_unique_locator(page, step)
                txt = (await loc.inner_text(timeout=timeout)).strip()[:400]
            elif step.target:
                loc = page.locator(step.target).first
                txt = (await loc.inner_text(timeout=timeout)).strip()[:400]
            else:
                txt = ""
            self.captured_values[key_name] = redact(txt, 400)

        elif step.action == "read_attribute":
            loc = await resolve_unique_locator(page, step)
            attr_name = str(step.value or "href").strip()
            val = await loc.get_attribute(attr_name, timeout=timeout)
            self.captured_values[f"attr:{attr_name}"] = redact(str(val or ""), 300)

        elif step.action == "read_numeric_value":
            key_name = (step.value or step.target or "number")[:60]
            if step.selector or step.candidates:
                loc = await resolve_unique_locator(page, step)
            elif step.target:
                loc = page.locator(step.target).first
            else:
                loc = None
            if loc is not None:
                # Strip transient floating animation children (e.g. "+4" score popups) before parsing!
                txt = await loc.evaluate("""el => {
                    const clone = el.cloneNode(true);
                    clone.querySelectorAll('[class*="addition"],[class*="floating"],[class*="delta"],[class*="anim"]').forEach(n => n.remove());
                    return (clone.innerText || clone.textContent || '').trim();
                }""")
            else:
                txt = ""
            self.captured_values[key_name] = _extract_first_number(txt)
            self.captured_values[f"{key_name}__raw"] = redact(str(txt), 120)

        elif step.action == "read_storage":
            raw_key = str(step.target or step.value or "").strip()
            area = "sessionStorage" if raw_key.startswith("session:") else "localStorage"
            clean_key = raw_key.split(":", 1)[1] if ":" in raw_key else raw_key
            if _SENSITIVE_KEY_RE.search(clean_key):
                self.captured_values[f"storage:{clean_key}"] = "<redacted>"
            else:
                val = await page.evaluate(f"([k]) => window.{area}.getItem(k)", [clean_key])
                self.captured_values[f"storage:{clean_key}"] = redact(str(val), 600) if val is not None else None

        elif step.action == "capture_dom_state":
            lbl = str(step.value or step.target or f"snap_{len(self.state_trace)}")[:60]
            await self._capture_state(page, lbl)

        elif step.action == "compare_state":
            if len(self.state_trace) >= 2:
                a, b = self.state_trace[-2], self.state_trace[-1]
                self.captured_values["state_changed"] = (
                    a.get("bodyText") != b.get("bodyText")
                    or a.get("local") != b.get("local")
                    or a.get("session") != b.get("session")
                    or a.get("numericEls") != b.get("numericEls")
                )

    async def _evaluate_assertion(self, page: Page, assertion: UIAssertion) -> AssertionResult:
        ast_name = assertion.assertion
        expected = assertion.expected

        try:
            if ast_name == "page_loaded":
                ready_state = await page.evaluate("document.readyState")
                dom_ready = ready_state in ("interactive", "complete")
                http_ok = True
                if self.last_http_status is not None and self.last_http_status >= 400:
                    http_ok = False
                passed = dom_ready and http_ok
                actual = f"{ready_state} (HTTP {self.last_http_status})" if self.last_http_status is not None else ready_state
                err = None
                if not dom_ready:
                    err = f"DOM ready state was '{ready_state}', expected 'interactive' or 'complete'"
                elif not http_ok:
                    err = f"Navigation returned HTTP {self.last_http_status} (application route failed to serve)"
                return AssertionResult(assertion=ast_name, passed=passed, expected="complete", actual=actual, error=err)

            elif ast_name == "url_matches":
                current_url = page.url
                passed = bool(re.search(expected, current_url)) if expected else False
                return AssertionResult(assertion=ast_name, passed=passed, expected=expected, actual=current_url)

            elif ast_name == "text_visible":
                loc = page.get_by_text(expected)
                count = await loc.count()
                visible = False
                if count > 0:
                    visible = await loc.first.is_visible()
                return AssertionResult(assertion=ast_name, passed=visible, expected=expected, actual=f"visible={visible}")

            elif ast_name == "element_visible":
                loc = await resolve_unique_locator(page, assertion)
                visible = await loc.is_visible()
                return AssertionResult(assertion=ast_name, passed=visible, expected="visible", actual=f"visible={visible}")

            elif ast_name == "element_hidden":
                try:
                    loc = await resolve_unique_locator(page, assertion)
                    hidden = await loc.is_hidden()
                except ValueError as ve:
                    # If element was not found, it is hidden/absent
                    hidden = "not found" in str(ve).lower()
                return AssertionResult(assertion=ast_name, passed=hidden, expected="hidden", actual=f"hidden={hidden}")

            elif ast_name == "input_value":
                loc = await resolve_unique_locator(page, assertion)
                val = await loc.input_value()
                passed = (val == expected)
                return AssertionResult(assertion=ast_name, passed=passed, expected=expected, actual=val)

            elif ast_name == "http_status":
                passed = (self.last_http_status == int(expected)) if self.last_http_status is not None else False
                return AssertionResult(assertion=ast_name, passed=passed, expected=str(expected), actual=str(self.last_http_status))

            elif ast_name == "storage_key_equals":
                raw_exp = expected or ""
                area = "localStorage"
                if raw_exp.startswith("session:"):
                    area = "sessionStorage"
                    raw_exp = raw_exp[len("session:"):]
                elif raw_exp.startswith("local:"):
                    raw_exp = raw_exp[len("local:"):]
                key, want_val = raw_exp.split("=", 1)
                actual_val = await page.evaluate(f"([k]) => window.{area}.getItem(k)", [key])
                passed = (actual_val == want_val)
                return AssertionResult(assertion=ast_name, passed=passed, expected=f"{key}={want_val}", actual=str(actual_val))

            elif ast_name == "storage_key_present":
                raw_exp = expected or ""
                area = "localStorage"
                if raw_exp.startswith("session:"):
                    area = "sessionStorage"
                    raw_exp = raw_exp[len("session:"):]
                elif raw_exp.startswith("local:"):
                    raw_exp = raw_exp[len("local:"):]
                actual_val = await page.evaluate(f"([k]) => window.{area}.getItem(k)", [raw_exp])
                passed = (actual_val is not None and str(actual_val) != "")
                return AssertionResult(assertion=ast_name, passed=passed, expected=f"{raw_exp} non-empty", actual=str(actual_val))

            elif ast_name == "image_src_changed":
                current_srcs = await page.evaluate(
                    "() => Array.from(document.querySelectorAll('img')).slice(0, 30).map((e, i) => [String(i), e.getAttribute('src') || e.currentSrc || ''])"
                )
                changed = False
                before_list = [v for k, v in self.initial_image_srcs.items() if k.startswith("idx:")]
                after_list = [str(v) for _, v in current_srcs]
                for i, aft in enumerate(after_list):
                    bef = self.initial_image_srcs.get(f"idx:{i}")
                    if bef is not None and bef != aft:
                        changed = True
                        break
                if not changed and before_list and after_list and before_list != after_list:
                    changed = True
                return AssertionResult(
                    assertion=ast_name,
                    passed=changed,
                    expected="image src changes after click",
                    actual=f"changed={changed} ({after_list[:2]})",
                )

            elif ast_name == "no_page_errors":
                passed = len(self.page_errors) == 0
                return AssertionResult(
                    assertion=ast_name,
                    passed=passed,
                    expected="0 uncaught JS errors",
                    actual=f"{len(self.page_errors)} error(s)" + (f": {self.page_errors[0][:160]}" if self.page_errors else ""),
                )

            elif ast_name == "no_horizontal_overflow":
                ov = await page.evaluate("() => !!(document.documentElement && document.documentElement.scrollWidth > window.innerWidth + 2)")
                return AssertionResult(
                    assertion=ast_name,
                    passed=not bool(ov),
                    expected="no horizontal overflow",
                    actual="overflow" if ov else "fits viewport",
                )

            elif ast_name == "dialog_seen":
                handled = self.dialog_ctrl.handled if self.dialog_ctrl else []
                want_type = (expected or "").strip().lower()
                if want_type:
                    matched = [d for d in handled if d.get("type") == want_type]
                    passed = len(matched) > 0
                else:
                    passed = len(handled) > 0
                return AssertionResult(
                    assertion=ast_name,
                    passed=passed,
                    expected=f"dialog type={want_type or 'any'}",
                    actual=f"seen={len(handled)} ({[d.get('type') for d in handled]})",
                )

            elif ast_name == "assert_number":
                raw_exp = str(expected or "").strip()
                op = "eq"
                want_s = raw_exp
                for pfx, name in ((">=", "gte"), ("<=", "lte"), (">", "gt"), ("<", "lt"), ("!=", "neq"), ("==", "eq")):
                    if raw_exp.startswith(pfx):
                        op = name
                        want_s = raw_exp[len(pfx):].strip()
                        break
                want = float(want_s)
                if assertion.selector or assertion.candidates:
                    loc = await resolve_unique_locator(page, assertion)
                    raw_num_txt = await loc.evaluate("""el => {
                        const clone = el.cloneNode(true);
                        clone.querySelectorAll('[class*="addition"],[class*="floating"],[class*="delta"],[class*="anim"]').forEach(n => n.remove());
                        return (clone.innerText || clone.textContent || '').trim();
                    }""")
                    actual = _extract_first_number(raw_num_txt)
                else:
                    # Fallback to latest captured numeric value
                    num_vals = [v for k, v in self.captured_values.items() if isinstance(v, (int, float)) and not k.endswith("__raw")]
                    actual = float(num_vals[-1]) if num_vals else None
                if actual is None:
                    return AssertionResult(assertion=ast_name, passed=False, expected=raw_exp, actual="None", error="No numeric value found")
                passed = (
                    (op == "eq" and abs(actual - want) <= 1e-4) or
                    (op == "neq" and abs(actual - want) > 1e-4) or
                    (op == "gte" and actual >= want) or
                    (op == "lte" and actual <= want) or
                    (op == "gt" and actual > want) or
                    (op == "lt" and actual < want)
                )
                return AssertionResult(assertion=ast_name, passed=passed, expected=raw_exp, actual=f"{actual:g}")

            elif ast_name == "assert_attribute":
                loc = await resolve_unique_locator(page, assertion)
                attr_name, want_val = (expected or "").split("=", 1) if "=" in (expected or "") else ("class", expected or "")
                actual_val = str(await loc.get_attribute(attr_name.strip()) or "")
                passed = want_val.strip() in actual_val
                return AssertionResult(assertion=ast_name, passed=passed, expected=f"{attr_name}={want_val}", actual=actual_val[:200])

            elif ast_name == "assert_state_change":
                if len(self.state_trace) < 2:
                    await self._capture_state(page, "auto_after")
                if len(self.state_trace) < 2:
                    return AssertionResult(assertion=ast_name, passed=False, expected="state changed", actual="insufficient snapshots")
                first_s, last_s = self.state_trace[0], self.state_trace[-1]
                # Compare specific label pair if expected='labelA->labelB'
                if expected and "->" in expected:
                    la, lb = [x.strip() for x in expected.split("->", 1)]
                    sa = next((s for s in self.state_trace if s.get("label") == la), first_s)
                    sb = next((s for s in self.state_trace if s.get("label") == lb), last_s)
                    first_s, last_s = sa, sb
                changed = (
                    first_s.get("bodyText") != last_s.get("bodyText")
                    or first_s.get("local") != last_s.get("local")
                    or first_s.get("session") != last_s.get("session")
                    or first_s.get("numericEls") != last_s.get("numericEls")
                    or first_s.get("tileCount") != last_s.get("tileCount")
                )
                diffs = []
                if first_s.get("numericEls") != last_s.get("numericEls"):
                    diffs.append(f"numeric {first_s.get('numericEls')[:2]} -> {last_s.get('numericEls')[:2]}")
                if first_s.get("local") != last_s.get("local"):
                    diffs.append("localStorage updated")
                if first_s.get("bodyText") != last_s.get("bodyText"):
                    diffs.append("DOM text updated")
                if first_s.get("tileCount") != last_s.get("tileCount"):
                    diffs.append(f"items {first_s.get('tileCount')} -> {last_s.get('tileCount')}")
                return AssertionResult(
                    assertion=ast_name,
                    passed=changed,
                    expected="observable DOM/storage/numeric state change",
                    actual=", ".join(diffs) if diffs else "no change detected",
                )

            elif ast_name == "assert_element_count":
                sel = (assertion.selector.value if assertion.selector else None) or (expected.split(":", 1)[0] if expected and ":" in expected else "div")
                want_expr = expected.split(":", 1)[1] if expected and ":" in expected else (expected or ">=1")
                cnt = await page.locator(sel).count()
                want_n = int(re.sub(r"[^0-9]", "", want_expr) or "1")
                if want_expr.startswith(">="):
                    passed = cnt >= want_n
                elif want_expr.startswith(">"):
                    passed = cnt > want_n
                elif want_expr.startswith("<="):
                    passed = cnt <= want_n
                else:
                    passed = cnt == want_n
                return AssertionResult(assertion=ast_name, passed=passed, expected=f"{sel} {want_expr}", actual=str(cnt))

            elif ast_name == "assert_numeric_delta":
                # expected format: "before_key->after_key:>=0" or "keyA->keyB:eq:0"
                parts = (expected or "").split(":")
                pair = parts[0]
                op_expr = parts[1] if len(parts) > 1 else ">=0"
                ka, kb = [x.strip() for x in pair.split("->", 1)] if "->" in pair else ("before", "after")
                va = self.captured_values.get(ka)
                vb = self.captured_values.get(kb)
                if not isinstance(va, (int, float)) or not isinstance(vb, (int, float)):
                    return AssertionResult(assertion=ast_name, passed=False, expected=expected, actual=f"{va} -> {vb}", error="Missing numeric captures")
                delta = vb - va
                if op_expr.startswith(">="):
                    passed = delta >= float(op_expr[2:])
                elif op_expr.startswith(">"):
                    passed = delta > float(op_expr[1:])
                elif op_expr.startswith("=="):
                    passed = abs(delta - float(op_expr[2:])) <= 1e-4
                else:
                    passed = delta != 0
                return AssertionResult(assertion=ast_name, passed=passed, expected=f"delta({ka}->{kb}) {op_expr}", actual=f"{va:g} -> {vb:g} (delta={delta:+g})")

            elif ast_name == "assert_calculation":
                spec = json.loads(expected or "{}")
                passed, want_s, got_s = _safe_calc(spec)
                # Optionally compare against live captured DOM number if 'compare_key' is specified
                ck = spec.get("compare_key")
                if ck and ck in self.captured_values and isinstance(self.captured_values[ck], (int, float)):
                    live = float(self.captured_values[ck])
                    try:
                        passed = abs(live - float(want_s)) <= float(spec.get("tolerance", 1e-4))
                        got_s = f"live={live:g} (formula={got_s})"
                    except ValueError:
                        passed = False
                return AssertionResult(assertion=ast_name, passed=passed, expected=f"{spec.get('op')}({spec.get('inputs')})={want_s}", actual=got_s)

            elif ast_name == "assert_state_persistence":
                # Verify storage key matches across 'before_reload' and 'after_reload' snapshots
                raw_key = str(expected or "").strip()
                area = "session" if raw_key.startswith("session:") else "local"
                clean_key = raw_key.split(":", 1)[1] if ":" in raw_key else raw_key
                bef = next((s for s in self.state_trace if "before" in str(s.get("label", "")).lower()), self.state_trace[0] if self.state_trace else None)
                aft = next((s for s in reversed(self.state_trace) if "after" in str(s.get("label", "")).lower() or "reload" in str(s.get("label", "")).lower()), self.state_trace[-1] if self.state_trace else None)
                if not bef or not aft:
                    return AssertionResult(assertion=ast_name, passed=False, expected=f"{clean_key} persisted", actual="missing snapshots")
                bv = (bef.get(area) or {}).get(clean_key)
                av = (aft.get(area) or {}).get(clean_key)
                passed = bool(bv) and (bv == av)
                return AssertionResult(
                    assertion=ast_name,
                    passed=passed,
                    expected=f"{clean_key} unchanged ({str(bv)[:80]})",
                    actual=f"before={str(bv)[:80]} | after={str(av)[:80]}",
                )

            else:
                return AssertionResult(assertion=ast_name, passed=False, error=f"Unknown assertion: {ast_name}")

        except Exception as e:
            return AssertionResult(assertion=ast_name, passed=False, error=redact(str(e)))


def main():
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: python -m resolveq_browser.test_runner <base64_payload>\n")
        return 1

    payload_json = base64.b64decode(sys.argv[1]).decode("utf-8")
    data = json.loads(payload_json)

    base_url = data["base_url"]
    run_id = data["run_id"]
    session_id = data["session_id"]
    test_def = UITestDefinition.model_validate(data["test_definition"])
    output_dir = Path(data.get("output_dir", f"/discovery/{session_id}"))
    limits = data.get("limits", {})

    runner = PlaywrightTestRunner(base_url, run_id, session_id, test_def, output_dir, limits)
    result = asyncio.run(runner.run())
    sys.stdout.write(result.model_dump_json() + "\n")
    return 0 if result.status == TestResultStatus.PASS else (2 if result.status == TestResultStatus.FAIL else 1)


if __name__ == "__main__":
    raise SystemExit(main())
