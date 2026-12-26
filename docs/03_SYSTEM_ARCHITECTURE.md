# 03 — System Architecture

ResolveQ operates independently on localhost ports `8001` (FastAPI backend) and `3001` (React/Vite frontend), using SQLite (`resolveq.db`), local Ollama (`127.0.0.1:11434`), and Docker Desktop with WSL 2.

```mermaid
flowchart TB
    subgraph UI["Frontend (React 19 + TypeScript + Vite :3001)"]
        W["Welcome / Overview / History"]
        NI["New Investigation + Regression Builder"]
        LI["Live Investigation & Replay (SSE)"]
        HA["Hypotheses + Evidence Matrix"]
        EC["Evidence & Conflicts Explorer"]
        RC["Recovery Centre + Git Timeline"]
        RP["Reports (JSON / HTML / Print PDF)"]
    end

    subgraph API["FastAPI Backend (:8001)"]
        SYS["system.py (/status, /profiles, /repositories)"]
        INV["investigations.py (CRUD, SSE, evidence, report)"]
        REC["recovery.py (/approve, /reject, /execute)"]
        PIPE["InvestigationPipeline"]
        BUS["EventBus (SSE)"]
    end

    subgraph CORE["Deterministic Engines"]
        PE["probe_engine.py + profiles/*.json"]
        AD["api_discovery.py (/openapi.json)"]
        HE["hypothesis_engine.py + Evidence Matrix"]
        CE["conflict_engine.py"]
        RE["rollback_engine.py (multi-commit)"]
        EM["evidence_manager.py (SHA-256)"]
        RR["repo_registry.py"]
    end

    subgraph INFRA["Local Runtime Infrastructure"]
        DB[("SQLite resolveq.db (13 tables)")]
        EV[("evidence/ (atomic SHA-256 files)")]
        OL["Ollama 127.0.0.1:11434 (qwen2.5-coder:3b)"]
        DK["Docker Sandbox (non-root, cap_drop=ALL, loopback-only)"]
        MD[("demo/managed_deploy/")]
    end

    UI <-->|"REST + SSE"| API
    API --> PIPE
    PIPE --> BUS --> LI
    PIPE --> CORE
    API --> DB
    EM --> EV
    PIPE --> OL
    PIPE --> DK
    RE --> MD
    RR --> DB
```

## Key Architectural Properties
- **Zero external runtime dependencies:** Fonts (`@fontsource/dm-sans`, `@fontsource/instrument-serif`), icons, charts, and Three.js are bundled locally.
- **Process isolation:** LLM execution runs on the host via Ollama loopback; target applications execute strictly inside network-disconnected Docker containers.
- **Non-destructive Git handling:** Source repositories are copied into disposable `workspaces/`; rollbacks execute only against `demo/managed_deploy/<repo_slug>`.
