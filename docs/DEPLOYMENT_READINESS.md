# ResolveQ Public Deployment Readiness (Vercel Prep — Not Yet Deployed)

This document prepares the ResolveQ frontend (`frontend/`) for a future Vercel deployment (**Iteration 4**) without deploying anything externally or exposing local host services.

---

## 1. Frontend API Base URL Configuration
- [`frontend/src/lib/api.ts`](../frontend/src/lib/api.ts) reads `import.meta.env.VITE_API_BASE_URL` and falls back to `http://127.0.0.1:8001` when unset, preserving zero-config local development.
- Copy [`frontend/.env.example`](../frontend/.env.example) to `.env.local` (never commit secrets).
- **Never** put API keys, DB credentials, tokens, or filesystem paths in `VITE_*` variables — Vite embeds them directly into public browser JS bundles.

## 2. Environment Variables
| Variable | Side | Purpose | Default |
|---|---|---|---|
| `VITE_API_BASE_URL` | Frontend (Vercel) | Explicit HTTPS backend API origin | `http://127.0.0.1:8001` |
| `CORS_ALLOWED_ORIGINS` | Backend (`backend/.env`) | Comma-separated explicit allowed origins (e.g. `https://resolveq.example.vercel.app`) | `""` (localhost only) |

Wildcard `*` values in `CORS_ALLOWED_ORIGINS` are explicitly rejected by `app/main.py` (`_build_allowed_origins()`).

## 3. Localhost Dependencies & Public Exposure Warning
The ResolveQ backend depends directly on:
- **Docker Engine** (hardened sibling sandboxes for executing untrusted repository code)
- **Ollama** (`http://127.0.0.1:11434`, local `qwen2.5-coder:3b`)
- **SQLite** (`resolveq.db`)
- **Local filesystem evidence store** (`evidence/`, `workspaces/`, `demo/managed_deploy/`)

> **DO NOT** expose local Docker sockets, Ollama port `11434`, SQLite files, or local filesystem directories directly to the public internet.

## 4. Live Investigation Streaming (SSE) & Report Downloads
- Live investigation updates use Server-Sent Events (`/api/investigations/{id}/events`). If placing a reverse proxy or Cloudflare Tunnel in front of FastAPI, disable response buffering (`X-Accel-Buffering: no`) and allow long-lived HTTP connections.
- Report downloads (`reportHtmlUrl`, `reportJsonUrl`, `reportPdfUrl`) and screenshot URLs (`evidenceDownloadUrl`) all derive from `VITE_API_BASE_URL`.
- Offline HTML exports embed Base64 PNG screenshots when `include_screenshots=true`, so downloaded reports continue working without backend access.

## 5. Routing (Vercel SPA Config)
- [`frontend/vercel.json`](../frontend/vercel.json) configures Vite build output (`dist`), SPA fallback rewrite (`/(.*) -> /index.html`), and baseline security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).

## 6. Backend Authentication & Multi-Tenant Gaps (Must Address Before Public Access)
Before allowing **any** public user to trigger investigations or approve rollbacks:
1. **Authentication & Authorization**: Current endpoints have no user auth/RBAC; add signed session auth (JWT/OAuth) and role checks (`viewer`, `reviewer`, `admin`).
2. **Approval Identity Binding**: Currently `approver_name` is operator-supplied text; bind approvals to authenticated user identity.
3. **Rate Limiting & Queue Quotas**: Enforce per-user concurrency limits, repo size caps, and cooldowns to protect Docker CPU/RAM/disk and GPU VRAM.
4. **Repository Allowlisting / Egress Policy**: Restrict arbitrary GitHub repository execution to vetted organizations or ephemeral VM runners — never run arbitrary public repos on a developer laptop.
5. **TLS & Secret Management**: Terminate HTTPS cleanly, keep `CORS_ALLOWED_ORIGINS` strictly scoped to the deployed Vercel origin, and store backend secrets outside the repo.
6. **Persistent Database**: Replace single-file SQLite with PostgreSQL for concurrent multi-user traffic.

## 7. Recommended Architecture for Future Iteration 4
- **Demo Showcase Mode (safest immediate option)**: Deploy `frontend/` to Vercel pointed at a **read-only** static snapshot or authenticated read-only backend exposing pre-verified investigations and embedded offline HTML reports.
- **Live Execution Mode**: Host the FastAPI backend + Docker + Ollama on an isolated, authenticated private VM behind HTTPS with strict rate limiting and no direct exposure of Docker/Ollama ports.
