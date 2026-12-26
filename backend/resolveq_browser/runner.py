"""Deterministic bounded BFS. Runs only in the TestQ sandbox browser environment."""
import asyncio
import base64
import json
import sys
from pathlib import Path

from playwright.async_api import Error, TimeoutError as NavigationTimeout
from .schemas import DiscoveryRequest, ApplicationMap, PageRecord, now
from .policies import Frontier, redact, safe_url, same_origin
from .inspection import inspect_page
from .observation import Observer
from .artifacts import Artifacts, EvidenceLimit, sanitize_trace
from .browser import BrowserSession
from .dialogs import DialogController


class DiscoveryEngine:
    def __init__(self, request, output, browser_factory=BrowserSession):
        self.request = request
        self.result = ApplicationMap(run_id=request.run_id,session_id=request.session_id,
                                     base_url=request.base_url,limits=request.limits)
        self.observer = Observer(self.result)
        self.artifacts = Artifacts(output,self.result)
        self.browser = browser_factory(request,Path(output),self.observer)
        self.frontier = Frontier(request.base_url,request.limits.max_pages,request.limits.max_depth)

    async def _navigate_with_milestones(self, page, url, record, dialog_ctrl):
        nav_ms = int(self.request.limits.navigation_timeout * 1000)
        record.navigation_milestone = "none"
        dialog_ctrl.set_trigger("page_load")
        # Step 1: commit milestone (fast response receipt check)
        response = await page.goto(url, wait_until="commit", timeout=nav_ms)
        record.navigation_milestone = "commit"
        record.status = response.status if response else None
        record.final_url = safe_url(page.url)
        if not same_origin(page.url, self.request.base_url):
            raise Error("Navigation left the target application")
        # Step 2: bounded wait for domcontentloaded
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=nav_ms)
            record.navigation_milestone = "domcontentloaded"
        except NavigationTimeout:
            self.observer.observe(
                "navigation_error",
                f"Reached 'commit' (HTTP {record.status}) on {safe_url(url)}, but timed out waiting for domcontentloaded "
                f"(dialogs_handled={len(dialog_ctrl.handled)}, limit_hit={dialog_ctrl.limit_hit})",
            )
            raise
        record.navigation = "http_error" if record.status and record.status >= 400 else "ok"
        if record.navigation == "http_error":
            self.observer.observe("navigation_error", f"Observed HTTP {record.status}")
        # Small bounded observation window for initial client-side scripts/dialogs/requests.
        await page.wait_for_timeout(min(300, int(self.request.limits.action_timeout * 1000)))

    async def visit(self, context, url, depth):
        record = PageRecord(url=safe_url(url), depth=depth)
        self.result.pages.append(record)
        self.observer.page_url = record.url
        index = len(self.result.pages) - 1
        tracing = self.request.limits.trace_enabled
        if tracing:
            await context.tracing.start(screenshots=False, snapshots=False, sources=False)

        page = None
        dialog_ctrl = None
        last_error = None
        for attempt in range(2):
            page = await context.new_page()
            self.observer.attach(page)
            dialog_ctrl = DialogController(on_observe=self.observer.observe, max_dialogs=5, trigger="page_load")
            # Direct async handler registered BEFORE navigation guarantees dialog resolution in order.
            page.on("dialog", dialog_ctrl.handle)
            page.on("popup", lambda popup: asyncio.create_task(popup.close()))
            try:
                await self._navigate_with_milestones(page, url, record, dialog_ctrl)
                last_error = None
                break
            except NavigationTimeout as error:
                last_error = error
                record.navigation = "timeout"
                record.final_url = safe_url(page.url)
                self.observer.observe(
                    "navigation_error",
                    f"Navigation timeout (attempt {attempt + 1}, milestone={record.navigation_milestone}, "
                    f"dialogs={len(dialog_ctrl.handled)}): {error}",
                )
            except Error as error:
                last_error = error
                record.navigation = "failed"
                record.final_url = safe_url(page.url)
                self.observer.observe("navigation_error", f"Navigation failed (attempt {attempt + 1}): {error}")
            # Bounded single retry in fresh page only for transient timeout/error on attempt 0
            if attempt == 0 and last_error is not None:
                try:
                    await page.close()
                except Exception:
                    pass
                page = None

        try:
            if page is not None and same_origin(page.url, self.request.base_url) and not page.is_closed():
                try:
                    links = await asyncio.wait_for(
                        inspect_page(page, record, self.request.base_url, self.request.limits.max_elements),
                        timeout=max(2.0, self.request.limits.action_timeout + 1.0),
                    )
                    for item in links:
                        self.frontier.add(item["href"], depth + 1, page.url)
                except (Error, TimeoutError) as exc:
                    self.observer.observe("evidence_error", f"DOM inspection skipped/timed out: {exc}")

                # Check mobile viewport overflow (390x844) without navigating away
                if record.navigation == "ok":
                    try:
                        await page.set_viewport_size({"width": 390, "height": 844})
                        await page.wait_for_timeout(120)
                        mobile_ov = await page.evaluate(
                            "() => !!(document.documentElement && document.documentElement.scrollWidth > window.innerWidth + 2)"
                        )
                        record.viewport_overflow["mobile"] = bool(mobile_ov)
                        await page.set_viewport_size({"width": 1280, "height": 720})
                    except Exception:
                        pass

                # Capture compact DOM excerpt for failure diagnostics
                if record.navigation != "ok":
                    try:
                        excerpt = await asyncio.wait_for(
                            page.evaluate("() => (document.body ? (document.body.innerText || document.body.innerHTML) : '').slice(0, 800)"),
                            timeout=2.0,
                        )
                        record.dom_excerpt = redact(str(excerpt or ""), 800)
                    except Exception:
                        pass

            if page is not None and not page.is_closed():
                try:
                    await asyncio.wait_for(
                        self.artifacts.screenshot(page, record, index),
                        timeout=max(3.0, self.request.limits.action_timeout + 2.0),
                    )
                except (Error, TimeoutError) as exc:
                    self.observer.observe("evidence_error", f"Screenshot skipped/timed out: {exc}")
        finally:
            if dialog_ctrl is not None and dialog_ctrl.handled:
                record.dialogs = list(dialog_ctrl.handled)
                self.result.dialogs.extend(dialog_ctrl.handled)
            try:
                if tracing:
                    raw = self.artifacts.directory / f"raw-{index:03d}.zip"
                    await asyncio.wait_for(context.tracing.stop(path=str(raw)), self.request.limits.action_timeout)
                    name = f"trace-{index:03d}.zip"
                    sanitize_trace(raw, self.artifacts.directory / name, self.request.limits.max_artifact_bytes)
                    raw.unlink(missing_ok=True)
                    self.artifacts.register(name, "trace", record.url)
            except (Error, TimeoutError, ValueError) as error:
                self.observer.observe("evidence_error", f"Trace unavailable: {error}")
            finally:
                if page is not None and not page.is_closed():
                    try:
                        await page.close()
                    except Exception:
                        pass
        if not self.browser.browser.is_connected():
            raise Error("Browser disconnected")
        self.observer.endpoints()
        self.artifacts.checkpoint()

    async def crawl(self):
        context = await self.browser.open()
        while self.frontier.queue:
            url,depth = self.frontier.queue.popleft()
            await self.visit(context,url,depth)
        self.result.truncated |= self.frontier.limited
        if self.frontier.limited:
            self.observer.observe("limit_reached","Page/depth frontier limit reached")

    async def watch_budget(self):
        while True:
            self.artifacts.check_budget()
            await asyncio.sleep(0.1)

    async def run(self):
        self.artifacts.checkpoint()
        tasks = []
        try:
            async with asyncio.timeout(self.request.limits.discovery_timeout):
                tasks = [asyncio.create_task(self.crawl()),asyncio.create_task(self.watch_budget())]
                done,_ = await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    await task
                self.result.status = "completed"
        except TimeoutError:
            self.result.status = "timed_out"
            self.result.error = "Discovery deadline exceeded"
            self.observer.observe("discovery_timeout",self.result.error)
        except EvidenceLimit as error:
            self.result.status = "failed"
            self.result.truncated = True
            self.result.error = str(error)
            self.observer.observe("limit_reached",str(error))
        except Exception as error:
            self.result.status = "failed"
            self.result.error = redact(str(error))
            self.observer.observe("browser_crash",self.result.error)
        finally:
            for task in tasks:
                if not task.done(): task.cancel()
            if tasks:
                await asyncio.gather(*tasks,return_exceptions=True)
            try:
                await asyncio.wait_for(self.browser.close(),5)
            except Exception as error:
                self.observer.observe("browser_crash",f"Browser close: {error}")
            self.observer.endpoints()
            self.result.finished_at = now()
            for record in self.result.pages:
                if record.navigation == "pending":
                    record.navigation = "timeout" if self.result.status == "timed_out" else "failed"
            try:
                self.artifacts.observations()
            except EvidenceLimit as error:
                self.result.status = "failed"
                self.result.error = str(error)
            self.artifacts.checkpoint()
        return self.result


def main():
    request = DiscoveryRequest.model_validate_json(base64.b64decode(sys.argv[1],validate=True))
    output = Path("/discovery")/request.session_id
    result = asyncio.run(DiscoveryEngine(request,output).run())
    print(json.dumps({"session_id":result.session_id,"status":result.status,"pages":len(result.pages)}))
    return 0 if result.status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
