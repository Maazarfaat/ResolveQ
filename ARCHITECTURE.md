# ResolveQ — System Architecture

**Tagline:** Investigate. Verify. Recover.  
**Problem Statement:** PS-07 — Verifiable Multi-Agent Code & Incident Resolution  
**Version:** `1.2.0` *(Iteration 3 Final Release)*

## High-Level Architecture

```mermaid
flowchart TD
    UI["React 19 + Vite UI (Port 3001)"] -->|REST + SSE| API["FastAPI Backend (Port 8001)"]
    API --> DB[("SQLite resolveq.db (14 Entities incl. Findings)")]
    API --> EV["SHA-256 Evidence Store"]
    API --> MODE_A["Mode A: RepoAnalysisPipeline"]
    API --> MODE_B["Mode B: InvestigationPipeline"]

    MODE_A --> GIT["Git Service (Full-History GitHub + Local + Immutable Snapshots)"]
    MODE_B --> GIT
    MODE_A --> INSP["Repo Inspector + Source Code Inspector (AST)"]
    MODE_B --> INSP
    INSP --> CTX["Shared InvestigationContext"]
    MODE_A --> CTX
    MODE_B --> CTX

    CTX --> PLAN["Autonomous Test Planner (Provenance + AST Validation Guards)"]
    CTX --> LLM["Local Ollama (qwen2.5-coder:3b, GPU)"]
    CTX --> SB["Hardened Docker Sandboxes"]

    subgraph SANDBOXES["ResolveQ-Owned Hardened Images (non-root, cap_drop=ALL, loopback-only)"]
        SB1["resolveq-sandbox-python:latest"]
        SB2["resolveq-sandbox-python-browser:latest (Chromium + Playwright)"]
        SB3["resolveq-sandbox-node:latest (Node 22 + Chromium + Playwright)"]
    end
    SB --> SANDBOXES

    subgraph AGENTS["Five Specialized Tool-Scoped Agents"]
        A1["1. Reproduction Agent"] --> A2["2. Hypothesis Agent"]
        A2 --> A3["3. Experiment Agent"]
        A3 --> A4["4. Verification Agent"]
        A4 --> A5["5. Recovery Agent"]
    end

    MODE_A --> AGENTS
    MODE_B --> AGENTS
    A3 --> PROBE["Declarative Probe Engine (Zero AI Code Exec)"]
    PROBE --> SB
    A4 --> HYP["Evidence-Based Hypothesis Engine"]
    A4 --> CONF["Conflict Detection Engine"]
    A5 --> RB["Multi-Commit Verified Rollback Engine"]
    RB --> HUMAN["Commit & Canonical-Suite-Bound Human Approval Gate"]
    HUMAN --> DEPLOY["Managed Deploy Restore + Post-Recovery Verification"]
```

## Security & Isolation Invariants

1. **Zero Arbitrary AI Code Execution:** LLM agents only emit schema-validated JSON selecting or proposing declarative `ProbeSpec` objects. Static ResolveQ-authored scripts execute inside sandboxes.
2. **Hardened Container Execution:** App processes run as UID/GID `10001:10001`, browser discovery as `10002:10002`, with `cap_drop=["ALL"]`, `no-new-privileges`, `seccomp-browser.json` (`clone3`→`ENOSYS` + `chroot`), CPU/memory/PID/ulimit bounds, and external Docker networks disconnected after setup (loopback `127.0.0.1` only at runtime).
3. **Evidence-Backed Regression Coverage Gate:** Metadata routes (`/health`, `/version`, `/diagnostics/logs`) never satisfy regression coverage. Generic AST validation extraction (`extract_validation_constraints`) generates negative/boundary guards directly from verified source conditions; candidates missing qualifying coverage return `INSUFFICIENT_REGRESSION_COVERAGE`.
4. **Commit & Canonical-Suite-Bound Human Approval:** Pre-execution revalidation in `rollback_engine.py` performs 8 deterministic checks before any Git change: duplicate guard, explicit valid approval, recomputed matrix digest, conflict/audit recheck, disk SHA-256 evidence re-verification, strict probe reconstruction, exact suite & canonical probe-spec digest match, and source commit availability.
5. **Non-Destructive Git Handling:** Original GitHub repos, approved local repos, and `TestQ/` are never modified. Remote-source GitHub recovery operates solely on immutable local snapshots and disposable `demo/managed_deploy/<slug>` copies.
6. **SHA-256 Evidence Integrity:** Every retained artifact (JSON, patch, screenshot, log) is checksum-verified on read.

## Database Schema (14 Entities)

- `repositories` & `application_versions` — Registered/ingested repos and genuine Git commits/tags
- `investigations` — Mode A/B lifecycle, GitHub metadata, `repo_summary`, `browser_map`, `static_findings`, `analysis_scope`, timing breakdown, and verification audit
- `findings` — Unified findings (`CONFIRMED`, `SUSPECTED`, `INCONCLUSIVE`, `EXPECTED_BEHAVIOUR`, `UNSUPPORTED`, `NOT_TESTED`) with exact `affected_file:line`, `expected_provenance`, and deterministic deduplication signature
- `agent_executions` — Per-agent role, model, real-LLM flag, permitted tools, token/duration telemetry, decision summary
- `hypotheses` — Competing hypotheses, causal claims, evidence matrix rows, status transitions, heuristic evidence score
- `experiments` & `test_results` — UI/API functional tests, diagnostic probes, candidate verification, and post-recovery results
- `evidence` — Artifact metadata + SHA-256 checksum
- `conflicts` — Contradiction type, refs, bounded re-execution count, resolution decision
- `recovery_candidates`, `recovery_approvals`, `recovery_results` — Full rollback audit trail
- `audit_events` — Timestamped chronological stream persisted alongside SSE
