# ResolveQ — Reused Components Provenance Ledger

> **Notice:** ResolveQ is an extended prototype built inside `AICUXORA/ResolveQ/` using compatible engineering infrastructure adapted from our team's previously developed and locally verified `TestQ` application (`AICUXORA/TestQ/`).  
> The original `TestQ/` directory was **never modified, moved, or overwritten**. ResolveQ runs **independently** on ports `8001` / `3001` with its own database (`resolveq.db`), virtual environment, Docker image tag (`resolveq-sandbox-python:latest`), evidence directory, and logs, and does **not** import modules from `TestQ/`.

| Original Component (`TestQ/`) | New Location (`ResolveQ/`) | Classification | Reused Functionality | Modifications Performed |
|---|---|---|---|---|
| `backend/app/config.py` | `backend/app/config.py` | B. Reused & modified | Pydantic Settings resolution anchored to app root, SQLite URL normalization | Updated to ResolveQ ports (`8001`/`3001`), `resolveq.db`, `qwen2.5-coder:3b`, `resolveq-sandbox-python:latest`, demo/managed deploy paths, and verification limits |
| `backend/app/database.py` | `backend/app/database.py` | B. Reused & modified | SQLAlchemy async SQLite engine, `DeclarativeBase`, session dependency | Replaced TestQ migrations with ResolveQ's 13-entity ORM schema |
| `backend/app/worker/control.py` | `backend/app/worker/control.py` | A. Reused (minimal) | Cooperative `threading.Event` cancellation & monotonic deadline `RunControl` | Renamed exceptions (`InvestigationCancelled`, `InvestigationDeadlineExceeded`) |
| `backend/app/worker/recovery.py` | `backend/app/worker/recovery.py` | B. Reused & modified | Startup cleanup of interrupted runs & orphaned Docker containers | Adapted to `Investigation` model and `resolveq.managed=true` container labels |
| `backend/app/ai/base.py` | `backend/app/ai/base.py` | A. Reused (minimal) | `AIProvider` abstract interface & typed AI exception hierarchy | Added `temperature` parameter to `generate()` |
| `backend/app/ai/factory.py` | `backend/app/ai/factory.py` | A. Reused (minimal) | Provider factory defaulting to local Ollama | Updated error message to ResolveQ |
| `backend/app/ai/ollama.py` | `backend/app/ai/ollama.py` | B. Reused & modified | Local Ollama HTTP loopback client, preflight check, Pydantic validation | Replaced TestQ-specific test JSON recovery with generic balanced-JSON extraction, added latency & token telemetry (`last_telemetry`), defaulted to `qwen2.5-coder:3b`, switched to `system` field |
| `backend/app/schemas/common.py` | `backend/app/schemas/common.py` | A. Reused (minimal) | `ProjectConfig`, `ExecutionResult`, `SandboxConfig`, `HealthCheckResult` | Removed `browser_enabled`, added `pids_limit` |
| `backend/app/services/sandbox_manager.py` | `backend/app/services/sandbox_manager.py` | B. Reused & modified | Non-root (`10001:10001`) Docker container creation, `cap_drop=["ALL"]`, `no-new-privileges`, CPU/memory/PID/ulimit limits, safe tar copy, network disconnect, bounded log capture | Switched labels to `resolveq.managed=true` & `resolveq.investigation_id`, removed browser seccomp options, added `put_bytes()` for ResolveQ-owned static probe runner |
| `backend/app/services/github_service.py` | `backend/app/services/git_service.py` | B. Reused & extended | Validated repo intake & cancellable Git subprocess execution | Removed `--depth=1` cloning, added full-history local demo repo copying, commit listing, tag extraction, diff inspection, isolated commit checkout, and managed deploy rollback (`apply_managed_rollback`) |
| `backend/app/services/project_detector.py` | `backend/app/services/project_detector.py` | B. Reused & simplified | Python/FastAPI project detection & port override reading | Simplified to focus on FastAPI/demo repos |
| `backend/app/services/build_manager.py` | `backend/app/services/build_manager.py` | B. Reused & modified | Containerized install/start orchestration | Added offline `verify_runtime_deps()` fast-path using preinstalled packages inside `resolveq-sandbox-python:latest` |
| `backend/app/services/health_checker.py` | `backend/app/services/health_checker.py` | A. Reused (minimal) | In-sandbox loopback curl health checker with retry & process exit check | Targeted `/health` endpoint directly and measured response latency |
| `backend/app/services/runtime_monitor.py` | `backend/app/services/runtime_monitor.py` | A. Reused (minimal) | Structured runtime observation collector | Removed browser-specific event ingestion; retained server stdout/stderr severity parsing |
| `backend/app/services/evidence_manager.py` | `backend/app/services/evidence_manager.py` | B. Reused & modified | Path-traversal-safe atomic evidence storage & SHA-256 verification | Generalized for investigation evidence phases (`reproduction`, `experiments`, `verification`, `recovery`, `post_recovery`) and added `digest_evidence_set()` |
| `backend/app/services/report_generator.py` | `backend/app/services/report_generator.py` | B. Reused & redesigned | JSON + escaped standalone dark HTML report structure | Rebuilt around 5-agent execution timeline, hypotheses, conflicts, commit-bound recovery matrix, and SHA-256 evidence ledger |
| `sandbox/Dockerfile.python` | `sandbox/Dockerfile.python` | B. Reused & modified | Hardened non-root Python 3.13 slim container pattern | Removed Playwright/Chromium bloat; pre-installed FastAPI/uvicorn/pydantic/httpx/pytest for fast network-isolated runs |
| `frontend/src/styles.css` | `frontend/src/styles.css` | B. Reused & adapted | Exact warm ivory paper palette (`#f7f6f2`, `#fffefa`, `#f1f1eb`, `#292c26`, `#606654`, `#e6e6df`, `#ac4c2a`), `DM Sans` + `Instrument Serif`, button/card/table/status/sidebar/topbar/terminal/welcome styles, responsive breakpoints & reduced motion | Extended with ResolveQ 5-agent workflow pipeline, recovery stepper, hypothesis cards, demo cards, and guided 4-step form styles |
| `frontend/src/components/Sculpture.tsx` | `frontend/src/components/Sculpture.tsx` | A. Reused (minimal) | Interactive Three.js terracotta `TorusKnotGeometry` sculpture (`#c66b47`) with visibility-paused rendering & disposal | Copied cleanly inside ResolveQ with `resolveq-motion` hook |
| `frontend/src/lib/three.ts` | `frontend/src/lib/three.ts` | A. Reused (identical surface) | Narrow tree-shaken Three.js export surface | Preserved verbatim |
| `frontend/src/lib/motion.ts` | `frontend/src/lib/motion.ts` | A. Reused (minimal) | `useMotionPreference()` hook honoring OS & local toggle | Switched storage key/event to `resolveq-reduce-motion` |
| `frontend/src/components/ui.tsx` | `frontend/src/components/ui.tsx` | B. Reused & modified | `Reveal`, `WordReveal`, `Empty`, `Loading` primitives | Switched `Reveal` to immediate mount animation for reliable visibility at all scroll heights; added `.word-mask` spacing fix |
| `frontend/src/pages/Welcome.tsx` & `components/WelcomeDetails.tsx` | `frontend/src/pages/Welcome.tsx` | B. Reused & adapted | Welcome editorial hero, 3D sculpture stage, marquee capability ribbon with pause control, interactive `EvidenceStack` | Rebranded for ResolveQ (`Investigate. Verify. Recover.`) with `Start Investigation` & `View Dashboard` actions |
| `frontend/public/favicon.svg` | `frontend/public/favicon.svg` | B. Reused & adapted | Rounded dark-olive `#252923` icon badge with `#f5eee2` & `#db744e` accents | Adapted glyph from magnifying glass to recovery loop + checkmark |

## Entirely Newly Authored ResolveQ Components (Category C)

- `demo/init_demo_repos.py` — Reproducible local Git repository generator creating genuine commits & tags for Version A (stable), Version B (faulty discount + misleading DB log), and Version C (fixes discount, introduces quantity validation regression), plus isolated `demo/managed_deploy/`.
- `backend/app/models/investigation.py` — 13 independent SQLAlchemy ORM models (`Repository`, `ApplicationVersion`, `Investigation`, `AgentExecution`, `Hypothesis`, `Experiment`, `TestResult`, `Evidence`, `Conflict`, `RecoveryCandidate`, `RecoveryApproval`, `RecoveryResult`, `AuditEvent`).
- `backend/app/schemas/agents.py` — Strict Pydantic input/output schemas for all 5 agents.
- `backend/app/services/probe_library.py` — Backwards-compatible facade over `probe_engine.py` and `profiles/storefront_ecommerce.json` providing predefined deterministic safe HTTP probes & static in-sandbox probe runner (prevents any AI-generated code execution).
- `backend/app/services/probe_engine.py` — *(Phase 5)* Application-independent declarative probe specification (`ProbeOutcome` enum, `AssertionSpec`, `ProbeSpec` with strict relative-path validation, `AppProfile`, `generic_health_probe`, `build_user_probe`, `load_profiles`, `select_profile`, `run_probe_spec_in_sandbox`).
- `backend/app/profiles/storefront_ecommerce.json` & `backend/app/profiles/shipping_fee.json` — *(Phase 5)* Declarative JSON test profiles decoupled from core pipeline logic.
- `backend/app/services/api_discovery.py` — *(Phase 5)* Dynamic in-sandbox OpenAPI `/openapi.json` discovery extracting routes, HTTP methods, schemas, parameters, and response codes over loopback.
- `backend/app/services/repo_registry.py` — *(Phase 5)* Controlled local repository registration (`approved_repos.json`) with symlink/traversal guards, `TestQ/` rejection, approved-root checks, and FastAPI compatibility inspection.
- `backend/app/services/hypothesis_engine.py` — Generic competing hypothesis lifecycle manager with documented evidence-ratio scoring formula (`S / (S + C + 1)`), structured `ProbeOutcome` gating (HTTP 404/infra errors cannot support business hypotheses), and `INCONCLUSIVE` fallback.
- `backend/app/services/conflict_engine.py` — Generic contradiction detector (`LOG_VS_TRACE_CONTRADICTION`, `HYPOTHESIS_VS_PROBE_CONTRADICTION`, `HEALTH_VS_FUNCTIONAL_FAILURE`, `FLAKY_REPRODUCTION`, `FIX_VS_REGRESSION_CONFLICT`) with bounded re-execution resolution and human escalation.
- `backend/app/services/rollback_engine.py` — Genuine Git-based multi-commit rollback verification engine (`evaluate_multiple_candidates`, up to 5 ancestors) with isolated candidate container testing, nearest-safe-ancestor preference, before/after comparison matrix, SHA-256 commit-bound approval enforcement, and post-recovery verification.
- `backend/app/services/event_bus.py` — In-process async pub/sub event bus powering live Server-Sent Events (`/api/investigations/{id}/events`).
- `backend/app/agents/` — Five specialized, tool-scoped agents (`reproduction_agent.py`, `hypothesis_agent.py`, `experiment_agent.py`, `verification_agent.py`, `recovery_agent.py`, `base.py`) refactored in Phase 5 for open hypothesis categories, discovered routes, and declarative probes.
- `backend/app/worker/investigation_pipeline.py` — Full end-to-end multi-agent investigation orchestrator.
- `backend/app/api/` — REST & SSE endpoints (`system.py`, `investigations.py`, `recovery.py`), including Phase 5 `GET /api/profiles` and `POST /api/repositories/register`.
- `frontend/` — ResolveQ React 19 / TypeScript / Vite / Tailwind CSS v4 application implementing the TestQ-inspired ivory/terracotta design language, Welcome page, and all 7 mandatory screens (enhanced in Phase 5 with repo registration, profile/probe inputs, candidate limit, multi-candidate comparison table, and structured probe outcome badges).
- `backend/tests/test_resolveq.py`, `backend/tests/test_phase5.py`, `backend/tests/test_phase6.py` & `backend/tests/test_phase7.py` — Automated unit, conflict, tamper-detection, approval-binding, declarative probe, 404-safety, multi-commit rollback, evidence-specific hypothesis evaluation, independent verification audit, regression coverage gating, print/PDF sanitization, and **real Docker orphan-container reconciliation (`test_phase7h_real_docker_orphan_reconciliation`)** test suites (**35 tests**).
- `frontend/src/components/GitRecoveryTimeline.tsx`, `frontend/src/components/BeforeAfterCompare.tsx` & `frontend/src/components/InvestigationReplay.tsx` — *(Phase 7)* Interactive chronological Git recovery timeline with comparative bug-introducer detection, 3-state side-by-side HTTP/JSON diff comparator, and read-only recorded investigation replay synced with the 5-agent workflow.
- `demo/repos/shipping-fee-app/`, `demo/repos/hotel-booking-app/` & `demo/repos/inventory-manager-app/` — *(Phase 5/6)* Additional controlled multi-commit FastAPI applications (including the frozen-engine 4-commit Phase 6F `inventory-manager-app` created via `demo/init_inventory_app.py`) used for cross-domain validation.

## Intentionally Excluded from TestQ (Category D)

- TestQ SQLite database (`testq.db`), `.env`, `evidence/`, `workspaces/`, `.git/`
- Playwright browser discovery/UI test runner (`testq_browser/`, `playwright_runner.py`, `discovery_service.py`)
- Node demo app (`demo/server.js`)

## Third-Party Libraries & Licensing (Phase 9I Provenance Audit)

| Layer | Libraries | Typical License |
|---|---|---|
| **Backend (Python)** | `fastapi`, `pydantic`, `pydantic-settings`, `uvicorn`, `httpx`, `sqlalchemy`, `aiosqlite`, `greenlet`, `docker`, `sse-starlette`, `pytest`, `pytest-asyncio` | MIT / BSD-3-Clause / Apache-2.0 |
| **Frontend (JS/TS)** | `react`, `react-dom`, `typescript`, `vite`, `tailwindcss`, `lucide-react`, `@tanstack/react-query`, `recharts`, `motion`, `three`, `@fontsource/dm-sans`, `@fontsource/instrument-serif` | MIT / ISC / SIL OFL 1.1 (fonts) |
| **Runtime (Local, Not Bundled)** | Docker Engine / Docker Desktop, Ollama, `qwen2.5-coder:3b` | Respective upstream licenses (not redistributed in `ResolveQ-Source.zip`) |

## Competition Eligibility Note

ResolveQ is explicitly classified as an **extended prototype** reusing compatible infrastructure (`sandbox_manager.py`, `health_checker.py`, `evidence_manager.py`, `ollama.py`, `control.py`, `recovery.py`, and the TestQ ivory/terracotta visual design system) from our team's previously built `TestQ` repository while keeping `TestQ/` completely untouched and running independently. Confirmation of hackathon reuse eligibility for previously developed team infrastructure should be disclosed openly to competition organizers alongside this ledger.

---

## Iteration 1 — Autonomous GitHub Investigation & Browser Discovery Reuse Ledger

| Original TestQ Location | ResolveQ Location | Action / Disposition | Modifications & Safety Enhancements |
|---|---|---|---|
| `TestQ/backend/app/services/github_service.py` | `ResolveQ/backend/app/services/git_service.py` | **Adapted & Extended** | Removed `--depth=1` shallow cloning (full history preserved for rollback), removed `demo_showcase.py` hook, added duplicate `.git` normalization, `ls-remote --symref` branch detection, size limits, and separate metadata fields. |
| `TestQ/backend/app/services/project_detector.py` | `ResolveQ/backend/app/services/project_detector.py` | **Adapted** | Extended to Next.js, React+Vite, Express/Node.js, FastAPI, and static HTML/CSS/JS; enforces `127.0.0.1` loopback binding; rejects unsupported stacks honestly (Rust, Go, Java, Ruby, PHP, .NET, etc.). |
| `TestQ/backend/app/services/build_manager.py` | `ResolveQ/backend/app/services/build_manager.py` | **Adapted** | Added `build_project()` for Node/Vite/Next, `static-web` no-op install, and kept offline preinstalled FastAPI dependency check. |
| `TestQ/backend/testq_browser/` (all 12 runtime files) | `ResolveQ/backend/resolveq_browser/` | **Copied & Rebranded** | Renamed internal imports to `resolveq_browser`; preserved bounded same-origin BFS, secret redaction, non-root `10002:10002` Playwright execution, and artifact limits. |
| `TestQ/sandbox/seccomp-browser.json` | `ResolveQ/sandbox/seccomp-browser.json` | **Reused Verbatim** | Loaded in `sandbox_manager.py` with `clone3` → `ENOSYS` + `chroot` syscall while keeping `cap_drop=["ALL"]` and `no-new-privileges`. |
| `TestQ/sandbox/Dockerfile.python` / `Dockerfile.node` (local layers) | `ResolveQ/sandbox/Dockerfile.python-browser`, `Dockerfile.node` | **Derived Offline** | Built ResolveQ-owned tags (`resolveq-sandbox-python-browser:latest`, `resolveq-sandbox-node:latest`) layering `/opt/resolveq/lib/resolveq_browser` atop local cached Playwright 1.63.0 + Chromium layers. |
| `TestQ/backend/app/services/discovery_service.py`, `playwright_runner.py`, `api_tester.py` | `ResolveQ/backend/app/services/browser_service.py` | **Adapted** | Unified host orchestration persisting screenshots, console/network logs, and test artifacts directly into ResolveQ's SHA-256 `EvidenceManager`. |
| `TestQ/backend/app/services/baseline_generator.py` | `ResolveQ/backend/app/services/functional_test_generator.py` | **Adapted** | Derived strictly from discovered pages/forms/inputs/controls/APIs + OpenAPI GET routes. Enforces observable-outcome rule (never marks blind button clicks as functionally verified). |
| `TestQ/backend/app/services/static_analyzer.py` | `ResolveQ/backend/app/services/static_analyzer.py` | **Adapted** | Read-only pattern scan only (no host `npm audit` execution on untrusted repos); findings tagged `verification_status="static_finding"`. |
| `TestQ/backend/app/services/deduplicator.py` | `ResolveQ/backend/app/services/deduplicator.py` | **Adapted** | Deterministic normalized signature deduplication into unified `Finding` records. |
| `TestQ/backend/app/services/demo_showcase.py` | *(none)* | **Intentionally Excluded** | Never imported or injected into normal ResolveQ investigations. |
| `TestQ/backend/app/services/failure_analyzer.py`, `test_planner.py`, `test_generator.py`, `report_generator.py`, `worker/pipeline.py` | *(reference only — deferred to Iteration 2)* | **Inspected** | ResolveQ retains its own 5-agent engine, evidence-based hypothesis engine, conflict detection, rollback engine, and print/PDF report generator. |

### Newly Authored in Iteration 1 (ResolveQ Original)
- `backend/app/services/repo_inspector.py` — automatic repository summary (`README.md`, languages, manifests, lockfiles, entry points, routes, DB indicators, tests, explicit `execution_support`).
- `backend/app/worker/repo_analysis_pipeline.py` — Mode A autonomous repository analysis pipeline with `limited_health_only` honesty guard.
- `Finding` ORM model + `/api/investigations/{id}/findings` + `/api/repositories/inspect-github`.
- Clean zero-state `Overview.tsx` (`"Start your first investigation"`) and GitHub-first `NewInvestigation.tsx` (Mode A / Mode B, optional branch, collapsed Advanced Settings, demo repos hidden from default `/api/repositories`).
- `backend/tests/test_iter1.py` + `backend/pytest.ini`.

---

## Iteration 2 — Unified Autonomous Multi-Agent Investigation Ledger

- **Inspired by (read-only reference, no `demo_showcase.py` copied):** `TestQ/backend/app/services/test_planner.py`, `test_generator.py` (untrusted-data encapsulation and strict relative-path Pydantic test validation patterns).
- **Newly Developed in ResolveQ (Iteration 2 Original):**
  - `backend/app/services/source_code_inspector.py` — bounded Python AST + JS/TS regex handler extraction with exact `file:line` references sized for `qwen2.5-coder:3b`.
  - `backend/app/services/investigation_context.py` — shared `InvestigationContext` unifying Mode A & Mode B metadata, discovered routes/pages, source snippets, logs, Git diffs, and evidence refs.
  - `backend/app/services/autonomous_test_planner.py` — generic NL-to-`ProbeSpec` planner with explicit expectation provenance (`user_provided`, `documented_requirement`, `existing_test`, `schema_constraint`, `historical_observation`, `ai_inferred`), linguistic `"X instead of Y"` inversion guard, read-only OpenAPI GET regression generation, and missing-spec clarification.
  - Canonical verification-spec SHA-256 binding (`compute_canonical_suite_digest`) + immutable remote GitHub snapshot recovery (`save_immutable_snapshot`) in `rollback_engine.py` and `git_service.py`.
  - Expectation-aware false-positive prevention (`EXPECTED_BEHAVIOUR` for unconfigured API root `/`, `CONFIRMED` / `SUSPECTED` / `INCONCLUSIVE` / `UNSUPPORTED` / `NOT_TESTED` finding statuses) and Mode A → Hypothesis Agent handoff reusing the same workspace.
  - Extended 20-section JSON/HTML/Print-PDF report in `report_generator.py`.
  - `backend/tests/test_iter2.py` (`7` unit tests).

---

## Iteration 3 — Automatic Validation Coverage, Mode A 5-Agent & Final Release Ledger

- **Newly Developed in ResolveQ (Iteration 3 Original):**
  - Generic Python AST validation-guard extractor (`extract_validation_constraints` in `backend/app/services/source_code_inspector.py`) detecting `if req.<field> <= bound: raise HTTPException(...)`, unknown-key `not in`, and empty-value checks with exact `file:line`.
  - Evidence-backed negative/boundary/missing-field regression probe generator (`build_validation_regression_probes` in `backend/app/services/autonomous_test_planner.py`).
  - Stricter non-metadata regression coverage gate (`_METADATA_PATHS` excluded in `rollback_engine.py:compute_regression_coverage()`).

---

## Consolidated Real-World Repository Investigation & Recovery Enhancement Ledger

- **No additional code copied from `TestQ/`** — all changes below are original ResolveQ engineering built on existing `resolveq_browser` and backend services:
  - `backend/resolveq_browser/dialogs.py` — bounded `alert`/`prompt`/`confirm`/`beforeunload` handling, destructive `confirm()` refusal guard, structured dialog audit entries, and observer-error resilience so dialogs never deadlock Chromium.
  - `backend/resolveq_browser/schemas.py` — added `dialog_handled` and `automation_dialog_limit` to `Observation.kind` (fixing the root-cause Pydantic `ValidationError` that caused MDN `c3fdd605` to stall at `domcontentloaded`), plus `ImageRecord`, `storage_keys`, `viewport_overflow`, `navigation_milestone`, `dom_excerpt`, and `dialogs`.
  - `backend/resolveq_browser/inspect.js` & `inspection.py` — DOM discovery extended to images (`broken`/`interactive`), `localStorage`/`sessionStorage` key names (values excluded), and horizontal overflow checks.
  - `backend/resolveq_browser/runner.py` — direct async dialog handler registered before navigation, milestone navigation (`commit` → `domcontentloaded`), bounded single retry in fresh page, mobile viewport overflow probe, diagnostic DOM excerpt on error/timeout, and bounded screenshot timeout.
  - `backend/resolveq_browser/test_schemas.py` & `test_runner.py` — removed duplicate unawaited `dialog.dismiss()` listener; added `reload`, `handle_dialog`, `clear_storage` steps and `storage_key_equals`, `storage_key_present`, `image_src_changed`, `no_page_errors`, `no_horizontal_overflow`, `dialog_seen` assertions.
  - `backend/app/services/failure_taxonomy.py` — canonical 10-category failure taxonomy and `is_shared_automation_failure()` detector.
  - `backend/app/services/browser_incident_planner.py` & `backend/app/worker/browser_incident_runner.py` — allowlisted Mode B frontend browser incident planning & 5-agent execution without requiring OpenAPI business APIs.
  - `backend/app/services/functional_test_generator.py` — dynamic discovery-driven button smoke checks, `localStorage`/`sessionStorage` persistence across reload, interactive image probes, and responsive overflow checks.
  - `backend/app/services/browser_recovery.py` — early abort on consecutive shared automation/timeout failures across ancestor commits.
  - `backend/app/services/report_generator.py` — URL scheme protection fixing `htt<local-path-redacted>.0.1` corruption while preserving spaced Windows/Unix path redaction, separated unique vs repeated execution metrics, non-legacy Mode A matrix explanation, and JavaScript Dialog Audit table.
  - `backend/tests/test_consolidated_enhancements.py` — unit test suite covering URL sanitization, report metrics, `DialogController` safety/bounds/resilience, failure taxonomy, extended UI test schemas, functional generator, and Mode B browser planner allowlist validation.

---

## Critical Investigation Intelligence Correction Ledger

- **No additional code copied from `TestQ/`** — all changes below are original ResolveQ engineering:
  - `backend/app/services/requirement_engine.py` — general-purpose requirement extraction (`R1..Rn`), unsupported capability detection, strict per-requirement status evaluation, and honest coverage/verdict computation (`REPRODUCED`, `NOT_REPRODUCED`, `INSUFFICIENT_INVESTIGATION_COVERAGE`, `ENVIRONMENT_BLOCKED`, `INCONCLUSIVE`).
  - `backend/app/services/source_code_inspector.py` — added `build_source_index()` indexing Python/JS/TS functions, classes, JS prototype methods, event listeners (`keydown`/`click`/etc.), DOM selectors, storage keys, and arithmetic expressions without executing target code.
  - `backend/resolveq_browser/inspect.js`, `inspection.py`, `schemas.py` — extended generic discovery to interactive `<a>` controls without `href`, headings (`h1`/`h2`), and numeric state containers (`score`, `total`, `result`, `balance`, `count`, `best`, `output`).
  - `backend/resolveq_browser/test_schemas.py` & `test_runner.py` — added allowlisted actions (`double_click`, `press_key`, `key_sequence`, `wait_for_element`, `wait_for_state_change`, `read_text`, `read_attribute`, `read_numeric_value`, `read_storage`, `capture_dom_state`, `compare_state`), safe structured assertions (`assert_number`, `assert_attribute`, `assert_state_change`, `assert_element_count`, `assert_numeric_delta`, `assert_calculation` with zero `eval()`, `assert_state_persistence`), and persisted `state_trace`, `dialogs`, and `captured_values`.
  - `backend/app/services/browser_incident_planner.py` & `backend/app/worker/browser_incident_runner.py` — requirement-driven, source-aware planning (distinct 2nd dialog prompt inputs, keyboard sequences, numeric score deltas, reset checks, exact storage reload equality), genuine `Hypothesis.evidence_matrix_row` population, and honest `INSUFFICIENT_INVESTIGATION_COVERAGE` verdicts.
  - `backend/app/services/report_generator.py` — added Requirement Coverage & Honest Verdict table, Before/After Browser State & Value Evidence section, and phase-tagged JavaScript Dialog Audit.
  - `backend/tests/test_requirement_engine.py` — automated unit tests covering requirement extraction, unsupported coverage blocking, JS source indexing, `_safe_calc`, safe keyboard allowlist, planner targeting, matrix population, and report rendering.

---

## Final Corrective Iteration & Feature Freeze Ledger

- **No additional code copied from `TestQ/`** — ResolveQ is now in **feature freeze** at `v1.2.0`:
  - `backend/resolveq_browser/inspect.js` & `inspection.py` — stopped assigning ARIA `role="link"` to `<a>` without `href`; added `is_leaf` metadata on numeric containers so current leaf score elements are selected over wrapper containers.
  - `backend/resolveq_browser/test_runner.py` — stripped transient floating animation nodes (`[class*="addition"]`, `[class*="floating"]`, `[class*="delta"]`, `[class*="anim"]`) when reading numeric values/assertions.
  - `backend/app/services/requirement_engine.py` — collapsed wrapped single-newline continuation lines inside prose before splitting requirements; ordered `storage_persistence` before `calculation`; enforced `INCONCLUSIVE` / `INSUFFICIENT_INVESTIGATION_COVERAGE` honesty.
  - `backend/app/services/browser_incident_planner.py` — leaf-first current-score selection (excluding `best`/`high`/`max`); full selector `candidates` lists passed on interactive controls; CSS-first preference for `<a>` controls without `href`.
  - `backend/app/worker/browser_incident_runner.py` — strict `_is_automation_error()` gate preventing selector/element/timeout errors from establishing `reproduced=True` or launching recovery candidate evaluations; aligned `Hypothesis.decision_rationale` with matrix evidence.
  - `backend/app/agents/recovery_agent.py` — distinguishes `new_regressions` from shared/pre-existing failures so zero-new-regression blocks are never mislabelled as newly introduced regressions.

  - Complete Mode A 5-agent lifecycle in `backend/app/worker/repo_analysis_pipeline.py` (Reproduction → Hypothesis → Experiment → Verification → Recovery honestly marked `SKIPPED` when no verified regression suite exists).
  - Multi-path readiness fallback (`/health`, `/`, `/openapi.json`) for real external FastAPI services without `/health`.
  - `backend/tests/test_iter3.py` (`2` unit tests).
