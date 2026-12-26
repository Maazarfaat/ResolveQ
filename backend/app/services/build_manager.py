"""Build manager reused from TestQ backend/app/services/build_manager.py.

Adapted for ResolveQ: skips unnecessary pip install for FastAPI apps whose
base dependencies are already preinstalled in resolveq-sandbox-python:latest,
allowing full offline/sandbox execution.
"""
from __future__ import annotations

from app.config import settings
from app.schemas.common import ExecutionResult, ProjectConfig


class BuildError(Exception):
    def __init__(self, stage: str, result: ExecutionResult):
        self.stage = stage
        self.result = result
        detail = "timed out" if result.timed_out else f"exit_code={result.exit_code}"
        super().__init__(f"{stage} failed ({detail}): {(result.stderr or result.stdout)[-1500:]}")


class BuildManager:
    def __init__(self, sandbox):
        self.sandbox = sandbox

    @staticmethod
    def workdir(config: ProjectConfig) -> str:
        return "/workspace" + ("/" + config.project_dir if config.project_dir != "." else "")

    def verify_runtime_deps(self, container_id: str, config: ProjectConfig) -> ExecutionResult:
        """Verify required Python packages exist inside the hardened image without network access."""
        res = self.sandbox.execute(
            container_id,
            "python -c 'import fastapi, uvicorn, pydantic, httpx; print(\"DEPS_OK\")'",
            timeout=30,
            working_dir=self.workdir(config),
            source="verify_deps",
        )
        if res.timed_out or res.exit_code != 0:
            raise BuildError("verify_deps", res)
        return res

    def install_dependencies(self, container_id: str, config: ProjectConfig, timeout: float | None = None) -> ExecutionResult:
        if config.framework == "static-web":
            return ExecutionResult(command="noop", exit_code=0, stdout="No dependencies required for static web app")
        if config.framework == "fastapi":
            # Try preinstalled check first so ResolveQ stays network-free at runtime
            try:
                return self.verify_runtime_deps(container_id, config)
            except BuildError:
                pass
        cmd = config.install_command
        if config.framework == "fastapi" and cmd.startswith("pip install"):
            # Safe low-risk speedup: prefer wheels, disable pip version check & interactive prompts
            cmd = f"{cmd} --prefer-binary --no-cache-dir --no-input --disable-pip-version-check"
        env = None
        if config.framework in ("nextjs", "vite-react", "express", "nodejs"):
            env = {
                "NODE_ENV": "development",
                "NPM_CONFIG_PRODUCTION": "false",
                "NPM_CONFIG_LEGACY_PEER_DEPS": "true",
                "NPM_CONFIG_AUDIT": "false",
                "NPM_CONFIG_FUND": "false",
            }
        res = self.sandbox.execute(
            container_id,
            cmd,
            timeout=timeout or settings.docker_timeout,
            working_dir=self.workdir(config),
            source="install",
            environment=env,
        )
        if res.timed_out or res.exit_code != 0:
            raise BuildError("install", res)
        return res

    def build_project(self, container_id: str, config: ProjectConfig, timeout: float | None = None) -> ExecutionResult | None:
        if not config.build_command:
            return None
        res = self.sandbox.execute(
            container_id,
            config.build_command,
            timeout=timeout or settings.docker_timeout,
            working_dir=self.workdir(config),
            source="build",
            environment={
                "NODE_ENV": "production",
                "NEXT_TELEMETRY_DISABLED": "1",
            },
        )
        if res.timed_out or res.exit_code != 0:
            raise BuildError("build", res)
        return res

    def start_application(self, container_id: str, config: ProjectConfig) -> str:
        return self.sandbox.execute_detached(
            container_id,
            config.start_command,
            working_dir=self.workdir(config),
            environment={"NODE_ENV": "production", "PORT": str(config.expected_port), "HOST": "127.0.0.1", "PYTHONUNBUFFERED": "1"},
        )
