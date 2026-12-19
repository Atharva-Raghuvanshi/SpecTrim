# Completion Roadmap — WP20–WP27

Created: 2026-12-19. Goal: take the project from "WP19 complete" to a fully working, deployed,
tested product with Gemini as the primary LLM provider, speech-to-spec input, and a zentra-style
dashboard UI — ending with a free deployment used for a one-time demo video and report.

Protocol: follow docs/AGENT_RULES.md per work package (implement → tests green → ruff+mypy clean →
docs/log.md entry → commit `WP<n>: <summary>` → STOP). This file's checkboxes are updated as each
WP lands. Any agent (e.g. Google Antigravity) can resume at the first unchecked box after reading
docs/AGENT_RULES.md, docs/log.md (last ~30 lines), and this file.

## Baseline (where we start)

- WP1–WP19 complete (see docs/log.md). E1 validity 30/30, E2 P 0.596 / R 0.810 (n=30).
- NOT MEASURED (Groq free-tier quota): E4b full, E5 ablation, E3b multi-file.
- Provider: Groq only (`groq/openai/gpt-oss-120b|20b`, `groq/qwen/qwen3.8-27b`) via LiteLLM.
- UI: purple glassmorphism theme, 4 pages (Overview / Specs / New spec / Connect).
- Known issues: Connect page advertises `<origin>/mcp` but no `/mcp` route exists on the API;
  README links to missing `evals/BENCHMARK_STATUS.md`; P10 prose compression declared not implemented.

## Work packages

- [x] **WP20 — Progress log repair + roadmap baseline.** Restore WP18/WP19 sections in docs/log.md
  (accidental truncation), re-apply the SUPERSEDED pass-rate DoD correction, backfill missing
  entries for WP19.5 / WP19.6 / WP19 final fixes / 0096def, create this roadmap file, refresh
  docs/STATUS.md.
- [x] **WP21 — Gemini provider integration.** `gemini_api_key` in settings.py; `GEMINI_API_KEY` in
  .env.example + docker-compose (api/worker/mcp); `gemini` profile in config/models.yaml
  (gemini-3.5-flash-lite cheap stages, gemini-3.8-flash builder stages) switchable via ACTIVE_CONFIG;
  proxy CHEAP/STRONG routing env-overridable with Gemini defaults; FakeGateway suite + isolation
  test stay green; one manual live smoke (never in CI).
- [x] **WP21.1 — Gemini ID update, speech stage pins, and dynamic `CONFIG_VERSION`.** Updated `gemini`
  profile to `gemini/gemini-3.5-flash-lite` / `gemini/gemini-3.8-flash`, added explicit pins for
  `lint`, `speech_spec`, `test_cases`, and `diagrams`, and replaced hardcoded
  `CONFIG_VERSION = "single_model"` in `orchestrator.py` with active-profile resolution via
  `resolve_config_name()`.
- [x] **WP22 — Speech-to-spec backend port** (from github.com/bitmorphic/speech-to-spec, MIT).
  `server/app/speech/` package: quote verification & finding validation + strict-JSON lint/spec/tests/diagrams
  prompts adapted to LiteLLM/Gemini JSON mode through the Gateway. `POST /speech/lint` synchronous
  transcript lint; transcript-mode sessions (`input_type: "transcript"`) whose lint pre-stage feeds
  the existing question_gate; spec package extended with BDD tests, Mermaid diagrams, build-pack
  prompts. Migration `006_speech.sql` (sessions.input_type); versioned prompts `prompts/lint/v1.md`
  (+ `speech_spec`, `test_cases`, `diagrams`); root `NOTICE`; FakeGateway golden-transcript tests
  (`server/tests/test_speech.py`).
- [x] **WP23 — Speech-to-spec UI.** New spec page transcript tab (paste box, live constraint
  highlighting, readiness gauge, conflict map), questions flow reuses existing modal, SSE progress;
  spec viewer sections for BDD tests, Mermaid diagrams (mermaid.js CDN), build-pack copy buttons.
  Vanilla JS/CSS per existing patterns; ui-smoke tests.
- [x] **WP24 — Zentra-style dashboard restyle + AI query bar + insights.** Light clean theme per
  the provided reference image (big KPI cards, colorful charts, pill nav; dark toggle kept).
  `POST /ui/api/ask` — Gemini answers grounded in live ui_api metrics with honest fallbacks;
  `GET /ui/api/insights` — cached daily LLM insight (demo mode canned). Bearer-gated +
  rate-limited; test_wp9.py pattern tests.
- [x] **WP25 — Free-tier Gemini Flash-Lite evals, pacing, and honest report (₹0 budget).**
  Added `gemini_free` profile in `config/models.yaml` (all stages routed to
  `gemini/gemini-3.5-flash-lite`, `temperature` omitted, `reasoning_effort: low`),
  Gemini 3.x param handling + `min_interval_s` pacing in `gateway/config.py` +
  `litellm_gateway.py`, Gemini RPD quota normalization + clean 429 daily stop/resume in
  `evals/quota.py` + `evals/runner.py`. Live ₹0 free-tier checks passed: `smoke-real`,
  `POST /speech/lint` (HTTP 200), transcript-to-spec (9/9 stages, 12 BDD tests, diagrams,
  0 warnings), E1/E2 `n=30` (`e1_e2_gemini_lite.json`: 30/30 valid, P 0.829 / R 0.690,
  208,983 tokens, 0 aborted), `demo-proxy` (OpenAI + Anthropic, 8 events each), and
  `demo-mcp` (handshake + `create_spec` 201 + `savings_report` 200; hardcoded
  `ses_0d9ca49a6000` 404 logged for WP26). Full `E4b`/`E5`/`E3b` matrices kept honestly
  `NOT MEASURED (free-tier ₹0 scope)` with paid/BYOK CLI commands in `evals/REPORT.md`.
  Dead `evals/BENCHMARK_STATUS.md` link removed from `README.md`. 213 passed, ruff+mypy clean,
  coverage 89.40% (≥80%).
- [x] **WP26 — Hardening, BYOK + `tenant_id` isolation, in-app `/mcp`, Vercel+Neon readiness, and UI polish.**
  `007_byok_tenant.sql` (`tenant_id` on `sessions`, `proxy_requests`, `proxy_cache`, `daily_spend`);
  per-call `api_key=` across gateway/proxy/speech/UI without `os.environ` mutation; `AUTH_MODE=byok`,
  `ALLOW_SERVER_KEY`, `POST /v1/keys/verify`, `redact_secrets`/`redact_headers`, compact BYOK Key Popover;
  stateless Streamable HTTP `/mcp` mounted inside FastAPI (`mcp.session_manager.run()` in `lifespan`,
  zero-loopback in-process ASGI transport, `evals/agents/mcp_client.py` auto-discovery);
  Vercel+Neon readiness (`pyproject.toml`, `vercel.json`, `connect_kwargs`, `SERVERLESS_PIPELINE` SSE);
  WP24 UI fixes (savings residual reconciliation, `deterministic · cached` badge, subtitle/gap spacing,
  sparse non-zero bar rendering + Y=0 clamp, `?v=wp26` + `no-cache`, `/healthz` safe error logging,
  Windows `scripts/run_api_local.py`). P10 stays honestly declared not-implemented.
- [x] **WP27 — Final production polish, live smoke script, demo kit, and final report.**
  Vercel Hobby + Neon Free Postgres + BYOK (`https://spectrim1010.vercel.app/ui/`): fixed `/mcp`
  `421 Invalid Host header` via `ALLOWED_HOSTS`/`ALLOWED_ORIGINS` normalization and `VERCEL=1`
  prod/preview domain auto-inclusion (without unverified `*.vercel.app` globs), audited MCP BYOK
  forwarding, added `GET /` and `GET /ui` `307 -> /ui/` redirects, polished BYOK UI/copy +
  empty-traffic footers + `?v=wp27` cache-bust, created `scripts/smoke_deploy.sh` +
  `docs/demo/DEMO_SCRIPT.md` + `docs/REPORT.md`, and generated `docs/artifacts/{junit,coverage}.xml`
  (226 passed, 90.10% coverage, ruff + mypy clean).

## Out of scope (declared)

- Real microphone/STT capture (user chose pasted transcripts; speech-to-spec's original behavior).
- P10 prose compression (remains declared not-implemented per WP15 scope unless trivial).
- tree-sitter (WP7, "Not built (per scope)" — unchanged).
