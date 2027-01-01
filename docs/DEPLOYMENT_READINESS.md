# ResolveQ Deployment Notes (Frontend-Only Vercel Hosting)

The ResolveQ web frontend is deployed on Vercel at **https://resolveq.vercel.app** (`maazarfaats-projects/resolveq`) in **`VITE_FRONTEND_ONLY=true`** mode.

## Hosted Frontend vs. Full Local Application
- **Hosted on Vercel (`https://resolveq.vercel.app`):** Renders the original ResolveQ interface across all eight views (`Welcome`, `Overview`, `New Investigation`, `Live Investigation`, `Hypotheses`, `Evidence`, `Recovery`, `Reports`) with **no backend deployed**, **no localhost API requests**, **no polling/SSE**, **no predefined demo reports**, and **no simulated data**. Actions requiring backend execution are cleanly disabled with a subtle offline indicator.
- **Full Local Application:** Runs via `START_RESOLVEQ.bat` on Windows (`http://127.0.0.1:3001` → `http://127.0.0.1:8001`) with Docker Desktop sandboxes, SQLite, Playwright Chromium, and local Ollama (`qwen2.5-coder:3b`).

## Environment Variables
| Variable | Scope | Purpose | Local Default | Vercel Production |
|---|---|---|---|---|
| `VITE_FRONTEND_ONLY` | Frontend | Disables all API requests, polling, SSE, and execution actions | `false` | `true` |
| `VITE_API_BASE_URL` | Frontend | Explicit HTTPS backend URL when a backend is later connected | `http://127.0.0.1:8001` | unset |
| `CORS_ALLOWED_ORIGINS` | Backend | Comma-separated explicit allowed origins (no `*`) | `""` (localhost only) | set when backend is hosted |

> **Never** place credentials, API keys, or secrets in `VITE_*` variables. Do not expose local Docker sockets, Ollama port `11434`, SQLite files, or local filesystem paths to the public internet.

## Future Backend Deployment
If a public backend is later enabled, use `PUBLIC_MODE=true` (enforces `scrypt` + HMAC-SHA256 authentication, RBAC, strict ownership isolation, rate limiting, bounded queue `PUBLIC_MAX_CONCURRENT=1`, and disables approved local repository access), set `CORS_ALLOWED_ORIGINS=https://resolveq.vercel.app`, configure `VITE_API_BASE_URL` in Vercel, and switch `VITE_FRONTEND_ONLY=false`.
