"""Extended Project Detector for ResolveQ.

Adapted from TestQ backend/app/services/project_detector.py.
Supports: FastAPI, Next.js, React+Vite, Express/Node.js, and Static HTML/CSS/JS.
Rejects unsupported ecosystems honestly (Java, Rust, Go, Ruby, PHP, .NET, etc.).
Always binds servers to loopback 127.0.0.1 for isolated runtime safety.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from app.schemas.common import ProjectConfig


class DetectionError(Exception):
    pass


class UnsupportedProjectError(DetectionError):
    def __init__(self, detected: str, message: str = ""):
        self.detected = detected
        super().__init__(message or f"Unsupported technology: {detected}")


UNSUPPORTED_INDICATORS = {
    "pom.xml": "Java / Maven",
    "build.gradle": "Java / Gradle",
    "build.gradle.kts": "Kotlin / Gradle",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "Gemfile": "Ruby",
    "composer.json": "PHP",
    "Package.swift": "Swift",
    "mix.exs": "Elixir",
    "pubspec.yaml": "Dart / Flutter",
}


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _file_exists(repo_path: Path, *names: str) -> str | None:
    for name in names:
        if (repo_path / name).exists():
            return name
    return None


def _detect_package_manager(repo_path: Path) -> str:
    if (repo_path / "pnpm-lock.yaml").exists():
        return "pnpm"
    if (repo_path / "yarn.lock").exists():
        return "yarn"
    return "npm"


def _get_install_command(pm: str, has_lockfile: bool) -> str:
    if pm == "pnpm":
        return "pnpm install --frozen-lockfile" if has_lockfile else "pnpm install"
    if pm == "yarn":
        return "yarn install --frozen-lockfile" if has_lockfile else "yarn install"
    return "npm ci" if has_lockfile else "npm install"


def _check_unsupported(repo_path: Path) -> str | None:
    for filename, tech in UNSUPPORTED_INDICATORS.items():
        if (repo_path / filename).exists():
            return tech
    if any(repo_path.glob("*.csproj")):
        return "C# / .NET"
    return None


def _detect_nextjs(repo_path: Path, pkg: dict) -> ProjectConfig | None:
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    if "next" not in deps:
        return None
    pm = _detect_package_manager(repo_path)
    has_lock = _file_exists(repo_path, "package-lock.json", "yarn.lock", "pnpm-lock.yaml") is not None
    scripts = pkg.get("scripts", {})
    has_ts = (repo_path / "tsconfig.json").exists()
    cfg = _file_exists(repo_path, "next.config.js", "next.config.mjs", "next.config.ts")
    return ProjectConfig(
        language="typescript" if has_ts else "javascript",
        framework="nextjs",
        package_manager=pm,
        install_command=_get_install_command(pm, has_lock),
        build_command=f"{pm} run build" if "build" in scripts else "npx next build",
        start_command=f"{pm} run start -- -H 127.0.0.1 -p 3000" if "start" in scripts else "npx next start -H 127.0.0.1 -p 3000",
        expected_port=3000,
        has_dockerfile=(repo_path / "Dockerfile").exists(),
        detected_files=[x for x in ("package.json", cfg, "tsconfig.json" if has_ts else None) if x],
    )


def _detect_vite_react(repo_path: Path, pkg: dict) -> ProjectConfig | None:
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    has_vite_cfg = _file_exists(repo_path, "vite.config.js", "vite.config.ts", "vite.config.mjs")
    if "vite" not in deps and not has_vite_cfg:
        return None
    if "react" not in deps and "react-dom" not in deps:
        return None
    pm = _detect_package_manager(repo_path)
    has_lock = _file_exists(repo_path, "package-lock.json", "yarn.lock", "pnpm-lock.yaml") is not None
    scripts = pkg.get("scripts", {})
    has_ts = (repo_path / "tsconfig.json").exists()
    build_cmd = f"{pm} run build" if "build" in scripts else "npx vite build"
    start_cmd = f"{pm} run preview -- --host 127.0.0.1" if "preview" in scripts else "npx vite preview --host 127.0.0.1"
    return ProjectConfig(
        language="typescript" if has_ts else "javascript",
        framework="vite-react",
        package_manager=pm,
        install_command=_get_install_command(pm, has_lock),
        build_command=build_cmd,
        start_command=start_cmd,
        expected_port=4173,
        has_dockerfile=(repo_path / "Dockerfile").exists(),
        detected_files=[x for x in ("package.json", has_vite_cfg) if x],
    )


def _detect_nodejs(repo_path: Path, pkg: dict) -> ProjectConfig | None:
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    scripts = pkg.get("scripts", {})
    if "start" not in scripts:
        return None
    pm = _detect_package_manager(repo_path)
    has_lock = _file_exists(repo_path, "package-lock.json", "yarn.lock", "pnpm-lock.yaml") is not None
    has_ts = (repo_path / "tsconfig.json").exists()
    fw = "express" if "express" in deps else "nodejs"
    port = 3000
    start_script = str(scripts.get("start", ""))
    for candidate in (8080, 8000, 5000, 4000):
        if str(candidate) in start_script:
            port = candidate
            break
    return ProjectConfig(
        language="typescript" if has_ts else "javascript",
        framework=fw,
        package_manager=pm,
        install_command=_get_install_command(pm, has_lock),
        build_command=f"{pm} run build" if "build" in scripts else None,
        start_command=f"{pm} run start",
        expected_port=port,
        has_dockerfile=(repo_path / "Dockerfile").exists(),
        detected_files=["package.json"],
    )


def _detect_fastapi(repo_path: Path) -> ProjectConfig | None:
    has_req = (repo_path / "requirements.txt").exists()
    has_pyproject = (repo_path / "pyproject.toml").exists()
    is_fastapi = False
    if has_req and "fastapi" in (repo_path / "requirements.txt").read_text(encoding="utf-8", errors="ignore").lower():
        is_fastapi = True
    elif has_pyproject and "fastapi" in (repo_path / "pyproject.toml").read_text(encoding="utf-8", errors="ignore").lower():
        is_fastapi = True
    if not is_fastapi:
        return None
    main_module = "main:app"
    for candidate in ("app/main.py", "src/main.py", "main.py", "app.py", "server.py"):
        if (repo_path / candidate).exists():
            main_module = candidate.replace("/", ".").replace(".py", "") + ":app"
            break
    return ProjectConfig(
        language="python",
        framework="fastapi",
        package_manager="pip",
        install_command="pip install -r requirements.txt" if has_req else "pip install .",
        build_command=None,
        start_command=f"uvicorn {main_module} --host 127.0.0.1 --port 8000",
        expected_port=8000,
        has_dockerfile=(repo_path / "Dockerfile").exists(),
        detected_files=[f for f in ("requirements.txt", "pyproject.toml", "main.py", "app/main.py") if (repo_path / f).exists()],
    )


def _detect_static_web(repo_path: Path) -> ProjectConfig | None:
    index = repo_path / "index.html"
    if not index.is_file():
        return None
    return ProjectConfig(
        language="html",
        framework="static-web",
        package_manager="none",
        install_command="echo no-install",
        build_command=None,
        start_command="python3 -m http.server 8080 --bind 127.0.0.1",
        expected_port=8080,
        has_dockerfile=(repo_path / "Dockerfile").exists(),
        detected_files=["index.html"],
    )


def _apply_port(config: ProjectConfig, path: Path, override: int | None = None) -> ProjectConfig:
    port = override
    if port is None and config.framework in ("nodejs", "express"):
        for name in ("server.js", "index.js", "app.js", "src/index.js", "src/server.js"):
            fp = path / name
            if fp.is_file() and fp.stat().st_size < 1024 * 1024:
                src = fp.read_text(encoding="utf-8", errors="replace")
                m = re.search(r"(?:\.listen\(\s*|\bPORT\s*\|\|\s*|\bport\s*=\s*)(\d{2,5})\b", src)
                if m:
                    cand = int(m.group(1))
                    if 1 <= cand <= 65535:
                        port = cand
                        break
    if port is not None:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise DetectionError("Invalid application port")
        config.expected_port = port
    if config.framework == "vite-react":
        config.start_command += f" --port {config.expected_port} --strictPort"
    elif config.framework == "nextjs":
        config.start_command = re.sub(r"-p \d+", f"-p {config.expected_port}", config.start_command)
    elif config.framework == "fastapi":
        config.start_command = re.sub(r"--port \d+", f"--port {config.expected_port}", config.start_command)
    elif config.framework == "static-web":
        config.start_command = f"python3 -m http.server {config.expected_port} --bind 127.0.0.1"
    return config


def _detect_root(repo_path: Path) -> ProjectConfig:
    unsupported = _check_unsupported(repo_path)
    if unsupported:
        raise UnsupportedProjectError(
            unsupported,
            f"Detected unsupported technology: {unsupported}. ResolveQ executes FastAPI, Node.js/Express, React+Vite, Next.js, and static HTML/CSS/JS repositories.",
        )

    pkg_path = repo_path / "package.json"
    if pkg_path.exists():
        pkg = _read_json(pkg_path)
        if pkg:
            for detector in (_detect_nextjs, _detect_vite_react, _detect_nodejs):
                cfg = detector(repo_path, pkg)
                if cfg:
                    return cfg

    cfg = _detect_fastapi(repo_path)
    if cfg:
        return cfg

    cfg = _detect_static_web(repo_path)
    if cfg:
        return cfg

    raise DetectionError(
        "Unsupported repository layout. ResolveQ supports Python/FastAPI, Node.js/Express, React+Vite, Next.js, and static HTML/CSS/JS applications."
    )


def detect_project(repo_path: str | Path) -> ProjectConfig:
    root = Path(repo_path).resolve()
    if not root.is_dir():
        raise DetectionError(f"Repository path missing: {root}")

    meta = _read_json(root / "resolveq.json") or _read_json(root / "testq.json")
    port_override = meta.get("port") if isinstance(meta.get("port"), int) else None
    selected = meta.get("project_dir")
    if isinstance(selected, str) and selected.strip():
        target = (root / selected).resolve()
        if not target.is_relative_to(root):
            raise DetectionError("project_dir escapes repository root")
        cfg = _apply_port(_detect_root(target), target, port_override)
        cfg.project_dir = target.relative_to(root).as_posix()
        return cfg

    try:
        return _apply_port(_detect_root(root), root, port_override)
    except UnsupportedProjectError:
        raise
    except DetectionError:
        pass

    # Fallback: single unambiguous nested app within depth 2
    candidates: list[ProjectConfig] = []
    visited = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        path = Path(directory)
        depth = len(path.relative_to(root).parts)
        dirs[:] = (
            sorted(
                d for d in dirs
                if d not in {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", ".next"}
                and not d.startswith(".")
                and not (path / d).is_symlink()
            )
            if depth < 2 else []
        )
        visited += 1
        if visited > 120:
            break
        if depth == 0 or not {"package.json", "requirements.txt", "pyproject.toml", "index.html"}.intersection(files):
            continue
        try:
            cfg = _apply_port(_detect_root(path), path, port_override)
            cfg.project_dir = path.relative_to(root).as_posix()
            candidates.append(cfg)
        except (DetectionError, UnsupportedProjectError):
            continue

    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        raise DetectionError(
            "Multiple nested apps detected (" + ", ".join(c.project_dir for c in candidates[:5]) +
            "); specify project_dir in resolveq.json."
        )
    raise DetectionError(
        "Unsupported repository layout. No FastAPI, Node.js/Express, React+Vite, Next.js, or static web entry point found."
    )
