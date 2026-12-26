# 10 — Testing & Results

## Automated Test Suite (`backend/tests/`)
Total: **35 tests** across 4 test modules:
- `test_resolveq.py` (9 tests): Git repo history, probe evaluator, hypothesis scoring, conflict engine, comparison matrix, SHA-256 tamper detection, approval binding, HTML escaping, API health.
- `test_phase5.py` (8 tests): HTTP 404 safety, expected 404 validation pass, DB-optional health check, traversal/URL blocking, timeout/connection classification, profile loading & OpenAPI matching, `HEALTH_VS_FUNCTIONAL_FAILURE`, repo registration guard.
- `test_phase6.py` (15 tests): 404 non-support, mislabeled LLM category (`routing` on DB timeout), overlapping hypothesis demotion, `INSUFFICIENT_REGRESSION_COVERAGE`, unsupported app, evidence matrix metadata, Ollama degraded fallback, Docker unavailable, modified evidence block, inconsistent probe audit, blocked approval (`409`), outdated SHA approval block, LLM verdict override prevention, orphan removal refusal for unrelated containers, cancellation control.
- `test_phase7.py` (3 tests): PDF/HTML path redaction & sections, probe input schema, **real Docker orphan-container reconciliation** (`test_phase7h_real_docker_orphan_reconciliation`).

## Live End-to-End Validation
Detailed fresh Phase 9B run IDs, timings, AI token telemetry, evidence integrity, and multi-commit candidate tables are recorded in [RELEASE_REPORT.md](../RELEASE_REPORT.md).

## Frontend & Offline Verification
- Production build (`tsc -b && vite build`): `0` TypeScript errors.
- Multi-viewport layout verification (`1920×1080`, `1536×864`, `1366×768`, `1280×720`, `390×844`): `0` page overflow, `0` console errors, `0` table overflow at `1366×768` (`scrollW=1056, clientW=1056`).
- Offline route-blocking check: `externalBlocked: []`.
- Read-only Replay check: `writeRequestsDuringReplay: []`.
