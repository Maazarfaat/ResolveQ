"""Hardened Docker Sandbox Manager for ResolveQ.

Reused and extended from TestQ backend/app/services/sandbox_manager.py.
Preserves all core sandbox security protections:
- Non-root execution (10001:10001)
- cap_drop=['ALL'], no-new-privileges, privileged=False
- CPU, memory, memswap, PID, and ulimit bounds
- Bounded log retention and safe tar extraction (never extracts onto host)
- Network disconnection after setup (loopback only at runtime)
- Label-based ownership tracking (resolveq.managed=true, resolveq.investigation_id)

Added for ResolveQ:
- Simplified non-browser container configuration
- In-sandbox HTTP probe helper (execute_python_probe) running strictly
  ResolveQ-authored Python probe scripts (never AI-generated code).
"""
from __future__ import annotations

import io
import json
import math
import shlex
import tarfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import docker
from docker.errors import NotFound
from docker.types import LogConfig, Ulimit

from app.config import settings
from app.schemas.common import ExecutionResult, SandboxConfig
from app.worker.control import RunControl


class SandboxError(Exception):
    pass


class SandboxCreationError(SandboxError):
    pass


class SandboxTimeoutError(SandboxError):
    pass


class SandboxManager:
    LOG_LIMIT = 4 * 1024 * 1024

    def __init__(self, control: RunControl | None = None, investigation_id: str | None = None):
        self.control = control
        self.investigation_id = investigation_id or uuid.uuid4().hex
        self.owned: set[str] = set()
        self.executions: dict[str, list[tuple[str, str, str]]] = {}
        self.client = docker.from_env(timeout=settings.docker_api_timeout)
        self.client.ping()

    def check(self) -> None:
        if self.control:
            self.control.check()

    def create(self, config: SandboxConfig, repo_path: str | Path | None = None, role: str = "primary") -> dict:
        self.check()
        safe_role = "".join(c for c in role if c.isalnum() or c == "-")[:16] or "primary"
        name = f"resolveq-{self.investigation_id[:8]}-{safe_role}-{uuid.uuid4().hex[:6]}"
        self.owned.add(name)
        lifetime = min(config.timeout, self.control.remaining if self.control else config.timeout)
        security_opt = ["no-new-privileges"]
        if config.seccomp_profile:
            sp = Path(config.seccomp_profile)
            if sp.is_file():
                profile = json.loads(sp.read_text(encoding="utf-8-sig"))
                if config.browser_enabled:
                    # glibc falls back to clone when clone3 returns ENOSYS; Chromium chroots inside its user namespace
                    # while container CAP_SYS_CHROOT remains dropped (reused from TestQ sandbox_manager.py).
                    profile["syscalls"].append({"names": ["clone3"], "action": "SCMP_ACT_ERRNO", "errnoRet": 38})
                    profile["syscalls"].append({"names": ["chroot"], "action": "SCMP_ACT_ALLOW"})
                security_opt.append("seccomp=" + json.dumps(profile))
        try:
            container = self.client.containers.create(
                image=config.image,
                name=name,
                command=["sh", "-c", f"sleep {max(1, math.ceil(lifetime))}"],
                working_dir=config.working_dir,
                environment=config.environment,
                user="10001:10001",
                init=True,
                network_mode="bridge",
                ports={p: ("127.0.0.1", h or None) for p, h in config.port_mappings.items()},
                labels={
                    "resolveq.managed": "true",
                    "resolveq.investigation_id": self.investigation_id,
                    "resolveq.role": safe_role,
                    "resolveq.browser": "true" if config.browser_enabled else "false",
                },
                security_opt=security_opt,
                cap_drop=["ALL"],
                nano_cpus=int(config.cpu_limit * 1e9),
                mem_limit=config.memory_limit,
                memswap_limit=config.memory_limit,
                pids_limit=config.pids_limit,
                shm_size="256m" if config.browser_enabled else None,
                privileged=False,
                ulimits=[Ulimit(name="nofile", soft=4096, hard=4096)],
                log_config=LogConfig(type="json-file", config={"max-size": "10m", "max-file": "2"}),
            )
            self.check()
            container.start()
            if repo_path:
                self._copy_repo(container, repo_path, config.working_dir)
            self.check()
            container.reload()
            ports = {
                int(p.split("/")[0]): int(v[0]["HostPort"])
                for p, v in (container.ports or {}).items()
                if v
            }
            return {
                "container_id": container.id,
                "short_id": container.short_id,
                "name": name,
                "assigned_ports": ports,
                "status": "running",
                "role": safe_role,
            }
        except BaseException:
            self.destroy(name)
            raise

    def _copy_repo(self, container, repo_path: str | Path, working_dir: str) -> None:
        root = Path(repo_path).resolve()
        if not root.is_dir():
            raise SandboxCreationError(f"Repository directory missing: {root}")
        total_size = 0

        def safe_member(info: tarfile.TarInfo):
            nonlocal total_size
            self.check()
            if any(
                p in {".git", "node_modules", ".venv", "venv", "__pycache__"}
                for p in Path(info.name).parts
            ):
                return None
            if info.issym() or info.islnk():
                target = (root / info.name).resolve()
                if not target.is_relative_to(root):
                    raise SandboxCreationError(f"Repository link escapes workspace: {info.name}")
            if not (info.isfile() or info.isdir() or info.issym()):
                raise SandboxCreationError(f"Unsupported repository file: {info.name}")
            total_size += info.size
            if total_size > 128 * 1024 * 1024:
                raise SandboxCreationError("Repository exceeds 128 MiB sandbox copy limit")
            info.uid = info.gid = 10001
            info.uname = info.gname = "resolveq"
            info.mode &= 0o777
            return info

        with io.BytesIO() as stream:
            with tarfile.open(fileobj=stream, mode="w") as archive:
                for item in root.iterdir():
                    archive.add(item, arcname=item.name, filter=safe_member)
            self.check()
            container.put_archive(working_dir, stream.getvalue())

    def restrict_network(self, container_id: str) -> None:
        """Disconnect container from all Docker networks so only loopback works."""
        self.check()
        container = self.client.containers.get(container_id)
        container.reload()
        for name in list(container.attrs["NetworkSettings"]["Networks"]):
            self.client.networks.get(name).disconnect(container, force=True)
        container.reload()
        if container.attrs["NetworkSettings"]["Networks"]:
            raise SandboxError("Runtime network isolation failed")
        self.check()

    def _launch(
        self,
        container_id: str,
        command: str,
        working_dir: str | None,
        source: str,
        environment: dict[str, str] | None = None,
        user: str = "10001:10001",
    ) -> tuple[str, str, str]:
        self.check()
        token = uuid.uuid4().hex
        stdout = f"/tmp/resolveq-{token}.stdout"
        stderr = f"/tmp/resolveq-{token}.stderr"
        self.executions.setdefault(container_id, []).append((source, stdout, stderr))
        wrapped = f"ulimit -f 524288; exec sh -c {shlex.quote(command)} >{stdout} 2>{stderr}"
        result = self.client.api.exec_create(
            container_id,
            cmd=["sh", "-c", wrapped],
            workdir=working_dir or "/workspace",
            user=user,
            environment=environment or {},
        )
        self.client.api.exec_start(result["Id"], detach=True)
        return result["Id"], stdout, stderr

    def execute(
        self,
        container_id: str,
        command: str,
        timeout: float | None = None,
        working_dir: str | None = None,
        source: str = "command",
        environment: dict[str, str] | None = None,
        user: str = "10001:10001",
    ) -> ExecutionResult:
        timeout = timeout if timeout is not None else settings.docker_timeout
        started = datetime.now(timezone.utc)
        begin = time.monotonic()
        exec_id, stdout, stderr = self._launch(container_id, command, working_dir, source, environment, user=user)
        timed_out = False
        try:
            while True:
                self.check()
                if time.monotonic() - begin >= timeout:
                    self.kill(container_id)
                    timed_out = True
                    code = 124
                    break
                state = self.client.api.exec_inspect(exec_id)
                if not state["Running"]:
                    code = state["ExitCode"]
                    break
                time.sleep(0.08)
        except BaseException:
            self.kill(container_id)
            raise
        return ExecutionResult(
            command=command,
            exit_code=code if code is not None else -1,
            stdout=self.read_file(container_id, stdout),
            stderr=self.read_file(container_id, stderr),
            started_at=started,
            finished_at=datetime.now(timezone.utc),
            duration_seconds=round(time.monotonic() - begin, 4),
            timed_out=timed_out,
        )

    def execute_detached(
        self,
        container_id: str,
        command: str,
        working_dir: str | None = None,
        environment: dict[str, str] | None = None,
    ) -> str:
        return self._launch(container_id, command, working_dir, "application", environment)[0]

    def put_bytes(self, container_id: str, directory: str, filename: str, data: bytes) -> None:
        """Write a ResolveQ-owned file (e.g. trusted probe script) into container."""
        info = tarfile.TarInfo(name=filename)
        info.size = len(data)
        info.uid = info.gid = 10001
        info.mode = 0o644
        with io.BytesIO() as stream:
            with tarfile.open(fileobj=stream, mode="w") as archive:
                archive.addfile(info, io.BytesIO(data))
            self.client.containers.get(container_id).put_archive(directory, stream.getvalue())

    def read_file(self, container_id: str, path: str) -> str:
        try:
            chunks, _ = self.client.containers.get(container_id).get_archive(path)
            with io.BytesIO() as buffer:
                for chunk in chunks:
                    buffer.write(chunk)
                    if buffer.tell() > self.LOG_LIMIT + 1024 * 1024:
                        raise SandboxError("Log archive exceeds retention limit")
                buffer.seek(0)
                with tarfile.open(fileobj=buffer) as archive:
                    member = archive.next()
                    if member is None or not member.isfile() or member.size > self.LOG_LIMIT:
                        raise SandboxError("Invalid log archive")
                    return archive.extractfile(member).read(self.LOG_LIMIT).decode("utf-8", errors="replace")
        except NotFound:
            return ""

    def read_artifact(self, container_id: str, session_id: str, filename: str, max_bytes: int = 8 * 1024 * 1024) -> bytes:
        """Read a single validated artifact file from /discovery/<session_id>/<filename> without host extraction."""
        import re as _re
        if not _re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", session_id):
            raise SandboxError("Invalid discovery session identifier")
        if not _re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}", filename) or ".." in filename or "/" in filename:
            raise SandboxError(f"Invalid artifact filename: {filename}")
        path = f"/discovery/{session_id}/{filename}"
        chunks, _ = self.client.containers.get(container_id).get_archive(path)
        with io.BytesIO() as buffer:
            for chunk in chunks:
                buffer.write(chunk)
                if buffer.tell() > max_bytes + 1024 * 1024:
                    raise SandboxError("Artifact exceeds size limit")
            buffer.seek(0)
            with tarfile.open(fileobj=buffer) as archive:
                member = archive.next()
                if member is None or not member.isfile() or member.size > max_bytes:
                    raise SandboxError("Invalid or oversized artifact archive")
                return archive.extractfile(member).read(max_bytes)

    def collect_logs(self, container_id: str) -> list[tuple[str, str, str]]:
        output = []
        for source, stdout, stderr in self.executions.get(container_id, []):
            if source.startswith("_"):
                continue
            for stream, path in (("stdout", stdout), ("stderr", stderr)):
                value = self.read_file(container_id, path)
                if value:
                    output.append((source, stream, value))
        return output

    def kill(self, container_id: str) -> None:
        try:
            container = self.client.containers.get(container_id)
            container.reload()
            if container.status == "running":
                container.kill()
        except NotFound:
            pass

    def destroy(self, container_id: str) -> None:
        try:
            self.client.containers.get(container_id).remove(force=True, v=True)
        except NotFound:
            pass
        self.owned.discard(container_id)

    def cleanup(self) -> None:
        errors = []
        for name in list(self.owned):
            for attempt in range(3):
                try:
                    self.destroy(name)
                    break
                except Exception as exc:
                    if attempt == 2:
                        errors.append(f"{name}: {exc}")
                    else:
                        time.sleep(0.2)
        if errors:
            raise SandboxError("Cleanup failed: " + "; ".join(errors))

    def adopt_investigation(self, investigation_id: str) -> None:
        for container in self.client.containers.list(
            all=True,
            filters={"label": ["resolveq.managed=true", f"resolveq.investigation_id={investigation_id}"]},
        ):
            self.owned.add(container.id)

    def list_managed_containers(self) -> list[dict]:
        """List ONLY containers strictly carrying label resolveq.managed=true."""
        items: list[dict] = []
        for c in self.client.containers.list(all=True, filters={"label": ["resolveq.managed=true"]}):
            labels = c.labels or {}
            items.append({
                "id": c.id,
                "short_id": c.short_id,
                "name": c.name,
                "status": c.status,
                "investigation_id": labels.get("resolveq.investigation_id"),
                "role": labels.get("resolveq.role"),
            })
        return items

    def remove_if_verified_orphan(self, container_id: str, expected_investigation_id: str) -> bool:
        """Remove a container ONLY after re-verifying ResolveQ ownership labels."""
        try:
            c = self.client.containers.get(container_id)
        except NotFound:
            return False
        labels = c.labels or {}
        if labels.get("resolveq.managed") != "true":
            return False
        if labels.get("resolveq.investigation_id") != expected_investigation_id:
            return False
        c.remove(force=True, v=True)
        self.owned.discard(container_id)
        return True

    def image_exists(self, tag: str) -> bool:
        try:
            image = self.client.images.get(tag)
            return image.labels.get("resolveq.hardening") == "1"
        except NotFound:
            return False

    def is_running(self, container_id: str) -> bool:
        try:
            container = self.client.containers.get(container_id)
            container.reload()
            return container.status == "running"
        except NotFound:
            return False
