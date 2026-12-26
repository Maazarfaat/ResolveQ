# 12 — Supported Frameworks, Limitations & Future Scope

## Supported Frameworks (Verified in Iteration 3)

| Technology | Detection | Sandbox Execution | Evidence |
|---|---|---|---|
| **Python / FastAPI** | `requirements.txt` / `pyproject.toml` | `resolveq-sandbox-python:latest` & `resolveq-sandbox-python-browser:latest` | Real GitHub `render-examples/fastapi` (`2/2` PASS) + local multi-commit repos |
| **Node.js / Express** | `package.json` (`scripts.start`) | `resolveq-sandbox-node:latest` | Real GitHub `render-examples/express-hello-world` (`1/1` PASS) + local Node fixture (`6/6` PASS) |
| **Static HTML/CSS/JS** | `index.html` | `resolveq-sandbox-python-browser:latest` | Real GitHub `mdn/beginner-html-site-styled` (`1/1` PASS) + local browser fixture (`5/6`, caught `/broken-route.html`) |
| **React + Vite / Next.js** | `package.json` (`vite`/`react`/`next`) | Detected & configured for `resolveq-sandbox-node:latest` | Detector unit-tested (`test_iter1.py`); live external Vite/Next GitHub repo not executed in Iteration 3 |
| **Unsupported Stacks** | `Cargo.toml`, `go.mod`, `pom.xml`, `build.gradle`, `Gemfile`, `composer.json`, `*.csproj`, etc. | Rejected honestly (`HTTP 400` / `unsupported`) | Verified live on Rust fixture (`HTTP 400`) & `octocat/Hello-World` (`unsupported`) |

## Known Limitations
1. **Not arbitrary-repository magic:** ResolveQ only executes supported layouts (FastAPI, Express/Node.js, React+Vite, Next.js, Static HTML/CSS/JS) that run without external paid APIs, private credentials, or external managed databases (Postgres/Redis/Mongo).
2. **Offline vs. online dependency install:** Local fixtures run offline when dependencies are preinstalled in the image; public GitHub FastAPI/Node repos require internet access inside the pre-network-disconnect build step (`pip install` / `npm install`).
3. **Small local LLM (`qwen2.5-coder:3b`):** Fast (`~3–18s/agent`, `100% GPU`, `2.2 GB` VRAM) but occasionally inverts `"X instead of Y"` assertions or produces verbose role labels. Generic deterministic guards (`_correct_inverted_instead_of_assertions`, role normalization, causal classification, and AST validation extractors) protect reliability.
4. **Browser button clicks:** ResolveQ refuses to mark a button functionally verified merely because clicking succeeded without an observable post-condition assertion.
5. **External asset blocking:** Loopback-only isolation blocks external CDNs/fonts (e.g., Google Fonts) during Chromium discovery; those are reported honestly as `SUSPECTED` rather than `CONFIRMED` bugs.
6. **Managed rollback target:** Rollbacks apply exclusively to isolated `demo/managed_deploy/<slug>` copies — never to GitHub remotes, original developer directories, or live production systems.
7. **Mode A rollback:** Mode A runs all 5 agents for confirmed browser defects and explicitly marks `recovery_agent` as `SKIPPED` when no verified multi-commit regression suite exists.
8. **Host PDF export:** Uses browser-native `Print / Save as PDF` (`@media print` ivory/terracotta report) rather than a server-side binary PDF generator.
9. **Fresh second-machine installation:** Release package reproducibility was verified by extracting `ResolveQ-Source.zip` into an isolated temp directory on this Windows machine (reusing the installed venv), not on a second physical computer.

## Future Scope
- Live external validation of React+Vite and Next.js GitHub repositories.
- Containerized sidecar database fixtures (disposable SQLite/Postgres) for stateful repositories.
- Optional pluggable larger local/remote LLM providers alongside `qwen2.5-coder:3b`.
- Automated negative/boundary AST extraction for Express/JS validation guards (currently Python/FastAPI AST).
- Linux/macOS launcher scripts alongside Windows `START_RESOLVEQ.bat` / `STOP_RESOLVEQ.bat` / `CHECK_RESOLVEQ.bat`.
