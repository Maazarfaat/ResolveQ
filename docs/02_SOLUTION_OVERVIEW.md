# 02 — Solution Overview

ResolveQ implements an **application-independent, local-first multi-agent investigation and verified Git recovery platform** for Python FastAPI services.

## Core Principles
- **Sandboxed Execution:** Target applications execute inside hardened, non-root (`10001:10001`), network-isolated Docker containers (`resolveq-sandbox-python:latest`) over loopback only.
- **Declarative Probes (Zero AI Code Execution):** All tests are strict Pydantic-validated JSON specifications (`ProbeSpec`) executed by a static ResolveQ-owned runner script (`/tmp/resolveq/run_probe.py`).
- **Dynamic OpenAPI Discovery:** Reads `/openapi.json` strictly inside the container to discover routes, HTTP methods, schemas, and response codes.
- **Five Specialized Agents:** Powered by local Ollama (`qwen2.5-coder:3b`, running 100% on GPU with `keep_alive=30m`), each bounded by typed Pydantic I/O schemas and explicit read/probe permissions.
- **Deterministic Safety Gates:** LLM recommendations never authorize recovery. Multi-commit evaluation, independent regression coverage (`INSUFFICIENT_REGRESSION_COVERAGE`), SHA-256 evidence integrity, and commit-bound human approval govern every rollback.

## Investigation Lifecycle Diagram

```mermaid
flowchart LR
    A["Select Repo & Describe Incident"] --> B["Isolated Git Workspace & Docker Sandbox"]
    B --> C["OpenAPI Discovery & Health Check"]
    C --> D["Reproduction Agent (up to 3 replays)"]
    D --> E["Hypothesis Agent (H1..H5)"]
    E --> F["Experiment Agent (validated probes)"]
    F --> G["Evidence Engine & Conflict Detection"]
    G --> H["Verification Agent (independent audit)"]
    H --> I{"Reproduced & Eligible Ancestors?"}
    I -- "No" --> J["Report / Human Review"]
    I -- "Yes" --> K["Multi-Commit Recovery Evaluation (1..5)"]
    K --> L{"Safe Candidate w/ Coverage?"}
    L -- "No" --> M["ROLLBACK_BLOCKED / INSUFFICIENT_REGRESSION_COVERAGE"]
    L -- "Yes" --> N["AWAITING_APPROVAL (commit + digest bound)"]
    N -- "Approve" --> O["Managed Deploy Rollback + Post-Recovery Check"]
    N -- "Reject" --> P["REJECTED"]
```
