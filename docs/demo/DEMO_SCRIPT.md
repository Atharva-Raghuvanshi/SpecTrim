# Demo Recording Checklist (2–3 Minutes)

Target URL: `https://spectrim1010.vercel.app/ui/` (strictly ₹0, zero paid server keys; BYOK via `sessionStorage`).

## Pre-flight (before hitting Record)
1. Open `https://spectrim1010.vercel.app/ui/` in a clean browser tab (no prior `sessionStorage`).
2. Have a free-tier Gemini API key (`AIza…`) ready in your clipboard (never paste into terminal logs or commit).
3. Have a terminal open with `DEPLOY_URL=https://spectrim1010.vercel.app` ready for the `/v1/optimize` and `/mcp` curls.

---

## 0:00 – 0:30 · Zentra Overview & Tokenizer/Residual Pill Honesty
1. Show `https://spectrim1010.vercel.app/` redirecting cleanly (`307`) to `/ui/`.
2. Point out the Zentra light Bento layout:
   - Single-row header (`Mode`, `Range`, `Live`, `healthy`, theme toggle, `BYOK key` button — no cluttered Bearer box in BYOK mode).
   - **Token optimization funnel** (`chars/4 est` badge) and the three reconciliation pills: `P9 cache`, `Compaction passes`, and `Tokenizer/residual` — explain that `chars/4` vs provider-reported prompt tokens is reconciled explicitly so `cache + passes + residual == total_saved_est`.
   - **Daily insight** & **Ask** bar showing honest empty-traffic / no-key status without fabricated numbers.

## 0:30 – 1:00 · BYOK Key Popover (`sessionStorage` only)
1. Click **BYOK key** in the top bar.
2. Point out `sessionStorage` badge and `"never persisted to server"`.
3. Select `gemini/gemini-3.5-flash-lite`, paste your free-tier key, click **Test key** -> show `Verified (gemini/gemini-3.5-flash-lite, tenant tnt_…)`.
4. Click **Use key** -> badge turns green (`BYOK active`), any prior 401 banner clears immediately, and Overview/Insights refresh for your isolated `tenant_id`.
5. Run a quick **Ask** query (e.g. click the `Token delta` chip) -> show grounded response.

## 1:00 – 1:50 · Speech-to-Spec Lint + Mermaid + Build Pack
1. Switch to **New spec** -> click the **Transcript** tab.
2. Paste a messy dictated transcript (80–12,000 chars) with a self-correction and missing decisions.
3. Show live cue highlighting + character counter (`min 80`).
4. Click **Lint transcript** -> show readiness gauge (`baseline` vs `current`), missing decisions, and clarifying questions.
5. Click **Create session** -> watch SSE stream progress (`SERVERLESS_PIPELINE` heartbeat + stage events) -> answer any blocking question -> open the finished spec in **Specs**:
   - **BDD Tests** tab
   - **Diagrams** tab (rendered Mermaid flowchart / ER diagram)
   - **Build Pack** copy buttons.

## 1:50 – 2:30 · `/v1/optimize` Proxy Proof & Live `/mcp`
1. In terminal, run deterministic compaction (no key required):
   ```bash
   curl -sS -X POST https://spectrim1010.vercel.app/v1/optimize \
     -H "Content-Type: application/json" \
     -d '{"messages":[{"role":"user","content":"Summarize this API contract cleanly."}]}'
   ```
   Show the rewritten payload and per-pass report.
2. Run live Streamable HTTP `/mcp` handshake:
   ```bash
   curl -sS -X POST https://spectrim1010.vercel.app/mcp \
     -H "Content-Type: application/json" \
     -H "Accept: application/json, text/event-stream" \
     -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"demo","version":"0.1"}}}'
   ```
   Show `200 OK` with `query-optimizer` capabilities, and point to the **Connect** tab for copy-ready Claude Desktop / Cursor / Claude Code snippets.
