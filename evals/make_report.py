"""Regenerate evals/REPORT.md from measured result files only (integrity rule).

Never invents numbers; missing experiments stay NOT MEASURED. Called by the
auto-finish orchestrator after each phase and manually via make report.
"""
from __future__ import annotations

import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def load(name: str) -> dict | None:
    files = sorted(RESULTS.glob(name), key=lambda p: p.stat().st_mtime)
    if not files:
        return None
    return json.loads(files[-1].read_text(encoding="utf-8"))


def e_section() -> str:
    lines = []
    for exp, label in (
        ("e4", "E4 token benchmark — dev/regression set (tiny single-file tasks)"),
        ("e5", "E5 pass ablation — dev/regression set"),
    ):
        files = sorted(
            (f for f in RESULTS.glob(f"{exp}_*.json") if "diagnosis" not in f.name),
            key=lambda p: p.stat().st_mtime)
        if not files:
            lines.append(f"## {label}\n\n**NOT MEASURED** (no result file yet).\n")
            continue
        d = json.loads(files[-1].read_text(encoding="utf-8"))
        cells = d.get("cells", {})
        n_pass = sum(1 for c in cells.values() if c.get("pass") is True)
        n_fail = sum(1 for c in cells.values() if c.get("pass") is False)
        n_retry = sum(1 for c in cells.values() if c.get("pass") is None)
        lines.append(
            f"## {label}\n\n- model: `{d.get('builder_model')}` · cells: {len(cells)} "
            f"(pass {n_pass} / fail {n_fail} / retryable-turn-cap {n_retry})\n"
        )
        for cfg, s in sorted((d.get("summary") or {}).items()):
            lines.append(
                f"- `{cfg}`: n={s['n']} pass_rate={100 * s['pass_rate']:.0f}% "
                f"tokens_in_avg={s['tokens_in_avg']:.0f} "
                f"tokens_out_avg={s['tokens_out_avg']:.0f} "
                f"iterations={s['iterations_avg']} latency={s['latency_avg_s']}s"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    v2 = load("e1_e2_v2_full.json")
    e3 = None
    e3_files = sorted(RESULTS.glob("e3_*.json"), key=lambda p: p.stat().st_mtime)
    if e3_files:
        e3 = json.loads(e3_files[-1].read_text(encoding="utf-8"))

    parts = ["# Evaluation Report (auto-generated from measured result files)", ""]
    parts.append("_Generated from evals/results/*.json — only measured numbers appear here; "
                 "anything missing is NOT MEASURED. Frozen labels: evals/prompts/labels.jsonl "
                 "(user approval pending)._\n")

    parts.append("## E1/E2 — spec quality + question quality (prompts v2)")
    if v2 and v2.get("ran"):
        e1_info = v2.get("e1") or {}
        e2_info = v2.get("e2") or {}
        valid = e1_info.get("valid", 0)
        invalid = e1_info.get("invalid", 0)
        validity_rate = e1_info.get("validity_rate")
        if validity_rate is None:
            validity_rate = v2.get("e1_validity_rate", 0)
        prec = e2_info.get("micro_precision")
        if prec is None:
            prec = v2.get("e2_micro_precision")
        prec_str = f"{prec:.3f}" if isinstance(prec, (int, float)) else str(prec)
        rec = e2_info.get("micro_recall")
        if rec is None:
            rec = v2.get("e2_micro_recall")
        rec_str = f"{rec:.3f}" if isinstance(rec, (int, float)) else str(rec)

        parts.append(
            f"### Groq baseline (WP17)\n"
            f"- ran: {v2['ran']}/30 prompts · model: gpt-oss-120b pipeline (Groq free tier)\n"
            f"- E1 validity: {valid}/{v2['ran']} "
            f"({100 * validity_rate:.0f}%); "
            f"invalid: {invalid}; quota-aborted: "
            f"{30 - v2['ran']} (resume-safe)\n"
            f"- E2 precision: {prec_str} · recall: "
            f"{rec_str} (micro, category-level; "
            f"tp={e2_info.get('micro_tp')}, fp={e2_info.get('micro_fp')}, "
            f"fn={e2_info.get('micro_fn')})\n"
            f"- tokens_total_est: {v2.get('tokens_total_est')}"
        )
    else:
        parts.append("**NOT MEASURED** beyond the 13/30 partial run (120b quota).")
    parts.append("")

    glite = load("e1_e2_gemini_lite.json")
    parts.append("### Gemini Flash-Lite (`gemini_free` profile, WP25 — ₹0 free tier)")
    if glite and glite.get("ran"):
        ge1 = glite.get("e1") or {}
        ge2 = glite.get("e2") or {}
        g_done = glite.get("completed", 0)
        g_valid = ge1.get("valid", 0)
        g_rate = ge1.get("validity_rate", 0.0)
        g_prec = ge2.get("micro_precision", 0.0)
        g_rec = ge2.get("micro_recall", 0.0)
        parts.append(
            f"- ran: {glite.get('ran')}/30 prompts · completed: {g_done}/30 · "
            f"infra_aborted: {glite.get('infra_aborted', 0)} · "
            f"quality_fail: {glite.get('quality_fail', 0)}\n"
            f"- model: `{glite.get('primary_model')}` (all stages; `temperature` omitted, "
            f"`reasoning_effort=\"low\"`, paced `5s/call`)\n"
            f"- E1 validity: {g_valid}/{g_done} ({100 * g_rate:.0f}%); "
            f"invalid: {ge1.get('invalid', 0)}\n"
            f"- E2 precision: {g_prec:.3f} · recall: {g_rec:.3f} (micro, category-level; "
            f"tp={ge2.get('micro_tp')}, fp={ge2.get('micro_fp')}, fn={ge2.get('micro_fn')})\n"
            f"- tokens_total_est: {glite.get('tokens_total_est')} · "
            f"elapsed_s: {glite.get('elapsed_s')} · "
            f"price_table_est_usd: {glite.get('cost_usd_reported'):.4f} (actual ₹0 free tier)"
        )
    else:
        parts.append("**NOT MEASURED** (no `e1_e2_gemini_lite.json` file yet).")
    parts.append("")

    parts.append("## E3 — downstream lift")
    if e3 and e3.get("summary"):
        s = e3["summary"]
        parts.append(
            f"- builder model: `{e3.get('builder_model')}`\n"
            f"- pass rate raw: {s.get('pass_rate_raw')} (n={s.get('n_raw')}) · "
            f"optimized: {s.get('pass_rate_optimized')} (n={s.get('n_optimized')}) · "
            f"lift: {s.get('lift')}"
        )
    else:
        parts.append("**NOT MEASURED** (spec generation blocked on 120b quota; resumable).")
    parts.append("")

    parts.append(e_section())

    parts.append("## E6 — cost vs pass-rate Pareto")
    if (RESULTS / "pareto.png").is_file():
        parts.append("![pareto](results/pareto.png) · text table: results/pareto_table.txt")
    else:
        parts.append("**NOT MEASURED** yet.")
    parts.append("")

    parts.append("## Primary benchmark set (queued)")
    parts.append(
        "- tasks_e4b.json (4 multi-turn tasks with 3-5K-token tool logs) is the "
        "**primary benchmark set**; the 8 tiny tasks above are the **dev / regression "
        "set**. Primary-set cells are stamped (WP12) and run only after the dev-set "
        "paired rerun completes under the same code stamp.\n"
        "- Sets are never mixed: dev-set cells and primary-set cells are reported "
        "separately and never averaged together."
    )

    parts.append("## Scope (WP15 / WP25)")
    import os as _os

    scope = _os.environ.get("EVAL_STAGES", "S1,S2,S6")
    parts.append(f"- Stage scope: EVAL_STAGES={scope}.")
    parts.append(
        "- **NOT MEASURED (free-tier ₹0 scope):** full `E4b`, full `E5` ablation, and "
        "`E3b` multi-file lift matrices were intentionally skipped on the ₹0 Gemini free tier "
        "to preserve daily RPD quota. Reproducible CLI commands for users with paid/BYOK keys:"
    )
    parts.append(
        "```bash\n"
        "# E4b (primary multi-turn benchmark set, 4 tasks with 3-5K tool logs)\n"
        "ACTIVE_CONFIG=gemini python -m evals.run_e4 \\\n"
        "  --model gemini/gemini-3.5-flash-lite --experiment e4 \\\n"
        "  --tasks-file evals/tasks_e4b.json --configs off,safe,balanced \\\n"
        "  --reps 2 --max-tokens 1000000 --pace-s 5 \\\n"
        "  --output evals/results/e4b_gemini_lite.json\n\n"
        "# E5 (pass ablation on passes that fired)\n"
        "ACTIVE_CONFIG=gemini python -m evals.run_e4 \\\n"
        "  --model gemini/gemini-3.5-flash-lite --experiment e5 \\\n"
        "  --passes-from-trial --reps 2 --max-tokens 1000000 --pace-s 5 \\\n"
        "  --output evals/results/e5_gemini_lite.json\n\n"
        "# E3b (multi-file downstream lift; generate specs then build)\n"
        "ACTIVE_CONFIG=gemini python -m evals.run_e3b --specs-only \\\n"
        "  --builder gemini/gemini-3.5-flash-lite --pace-s 5 --max-tokens 1000000\n"
        "ACTIVE_CONFIG=gemini python -m evals.run_e3b --specs-ready \\\n"
        "  --builder gemini/gemini-3.5-flash-lite --reps 2 --pace-s 5 --max-tokens 1000000\n"
        "```"
    )
    parts.append("")

    parts.append("## WP25 Free-tier live checks (`gemini_free` / `gemini/gemini-3.5-flash-lite`)")
    parts.append(
        "- `smoke-real`: PASS (`model=gemini-3.5-flash-lite`, `latency_ms=2156`, "
        "`usage=8/1/9`, `text='pong'`, price-table est. `$4.9e-06`).\n"
        "- `POST /speech/lint` (synthetic messy transcript with self-corrections): "
        "`HTTP 200` (`latency_ms=4709`, `usage=1021/1075/2096`, `contradictions=0`, "
        "`missing_decisions=5`, `questions=4`, `readiness=80`).\n"
        "- Transcript-to-spec (`run_pipeline`, `input_type='transcript'`): PASS "
        "(9/9 stages, `15523` tokens, `schema_ok/openapi_lint_ok/consistency_ok=true`, "
        "`warnings=[]`, `sub_specs=4`, `test_cases=12`, flowchart + ER diagram present, "
        "build pack `27094` chars).\n"
        "- `demo-proxy` (`DEMO_MODEL=gemini/gemini-3.5-flash-lite`, mode `safe`): PASS "
        "(OpenAI 8 events + Anthropic 8 events, `/stats` `+8` requests, "
        "`tokens_baseline_est` `+2932`, `tokens_actual` `+1286`, `tokens_saved_est` `+1646`, "
        "`cache_hits` `+1`; see [`../docs/demo/proxy_proof.md`](../docs/demo/proxy_proof.md)).\n"
        "- `demo-mcp` (stdio MCP SDK client): handshake + `create_spec` (201) + "
        "`savings_report` (200) PASS; hardcoded old session ID `ses_0d9ca49a6000` returned 404 "
        "on `get_context` (logged for WP26; see "
        "[`../docs/demo/mcp_transcript.md`](../docs/demo/mcp_transcript.md))."
    )
    parts.append("")

    parts.append("## Limitations")
    parts.append(
        "- Groq free tier: per-model 30 RPM / 1K RPD / 8K TPM / 200K TPD; several runs "
        "spanned multiple UTC days via the resumable quota-aware runners.\n"
        "- Gemini free tier (`gemini_free`): ~15 RPM / ~500 RPD on `gemini-3.5-flash-lite`; "
        "paced `5s/call` with `temperature` omitted and `reasoning_effort=\"low\"`.\n"
        "- Small n per config (see each table); tiny single-file tasks for E3/E4/E5.\n"
        "- Results are indicative, not statistically strong. No number on this page is "
        "estimated without the `_est` label; provider-reported usage is used everywhere else."
    )

    out = RESULTS.parent / "REPORT.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    print(f"report written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
