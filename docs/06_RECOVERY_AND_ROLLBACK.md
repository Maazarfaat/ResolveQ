# 06 — Recovery & Verified Multi-Commit Rollback

Implemented in `backend/app/services/rollback_engine.py`.

## Multi-Commit Candidate Selection

```mermaid
flowchart TD
    S["Faulty HEAD (commits[0])"] --> L["Inspect ancestors commits[1..limit] (max 5)"]
    L --> W["Create isolated workspace + fresh Docker sandbox"]
    W --> T["Run /health + reproduction + independent regression checks"]
    T --> G1{"Health OK & Incident Fixed & 0 Failures & Integrity OK & 0 Unresolved Conflicts?"}
    G1 -- "No" --> B["ROLLBACK_BLOCKED (try older ancestor)"]
    G1 -- "Yes" --> G2{"Independent checks >= 1 (excl. health + repro)?"}
    G2 -- "No" --> IC["INSUFFICIENT_REGRESSION_COVERAGE (HTTP 409 on approve)"]
    G2 -- "Yes" --> A["AWAITING_APPROVAL (commit SHA + SHA-256 matrix digest bound)"]
    A --> U{"Explicit Human Approval"}
    U -- "Reject" --> RJ["REJECTED"]
    U -- "Approve + Execute" --> AP["Apply rollback to demo/managed_deploy/<slug>"]
    AP --> PV["Post-recovery Docker re-verification"]
    PV --> OK{"All checks PASS?"}
    OK -- "Yes" --> RS["ROLLBACK_SUCCESSFUL"]
    OK -- "No" --> PF["POST_RECOVERY_FAILED"]
```

## Human Approval Binding Workflow

```mermaid
sequenceDiagram
    participant Op as Human Operator
    participant UI as Recovery Centre
    participant API as recovery.py
    participant Engine as rollback_engine.py
    participant DB as SQLite

    Op->>UI: Enter Reviewer Name + Decision Note
    UI->>API: POST /api/investigations/{id}/recovery/approve
    API->>Engine: record_approval_decision()
    Engine->>DB: Verify eligible_for_approval & no audit blocks
    Engine->>DB: Store bound_commit_sha + bound_evidence_digest
    Op->>UI: Click Execute rollback & verify
    UI->>API: POST /api/investigations/{id}/recovery/execute
    API->>Engine: execute_verified_rollback()
    Engine->>DB: Validate valid approval + exact SHA + exact digest
    Engine->>DB: Restore managed_deploy & run post-recovery probes
```

- Approvals are **invalidated** if the commit SHA or evidence matrix digest changes.
- Candidates with `ROLLBACK_BLOCKED` or `INSUFFICIENT_REGRESSION_COVERAGE` return **HTTP `409`** on attempted approval.
- Executing rollback without valid approval returns **HTTP `403`**.
