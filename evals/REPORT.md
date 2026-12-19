# Evaluation Report (auto-generated from measured result files)

_Generated from evals/results/*.json — only measured numbers appear here; anything missing is NOT MEASURED. Frozen labels: evals/prompts/labels.jsonl (user approval pending)._

## E1/E2 — spec quality + question quality (prompts v2)
### Groq baseline (WP17)
- ran: 30/30 prompts · model: gpt-oss-120b pipeline (Groq free tier)
- E1 validity: 30/30 (100%); invalid: 0; quota-aborted: 0 (resume-safe)
- E2 precision: 0.596 · recall: 0.810 (micro, category-level; tp=34, fp=23, fn=8)
- tokens_total_est: 399595

### Gemini Flash-Lite (`gemini_free` profile, WP25 — ₹0 free tier)
- ran: 30/30 prompts · completed: 30/30 · infra_aborted: 0 · quality_fail: 0
- model: `gemini/gemini-3.5-flash-lite` (all stages; `temperature` omitted, `reasoning_effort="low"`, paced `5s/call`)
- E1 validity: 30/30 (100%); invalid: 0
- E2 precision: 0.829 · recall: 0.690 (micro, category-level; tp=29, fp=6, fn=13)
- tokens_total_est: 208983 · elapsed_s: 1135.6 · price_table_est_usd: 0.2601 (actual ₹0 free tier)

## E3 — downstream lift
- builder model: `groq/openai/gpt-oss-20b`
- pass rate raw: 0.8333333333333334 (n=12) · optimized: 0.7272727272727273 (n=11) · lift: -0.10606060606060608

## E4 token benchmark — dev/regression set (tiny single-file tasks)

- model: `groq/openai/gpt-oss-20b` · cells: 4 (pass 0 / fail 0 / retryable-turn-cap 4)


## E5 pass ablation — dev/regression set

- model: `groq/openai/gpt-oss-20b` · cells: 0 (pass 0 / fail 0 / retryable-turn-cap 0)

- `balanced`: n=4 pass_rate=100% tokens_in_avg=282 tokens_out_avg=816 iterations=1.0 latency=0.67s
- `balanced_no_P5`: n=4 pass_rate=100% tokens_in_avg=282 tokens_out_avg=816 iterations=1.0 latency=0.09s
- `balanced_no_P9`: n=4 pass_rate=100% tokens_in_avg=282 tokens_out_avg=816 iterations=1.0 latency=0.08s

## E6 — cost vs pass-rate Pareto
![pareto](results/pareto.png) · text table: results/pareto_table.txt

## Primary benchmark set (queued)
- tasks_e4b.json (4 multi-turn tasks with 3-5K-token tool logs) is the **primary benchmark set**; the 8 tiny tasks above are the **dev / regression set**. Primary-set cells are stamped (WP12) and run only after the dev-set paired rerun completes under the same code stamp.
- Sets are never mixed: dev-set cells and primary-set cells are reported separately and never averaged together.
## Scope (WP15 / WP25)
- Stage scope: EVAL_STAGES=S1,S2,S6.
- **NOT MEASURED (free-tier ₹0 scope):** full `E4b`, full `E5` ablation, and `E3b` multi-file lift matrices were intentionally skipped on the ₹0 Gemini free tier to preserve daily RPD quota. Reproducible CLI commands for users with paid/BYOK keys:
```bash
# E4b (primary multi-turn benchmark set, 4 tasks with 3-5K tool logs)
ACTIVE_CONFIG=gemini python -m evals.run_e4 \
  --model gemini/gemini-3.5-flash-lite --experiment e4 \
  --tasks-file evals/tasks_e4b.json --configs off,safe,balanced \
  --reps 2 --max-tokens 1000000 --pace-s 5 \
  --output evals/results/e4b_gemini_lite.json

# E5 (pass ablation on passes that fired)
ACTIVE_CONFIG=gemini python -m evals.run_e4 \
  --model gemini/gemini-3.5-flash-lite --experiment e5 \
  --passes-from-trial --reps 2 --max-tokens 1000000 --pace-s 5 \
  --output evals/results/e5_gemini_lite.json

# E3b (multi-file downstream lift; generate specs then build)
ACTIVE_CONFIG=gemini python -m evals.run_e3b --specs-only \
  --builder gemini/gemini-3.5-flash-lite --pace-s 5 --max-tokens 1000000
ACTIVE_CONFIG=gemini python -m evals.run_e3b --specs-ready \
  --builder gemini/gemini-3.5-flash-lite --reps 2 --pace-s 5 --max-tokens 1000000
```

## WP25 Free-tier live checks (`gemini_free` / `gemini/gemini-3.5-flash-lite`)
- `smoke-real`: PASS (`model=gemini-3.5-flash-lite`, `latency_ms=2156`, `usage=8/1/9`, `text='pong'`, price-table est. `$4.9e-06`).
- `POST /speech/lint` (synthetic messy transcript with self-corrections): `HTTP 200` (`latency_ms=4709`, `usage=1021/1075/2096`, `contradictions=0`, `missing_decisions=5`, `questions=4`, `readiness=80`).
- Transcript-to-spec (`run_pipeline`, `input_type='transcript'`): PASS (9/9 stages, `15523` tokens, `schema_ok/openapi_lint_ok/consistency_ok=true`, `warnings=[]`, `sub_specs=4`, `test_cases=12`, flowchart + ER diagram present, build pack `27094` chars).
- `demo-proxy` (`DEMO_MODEL=gemini/gemini-3.5-flash-lite`, mode `safe`): PASS (OpenAI 8 events + Anthropic 8 events, `/stats` `+8` requests, `tokens_baseline_est` `+2932`, `tokens_actual` `+1286`, `tokens_saved_est` `+1646`, `cache_hits` `+1`; see [`../docs/demo/proxy_proof.md`](../docs/demo/proxy_proof.md)).
- `demo-mcp` (stdio MCP SDK client): handshake + `create_spec` (201) + `savings_report` (200) PASS; hardcoded old session ID `ses_0d9ca49a6000` returned 404 on `get_context` (logged for WP26; see [`../docs/demo/mcp_transcript.md`](../docs/demo/mcp_transcript.md)).

## Limitations
- Groq free tier: per-model 30 RPM / 1K RPD / 8K TPM / 200K TPD; several runs spanned multiple UTC days via the resumable quota-aware runners.
- Gemini free tier (`gemini_free`): ~15 RPM / ~500 RPD on `gemini-3.5-flash-lite`; paced `5s/call` with `temperature` omitted and `reasoning_effort="low"`.
- Small n per config (see each table); tiny single-file tasks for E3/E4/E5.
- Results are indicative, not statistically strong. No number on this page is estimated without the `_est` label; provider-reported usage is used everywhere else.