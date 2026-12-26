"""In-sandbox loopback health checker.

Reused from TestQ backend/app/services/health_checker.py.
"""
from __future__ import annotations

import asyncio
import time

from app.schemas.common import HealthCheckResult


class HealthChecker:
    def __init__(self, max_retries: int = 25, retry_interval: float = 0.6, timeout: float = 4.0):
        self.max_retries = max_retries
        self.retry_interval = retry_interval
        self.timeout = timeout

    async def check_sandbox(
        self,
        sandbox,
        container_id: str,
        port: int,
        control,
        blocking,
        exec_id: str | None = None,
        fallback_paths: tuple[str, ...] = (),
    ) -> HealthCheckResult:
        url = f"http://127.0.0.1:{port}/health"
        error = "Application did not respond"
        attempts_log: list[str] = []
        attempt = 0
        for attempt in range(1, self.max_retries + 1):
            control.check()
            if exec_id:
                state = await blocking(sandbox.client.api.exec_inspect, exec_id)
                if not state["Running"]:
                    error = f"Application exited early with code {state['ExitCode']}"
                    break
            t0 = time.monotonic()
            result = await blocking(
                sandbox.execute,
                container_id,
                f"curl --noproxy '*' --max-time {self.timeout} -s -o /dev/null -w '%{{http_code}}' {url}",
                timeout=self.timeout + 2,
                source="_health_probe",
            )
            elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
            code = int(result.stdout.strip()) if result.stdout.strip().isdigit() else 0
            if result.exit_code == 0 and 200 <= code < 400:
                attempts_log.append(f"Attempt {attempt}: HTTP {code} ({elapsed_ms}ms)")
                return HealthCheckResult(
                    is_healthy=True,
                    url=url,
                    status_code=code,
                    response_time_ms=elapsed_ms,
                    attempts=attempt,
                    details="; ".join(attempts_log),
                )
            # Server is already accepting HTTP requests (e.g. 404 on /health); check configured fallbacks immediately.
            if fallback_paths and result.exit_code == 0 and code >= 400:
                for fb_path in fallback_paths:
                    fb_url = f"http://127.0.0.1:{port}{fb_path}"
                    fb_res = await blocking(
                        sandbox.execute,
                        container_id,
                        f"curl --noproxy '*' --max-time {self.timeout} -s -o /dev/null -w '%{{http_code}}' {fb_url}",
                        timeout=self.timeout + 2,
                        source="readiness_fallback",
                    )
                    fb_code = int(fb_res.stdout.strip()) if fb_res.stdout.strip().isdigit() else 0
                    if fb_res.exit_code == 0 and 200 <= fb_code < 400:
                        attempts_log.append(f"Attempt {attempt}: {fb_path} HTTP {fb_code} ({elapsed_ms}ms)")
                        return HealthCheckResult(
                            is_healthy=True,
                            url=fb_url,
                            status_code=fb_code,
                            response_time_ms=elapsed_ms,
                            attempts=attempt,
                            details="; ".join(attempts_log),
                        )
            attempts_log.append(f"Attempt {attempt}: HTTP {code or 'pending'}")
            error = f"HTTP {code}: {result.stderr[:200]}"
            until = time.monotonic() + self.retry_interval
            while time.monotonic() < until:
                control.check()
                await asyncio.sleep(0.1)
        return HealthCheckResult(
            is_healthy=False,
            url=url,
            error=error,
            attempts=attempt,
            details="; ".join(attempts_log),
        )
