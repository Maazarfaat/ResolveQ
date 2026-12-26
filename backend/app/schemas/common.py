"""Common schemas reused from TestQ backend/app/schemas/common.py."""
from datetime import datetime
from pydantic import BaseModel, Field


class ProjectConfig(BaseModel):
    language: str = Field(..., description="Primary language: python, javascript, typescript")
    framework: str = Field(..., description="Framework: fastapi, nodejs, nextjs, vite-react")
    package_manager: str = Field(..., description="Package manager: pip, npm, yarn, pnpm")
    install_command: str = Field(...)
    build_command: str | None = None
    start_command: str = Field(...)
    expected_port: int = Field(8000, ge=1, le=65535)
    project_dir: str = "."
    has_dockerfile: bool = False
    detected_files: list[str] = Field(default_factory=list)


class ExecutionResult(BaseModel):
    command: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float = 0.0
    timed_out: bool = False


class SandboxConfig(BaseModel):
    image: str
    cpu_limit: float = 1.5
    memory_limit: str = "1g"
    pids_limit: int = 256
    timeout: float = Field(180.0, gt=0)
    working_dir: str = "/workspace"
    environment: dict[str, str] = Field(default_factory=dict)
    port_mappings: dict[int, int] = Field(default_factory=dict)
    browser_enabled: bool = False
    seccomp_profile: str | None = None


class HealthCheckResult(BaseModel):
    is_healthy: bool
    url: str
    status_code: int | None = None
    response_time_ms: float | None = None
    error: str | None = None
    attempts: int = 0
    details: str | None = None
