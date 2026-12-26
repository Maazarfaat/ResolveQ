"""Git repository service for ResolveQ with full-history GitHub ingestion & rollback support.

Adapted and significantly extended from TestQ backend/app/services/github_service.py.
Key ResolveQ extensions:
- Public GitHub HTTPS URL normalization (strips trailing slashes & duplicate .git suffixes)
- Remote accessibility & default branch detection via cancellable `git ls-remote --symref`
- Full commit history cloning (NEVER --depth=1!) for multi-commit recovery evaluation
- Separate metadata for source URL, repo identifier, owner, name, branch, commit, workspace
- Controlled local repository support & safe managed deployment rollback (never mutates sources)
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from app.config import settings
from app.worker.control import RunControl

GITHUB_PATH_RE = re.compile(r"^/([A-Za-z0-9](?:[A-Za-z0-9_.-]{0,38}))/([A-Za-z0-9_.-]{1,100})$")
COMMIT_SHA_PATTERN = re.compile(r"^[0-9a-f]{7,40}$")
BRANCH_BAD_CHARS = re.compile(r"[\s~^:?*\[\]\\]|(?:\.\.)|(?:\.lock$)")


class GitServiceError(Exception):
    pass


class InvalidRepositoryError(GitServiceError):
    pass


class RepositoryNotFoundError(GitServiceError):
    pass


class BranchNotFoundError(GitServiceError):
    pass


class RepositoryAccessError(GitServiceError):
    pass


def normalize_github_url(raw_url: str) -> dict[str, str]:
    """Validate and normalize a public GitHub HTTPS URL (tolerates optional/duplicate .git)."""
    text = (raw_url or "").strip()
    if not text:
        raise InvalidRepositoryError("GitHub repository URL is required.")
    if text.startswith("http://"):
        text = "https://" + text[len("http://"):]
    try:
        parsed = urlsplit(text)
    except ValueError as exc:
        raise InvalidRepositoryError(f"Malformed repository URL: {exc}") from exc

    if parsed.scheme.lower() != "https":
        raise InvalidRepositoryError("Only public https://github.com/<owner>/<repository> URLs are accepted.")
    if (parsed.hostname or "").lower() != "github.com":
        raise InvalidRepositoryError("Only github.com public HTTPS repositories are supported.")
    if parsed.username or parsed.password:
        raise InvalidRepositoryError("Credentials embedded in repository URLs are not permitted.")
    if parsed.query or parsed.fragment:
        raise InvalidRepositoryError("Repository URL must not include query strings or fragments.")
    if parsed.port not in (None, 443):
        raise InvalidRepositoryError("Unexpected port in GitHub URL.")

    path = parsed.path.rstrip("/")
    # Strip duplicate .git suffixes safely (e.g., repo.git.git -> repo)
    while path.lower().endswith(".git"):
        path = path[:-4].rstrip("/")

    m = GITHUB_PATH_RE.fullmatch(path)
    if not m:
        raise InvalidRepositoryError(
            "Invalid GitHub repository URL. Expected format: https://github.com/<owner>/<repository>"
        )
    owner, repo = m.group(1), m.group(2)
    if repo in (".", "..") or ".." in owner or ".." in repo:
        raise InvalidRepositoryError("Repository path contains invalid segments.")

    source_url = f"https://github.com/{owner}/{repo}"
    return {
        "source_url": source_url,
        "clone_url": f"{source_url}.git",
        "repository_identifier": f"{owner}/{repo}".lower(),
        "repository_owner": owner,
        "repository_name": repo,
    }


def _validate_branch_name(branch: str) -> str:
    b = branch.strip()
    if not b:
        return ""
    if b.startswith("-") or b.startswith("/") or b.endswith("/") or BRANCH_BAD_CHARS.search(b):
        raise BranchNotFoundError(f"Invalid branch name: '{branch}'")
    return b


def _directory_size_bytes(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path, followlinks=False):
        for f in files:
            fp = Path(root) / f
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                continue
    return total


class GitService:
    def __init__(self, workspaces_dir: str | Path | None = None, control: RunControl | None = None):
        self.workspaces_dir = Path(workspaces_dir or settings.workspaces_path).resolve()
        self.demo_repo_dir = settings.demo_repo_path.resolve()
        self.managed_deploy_dir = settings.managed_deploy_path.resolve()
        self.control = control

    def _git(
        self,
        repo_path: str | Path | None,
        args: list[str],
        *,
        timeout: float | None = None,
        progress_cb: Callable[[str], None] | None = None,
    ) -> str:
        control = self.control or RunControl(timeout or settings.git_clone_timeout)
        control.check()
        options = (
            {"creationflags": subprocess.CREATE_NO_WINDOW}
            if os.name == "nt"
            else {"start_new_session": True}
        )
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
        cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "credential.helper="]
        if repo_path is not None:
            cmd += ["-C", str(repo_path)]
        cmd += args
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, **options)
        import time
        deadline = time.monotonic() + (timeout or settings.git_clone_timeout)
        try:
            while True:
                control.check()
                if time.monotonic() > deadline:
                    raise GitServiceError(f"Git command timed out after {int(timeout or settings.git_clone_timeout)}s")
                try:
                    out, err = process.communicate(timeout=0.15)
                    break
                except subprocess.TimeoutExpired:
                    if progress_cb:
                        progress_cb("cloning")
                    continue
        except BaseException:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=10,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            else:
                os.killpg(process.pid, signal.SIGKILL)
            try:
                process.communicate(timeout=10)
            except Exception:
                pass
            raise
        if process.returncode != 0:
            msg = err.decode("utf-8", errors="replace")[-4000:].strip()
            raise GitServiceError(msg)
        return out.decode("utf-8", errors="replace").strip()

    def probe_remote_repository(self, raw_url: str, branch: str | None = None) -> dict[str, Any]:
        """Validate public GitHub accessibility, detect default branch, and list available branches."""
        meta = normalize_github_url(raw_url)
        requested_branch = _validate_branch_name(branch) if branch else ""
        try:
            out = self._git(None, ["ls-remote", "--symref", meta["clone_url"]], timeout=25)
        except GitServiceError as exc:
            low = str(exc).lower()
            if "repository not found" in low or "does not appear to be a git repository" in low or "404" in low:
                raise RepositoryNotFoundError(f"Repository not found or inaccessible: {meta['source_url']}") from exc
            if "could not read username" in low or "authentication failed" in low or "403" in low:
                raise RepositoryAccessError(f"Repository not found, private, or inaccessible: {meta['source_url']}") from exc
            if "could not resolve host" in low or "failed to connect" in low or "unable to access" in low:
                raise RepositoryAccessError(f"Network error contacting GitHub for {meta['source_url']}: {exc}") from exc
            raise GitServiceError(f"Unable to inspect remote repository: {exc}") from exc

        default_branch = "main"
        branches: list[str] = []
        head_commit: str | None = None
        for line in out.splitlines():
            parts = line.split()
            if line.startswith("ref: refs/heads/") and len(parts) >= 3 and parts[2] == "HEAD":
                default_branch = parts[1].removeprefix("refs/heads/")
            elif len(parts) == 2 and parts[1] == "HEAD":
                head_commit = parts[0]
            elif len(parts) == 2 and parts[1].startswith("refs/heads/"):
                branches.append(parts[1].removeprefix("refs/heads/"))

        if not branches and not head_commit:
            raise RepositoryNotFoundError(f"Repository appears empty or has no branches: {meta['source_url']}")

        # Sort with default branch first
        branches = sorted(set(branches), key=lambda b: (b != default_branch, b.lower()))
        selected_branch = requested_branch or default_branch
        if requested_branch and branches and requested_branch not in branches:
            raise BranchNotFoundError(
                f"Branch '{requested_branch}' not found in {meta['repository_identifier']}. "
                f"Available branches: {', '.join(branches[:10])}"
            )

        return {
            **meta,
            "accessible": True,
            "default_branch": default_branch,
            "selected_branch": selected_branch,
            "branches": branches[:50],
            "head_commit": head_commit,
        }

    def list_user_repositories(self) -> list[dict[str, Any]]:
        """List ONLY user-registered approved local repositories (excludes internal demo fixtures)."""
        from app.services.repo_registry import list_registered_repositories
        results = []
        for slug, entry in list_registered_repositories().items():
            p = Path(entry["path"]).resolve()
            if p.is_dir() and (p / ".git").exists():
                commits = self.list_commits(p, max_count=20)
                results.append({
                    "id": slug,
                    "name": slug,
                    "label": entry.get("label") or slug,
                    "source_type": "approved_local",
                    "url_or_path": str(p),
                    "default_branch": self._git(p, ["rev-parse", "--abbrev-ref", "HEAD"]),
                    "head_commit": commits[0]["commit_sha"] if commits else None,
                    "commits": commits,
                    "commit_count": self.count_commits(p),
                    "default_profile_id": entry.get("default_profile_id", "auto"),
                    "compatibility": entry.get("compatibility"),
                })
        return results

    def list_demo_repositories(self) -> list[dict[str, Any]]:
        """Internal/regression helper: list demo repos under demo/repos/ plus approved local repos."""
        results = []
        seen: set[str] = set()
        if self.demo_repo_dir.exists():
            for child in sorted(self.demo_repo_dir.iterdir()):
                if child.is_dir() and (child / ".git").exists():
                    commits = self.list_commits(child, max_count=20)
                    results.append({
                        "id": child.name,
                        "name": child.name,
                        "source_type": "demo_local",
                        "url_or_path": str(child),
                        "default_branch": self._git(child, ["rev-parse", "--abbrev-ref", "HEAD"]),
                        "head_commit": commits[0]["commit_sha"] if commits else None,
                        "commits": commits,
                        "commit_count": len(commits),
                    })
                    seen.add(child.name)

        for entry in self.list_user_repositories():
            if entry["id"] not in seen:
                results.append(entry)
        return results

    def get_snapshot_path(self, slug: str) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", slug).strip("._") or "repo"
        snap_root = (self.workspaces_dir / "_snapshots").resolve()
        snap_root.mkdir(parents=True, exist_ok=True)
        target = (snap_root / safe).resolve()
        if not target.is_relative_to(snap_root):
            raise GitServiceError("Snapshot path escapes root")
        return target

    def save_immutable_snapshot(self, slug: str, repo_path: str | Path) -> Path:
        """Persist an immutable full-history local snapshot so remote GitHub repos support managed recovery."""
        src = Path(repo_path).resolve()
        snap = self.get_snapshot_path(slug)
        if snap.exists():
            def _rm_ro(fn, item, _err):
                os.chmod(item, 0o700)
                fn(item)
            shutil.rmtree(snap, onerror=_rm_ro)
        shutil.copytree(src, snap)
        return snap

    def resolve_source_path(self, repo_key_or_url: str) -> tuple[str, Path | None]:
        """Return (source_type, local_path_or_None)."""
        from app.services.repo_registry import get_registered_path
        key = (repo_key_or_url or "").strip()
        candidate = (self.demo_repo_dir / key).resolve()
        if key and candidate.is_relative_to(self.demo_repo_dir) and candidate.is_dir() and (candidate / ".git").exists():
            return "demo_local", candidate
        if key.startswith("demo://"):
            slug = key.replace("demo://", "").strip("/")
            candidate = (self.demo_repo_dir / slug).resolve()
            if candidate.is_relative_to(self.demo_repo_dir) and candidate.is_dir() and (candidate / ".git").exists():
                return "demo_local", candidate
            raise InvalidRepositoryError(f"Demo repository not found: {slug}")
        reg_path = get_registered_path(key)
        if reg_path is not None:
            return "approved_local", reg_path
        snap = self.get_snapshot_path(key) if key and not key.startswith(("http://", "https://")) else None
        if snap and snap.is_dir() and (snap / ".git").exists():
            return "github_snapshot", snap
        if key.startswith(("http://", "https://")):
            normalize_github_url(key)
            return "github", None
        raise InvalidRepositoryError(
            f"Unsupported repository identifier '{repo_key_or_url}'. "
            "Provide a public GitHub HTTPS URL or register an approved local repository."
        )

    def clone_github_repository(
        self,
        raw_url: str,
        branch: str | None = None,
        target_name: str | None = None,
        max_size_mb: int | None = None,
        progress_cb: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Clone a public GitHub repository with FULL commit history (never --depth=1)."""
        probe = self.probe_remote_repository(raw_url, branch=branch)
        folder = target_name or f"gh-{uuid.uuid4().hex[:12]}"
        target = (self.workspaces_dir / folder).resolve()
        if not target.is_relative_to(self.workspaces_dir) or target == self.workspaces_dir:
            raise GitServiceError("Workspace target must stay inside ResolveQ workspaces directory")
        if target.exists():
            self.cleanup_workspace(target)
        target.parent.mkdir(parents=True, exist_ok=True)

        limit_bytes = int((max_size_mb or settings.max_repo_size_mb) * 1024 * 1024)
        try:
            args = ["clone", "--single-branch" if branch else "--no-tags", "--branch", probe["selected_branch"]]
            # Full history intentionally preserved for multi-commit recovery evaluation (no --depth=1)
            if not branch:
                args = ["clone", "--branch", probe["selected_branch"]]
            args += ["--", probe["clone_url"], str(target)]
            if progress_cb:
                progress_cb(f"Cloning {probe['repository_identifier']} ({probe['selected_branch']}) with full history")
            self._git(None, args, timeout=settings.git_clone_timeout, progress_cb=progress_cb)

            size_bytes = _directory_size_bytes(target)
            if size_bytes > limit_bytes:
                raise GitServiceError(
                    f"Repository exceeds configured size limit ({size_bytes / (1024*1024):.1f} MiB > "
                    f"{limit_bytes / (1024*1024):.0f} MiB)"
                )

            commits = self.list_commits(target, max_count=50)
            total_commits = self.count_commits(target)
            head = self._git(target, ["rev-parse", "HEAD"])
            active_branch = self._git(target, ["rev-parse", "--abbrev-ref", "HEAD"])
            return {
                "repo_path": str(target),
                "source_type": "github",
                "source_url": probe["source_url"],
                "repository_identifier": probe["repository_identifier"],
                "repository_owner": probe["repository_owner"],
                "repository_name": probe["repository_name"],
                "default_branch": probe["default_branch"],
                "selected_branch": active_branch if active_branch != "HEAD" else probe["selected_branch"],
                "branch": active_branch if active_branch != "HEAD" else probe["selected_branch"],
                "commit_sha": head,
                "commit_count": total_commits,
                "commits": commits,
                "size_bytes": size_bytes,
            }
        except BaseException:
            self.cleanup_workspace(target)
            raise

    def create_workspace_copy(
        self,
        repo_key_or_url: str,
        target_name: str | None = None,
        commit_sha: str | None = None,
        branch: str | None = None,
    ) -> dict[str, Any]:
        """Copy/clone repository with full history into an isolated ResolveQ workspace."""
        source_type, local_path = self.resolve_source_path(repo_key_or_url)
        if source_type == "github":
            info = self.clone_github_repository(repo_key_or_url, branch=branch, target_name=target_name)
            if commit_sha:
                self.checkout_commit(info["repo_path"], commit_sha)
                info["commit_sha"] = self._git(info["repo_path"], ["rev-parse", "HEAD"])
            return info

        folder = target_name or uuid.uuid4().hex
        target = (self.workspaces_dir / folder).resolve()
        if not target.is_relative_to(self.workspaces_dir) or target == self.workspaces_dir:
            raise GitServiceError("Workspace target must stay inside ResolveQ workspaces directory")
        if target.exists():
            self.cleanup_workspace(target)
        target.parent.mkdir(parents=True, exist_ok=True)

        try:
            assert local_path is not None
            shutil.copytree(local_path, target)
            if commit_sha:
                self.checkout_commit(target, commit_sha)
            elif branch:
                safe_b = _validate_branch_name(branch)
                if safe_b:
                    self._git(target, ["checkout", safe_b])

            head = self._git(target, ["rev-parse", "HEAD"])
            active_branch = self._git(target, ["rev-parse", "--abbrev-ref", "HEAD"])
            commits = self.list_commits(target, max_count=50)
            return {
                "repo_path": str(target),
                "source_type": source_type,
                "source_url": str(local_path),
                "repository_identifier": folder if source_type == "demo_local" else Path(local_path).name.lower(),
                "repository_owner": "local",
                "repository_name": Path(local_path).name,
                "selected_branch": active_branch,
                "branch": active_branch,
                "commit_sha": head,
                "commit_count": self.count_commits(target),
                "commits": commits,
            }
        except BaseException:
            self.cleanup_workspace(target)
            raise

    def checkout_commit(self, repo_path: str | Path, commit_sha: str) -> str:
        """Checkout a specific commit strictly inside a managed workspace copy."""
        resolved = Path(repo_path).resolve()
        if not (
            resolved.is_relative_to(self.workspaces_dir)
            or resolved.is_relative_to(self.managed_deploy_dir)
        ):
            raise GitServiceError("Refusing checkout outside ResolveQ managed directories")
        if not COMMIT_SHA_PATTERN.fullmatch(commit_sha.strip().lower()):
            raise GitServiceError(f"Invalid commit SHA: {commit_sha}")
        self._git(resolved, ["checkout", "--detach", commit_sha.strip()])
        return self._git(resolved, ["rev-parse", "HEAD"])

    def count_commits(self, repo_path: str | Path) -> int:
        try:
            raw = self._git(repo_path, ["rev-list", "--count", "HEAD"])
            return int(raw.strip())
        except Exception:
            return 0

    def list_commits(self, repo_path: str | Path, max_count: int = 20) -> list[dict[str, Any]]:
        fmt = "%H|%h|%s|%an|%aI|%D"
        raw = self._git(repo_path, ["log", f"-n{max_count}", f"--pretty=format:{fmt}"])
        commits = []
        for line in raw.splitlines():
            if not line.strip():
                continue
            parts = line.split("|", 5)
            sha, short_sha, subject, author, committed_at, refs = parts
            tags = [r.strip().replace("tag: ", "") for r in refs.split(",") if r.strip().startswith("tag: ")]
            commits.append(
                {
                    "commit_sha": sha,
                    "short_sha": short_sha,
                    "message": subject,
                    "author": author,
                    "committed_at": committed_at,
                    "tags": tags,
                }
            )
        return commits

    def get_diff(self, repo_path: str | Path, from_commit: str, to_commit: str, max_chars: int = 12000) -> str:
        for sha in (from_commit, to_commit):
            if not COMMIT_SHA_PATTERN.fullmatch(sha.strip().lower()):
                raise GitServiceError(f"Invalid commit SHA for diff: {sha}")
        diff = self._git(repo_path, ["diff", from_commit.strip(), to_commit.strip()])
        if len(diff) > max_chars:
            return diff[:max_chars] + "\n... [diff truncated]"
        return diff

    def get_head_commit(self, repo_path: str | Path) -> str:
        return self._git(repo_path, ["rev-parse", "HEAD"])

    def get_managed_deploy_path(self, repo_slug: str, investigation_id: str | None = None) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9_.-]+", "_", repo_slug).strip("._") or "repo"
        if investigation_id:
            inv_part = re.sub(r"[^a-zA-Z0-9-]+", "", investigation_id)[:12]
            folder = f"{safe}__{inv_part}" if inv_part else safe
        else:
            folder = safe
        target = (self.managed_deploy_dir / folder).resolve()
        if not target.is_relative_to(self.managed_deploy_dir):
            raise GitServiceError("Managed deploy path escapes root")
        return target

    def initialize_managed_deployment(
        self,
        repo_slug: str,
        investigation_id: str,
        source_repo_path: Path,
        expected_commit_sha: str,
    ) -> dict[str, Any]:
        """Initialize an isolated per-investigation managed deployment strictly at expected_commit_sha.

        Preserves existing legacy managed deployments and never modifies the original source repository.
        """
        if not COMMIT_SHA_PATTERN.fullmatch(expected_commit_sha.strip().lower()):
            raise GitServiceError(f"Invalid expected commit SHA: {expected_commit_sha}")
        deploy_path = self.get_managed_deploy_path(repo_slug, investigation_id=investigation_id)
        deploy_path.parent.mkdir(parents=True, exist_ok=True)
        if not deploy_path.exists():
            shutil.copytree(source_repo_path, deploy_path)
            self.checkout_commit(deploy_path, expected_commit_sha)
        head = self.get_head_commit(deploy_path)
        return {
            "deploy_path": str(deploy_path),
            "head_commit": head,
            "matches_expected": head.startswith(expected_commit_sha.strip().lower())
            or expected_commit_sha.strip().lower().startswith(head),
        }

    def apply_managed_rollback(
        self,
        repo_slug: str,
        source_repo_path: Path,
        target_commit_sha: str,
        *,
        investigation_id: str | None = None,
        expected_current_commit: str | None = None,
    ) -> dict[str, Any]:
        """Restore the verified candidate commit in an isolated managed deployment directory.

        Never touches demo/repos/ source repositories, remote repos, or TestQ.
        Explicitly detects ALREADY_AT_TARGET and unexpected deployment HEAD drift.
        """
        target_sha = target_commit_sha.strip().lower()
        if not COMMIT_SHA_PATTERN.fullmatch(target_sha):
            raise GitServiceError(f"Invalid target commit SHA: {target_commit_sha}")

        deploy_path = self.get_managed_deploy_path(repo_slug, investigation_id=investigation_id)
        deploy_path.parent.mkdir(parents=True, exist_ok=True)
        initialized_now = False
        if not deploy_path.exists():
            shutil.copytree(source_repo_path, deploy_path)
            if expected_current_commit and COMMIT_SHA_PATTERN.fullmatch(expected_current_commit.strip().lower()):
                self.checkout_commit(deploy_path, expected_current_commit.strip().lower())
            initialized_now = True

        previous_sha = self.get_head_commit(deploy_path)
        prev_l = previous_sha.strip().lower()

        # Explicit ALREADY_AT_TARGET check (never report a no-op as a successful rollback!)
        if prev_l == target_sha or prev_l.startswith(target_sha) or target_sha.startswith(prev_l):
            return {
                "deploy_path": str(deploy_path),
                "previous_commit": previous_sha,
                "restored_commit": previous_sha,
                "verified_match": True,
                "head_changed": False,
                "already_at_target": True,
                "drift_detected": False,
                "initialized_now": initialized_now,
            }

        # Strict deployment HEAD drift guard
        if expected_current_commit:
            exp_l = expected_current_commit.strip().lower()
            if not (prev_l == exp_l or prev_l.startswith(exp_l) or exp_l.startswith(prev_l)):
                return {
                    "deploy_path": str(deploy_path),
                    "previous_commit": previous_sha,
                    "restored_commit": previous_sha,
                    "verified_match": False,
                    "head_changed": False,
                    "already_at_target": False,
                    "drift_detected": True,
                    "expected_current_commit": expected_current_commit,
                    "initialized_now": initialized_now,
                }

        self.checkout_commit(deploy_path, target_sha)
        restored_sha = self.get_head_commit(deploy_path)
        rest_l = restored_sha.strip().lower()
        return {
            "deploy_path": str(deploy_path),
            "previous_commit": previous_sha,
            "restored_commit": restored_sha,
            "verified_match": rest_l == target_sha or rest_l.startswith(target_sha) or target_sha.startswith(rest_l),
            "head_changed": rest_l != prev_l,
            "already_at_target": False,
            "drift_detected": False,
            "initialized_now": initialized_now,
        }

    def cleanup_workspace(self, repo_path: str | Path) -> None:
        path = Path(repo_path).resolve()
        if path == self.workspaces_dir or not path.is_relative_to(self.workspaces_dir):
            raise GitServiceError("Refusing cleanup outside ResolveQ workspace root")
        if path.exists():
            def writable_retry(fn, item, _err):
                os.chmod(item, 0o700)
                fn(item)
            shutil.rmtree(path, onerror=writable_retry)
