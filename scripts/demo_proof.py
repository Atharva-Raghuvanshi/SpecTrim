#!/usr/bin/env python3
"""Repeatable live-deployment proof script for Query Optimizer.

Key-free mode (default, zero LLM calls):
  python scripts/demo_proof.py

Opt-in live mode (only when TEST_KEY is set in env; never echoed or written):
  TEST_KEY=... python scripts/demo_proof.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

DEFAULT_URL = "https://spectrim1010.vercel.app"


def est_tokens(messages: list[dict[str, Any]]) -> int:
    """Mirror server/app/optimizer/passes.py::_est_tokens on serialized messages."""
    return max(1, len(json.dumps(messages)) // 4)


def infer_model(api_key: str) -> str:
    override = os.environ.get("DEMO_MODEL", "").strip()
    if override:
        return override
    if api_key.startswith("AQ.") or api_key.startswith("AIza"):
        return "gemini/gemini-3.5-flash-lite"
    if api_key.startswith("gsk_"):
        return "groq/llama-3.1-8b-instant"
    if api_key.startswith("sk-ant-"):
        return "anthropic/claude-3-5-haiku-latest"
    return "openai/gpt-4o-mini"


def http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = {"Accept": "application/json"}
    if payload is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw[:300]}
        return exc.code, body


def drain_sse(url: str, headers: dict[str, str], timeout: float = 90.0) -> list[str]:
    """Open SSE /events stream (triggers serverless pipeline execution on Vercel)."""
    req = urllib.request.Request(
        url,
        headers={**headers, "Accept": "text/event-stream"},
        method="GET",
    )
    events_seen: list[str] = []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if line.startswith("event:"):
                events_seen.append(line.split(":", 1)[1].strip())
    return events_seen


def build_bulky_prompts(nonce: str = "") -> list[tuple[str, list[dict[str, Any]]]]:
    tag = f" [run:{nonce}]" if nonce else ""
    build_log = "\n".join(
        [f"\x1b[32mINFO\x1b[0m [step {i:03d}] compiling module_{i % 7}.py ... ok" for i in range(1, 55)]
        + [
            "\x1b[31mERROR\x1b[0m tests/test_auth.py::test_byok_header - "
            "AssertionError: expected 401 got 500",
            "Traceback (most recent call last):",
            '  File "server/app/security.py", line 110, in resolve_byok_context',
            "    raise HTTPException(status_code=401)",
        ]
        + [f"\x1b[33mWARN\x1b[0m [step {i:03d}] deprecation warning in legacy_shim.py" for i in range(55, 85)]
    )

    p1 = [
        {"role": "system", "content": f"You are a concise DevOps assistant.{tag}"},
        {"role": "user", "content": "Run the CI build and tell me why it failed."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_ci_1",
                    "type": "function",
                    "function": {"name": "run_ci_build", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_ci_1", "content": build_log},
        {"role": "user", "content": "In 2 bullets, why did the build fail and which file is implicated?"},
    ]

    prior_turns: list[dict[str, Any]] = [
        {"role": "system", "content": f"You are a senior Python code reviewer.{tag}"},
    ]
    for idx in range(1, 6):
        prior_turns.append({
            "role": "user",
            "content": (
                f"Review note #{idx}: Check rate_limiter, tenant_id derivation, and error redaction "
                f"across middleware handlers. Make sure no secrets leak in logs or stack traces. " * 3
            ).strip(),
        })
        prior_turns.append({
            "role": "assistant",
            "content": (
                f"Acknowledged review note #{idx}. Checked SlidingWindowRateLimiter, derive_tenant_id, "
                f"and redact_secrets in security.py; all three paths mask sensitive headers."
            ),
        })
    prior_turns.append({
        "role": "user",
        "content": "In 2 bullets, summarize the key security guarantees we verified.",
    })

    trace_lines = [
        json.dumps({
            "ts": f"2026-12-20T00:{i:02d}:00Z",
            "endpoint": "/v1/chat/completions",
            "status": 200,
            "ms": 140 + i,
        })
        for i in range(1, 55)
    ] + [
        json.dumps({
            "ts": "2026-12-20T00:55:00Z",
            "endpoint": "/v1/keys/verify",
            "status": 502,
            "error": "upstream timeout",
        })
    ]
    p3 = [
        {"role": "system", "content": f"You are an API reliability engineer.{tag}"},
        {"role": "user", "content": "Fetch the recent gateway trace logs."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_trace_1",
                    "type": "function",
                    "function": {"name": "fetch_gateway_logs", "arguments": "{\"limit\":55}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_trace_1", "content": "\n".join(trace_lines)},
        {"role": "user", "content": "Which endpoint returned 502 and what was the error?"},
    ]

    return [
        ("1. CI Build Log", p1),
        ("2. Multi-Turn Review", prior_turns),
        ("3. API Trace JSON", p3),
    ]


def run_key_free(base_url: str) -> int:
    print(f"=== Key-Free Optimization Proof ({base_url}/v1/optimize) ===")
    print("Zero LLM calls; deterministic token estimates only (_est = len(json)//4).\n")
    prompts = build_bulky_prompts()

    header = (
        f"{'Prompt':<24} | {'Before_est':>10} | {'After_est':>9} | "
        f"{'Saved':>7} | {'%':>6} | {'Applied Passes'}"
    )
    print(header)
    print("-" * len(header))

    total_before = 0
    total_after = 0
    failures = 0

    for label, messages in prompts:
        before_est = est_tokens(messages)
        status, data = http_json(
            f"{base_url}/v1/optimize",
            method="POST",
            payload={"messages": messages},
            headers={"x-optimizer-mode": "balanced"},
        )
        if status != 200 or "request" not in data:
            print(f"{label:<24} | {'ERR':>10} | {'ERR':>9} | {'-':>7} | {'-':>6} | HTTP {status}")
            failures += 1
            continue
        opt_msgs = data["request"].get("messages", [])
        after_est = est_tokens(opt_msgs)
        saved = before_est - after_est
        pct = (saved / before_est * 100.0) if before_est else 0.0
        applied = [r["pass"] for r in data.get("reports", []) if r.get("changed")]
        applied_str = ",".join(applied) if applied else "none"
        print(f"{label:<24} | {before_est:>10} | {after_est:>9} | {saved:>7} | {pct:>5.1f}% | {applied_str}")
        total_before += before_est
        total_after += after_est

    if total_before > 0:
        total_saved = total_before - total_after
        total_pct = total_saved / total_before * 100.0
        print("-" * len(header))
        print(
            f"{'TOTAL':<24} | {total_before:>10} | {total_after:>9} | "
            f"{total_saved:>7} | {total_pct:>5.1f}% |"
        )

    return 1 if failures else 0


def run_live_proxy_proof(base_url: str, api_key: str, model: str) -> int:
    print(f"\n=== Opt-In Live Proxy Proof ({base_url}/v1/chat/completions, model={model}) ===")
    nonce = uuid.uuid4().hex[:8]
    _, messages = build_bulky_prompts(nonce=nonce)[0]
    est_before = est_tokens(messages)
    _, opt_data = http_json(
        f"{base_url}/v1/optimize",
        method="POST",
        payload={"messages": messages},
        headers={"x-optimizer-mode": "balanced"},
    )
    est_after = est_tokens(opt_data.get("request", {}).get("messages", messages))

    headers = {
        "x-provider-api-key": api_key,
        "x-optimizer-mode": "balanced",
    }
    payload = {"model": model, "messages": messages, "max_tokens": 120}

    print(
        f"{'Call':<12} | {'Est_Before':>10} | {'Est_After':>9} | "
        f"{'Actual_In':>9} | {'Actual_Out':>10} | {'Cache_Hit':<9} | {'Latency_ms':>10}"
    )
    print("-" * 84)

    for idx in (1, 2):
        t0 = time.perf_counter()
        status, resp = http_json(
            f"{base_url}/v1/chat/completions",
            method="POST",
            payload=payload,
            headers=headers,
            timeout=90.0,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        if status != 200:
            print(f"Call #{idx:<6} | HTTP {status}: {resp.get('error', resp)}")
            return 1
        usage = resp.get("usage") or {}
        actual_in = usage.get("prompt_tokens", "-")
        actual_out = usage.get("completion_tokens", "-")
        cache_hit = bool(resp.get("cache_hit", False))
        print(
            f"Call #{idx:<6} | {est_before:>10} | {est_after:>9} | "
            f"{str(actual_in):>9} | {str(actual_out):>10} | {str(cache_hit):<9} | {ms:>10}"
        )
    return 0


def run_live_spec_proof(base_url: str, api_key: str, model: str) -> int:
    print(f"\n=== Opt-In Live Spec Generation Proof ({base_url}/sessions, model={model}) ===")
    headers = {
        "x-provider-api-key": api_key,
        "x-model": model,
    }
    idem_key = f"demo-proof-{uuid.uuid4().hex[:12]}"
    idea = (
        "Build a lightweight URL shortener API with POST /links to create short codes, "
        "GET /{code} to redirect, click-count analytics, and per-key rate limiting."
    )
    status, created = http_json(
        f"{base_url}/sessions",
        method="POST",
        payload={"idea": idea, "input_type": "idea"},
        headers={**headers, "Idempotency-Key": idem_key},
    )
    if status not in (200, 201) or "id" not in created:
        print(f"POST /sessions failed: HTTP {status} {created}")
        return 1

    session_id = created["id"]
    print(f"Created session: {session_id} (initial status={created.get('status')})")

    for round_idx in range(1, 4):
        events = drain_sse(f"{base_url}/sessions/{session_id}/events", headers=headers, timeout=120.0)
        _, sess = http_json(f"{base_url}/sessions/{session_id}", headers=headers)
        st = sess.get("status")
        print(f"Round {round_idx}: SSE events={events[-3:] if events else []}, status={st}")

        if st == "awaiting_user":
            _, q_data = http_json(f"{base_url}/sessions/{session_id}/questions", headers=headers)
            questions = q_data.get("questions", [])
            if not questions:
                print("Session awaiting_user but no unanswered questions returned.")
                return 1
            answers = [
                {
                    "id": q["id"],
                    "answer": "Keep it minimal: SQLite/Postgres, 100 req/min rate limit, JSON responses.",
                }
                for q in questions
            ]
            ans_status, ans_resp = http_json(
                f"{base_url}/sessions/{session_id}/answers",
                method="POST",
                payload={"answers": answers},
                headers=headers,
            )
            print(f"Submitted {len(answers)} mock answers -> HTTP {ans_status} {ans_resp}")
            continue
        if st in ("completed", "failed", "cancelled"):
            break
        time.sleep(1.0)

    _, sess = http_json(f"{base_url}/sessions/{session_id}", headers=headers)
    if sess.get("status") != "completed":
        print(f"Session did not complete: {sess}")
        return 1

    exp_status, pkg = http_json(f"{base_url}/sessions/{session_id}/export?format=json", headers=headers)
    if exp_status != 200:
        print(f"GET /sessions/{session_id}/export failed: HTTP {exp_status} {pkg}")
        return 1

    master = pkg.get("master_spec") or {}
    sub_specs = pkg.get("sub_specs") or {}
    contract = pkg.get("contract") or {}
    openapi = contract.get("openapi") or {}
    validation = pkg.get("validation") or {}
    speech = pkg.get("speech")

    has_openapi = bool(openapi.get("paths"))
    has_mermaid = bool(isinstance(speech, dict) and speech.get("diagrams"))
    has_build_pack = bool(
        isinstance(speech, dict) and (speech.get("build_pack") or speech.get("build_pack_md"))
    )

    print("\n--- Generated Spec Summary ---")
    print(f"Session ID      : {session_id}")
    print(f"Version / Spend : v{sess.get('current_version')} / ${sess.get('spend_usd', 0.0):.4f}")
    print(f"Summary         : {master.get('summary', '')[:160]}")
    print(f"Features        : {len(master.get('features') or [])}")
    print(f"Sub-specs       : {', '.join(sub_specs.keys()) or 'none'}")
    print(f"Validation      : {validation}")
    print(
        f"Artifacts       : OpenAPI={has_openapi} ({len(openapi.get('paths') or {})} paths), "
        f"Mermaid={has_mermaid}, BuildPack={has_build_pack} "
        f"(note: Mermaid/BuildPack are only populated for input_type='transcript')"
    )
    return 0


def run_actual_to_actual_benchmark(base_url: str, api_key: str, model: str) -> int:
    """Run actual-to-actual baseline (mode=off) vs optimized (mode=balanced) on all 3 presets."""
    print(f"\n=== Actual-to-Actual 3-Preset Benchmark ({base_url}/v1/chat/completions, model={model}) ===")
    print("Each preset uses a fresh nonce: 1 unoptimized call (mode=off), 1 optimized call (mode=balanced),")
    print("and 1 repeated optimized call labeled separately as a P9 cache-hit check.\n")

    print("| Preset | Unopt_Prompt | Opt_Prompt | Saved | % | Passes | Cache_Hit | Latency_ms |")
    print("|---|---:|---:|---:|---:|---|---|---:|")

    tot_unopt = 0
    tot_opt = 0
    failures = 0

    for label, _ in build_bulky_prompts():
        nonce = uuid.uuid4().hex[:8]
        # Rebuild with unique nonce per preset so unoptimized & optimized compare apples-to-apples
        fresh_prompts = dict(build_bulky_prompts(nonce=nonce))
        messages = fresh_prompts[label]
        payload = {"model": model, "messages": messages, "max_tokens": 120}

        _, opt_preview = http_json(
            f"{base_url}/v1/optimize",
            method="POST",
            payload={"messages": messages},
            headers={"x-optimizer-mode": "balanced"},
        )
        applied = [r["pass"] for r in opt_preview.get("reports", []) if r.get("changed")]
        passes_str = ",".join(applied) if applied else "none"

        # 1. Unoptimized baseline (x-optimizer-mode: off forwards payload unchanged)
        t0 = time.perf_counter()
        s_off, r_off = http_json(
            f"{base_url}/v1/chat/completions",
            method="POST",
            payload=payload,
            headers={"x-provider-api-key": api_key, "x-optimizer-mode": "off"},
            timeout=90.0,
        )
        ms_off = int((time.perf_counter() - t0) * 1000)
        if s_off != 200:
            print(f"| {label} | ERR | ERR | - | - | {passes_str} | - | {ms_off} |")
            failures += 1
            continue
        unopt_prompt = int((r_off.get("usage") or {}).get("prompt_tokens") or 0)

        # 2. Optimized call (x-optimizer-mode: balanced)
        t1 = time.perf_counter()
        s_opt, r_opt = http_json(
            f"{base_url}/v1/chat/completions",
            method="POST",
            payload=payload,
            headers={"x-provider-api-key": api_key, "x-optimizer-mode": "balanced"},
            timeout=90.0,
        )
        ms_opt = int((time.perf_counter() - t1) * 1000)
        if s_opt != 200:
            print(f"| {label} | {unopt_prompt} | ERR | - | - | {passes_str} | - | {ms_opt} |")
            failures += 1
            continue
        opt_prompt = int((r_opt.get("usage") or {}).get("prompt_tokens") or 0)

        # 3. Repeated optimized call (cache-hit check only; NOT folded into compression savings)
        t2 = time.perf_counter()
        s_rep, r_rep = http_json(
            f"{base_url}/v1/chat/completions",
            method="POST",
            payload=payload,
            headers={"x-provider-api-key": api_key, "x-optimizer-mode": "balanced"},
            timeout=90.0,
        )
        ms_rep = int((time.perf_counter() - t2) * 1000)
        cache_hit_str = f"Yes ({ms_rep}ms)" if (s_rep == 200 and r_rep.get("cache_hit")) else "No"

        saved = unopt_prompt - opt_prompt
        pct = (saved / unopt_prompt * 100.0) if unopt_prompt else 0.0
        tot_unopt += unopt_prompt
        tot_opt += opt_prompt
        print(
            f"| {label} | {unopt_prompt} | {opt_prompt} | {saved} | {pct:.1f}% | "
            f"{passes_str} | {cache_hit_str} | {ms_opt} |"
        )

    if tot_unopt > 0:
        tot_saved = tot_unopt - tot_opt
        tot_pct = tot_saved / tot_unopt * 100.0
        print(
            f"| **TOTAL (3 distinct presets)** | **{tot_unopt}** | **{tot_opt}** | "
            f"**{tot_saved}** | **{tot_pct:.1f}%** | — | — | — |"
        )

    print(
        "\nScope note: n=3 synthetic bulky presets (CI Build Log, Multi-Turn Review, API Trace JSON). "
        "Compression savings compare single unoptimized vs. single optimized provider-reported prompt "
        "tokens; the repeated P9 cache-hit check is reported separately and excluded from TOTAL."
    )
    return 1 if failures else 0


def main() -> int:
    base_url = os.environ.get("DEPLOY_URL", DEFAULT_URL).rstrip("/")
    if len(sys.argv) > 1 and sys.argv[1].startswith("http"):
        base_url = sys.argv[1].rstrip("/")

    rc = run_key_free(base_url)
    test_key = os.environ.get("TEST_KEY", "").strip()
    if not test_key:
        return rc

    model = infer_model(test_key)
    rc |= run_actual_to_actual_benchmark(base_url, test_key, model)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
