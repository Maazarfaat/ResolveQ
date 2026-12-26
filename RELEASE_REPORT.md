# ResolveQ — Final Release Report (Iteration 3 of 3)

**Project:** ResolveQ — *Investigate. Verify. Recover.*  
**Problem Statement:** PS-07 — Verifiable Multi-Agent Code & Incident Resolution  
**Release Version:** `1.2.0` *(Iteration 3 Final Release)*  
**Live Local URLs:** Frontend `http://127.0.0.1:3001` · Backend `http://127.0.0.1:8001`

Recoverable checkpoints: `backups/pre_iter1_v1_2_0/`, `backups/legacy_v1_2_0_runtime/`, `backups/pre_iter2/`, `backups/pre_iter3/` (plus earlier `backups/resolveq_pre_phase9*.db` & code zips). `TestQ/` remained completely untouched.

---

## 1. Release Package & Manifest

| Field | Value |
|---|---|
| **Archive** | `release/ResolveQ-Source.zip` |
| **External Manifest & Checksum** | `release/ResolveQ-Source-MANIFEST.json` *(size, file count, and SHA-256 stored externally to avoid self-referential checksums)* |
| **Excluded Files** | `.env`, `.env.*` (keeps `.env.example`), `approved_repos.json`, `*.db*`, `evidence/`, `workspaces/`, `logs/`, `backups/`, `release/`, `node_modules/`, `.venv/`, `dist/`, `__pycache__/`, `tsconfig.tsbuildinfo`, `demo/repos/`, `demo/managed_deploy/`, `TestQ/`, `.git/` |

---

## 2. Completed Capabilities (Iterations 1–3)

- **GitHub-first workflow:** Mode A (*Automatic Repository Inspection*) & Mode B (*Targeted Incident Investigation* — natural language only, zero mandatory manual JSON/endpoints/probes), full-history cloning (never `--depth=1`), duplicate `.git` normalization, `ls-remote --symref` branch detection, immutable snapshots for remote recovery, and zero-state fresh dashboard (`"Start your first investigation"`).
- **Hardened multi-runtime sandboxes:** `resolveq-sandbox-python:latest`, `resolveq-sandbox-python-browser:latest` (Playwright 1.63.0 + Chromium), `resolveq-sandbox-node:latest` (Node 22 + Chromium). Non-root (`10001:10001` app / `10002:10002` browser), `cap_drop=["ALL"]`, `no-new-privileges`, `seccomp-browser.json` (`clone3`→`ENOSYS` + `chroot`), loopback-only runtime isolation, and multi-path readiness fallback (`/health`, `/`, `/openapi.json`).
- **Generic AST validation regression coverage (Iteration 3):** `extract_validation_constraints()` parses real Python FastAPI `HTTPException` guards (`<= 0`, `< 0`, `not in`, empty checks) and `build_validation_regression_probes()` derives negative/boundary/missing-field probes with provenance `source_validation_constraint` / `schema_constraint`. Metadata endpoints (`/health`, `/version`, `/diagnostics/logs`) never satisfy `compute_regression_coverage()`.
- **Unified Findings & 5-Agent Mode A/B Engine:** Both Mode A (`RepoAnalysisPipeline`) and Mode B (`InvestigationPipeline`) share `InvestigationContext`, `source_code_inspector`, unified `Finding` records (`CONFIRMED`, `SUSPECTED`, `INCONCLUSIVE`, `EXPECTED_BEHAVIOUR`, `UNSUPPORTED`, `NOT_TESTED`), and all 5 agents (with `recovery_agent` honestly marked `SKIPPED` when no verified regression suite exists).
- **Hardened rollback & approval:** 8 pre-execution safeguards in `rollback_engine.py`, including recomputed matrix digest, full canonical probe-spec digest (`compute_canonical_suite_digest`), disk SHA-256 evidence verification, strict coverage re-check, duplicate-execution prevention, and mandatory human approval.
- **20-Section Report:** Standalone print-friendly ivory/terracotta HTML/JSON/Print-PDF reports with zero credentials or local host path leakage.

---

## 3. Mandatory Acceptance Tests & Real External GitHub Results

### A. Mandatory Inventory NL-Only Run (Zero Manual Endpoints / Payloads / Regressions)
- **Investigation ID:** `1269a687-91d2-4b60-af68-5bf53afaa28f` (`76.2s`, `inventory-manager-app`, `4` commits)
- **Input:** `"Ordering 10 units of SKU-A from a stock of 50 deducts 20 units instead of 10."` (nothing else)
- **Result:** Reproduced **`3/3`**, **`5/5` real-LLM agents**, `36` checks executed (`28` passed), `22` SHA-256 evidence items, `CONFIRMED` finding, report HTTP **`200`**.
- **Multi-commit recovery:**
  - `v1.2.0` (`5f5a761fd7`) → **`ROLLBACK_BLOCKED`** (`6/7`, `repro_fixed: false`)
  - **`v1.1.0` (`8bb2d69159`) → `ROLLBACK_BLOCKED` (`6/7`, `repro_fixed: true`, `1 new regression(s): auto_val_reg_2` — invalid-quantity validation guard caught automatically!)**
  - **`v1.0.0` (`c7cf822809`) → `AWAITING_APPROVAL` (`7/7`, `repro_fixed: true`, `indep=4`, `eligible=true`; human approval preserved!)**

### B. Mode A Full 5-Agent Browser Defect Lifecycle
- **Investigation ID:** `bd12ba6a-951b-406b-a16a-593fe00c617d` (`67.2s`, `local-web-browser-fixture`, `CLEANED`)
- **Result:** `2` `CONFIRMED` findings (`/broken-route.html`), `2` `SUSPECTED` console errors, `26` evidence items. All 5 agents logged honestly: `reproduction_agent` (`COMPLETED`), `hypothesis_agent` (`COMPLETED`, real LLM), `experiment_agent` (`COMPLETED`), `verification_agent` (`COMPLETED`, real LLM), `recovery_agent` (**`SKIPPED`** with explicit reason).

### C. Three Real External Public GitHub Repositories

| Slot | Repository URL | Investigation ID | Branch / SHA / Commits | Framework & Image | Result | Tests | Findings | Evidence | Wall | Report |
|---|---|---|---|---|---|---|---|---|---|---|
| **A. Static Web** | `https://github.com/mdn/beginner-html-site-styled` | `87020421-476e-4cd0-bfac-35c3b7dd8a66` | `main` / `ce5b1cee` / `19` | `Static HTML/CSS/JS` (`python-browser`) | `COMPLETED` (`CLEANED`) | `1/1` PASS | `0` confirmed, `2` suspected (blocked external font/req) | `9` | `36.4s` | HTTP `200` |
| **B. FastAPI** | `https://github.com/render-examples/fastapi` | `fd4e2d5f-cb09-425a-81ef-2588c21e0552` | `main` / `f829276c` / `6` | `FastAPI` (`python-browser`, real PyPI install) | `COMPLETED` (`CLEANED`) | `2/2` PASS | `0` confirmed, `0` suspected | `10` | `131.5s` | HTTP `200` |
| **C. Express / Node** | `https://github.com/render-examples/express-hello-world` | `c064a8f1-b17c-4056-b134-53d970500f39` | `main` / `039c3477` / `19` | `Express` (`node`, real npm install) | `COMPLETED` (`CLEANED`) | `1/1` PASS | `0` confirmed, `6` suspected (blocked external assets) | `9` | `40.5s` | HTTP `200` |

### D. Additional Acceptance Verification (Iterations 1–3)
- Healthy Node.js app (`f27323b6`): `6/6` passed, `0` defects (**VERIFIED**).
- API-only FastAPI root `/` (`ab8adedc`): `3/3` passed, `/` classified `EXPECTED_BEHAVIOUR` (**VERIFIED**).
- Ambiguous incident (`ed4772ad`): `INCONCLUSIVE`, `clarification_prompt` returned (**VERIFIED**).
- Startup failure (`f42a46d6`): `HUMAN_INTERVENTION_REQUIRED`, `startup_logs.txt` saved, `FAILED_CLEANED` (**VERIFIED**).
- Unsupported Rust repo (`Cargo.toml`): rejected cleanly with HTTP `400` (**VERIFIED**).
- Invalid GitHub URL / nonexistent repo: HTTP `400` / HTTP `403` (**VERIFIED**).
- Simulated approval/rollback revalidation (isolated disposable fixtures): `8/8` `test_phase9_1.py` (**VERIFIED**).

---

## 4. Exact Automated Test Counts & Build Results

- **Backend `pytest` (single sequential run, zero SQLite lock contention):** **`58 passed, 0 failed, 0 skipped` (`30.30s`)**
  - `test_iter1.py`: `6`
  - `test_iter2.py`: `7`
  - `test_iter3.py`: `2`
  - `test_phase5.py`: `8`
  - `test_phase6.py`: `15`
  - `test_phase7.py`: `3` *(incl. real Docker `test_phase7h_real_docker_orphan_reconciliation`)*
  - `test_phase9_1.py`: `8`
  - `test_resolveq.py`: `9`
  - **Total unique tests:** **`58`**
- **Frontend production build (`tsc -b && vite build`):** **`0` errors** (`10.64s`, `2470` modules).
- **Docker cleanup:** `docker ps -a --filter "label=resolveq.managed=true"` → empty (`0` leftover containers).
- **`TestQ/` untouched:** Verified via `git -C TestQ status --short`.

---

## 5. Known Limitations & Honest Verification Status

- **Interactive Chrome DevTools browser walkthrough:** **NOT TESTED** in Iteration 3 (user's desktop Chrome did not have `chrome://inspect/#remote-debugging` enabled; headless Chromium shell screenshots captured directly when available — see `docs/screenshots/` and `docs/screenshots/iter3/`).
- **External React+Vite / Next.js GitHub repo:** Detector unit-tested (`test_iter1.py`); live external GitHub build/run **NOT TESTED**.
- **Separate physical machine fresh install:** Extracted-ZIP verification runs on this Windows machine (reusing the installed venv); second-machine `pip install` / `npm install` / `docker build` **NOT TESTED**.
- **JS/Express AST validation extractor:** Currently implemented for Python/FastAPI AST; JS/TS validation guards remain future work.
- **No external publishing or arbitrary-repository claims:** All work stays strictly local; live production rollbacks and repos requiring paid APIs/external DBs are out of scope by design.
