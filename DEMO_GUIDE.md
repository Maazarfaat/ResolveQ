# ResolveQ — Personal Testing & Demo Guide (Iteration 3 Final)

**Tagline:** *Investigate. Verify. Recover.*  
**Local URLs:** Frontend `http://127.0.0.1:3001` · Backend `http://127.0.0.1:8001` (`v1.2.0`)

---

## 1. One-Click Startup & Health Check

- Double-click **`START_RESOLVEQ.bat`** (starts Docker/Ollama if needed, warms `qwen2.5-coder:3b`, starts backend `8001` and frontend `3001`, opens `http://127.0.0.1:3001`).
- Double-click **`CHECK_RESOLVEQ.bat`** for a read-only `READY` / `DEGRADED` / `NOT READY` check.
- Double-click **`STOP_RESOLVEQ.bat`** to stop only ResolveQ-owned processes cleanly.

---

## 2. Step-by-Step Personal Testing Workflow

### Test A — Mode A: Autonomous GitHub Repository Inspection
1. Open `http://127.0.0.1:3001` → **View Dashboard** → **New Investigation**.
2. Keep **GitHub URL** selected and paste one of:
   - `https://github.com/mdn/beginner-html-site-styled` *(Static HTML/CSS/JS)*
   - `https://github.com/render-examples/fastapi` *(FastAPI backend)*
   - `https://github.com/render-examples/express-hello-world` *(Express Node.js)*
3. Click **Check** to validate accessibility and detect the default branch.
4. Keep **Mode A — Repository Analysis** selected → click **Analyze Repository**.
5. Inspect **Evidence → Findings**, **Repository Summary**, **Test Results**, and **Reports → Print / Save as PDF**.

### Test B — Mode B: Targeted Incident Investigation (Zero Manual Endpoints)
1. Click **New Investigation** → **Approved Local** (or a public GitHub URL).
2. Select **`inventory-manager-app`** (registered from `demo/repos/inventory-manager-app`).
3. Choose **Mode B — Report an Incident**.
4. Enter only the natural-language incident (leave Expected Behaviour and **Advanced Settings** blank!):
   > `Ordering 10 units of SKU-A from a stock of 50 deducts 20 units instead of 10.`
5. Click **Start Investigation** (`~75s` on RTX 4050 `100% GPU`).
6. Open **Recovery** to observe:
   - `v1.2.0` → **Blocked** (original defect still reproduces)
   - `v1.1.0` → **Blocked** (`auto_val_reg_2` — invalid-quantity validation regression caught automatically!)
   - `v1.0.0` → **Awaiting Approval** (`7/7`, `4` independent checks)
7. Review and optionally approve/execute manually (ResolveQ never auto-approves).

### Test C — Preserved Verifiable Runs in Current DB
- `1269a687-91d2-4b60-af68-5bf53afaa28f` — Inventory NL-only (`v1.0.0` `AWAITING_APPROVAL`, `v1.1.0`/`v1.2.0` blocked)
- `bd12ba6a-951b-406b-a16a-593fe00c617d` — Mode A 5-agent browser defect (`recovery_agent` honestly `SKIPPED`)
- `87020421-476e-4cd0-bfac-35c3b7dd8a66` — Real GitHub `mdn/beginner-html-site-styled` (`1/1`)
- `fd4e2d5f-cb09-425a-81ef-2588c21e0552` — Real GitHub `render-examples/fastapi` (`2/2`)
- `c064a8f1-b17c-4056-b134-53d970500f39` — Real GitHub `render-examples/express-hello-world` (`1/1`)
- `ed4772ad-65a7-4aa5-b4de-e3d62ee9f9f6` — Ambiguous incident → `INCONCLUSIVE` + clarification prompt
- `f27323b6-073e-430d-9692-17038eba2465` — Healthy Node.js app (`6/6`, `0` defects)
- `ab8adedc-a62a-4bf1-bacf-8198030151bf` — API-only FastAPI root `/` → `EXPECTED_BEHAVIOUR`

### Troubleshooting
- **Docker unreachable:** Start Docker Desktop (WSL 2 engine) and re-run `CHECK_RESOLVEQ.bat`.
- **External assets blocked:** Expected during loopback-only Chromium runs (reported as `SUSPECTED`, not `CONFIRMED`).
- **Print PDF:** Open **Reports** → **Print / Save as PDF** (ivory/terracotta print stylesheet, local host paths redacted).
