# 07 — Database Design

ResolveQ uses an independent SQLite database (`resolveq.db`) via SQLAlchemy async (`aiosqlite`), with 13 normalized ORM entities defined in `backend/app/models/investigation.py`. Additive idempotent migrations run automatically in `database.py:init_db()`.

```mermaid
erDiagram
    REPOSITORIES ||--o{ APPLICATION_VERSIONS : tracks
    REPOSITORIES ||--o{ INVESTIGATIONS : targets
    INVESTIGATIONS ||--o{ AGENT_EXECUTIONS : runs
    INVESTIGATIONS ||--o{ HYPOTHESES : evaluates
    INVESTIGATIONS ||--o{ EXPERIMENTS : schedules
    INVESTIGATIONS ||--o{ TEST_RESULTS : records
    INVESTIGATIONS ||--o{ EVIDENCE : stores
    INVESTIGATIONS ||--o{ CONFLICTS : detects
    INVESTIGATIONS ||--o{ RECOVERY_CANDIDATES : tests
    INVESTIGATIONS ||--o{ RECOVERY_APPROVALS : binds
    INVESTIGATIONS ||--o{ RECOVERY_RESULTS : verifies
    INVESTIGATIONS ||--o{ AUDIT_EVENTS : logs
    EXPERIMENTS ||--o{ TEST_RESULTS : produces
    RECOVERY_CANDIDATES ||--o{ TEST_RESULTS : compares
    RECOVERY_CANDIDATES ||--o{ RECOVERY_APPROVALS : governs
    RECOVERY_CANDIDATES ||--o{ RECOVERY_RESULTS : yields
    RECOVERY_APPROVALS ||--o{ RECOVERY_RESULTS : authorizes
```

## Key Phase 5–8 Columns
- `investigations`: `profile_id`, `discovered_routes`, `custom_probe_spec`, `max_recovery_candidates`, `active_duration_ms`, `ai_inference_duration_ms`, `approval_wait_started_at`, `approval_wait_duration_ms`, `recovery_verify_duration_ms`, `verification_audit`.
- `hypotheses`: `causal_claim`, `predicted_behavior`, `expected_supporting`, `expected_contradicting`, `evidence_matrix_row`.
- `recovery_candidates`: `independent_regression_count`, `missing_coverage`, `evidence_digest`.
- `test_results`: `outcome` (structured `ProbeOutcome`).
