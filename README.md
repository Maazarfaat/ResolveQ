# ResolveQ

**Investigate. Verify. Recover.**

> **PS-07 — Verifiable Multi-Agent Code & Incident Resolution**  
> A verifiable multi-agent incident investigation platform combining sandboxed execution, AI-assisted root-cause analysis, evidence verification, and human-approved Git recovery.

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Isolated%20Sandbox-2496ED?logo=docker&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Browser%20Tests-2EAD33?logo=playwright&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-qwen2.5--coder%3A3b-000000)
![Version](https://img.shields.io/badge/Version-v1.2.0-ac4c2a)

![ResolveQ Welcome Experience](docs/screenshots/01_welcome.png)

---

## Overview

Modern software incident response often fails in two ways: engineers lose time chasing noisy log messages instead of testing real hypotheses, or automated rollbacks revert to an older commit that fixes one bug while quietly introducing another regression.

**ResolveQ** (`v1.2.0`) executes reported incidents and public GitHub repositories inside hardened, network-isolated Docker sandboxes, decomposes natural-language reports into testable requirements, coordinates five specialized AI agents running locally via Ollama (`qwen2.5-coder:3b`), checks evidence integrity with SHA-256 digests, and gates every Git recovery behind multi-commit regression testing and explicit human approval.

---

## Problem Statement (PS-07)

**Verifiable Multi-Agent Code & Incident Resolution:** Build an agentic pipeline that reproduces bugs or production incidents in sandboxed environments, formulates competing hypotheses, executes tests as evidence, and rolls back safely when tool outputs conflict.

## Proposed Solution

1. **Reproduce deterministically** inside isolated Docker sandboxes (`cap_drop=["ALL"]`, `no-new-privileges`, loopback-only networking, non-root execution).
2. **Separate automation errors from application defects** — selector ambiguity, timeouts, and sandbox-blocked external resources never establish false defects or trigger rollbacks.
3. **Evaluate competing hypotheses against executable evidence** via an explicit Hypothesis vs. Evidence Matrix (`SUPPORTING`, `CONTRADICTING`, `NEUTRAL`, `INCONCLUSIVE`, `NOT_EXECUTED`).
4. **Verify multi-commit recovery candidates** inside fresh sandboxes with independent regression coverage before allowing commit-bound human approval.
5. **Preserve original and remote repositories** — recovery executes solely inside isolated per-investigation managed deployments.

---

## Key Implemented Features

- **Two unified investigation modes:**
  - **Mode A — Repository Analysis:** Clones a public GitHub HTTPS URL or local Git repository with full history, detects the framework, launches the sandbox, discovers routes/UI controls, runs automated functional & browser checks, and produces deduplicated findings.
  - **Mode B — Report an Incident:** Accepts a repository plus a natural-language incident description (and optional expected behavior). Routes FastAPI services through OpenAPI discovery + autonomous probe planning, and routes frontend/static/React/Next.js repositories through requirement-driven, allowlisted Playwright browser verification.
- **Requirement Extraction & Coverage Gating:** Decomposes multi-sentence reports into discrete testable requirements (`R1..Rn`) and computes coverage separately from generic smoke checks. Prevents hiding untested or unsupported requirements behind `NOT_REPRODUCED` by emitting `INSUFFICIENT_INVESTIGATION_COVERAGE` when appropriate.
- **Zero-`eval()` Safe Browser Execution Engine:** Strictly allowlisted Playwright actions (`goto`, `click`, `double_click`, `fill`, `select`, `press_key`, `key_sequence`, `reload`, `handle_dialog`, `read_text`, `read_numeric_value`, `read_storage`, `capture_dom_state`, `compare_state`) and structured assertions (`assert_number`, `assert_numeric_delta`, `assert_calculation`, `assert_state_change`, `assert_state_persistence`, `dialog_seen`, `no_page_errors`, `no_horizontal_overflow`).
- **Bounded JavaScript Dialog Controller:** Handles `alert()`, `prompt()`, `confirm()`, and `beforeunload` safely with distinct supplied test inputs, destructive `confirm()` refusal, bounded dialog limits, and full audit logging.
- **Structured Source-Code Indexing:** Python AST and JS/TS scanning detecting functions, classes, prototype methods, event listeners (`keydown`, `click`), DOM selectors, storage keys, validation guards, and arithmetic expressions — without executing target code on the host.
- **Read-Only Investigation Replay:** Step through or replay persisted execution timelines (`1x`, `2x`, `4x`) with zero containers or AI inference.
- **SHA-256 Evidence Store & Reports:** Atomic checksum-verified artifacts with JSON, HTML, and Print-to-PDF reports featuring URL-safe local host path redaction.

---

## Five-Agent Architecture

| Agent | Responsibility | Safety Boundary |
|---|---|---|
| **1. Reproduction Agent** | Plans & executes isolated replays (API probes or allowlisted browser tests) and reports untested requirements | Cannot mark automation/selector errors as reproduced defects |
| **2. Hypothesis Agent** | Generates 2–5 competing falsifiable root-cause hypotheses grounded in source excerpts, diffs, and logs | Outputs treated as unverified claims until tested |
| **3. Experiment Agent** | Runs targeted diagnostic experiments and maps results onto hypothesis matrix rows | Executes only validated JSON probe/UI specs — never arbitrary LLM code |
| **4. Verification Agent** | Independently audits relevance, duplicates, conflicts, and SHA-256 integrity; enforces coverage verdicts | Deterministic gates override unsupported LLM prose |
| **5. Recovery Agent** | Evaluates up to 5 ancestor Git commits in isolated sandboxes and advises human operators | Never auto-approves or executes rollback without bound human approval |

---

## System Architecture

```mermaid
flowchart LR
    UI["React 19 + Vite UI (:3001)"] <-->|"REST + SSE"| API["FastAPI Backend (:8001)"]
    API --> MODEA["Mode A: Repo Analysis Pipeline"]
    API --> MODEB["Mode B: Incident Pipeline (API / Browser)"]
    MODEA --> ORCH["5-Agent Orchestrator"]
    MODEB --> ORCH
    ORCH --> OL["Ollama (qwen2.5-coder:3b)"]
    ORCH --> SRC["Source Index & Requirement Engine"]
    ORCH --> DK["Hardened Docker Sandboxes"]
    DK --> BRW["Allowlisted Playwright Runner"]
    DK --> PRB["Declarative HTTP Probe Runner"]
    ORCH --> DB[("SQLite resolveq.db")]
    ORCH --> EV[("SHA-256 Evidence Store")]
    ORCH --> MD[("Isolated Managed Deployments")]
```

## Complete Investigation Workflow

```mermaid
flowchart TD
    A["GitHub URL or Local Repo"] --> B["Full-History Clone & Framework Detection"]
    B --> C["Source Indexing & Static Scan"]
    C --> D["Hardened Sandbox Startup & Loopback Isolation"]
    D --> E["OpenAPI / Browser DOM Discovery"]
    E --> F["Requirement Extraction & Safe Test Planning"]
    F --> G["Isolated Execution & Before/After State Capture"]
    G --> H{"Confirmed Defect Reproduced?"}
    H -- "No / Automation Error" --> I["Honest Verdict: NOT_REPRODUCED or INSUFFICIENT_INVESTIGATION_COVERAGE"]
    H -- "Yes (Assertion Failed)" --> J["Competing Hypotheses, Conflicts & Evidence Matrix"]
    J --> K["Multi-Commit Recovery Candidate Verification"]
    K --> L{"Safe Candidate + Coverage Gate Passed?"}
    L -- "No" --> M["ROLLBACK_BLOCKED / NO_SAFE_CANDIDATE"]
    L -- "Yes" --> N["AWAITING_APPROVAL (Bound Commit + SHA-256 Digest)"]
    N --> O["Human Decision -> Isolated Post-Recovery Verification"]
```

---

## Evidence Verification, Conflict Detection & Recovery Safeguards

- **SHA-256 Evidence Ledger:** Every screenshot, state snapshot, test plan, probe result, log, and candidate matrix is stored atomically with a verified SHA-256 checksum.
- **Conflict Detection:** Flags `LOG_VS_TRACE_CONTRADICTION`, `HYPOTHESIS_VS_PROBE_CONTRADICTION`, `HEALTH_VS_FUNCTIONAL_FAILURE`, `FLAKY_REPRODUCTION`, and candidate-scoped `FIX_VS_REGRESSION_CONFLICT`.
- **Pre-Execution Revalidation:** Before any approved rollback executes, ResolveQ recomputes candidate digests, re-verifies SHA-256 evidence files, checks mandatory regression coverage, verifies candidate-scoped blocking conflicts, rejects deployment `HEAD` drift, reports `ALREADY_AT_TARGET` rather than a fake no-op success, and restores the prior commit if post-recovery verification fails.
- **Heuristic Evidence Score:** Any displayed `S / (S + C + 1)` score is strictly documented as a heuristic ratio — **never** a calibrated probability.
- **No Remote Mutations:** ResolveQ never pushes to remote GitHub repositories and never modifies original source repositories or production infrastructure.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, TypeScript, Vite, Tailwind CSS v4, Lucide React, TanStack Query, Recharts, Motion, Three.js, `@fontsource/dm-sans`, `@fontsource/instrument-serif` |
| **Backend** | Python 3.13, FastAPI, Pydantic v2, SQLAlchemy Async (`aiosqlite`), SQLite, HTTPX, Server-Sent Events (`sse-starlette`) |
| **AI Runtime** | Local Ollama (`http://127.0.0.1:11434`), `qwen2.5-coder:3b` |
| **Sandboxing** | Docker Engine / Desktop (WSL 2), hardened non-root Python & Node containers, seccomp profile, loopback-only runtime networking, Playwright |
| **Testing & Tooling** | Pytest, `pytest-asyncio`, Git CLI, Windows PowerShell startup scripts |

---

## Application Screenshots

| Welcome Experience | Operations Overview |
|---|---|
| ![Welcome Page](docs/screenshots/01_welcome.png) | ![Overview Dashboard](docs/screenshots/02_dashboard.png) |

| New Investigation | Multi-Agent Workflow |
|---|---|
| ![New Investigation](docs/screenshots/03_new_investigation.png) | ![Agent Collaboration](docs/screenshots/06_agent_collaboration.png) |

| Hypothesis Analysis | Evidence Matrix |
|---|---|
| ![Hypothesis Analysis](docs/screenshots/07_hypothesis_analysis.png) | ![Evidence Matrix](docs/screenshots/08_evidence_matrix.png) |

| Before / After Recovery Comparison | Verified Recovery |
|---|---|
| ![Before After Comparison](docs/screenshots/11_before_after_comparison.png) | ![Verified Recovery](docs/screenshots/13_verified_recovery.png) |

| MDN Mode B Report (Dialogs & State) | 2048 Mode B Report (Requirement Coverage) |
|---|---|
| ![MDN Mode B Report](docs/screenshots/intel_correction/test_a_mdn_mode_b_report.png) | ![2048 Mode B Report](docs/screenshots/final_freeze/final_2048_mode_b_report.png) |

---

## Installation & Quick Start

Full prerequisites, virtual environment setup, Docker image notes, and demo initialization commands are documented in [docs/11_INSTALLATION_GUIDE.md](docs/11_INSTALLATION_GUIDE.md).

> **Important Docker base-image note:** `sandbox/Dockerfile.python` builds independently. The two browser-enabled Dockerfiles (`sandbox/Dockerfile.python-browser` and `sandbox/Dockerfile.node`) layer `resolveq_browser` onto locally pre-built `testq-sandbox-python:latest` and `testq-sandbox-node:latest` base images, which are not bundled in this repository. See [docs/11_INSTALLATION_GUIDE.md](docs/11_INSTALLATION_GUIDE.md#docker-sandbox-image-preparation) for exact details.

```powershell
git clone https://github.com/Maazarfaat/ResolveQ.git
cd ResolveQ
Copy-Item .env.example .env
# Follow docs/11_INSTALLATION_GUIDE.md for venv, npm install, and Docker images
.\START_RESOLVEQ.bat
```

- **Frontend:** `http://127.0.0.1:3001`
- **Backend:** `http://127.0.0.1:8001` (`/health`, `/docs`)

---

## Repository Structure

```text
ResolveQ/
├── backend/                  # FastAPI API, 5 agents, pipelines, services, resolveq_browser, tests
├── frontend/                 # React 19 + TypeScript + Vite + Tailwind CSS v4 UI
├── sandbox/                  # Hardened Python & browser Dockerfiles + seccomp profile
├── scripts/                  # Startup helpers and clean release packager
├── demo/                     # Reproducible demo repository init scripts (no generated repos)
├── docs/                     # Architecture docs (01–12) and documentation screenshots
├── .env.example              # Safe environment variable template
├── .gitignore                # Excludes secrets, DBs, evidence, caches, generated artifacts
├── ARCHITECTURE.md           # High-level architecture summary
├── DEMO_GUIDE.md             # Hackathon demonstration walkthrough
├── RELEASE_REPORT.md         # Historical release summary
├── REUSED_COMPONENTS.md      # Component provenance & attribution ledger
├── requirements.txt          # Top-level Python requirements reference
├── START_RESOLVEQ.bat        # Windows one-click launcher
├── CHECK_RESOLVEQ.bat        # Windows readiness checker
└── STOP_RESOLVEQ.bat         # Windows safe stopper
```

---

## Testing & Validation Results (v1.2.0 Final Freeze)

### Automated Verification
- **Backend `pytest` suite:** **95 passed, 1 environment-dependent Docker test skipped, 0 failed** (`37.68s`).
- **Frontend production build (`tsc -b && vite build`):** **Passed with 0 errors** (`9.42s`).

### Live End-to-End Validation (External Public GitHub vs. Controlled Fixtures)

| Type | Repository / Scenario | Verified Outcome |
|---|---|---|
| **External public GitHub** | `render-examples/fastapi` (Mode A) | **3/3 checks passed**, `COMPLETED`, `NOT_REQUIRED` |
| **External public GitHub** | `mdn/beginner-html-site-scripted` (Mode A) | **5/5 checks passed** (incl. dialog handling, `localStorage` reload, image toggle), `COMPLETED`, `NOT_REQUIRED` |
| **External public GitHub** | `mdn/beginner-html-site-scripted` (Mode B) | **4/4 checks passed**, **3/3 requirements (`100.0%`)**, initial & user-triggered dialogs + heading/storage snapshots verified |
| **External public GitHub** | `gabrielecirulli/2048` (Mode B) | **6/6 automated browser checks passed** (arrow keys, leaf score `0 → 24`, reset `12 → 0`, reload persistence), **3/5 requirements (`60.0%` coverage)**, honest `INSUFFICIENT_INVESTIGATION_COVERAGE` verdict (`0` false defects, `0` spurious rollback runs) |
| **External public GitHub** | Unsupported WebGL/OAuth incident on MDN (Mode B) | **0/3 requirements verified (`0.0%`)**, honest `INSUFFICIENT_INVESTIGATION_COVERAGE`, recovery skipped |
| **Controlled fixture** | `inventory-manager-app` (Mode B, 4 commits) | **3/3 reproduction attempts** confirmed double-deduction defect; **2 unsafe candidates blocked** (`v1.2.0`, `v1.1.0`); `v1.0.0` reached `AWAITING_APPROVAL` and completed human-approved recovery verification with **6/6 post-recovery checks passed** |
| **Controlled fixture** | `broken-link-recovery-fixture` (Mode A) | Broken internal link reproduced (`NAV-002:FAIL`); unsafe `v1.1.0` blocked; `v1.0.0` reached `AWAITING_APPROVAL` |
| **Controlled fixture** | Ambiguous CSS selector (`AMBIG-001`) | Classified as `ERROR` / automation error — `reproduced_defect=False` |
| **Controlled fixture** | Discount formula defect (`CALC-DEFECT-001`) | Caught via `assert_calculation` (`expected 80`, `actual 120`, zero `eval()`) |

> Note: Demo repositories must be generated locally using `demo/init_*.py` before running tests that depend on their Git histories.

---

## Known Limitations & Future Scope

- **Randomized initial states (e.g., 2048):** Without seeded state injection, exact merge formulas (`2+2=4`, `4+4=8`) cannot always be forced deterministically; ResolveQ reports `PARTIALLY_VERIFIED` and `INSUFFICIENT_INVESTIGATION_COVERAGE` instead of over-claiming.
- **Browser Docker base images:** `Dockerfile.python-browser` and `Dockerfile.node` currently reference local `testq-sandbox-*:latest` base layers rather than standalone public images.
- **No production deployment rollback:** Rollbacks execute strictly inside isolated local managed deployments — never against remote GitHub repositories or live production infrastructure.
- **Framework scope:** Focused on Python FastAPI, Express/Node.js, React+Vite, Next.js, and static HTML/CSS/JS; arbitrary languages/frameworks (Rust, Go, Java, native mobile, WebGL, OAuth/SSO) are not executed.
- **Small local LLM nuance:** `qwen2.5-coder:3b` free-text summaries can occasionally lag behind structured matrix evidence; deterministic code always governs verdicts and safety gates.
- **Future roadmap:** Standalone public Playwright Dockerfiles, seeded deterministic browser state hooks, Mode A hypothesis-matrix parity with Mode B, and broader framework runners.

---

## Component Reuse & Acknowledgements

ResolveQ is an extended prototype developed for PS-07 adapting compatible infrastructure (`sandbox_manager.py`, `health_checker.py`, `evidence_manager.py`, `ollama.py`, `control.py`, `recovery.py`, browser runner foundation, and the warm ivory/terracotta design system) from our team's previously developed **TestQ** project. The original `TestQ` directory remains completely untouched, and ResolveQ runs independently. See [REUSED_COMPONENTS.md](REUSED_COMPONENTS.md) for the complete provenance and third-party library table.

---

## Author & Submission

- **GitHub:** [@Maazarfaat](https://github.com/Maazarfaat)
- **Project:** ResolveQ (`v1.2.0`) — PS-07: Verifiable Multi-Agent Code & Incident Resolution
- **Repository:** https://github.com/Maazarfaat/ResolveQ

## Documentation Index

- [ARCHITECTURE.md](ARCHITECTURE.md) · [DEMO_GUIDE.md](DEMO_GUIDE.md) · [RELEASE_REPORT.md](RELEASE_REPORT.md) · [REUSED_COMPONENTS.md](REUSED_COMPONENTS.md)
- [docs/01_PROBLEM_STATEMENT.md](docs/01_PROBLEM_STATEMENT.md) · [docs/02_SOLUTION_OVERVIEW.md](docs/02_SOLUTION_OVERVIEW.md) · [docs/03_SYSTEM_ARCHITECTURE.md](docs/03_SYSTEM_ARCHITECTURE.md)
- [docs/04_MULTI_AGENT_WORKFLOW.md](docs/04_MULTI_AGENT_WORKFLOW.md) · [docs/05_EVIDENCE_VERIFICATION.md](docs/05_EVIDENCE_VERIFICATION.md) · [docs/06_RECOVERY_AND_ROLLBACK.md](docs/06_RECOVERY_AND_ROLLBACK.md)
- [docs/07_DATABASE_DESIGN.md](docs/07_DATABASE_DESIGN.md) · [docs/08_API_DOCUMENTATION.md](docs/08_API_DOCUMENTATION.md) · [docs/09_SECURITY_AND_SANDBOX.md](docs/09_SECURITY_AND_SANDBOX.md)
- [docs/10_TESTING_AND_RESULTS.md](docs/10_TESTING_AND_RESULTS.md) · [docs/11_INSTALLATION_GUIDE.md](docs/11_INSTALLATION_GUIDE.md) · [docs/12_LIMITATIONS_AND_FUTURE_SCOPE.md](docs/12_LIMITATIONS_AND_FUTURE_SCOPE.md)
