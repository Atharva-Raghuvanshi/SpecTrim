# Query Optimizer — Final Report (WP27)

- **Live deployment (₹0 BYOK):** [`https://spectrim1010.vercel.app/ui/`](https://spectrim1010.vercel.app/ui/) (`/` and `/ui` redirect `307` -> `/ui/`)
- **Streamable HTTP MCP endpoint:** `https://spectrim1010.vercel.app/mcp`
- **Live smoke log:** `docs/artifacts/vercel_smoke.log` *(run `./scripts/smoke_deploy.sh` after deploying WP27)*
- **Demo video:** `[TBD — add recording URL after running docs/demo/DEMO_SCRIPT.md]`

---

## 1. Architecture

Query Optimizer combines a **multi-stage spec agent** and a **token-optimizing LLM proxy + MCP server** in a single FastAPI application:

- **API & UI (`server/app/main.py`, `server/app/ui_api.py`, `server/app/ui/`):**
  - FastAPI service with `lifespan` managing Neon/Postgres connection pooling (`psycopg` with `prepare_threshold=None` for `-pooler` DSNs, `connect_timeout=10`, and `RUN_MIGRATIONS_ON_STARTUP` gating `apply_migrations()`).
  - Zentra light Bento dashboard served at `/ui/` with `Cache-Control: no-cache` and `?v=wp27` cache-busting.
  - `SERVERLESS_PIPELINE=true` (auto-enabled when `VERCEL=1`) executes pipeline/revision jobs inline inside `GET /sessions/{id}/events` SSE streams with an immediate `: heartbeat\n\n` while keeping `worker.py` intact for Docker/local runs.
- **Gateway (`server/app/gateway/`):**
  - All LLM calls route exclusively through LiteLLM (`LiteLLMGateway` / `ScopedGateway`, enforced by isolation tests).
  - Supports per-call `api_key=` and `model_override=` without mutating `os.environ`.
- **BYOK & Tenant Isolation (`server/app/security.py`, migration `007_byok_tenant.sql`):**
  - In `AUTH_MODE=byok` with `ALLOW_SERVER_KEY=false`, zero paid provider keys are stored on the server.
  - Browser keys are held in `sessionStorage` only and sent per request via `x-provider-api-key` (or `Authorization: Bearer` / `x-api-key` on `/v1/*` proxy routes).
  - `derive_tenant_id(api_key, SERVER_TENANT_SALT)` computes a non-reversible HMAC-SHA256 `tnt_<24hex>` ID scoping `sessions`, `proxy_requests`, `proxy_cache`, `daily_spend`, and `insights_cache`.
- **Speech-to-Spec (`server/app/speech/`):**
  - `POST /speech/lint` + `input_type="transcript"` sessions detect self-corrections, contradictions, and missing decisions with quote verification, readiness scoring, BDD test cases, Mermaid diagrams, and build-pack exports.
- **In-App Streamable HTTP `/mcp` (`server/app/mcp_server.py`):**
  - Stateless Streamable HTTP MCP app (`build_mcp_app()`) mounted at `/` after all FastAPI routes, with `mcp.session_manager.run()` entered in FastAPI `lifespan` and zero-loopback ASGI transport (`set_inprocess_app()`).
  - `build_transport_security()` normalizes `ALLOWED_HOSTS` (expanding bare hosts to `<host>` and `<host>:*`) and `ALLOWED_ORIGINS`, and auto-includes `VERCEL_PROJECT_PRODUCTION_URL` and `VERCEL_URL` when `VERCEL=1` (without relying on unverified `*.vercel.app` globs, since `mcp.server.transport_security` only supports exact matches and `:*` port wildcards).
  - **MCP BYOK Audit:** `_headers()` only attaches `Authorization: Bearer {BEARER}`, and `_call()` only sends `x-provider-api-key` if explicitly passed in `headers=...`. None of the 7 `@mcp.tool()` functions forward a caller key:
    - `create_spec` calls BYOK-gated `POST /sessions` and returns `401 missing_api_key` when `ALLOW_SERVER_KEY=false`.
    - `answer_questions`, `revise_spec`, `get_contract`, `diff_versions`, and `get_context` operate on the `"default"` tenant and cannot access BYOK-tenant sessions without a key.
    - `savings_report` (`GET /stats`) is deterministic and read-only, working without a key when `ALLOW_SERVER_KEY=false` (reporting `"default"` tenant metrics).

---

## 2. Measured Evaluation Results (Honest Scope)

All numbers below come directly from `evals/REPORT.md` and `evals/results/*.json`. Unmeasured matrices are explicitly labeled `NOT MEASURED`.

### E1/E2 — Spec & Question Quality (`n = 30` prompts)

| Run | Model / Profile | E1 Validity | E2 Micro Precision | E2 Micro Recall | Tokens (est) | Budget |
|---|---|---:|---:|---:|---:|---|
| Groq WP17 baseline | `gpt-oss-120b` / `20b` | 30/30 (100%) | 0.596 | 0.810 (`tp=34, fp=23, fn=8`) | 399,595 | ₹0 free tier |
| Gemini WP25 (`gemini_free`) | `gemini/gemini-3.5-flash-lite` | 30/30 (100%) | 0.829 | 0.690 (`tp=29, fp=6, fn=13`) | 208,983 | ₹0 free tier |

### E4b / E5 / E3b — Token Benchmark, Ablation & Multi-File Lift

- **Status:** `NOT MEASURED — free-tier ₹0 scope` (intentionally skipped on the ₹0 Gemini free tier to stay within daily RPD quota; exact paid/BYOK CLI reproduction commands are in `evals/REPORT.md`).

### Pass Status

- **Implemented & active:** `P9` (exact-match response cache), `P4` (tool-output compaction), `P5` (history compaction), `P2` (spec-as-context), `P3` (BM25-lite context selection), `P1` (cache-aware assembly), `P7` (output controls), `P6` (edit-format enforcement), `P8` (cheap-first routing cascade), `P11` (budget governor + circuit breakers).
- **`P10` (prose compression):** **not implemented** (remains disabled/unbuilt per WP15 scope; requires evaluation before shipping).

---

## 3. Tokenizer / Residual Accounting Finding (WP26)

- In `proxy_requests`, `tokens_baseline_est` is estimated via `chars/4` of the JSON-serialized `messages` array, whereas `prompt_tokens_actual` is provider-reported.
- On `gemini/gemini-3.5-flash-lite`, `chars/4` over-estimated relative to the provider tokenizer (e.g., `905 est` vs `207 actual` prompt tokens), and cache hits record the original provider `prompt_tokens_actual`.
- **Fix shipped:** `SavingsLedger.summary()` computes `residual_tokens_delta_est` and the UI funnel displays a 3rd `Tokenizer/residual` split pill so the accounting identity:
  `cache_hit_tokens_saved_est + pass_tokens_saved_est + residual_tokens_delta_est == tokens_saved_est`
  always holds transparently.

---

## 4. Verification & Test Artifacts

- **Test suite (`docs/artifacts/junit.xml`):** **226 passed, 0 failed, 0 skipped** (FakeGateway only, zero live LLM calls).
- **Coverage (`docs/artifacts/coverage.xml`):** **90.10%** across core packages (`788` statements, `78` missed; gate `≥ 80%`).
- **Linters:** `ruff check --no-cache .` (All checks passed) and `mypy server/app` (0 issues across 63 source files).
