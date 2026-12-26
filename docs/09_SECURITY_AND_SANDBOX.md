# 09 — Security & Sandbox Isolation

## Container Hardening (`sandbox_manager.py` & `sandbox/Dockerfile.python`)
- **Non-root execution:** Runs strictly as UID/GID `10001:10001`.
- **Capabilities dropped:** `cap_drop=["ALL"]`, `security_opt=["no-new-privileges"]`, `privileged=False`.
- **Resource bounds:** CPU limit `1.5`, memory `1g`, `memswap_limit="1g"`, `pids_limit=256`, `nofile=4096`, `ulimit -f 524288`.
- **Network isolation:** All Docker networks disconnected after setup (`restrict_network`); probes hit `127.0.0.1` loopback only.
- **No host Docker socket inside containers** and no unnecessary host mounts.
- **Safe tar transfer:** Copies workspace files excluding `.git`, `node_modules`, `.venv`, `__pycache__`; blocks escaping symlinks and enforces a `128 MiB` limit.
- **Label-verified cleanup:** Only containers carrying **both** `resolveq.managed=true` and matching `resolveq.investigation_id` are ever removed during cleanup or startup reconciliation.

## Application & AI Security
- **Zero AI code execution:** Agents output validated Pydantic JSON only; HTTP probes run strictly via static ResolveQ-authored `/tmp/resolveq/run_probe.py` against relative paths (`^/[a-zA-Z0-9_./-]*$`, blocking `..`, `//`, and external URLs).
- **Untrusted inputs:** Logs, OpenAPI schemas, and Git diffs are labeled untrusted in prompts.
- **Repository boundary guards (`repo_registry.py`):** Restricts registration to approved workspace roots, rejects symlinks/traversal, and explicitly prohibits registering `TestQ/`.
- **Report redaction:** Absolute host paths (`C:\...`, `/Users/...`) are redacted in exported HTML/JSON reports.
- **Evidence tamper protection:** Atomic writes + SHA-256 checksums checked before serving evidence (`HTTP 410`) or authorizing recovery.
