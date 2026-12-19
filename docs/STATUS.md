# STATUS (updated 2026-12-19)

- current stage: post-WP19 completion run (WP20–WP27, see docs/ROADMAP.md)
- WP20 DONE: docs/log.md WP18/WP19 sections restored, backfilled entries, roadmap created.
- WP21 DONE (`67cbc18`): Gemini provider integration (`gemini_api_key`, `gemini` profile in `config/models.yaml`, env-overridable proxy routing).
- WP22 DONE: Speech-to-spec backend port (`server/app/speech/`, `prompts/{lint,speech_spec,test_cases,diagrams}/v1.md`, `006_speech.sql`, `POST /speech/lint`, `POST /sessions` `input_type`, root `NOTICE`, `server/tests/golden/speech_golden.json`, `server/tests/test_speech.py`). FakeGateway: 109 passed / 81 skipped (Postgres down), ruff + mypy clean; coverage 54.21% until Postgres is up.
- next: **WP21.1** (`config/models.yaml`: replace deprecated `gemini-2.5-*` with `3.5-flash-lite` / `3.8-flash`, pin the 4 speech stages, and fix `orchestrator.py:48` `CONFIG_VERSION`), then WP23 (Speech-to-spec UI).
- final deployment target (WP26/WP27): **Vercel Hobby + Neon Free Postgres + BYOK** (per-call `api_key`, `tenant_id` isolation reserved for migration `007_*.sql`, Streamable HTTP `/mcp` mounted on FastAPI) — supersedes earlier Render workers / HF Docker plan.
- blockers: Docker Desktop / Postgres down locally (needed to verify `make migrate` for `006_speech.sql` and run the 81 skipped DB tests + ≥80% coverage gate); `NOTICE` awaits manual copy of upstream copyright line/year from `bitmorphic/speech-to-spec`; WP25 needs `GEMINI_API_KEY` in `.env`.
- git remote `origin` is ahead by local commits (push manually when ready).
