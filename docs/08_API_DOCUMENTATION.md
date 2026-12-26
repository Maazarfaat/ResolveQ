# 08 — API Documentation

Base URL: `http://127.0.0.1:8001` (FastAPI + Pydantic, interactive OpenAPI at `/docs`).

## System & Repository Endpoints (`api/system.py`)
| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/system/status` | Backend version, Docker/sandbox readiness (10s cached), Ollama readiness (`preflight(warm_up=False)`), workspace metrics |
| `GET` | `/api/profiles` | List loaded declarative JSON application profiles (`backend/app/profiles/*.json`) |
| `GET` | `/api/repositories` | List controlled demo + registered approved local repositories with Git commit history |
| `POST` | `/api/repositories/register` | Register a local FastAPI Git repository inside approved workspace roots (rejects `TestQ/`, symlinks, traversal) |
| `GET` | `/api/demo-scenarios` | Return neutral preset configurations for the 4 controlled storefront scenarios |

## Investigation Endpoints (`api/investigations.py`)
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/investigations` | Create & launch background investigation (`repo_slug`, `title`, `incident_description`, `expected_behavior`, `profile_id`, `max_recovery_candidates`, `custom_probe`, `additional_regression_probes` deduplicated canonically) |
| `GET` | `/api/investigations` | List persisted investigations (`limit`, `offset`) |
| `GET` | `/api/investigations/{id}` | Full bundle: investigation, agents, hypotheses, experiments, test results, evidence (w/ live SHA-256 verification), conflicts, recovery candidates/approvals/results, audit events, `evidence_matrix`, `timing_breakdown`, `repository_commits` |
| `GET` | `/api/investigations/{id}/events` | Server-Sent Events (SSE) stream (`stage`, `agent`, `audit`, `done`) |
| `POST` | `/api/investigations/{id}/cancel` | Cooperatively cancel running investigation & clean sandbox |
| `GET` | `/api/investigations/{id}/evidence` | List evidence artifacts with SHA-256 integrity status |
| `GET` | `/api/investigations/{id}/evidence/{evidence_id}` | Download verified evidence file (HTTP `410` if tampered/missing) |
| `GET` | `/api/investigations/{id}/report` | Downloadable JSON report (`?download=true`; local paths redacted) |
| `GET` | `/api/investigations/{id}/report/html` | Print/PDF-ready ivory & terracotta HTML report (`?download=true`, `?print_mode=true`) |

## Recovery Endpoints (`api/recovery.py`)
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/investigations/{id}/recovery/approve` | Commit- & digest-bound human approval (HTTP `409` if blocked / `INSUFFICIENT_REGRESSION_COVERAGE` / audit-blocked) |
| `POST` | `/api/investigations/{id}/recovery/reject` | Record human rejection (sets `REJECTED`, `HUMAN_INTERVENTION_REQUIRED`) |
| `POST` | `/api/investigations/{id}/recovery/execute` | Execute approved rollback in `demo/managed_deploy/<slug>` + post-recovery Docker check (HTTP `403` without valid approval) |
