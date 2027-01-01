"""ResolveQ settings resolved against the ResolveQ repository root.

Adapted from TestQ backend/app/config.py with independent ResolveQ paths,
ports (8001/3001), database (resolveq.db), and Ollama model (qwen2.5-coder:3b).
"""
from pathlib import Path
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

APP_ROOT = Path(__file__).resolve().parents[2]


def absolute_path(value: str) -> str:
    path = Path(value).expanduser()
    return str((path if path.is_absolute() else APP_ROOT / path).resolve())


class Settings(BaseSettings):
    APP_ROOT: Path = APP_ROOT
    app_version: str = "1.2.0"
    database_url: str = "sqlite+aiosqlite:///./resolveq.db"

    ai_provider: str = "ollama"
    ollama_host: str = "http://127.0.0.1:11434"
    ai_model: str = "qwen2.5-coder:3b"
    ai_keep_alive: str = "30m"
    ai_num_predict: int = Field(900, ge=128, le=4096)
    ai_enabled: bool = True
    ai_max_retries: int = Field(2, ge=0, le=5)
    ai_request_timeout: float = Field(120.0, gt=0, le=300)
    ai_preflight_timeout: float = Field(15.0, gt=0, le=60)
    ai_agent_timeout: float = Field(90.0, gt=0, le=300)
    ai_max_output_bytes: int = Field(262144, ge=1024, le=1048576)

    sandbox_python_image: str = "resolveq-sandbox-python:latest"
    sandbox_python_browser_image: str = "resolveq-sandbox-python-browser:latest"
    sandbox_node_image: str = "resolveq-sandbox-node:latest"
    seccomp_browser_path: str = "../sandbox/seccomp-browser.json"
    max_repo_size_mb: int = Field(500, ge=10, le=2048)
    git_clone_timeout: float = Field(180.0, gt=5, le=600)
    docker_timeout: float = Field(180.0, gt=0)
    investigation_timeout: float = Field(600.0, gt=0)
    docker_api_timeout: float = Field(20.0, gt=0)
    docker_cpu_limit: float = Field(1.5, gt=0)
    docker_memory_limit: str = "1g"
    docker_pids_limit: int = Field(256, ge=32, le=1024)

    host: str = "127.0.0.1"
    backend_port: int = Field(8001, ge=1, le=65535)
    frontend_port: int = Field(3001, ge=1, le=65535)
    # Optional comma-separated explicit allowed CORS origins for a hosted frontend (e.g. Vercel).
    # Wildcard '*' is rejected by main.py to preserve strict origin controls.
    cors_allowed_origins: str = ""

    # Public web hosting controls (Iteration 4). Default PUBLIC_MODE=False preserves
    # 100% existing offline local START_RESOLVEQ.bat behaviour unchanged.
    public_mode: bool = False
    auth_secret: str = ""
    auth_token_ttl_seconds: int = Field(86400, ge=300, le=604800)
    admin_username: str = "admin"
    admin_password: str = ""
    demo_user_username: str = ""
    demo_user_password: str = ""
    public_max_concurrent: int = Field(1, ge=1, le=4)
    public_max_queue: int = Field(5, ge=1, le=20)
    rate_limit_requests_per_min: int = Field(60, ge=5, le=600)
    rate_limit_investigations_per_hour: int = Field(10, ge=1, le=100)
    # Explicit comma-separated IDs permitted read-only for guests (empty by default).
    public_showcase_ids: str = ""

    evidence_dir: str = "./evidence"
    workspaces_dir: str = "./workspaces"
    demo_repo_dir: str = "./demo/repos"
    managed_deploy_dir: str = "./demo/managed_deploy"
    log_dir: str = "./logs"
    log_level: str = "INFO"

    max_reproduction_attempts: int = Field(3, ge=1, le=5)
    max_conflict_reexecutions: int = Field(2, ge=1, le=5)
    max_hypotheses: int = Field(5, ge=1, le=8)

    model_config = SettingsConfigDict(
        env_file=APP_ROOT / ".env",
        env_file_encoding="utf-8",
        validate_default=True,
        extra="ignore",
    )

    @field_validator("database_url")
    @classmethod
    def normalize_database(cls, value: str) -> str:
        url = make_url(value)
        if url.drivername in {"sqlite", "sqlite+aiosqlite"}:
            database = url.database
            if database and database != ":memory:":
                database = absolute_path(database)
            url = url.set(drivername="sqlite+aiosqlite", database=database)
        return url.render_as_string(hide_password=False)

    @field_validator("evidence_dir", "workspaces_dir", "demo_repo_dir", "managed_deploy_dir", "log_dir")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return absolute_path(value)

    @property
    def evidence_path(self) -> Path:
        path = Path(self.evidence_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def workspaces_path(self) -> Path:
        path = Path(self.workspaces_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def demo_repo_path(self) -> Path:
        return Path(self.demo_repo_dir)

    @property
    def managed_deploy_path(self) -> Path:
        path = Path(self.managed_deploy_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def log_path(self) -> Path:
        path = Path(self.log_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()
