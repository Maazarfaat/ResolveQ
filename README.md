# ResolveQ

**Investigate. Verify. Recover.**

Verifiable Multi-Agent Code & Incident Resolution — **Hackathon Problem Statement PS-07**.

![ResolveQ Overview Dashboard](docs/screenshots/02_dashboard.png)

---

## 1. Problem Overview
Modern incident response breaks down when debugging tools blindly trust noisy logs or single-prompt AI guesses. A misleading timeout warning can divert engineers toward healthy dependencies, and reverting blindly to an older commit can resolve one defect while introducing a silent regression.

## 2. Proposed Solution
ResolveQ is a **local-first, application-independent multi-agent incident investigation and verified Git rollback platform** for Python FastAPI services. Every conclusion must be backed by executable probes run inside hardened, network-isolated Docker containers, and every rollback must pass multi-commit regression verification, independent coverage checks, SHA-256 evidence integrity verification, and commit-bound human approval.

## 3. Core Capabilities
- **Hardened Sandbox Execution:** Non-root (`10001:10001`), `cap_drop=["ALL"]`, `no-new-privileges`, CPU/memory/PID bounds, loopback-only runtime networking.
- **Dynamic OpenAPI Discovery:** Automatically inspects `/openapi.json` inside the container to map endpoints, methods, and schemas.
- **Declarative Probe Engine:** Pure JSON `ProbeSpec` definitions (`profiles/*.json` + browser **Regression Check Builder**); **zero AI-generated code execution**.
- **Five Specialized AI Agents:** Powered by local Ollama (`qwen2.5-coder:3b`, 100% GPU with `keep_alive=30m`), typed Pydantic schemas, scoped permissions, and deterministic fallback.
- **Evidence-Based Hypothesis Engine:** Interactive **Hypothesis vs. Evidence Matrix** distinguishing `SUPPORTING`, `CONTRADICTING`, `NEUTRAL`, `INCONCLUSIVE`, and `NOT_EXECUTED` cells; prevents symptom-only over-support and mislabeled LLM categories.
- **Conflict Detection & Bounded Re-Execution:** Detects log-vs-trace, health-vs-functional, outage-vs-2xx, flakiness, and fix-vs-regression contradictions.
- **Multi-Commit Rollback Verification:** Evaluates up to 5 ancestor commits in isolated sandboxes, prefers the nearest safe ancestor, and blocks under-covered candidates (`INSUFFICIENT_REGRESSION_COVERAGE`).
- **Interactive Git Recovery Timeline & Before/After Comparison:** Chronological commit graph, changed files, diffs, and 3-stage HTTP/JSON field diffing.
- **Read-Only Investigation Replay:** Step/play persisted timelines (`1x / 2x / 4x`) without starting containers or AI calls.
- **SHA-256 Evidence Ledger & Reports:** Atomic checksum-verified artifacts and JSON / HTML / Print-to-PDF reports with local-path redaction.

![Hypothesis vs Evidence Matrix](docs/screenshots/08_evidence_matrix.png)

---

## 4. System Architecture

```mermaid
flowchart LR
    UI["React 19 + Vite UI (:3001)"] <-->|"REST + SSE"| API["FastAPI Backend (:8001)"]
    API --> PIPE["5-Agent Orchestrator"]
    PIPE --> OL["Ollama (qwen2.5-coder:3b, GPU)"]
    PIPE --> DK["Hardened Docker Sandbox"]
    PIPE --> DB[("SQLite resolveq.db")]
    PIPE --> EV[("SHA-256 Evidence Store")]
    PIPE --> MD[("demo/managed_deploy/")]
```

Full architecture and diagrams live in [docs/03_SYSTEM_ARCHITECTURE.md](docs/03_SYSTEM_ARCHITECTURE.md).

## 5. Five-Agent Responsibilities
1. **Reproduction Agent** — Plans & replays incident probes up to 3 attempts inside the sandbox.
2. **Hypothesis Agent** — Proposes 2–5 distinct, falsifiable competing root-cause hypotheses with causal claims and predicted behavior.
3. **Experiment Agent** — Selects and runs validated probes strictly from active profile/user specs.
4. **Verification Agent** — Independently audits relevance, duplicates, conflicts, and SHA-256 integrity; overrides unsupported LLM verdicts.
5. **Recovery Agent** — Summarizes isolated multi-commit safety gates and requests human approval (never auto-executes).

## 6. Evidence-Based Hypothesis Evaluation & Conflict Resolution
- A failed reproduction probe proves a **symptom exists**, never that every proposed hypothesis is supported.
- Causal mechanism classification inspects the hypothesis text (`title`, `causal_claim`, `explanation`, `predicted_behavior`) rather than trusting LLM `category` labels alone.
- Heuristic evidence score `S / (S + C + 1)` is explicitly **not** a calibrated probability.
- Unresolved material conflicts, tampered evidence, or inconsistent probe outcomes block recovery approval.

## 7. Multi-Commit Rollback & Human Approval
- Evaluates ancestor commits `commits[1..limit]` (`limit` 1–5) in isolated sandboxes.
- Requires health check OK, incident fixed, zero regressions, zero missing/skipped mandatory tests, SHA-256 integrity OK, zero unresolved material conflicts, and **≥1 independent regression check** beyond health + reproduction (otherwise **`INSUFFICIENT_REGRESSION_COVERAGE`**, HTTP `409`).
- Approval binds strictly to `(candidate_commit_sha, evidence_digest)`. Stale/mismatched approvals are invalidated.

![Git Recovery Timeline](docs/screenshots/10_git_recovery_timeline.png)

---

## 8. Technology Stack
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS v4, Lucide React, TanStack Query, Recharts, Motion, Three.js, local `@fontsource` (`DM Sans`, `Instrument Serif`).
- **Backend:** Python 3.13, FastAPI, Pydantic v2, SQLAlchemy async (`aiosqlite`), SQLite, HTTPX, Server-Sent Events (`sse-starlette`).
- **AI Runtime:** Ollama (`127.0.0.1:11434`), `qwen2.5-coder:3b` (`100% GPU`, `keep_alive=30m`).
- **Infrastructure:** Docker SDK, Git, Pytest, isolated temporary workspaces.

## 9. Hardware & Software Requirements
- Windows 10/11 (PowerShell 5.1)
- Python 3.11+, Node.js 20+, Git
- Docker Desktop (WSL 2 Linux engine)
- Ollama with `qwen2.5-coder:3b` (`~2.2 GB` VRAM; verified on RTX 4050 Laptop GPU 6 GB, 16 GB RAM, Ryzen 7 7445HS)

## 10. Installation & One-Click Windows Startup
See [docs/11_INSTALLATION_GUIDE.md](docs/11_INSTALLATION_GUIDE.md) for fresh setup from `ResolveQ-Source.zip`.

Once installed:
- **`START_RESOLVEQ.bat`** — Checks dependencies (including all three standalone sandbox images), starts Docker/Ollama if stopped, warms `qwen2.5-coder:3b`, starts backend (`8001`) & frontend (`3001`), opens browser.
- **`CHECK_RESOLVEQ.bat`** — Read-only diagnostic checking all three standalone sandbox images and returning `READY` / `DEGRADED` / `NOT READY`.
- **`STOP_RESOLVEQ.bat`** — Safely stops only ResolveQ-owned servers when no investigation is running.

### Standalone Sandbox Docker Images (Zero External Image Dependencies)
All three default Dockerfiles (`sandbox/Dockerfile.python`, `sandbox/Dockerfile.python-browser`, and `sandbox/Dockerfile.node`) build cleanly from official base images (`python:3.13-slim` and `node:22-bookworm-slim`) with Playwright, Chromium, and `libatomic1` pre-installed:
```powershell
# Build & verify with non-destructive tags
.\scripts\build_standalone_sandboxes.ps1 -TagSuffix standalone-test
.\scripts\test_standalone_sandboxes.ps1 -TagSuffix standalone-test

# Safely back up existing :latest tags and promote validated images (never deletes old images)
.\scripts\promote_standalone_sandboxes.ps1 -SourceTag standalone-test
```

## 11. Supported Application Types & Custom Repository Registration
- **Supported:** Python FastAPI services (`resolveq-sandbox-python:latest`), static HTML/CSS/JS apps (`resolveq-sandbox-python-browser:latest`), and Node.js / Vite / Next.js apps (`resolveq-sandbox-node:latest`), built standalone from ResolveQ's own Dockerfiles with zero sibling-project image dependencies.
- **Custom repos:** Place inside an approved workspace root and register via **New Investigation → Register local repository** (`POST /api/repositories/register`). Original `TestQ/` paths, symlinks, and traversal paths are blocked.

## 12. Demonstration Guide
See [DEMO_GUIDE.md](DEMO_GUIDE.md) for 3-minute and 5-minute demo scripts covering Inventory (`4` commits), Hotel Booking (`INSUFFICIENT_REGRESSION_COVERAGE` vs. covered), Shipping (`3` commits), Storefront (misleading DB log), Negative 404, Replay, and PDF export.

## 13. Automated Test Results
- **Backend `pytest` (sequential, zero lock contention):** **`58/58` passing** (`0` failed, `0` skipped, `30.30s`):
  - `test_iter1.py` (`6`), `test_iter2.py` (`7`), `test_iter3.py` (`2`), `test_phase5.py` (`8`), `test_phase6.py` (`15`), `test_phase7.py` (`3`, incl. **real Docker orphan-container reconciliation**), `test_phase9_1.py` (`8`), `test_resolveq.py` (`9`).
- **Frontend build (`tsc -b && vite build`):** `0` errors (`10.64s`, `2470` modules).
- **Real External GitHub Repos Validated:** `mdn/beginner-html-site-styled` (`19` commits, Static HTML/CSS/JS, `1/1`), `render-examples/fastapi` (`6` commits, FastAPI, `2/2`), `render-examples/express-hello-world` (`19` commits, Express, `1/1`).
- **Mandatory NL-Only Inventory Run (`1269a687`):** Reproduced `3/3`, all 5 real-LLM agents, `v1.2.0` blocked (`repro_fixed: false`), **`v1.1.0` blocked (`auto_val_reg_2` invalid-quantity regression)**, **`v1.0.0` `AWAITING_APPROVAL` (`7/7`, `indep=4`)**.
- **Full final release results:** See [RELEASE_REPORT.md](RELEASE_REPORT.md).

## 14. Security & Isolation
See [docs/09_SECURITY_AND_SANDBOX.md](docs/09_SECURITY_AND_SANDBOX.md).

## 15. Known Limitations & Future Scope
See [docs/12_LIMITATIONS_AND_FUTURE_SCOPE.md](docs/12_LIMITATIONS_AND_FUTURE_SCOPE.md).

## 16. Reused Components & Attribution
ResolveQ is an extended prototype built inside `AICUXORA/ResolveQ/` adapting compatible infrastructure and design tokens from our team's previously developed `TestQ` project (`AICUXORA/TestQ/`). The original `TestQ/` directory was **never modified**. Full component-by-component provenance and third-party licensing notes are documented in [REUSED_COMPONENTS.md](REUSED_COMPONENTS.md).

---

## Documentation Index
- [01 — Problem Statement](docs/01_PROBLEM_STATEMENT.md)
- [02 — Solution Overview](docs/02_SOLUTION_OVERVIEW.md)
- [03 — System Architecture](docs/03_SYSTEM_ARCHITECTURE.md)
- [04 — Multi-Agent Workflow](docs/04_MULTI_AGENT_WORKFLOW.md)
- [05 — Evidence Verification](docs/05_EVIDENCE_VERIFICATION.md)
- [06 — Recovery & Rollback](docs/06_RECOVERY_AND_ROLLBACK.md)
- [07 — Database Design](docs/07_DATABASE_DESIGN.md)
- [08 — API Documentation](docs/08_API_DOCUMENTATION.md)
- [09 — Security & Sandbox](docs/09_SECURITY_AND_SANDBOX.md)
- [10 — Testing & Results](docs/10_TESTING_AND_RESULTS.md)
- [11 — Installation Guide](docs/11_INSTALLATION_GUIDE.md)
- [12 — Limitations & Future Scope](docs/12_LIMITATIONS_AND_FUTURE_SCOPE.md)
- [DEMO_GUIDE.md](DEMO_GUIDE.md) · [RELEASE_REPORT.md](RELEASE_REPORT.md) · [REUSED_COMPONENTS.md](REUSED_COMPONENTS.md)
