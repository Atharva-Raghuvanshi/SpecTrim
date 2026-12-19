"""WP13 PART 2: QuotaTracker key normalization, merged-total stop, 429-daily handling."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evals.quota import (  # noqa: E402
    QuotaTracker,
    _merge_split_keys,
    is_daily_limit_error,
    normalize_key,
)


def tracker(tmp_path: Path, seed: dict | None = None) -> QuotaTracker:
    t = QuotaTracker(quota_file=tmp_path / "quota.json")
    if seed:
        t.data = seed
        t._save()
        t.data = t._load()
    return t


def test_normalize_key_strips_provider_prefixes() -> None:
    assert normalize_key("groq/openai/gpt-oss-20b") == "openai/gpt-oss-20b"
    assert normalize_key("openai/gpt-oss-20b") == "openai/gpt-oss-20b"
    assert normalize_key("groq/qwen/qwen3.8-27b") == "qwen/qwen3.8-27b"
    assert normalize_key("qwen/qwen3.8-27b") == "qwen/qwen3.8-27b"


def test_normalized_keys_share_one_counter(tmp_path: Path) -> None:
    t = tracker(tmp_path)
    t.record_usage("groq/openai/gpt-oss-20b", 1000)
    t.record_usage("openai/gpt-oss-20b", 500)
    d = json.loads((tmp_path / "quota.json").read_text(encoding="utf-8"))
    assert d["models"]["openai/gpt-oss-20b"]["tokens_today"] == 1500
    assert "groq/openai/gpt-oss-20b" not in d["models"]


def test_check_tpd_allows_below_threshold(tmp_path: Path) -> None:
    t = tracker(tmp_path)
    t.record_usage("openai/gpt-oss-20b", 10000)
    assert t.check_tpd("groq/openai/gpt-oss-20b", 5000) is True


def test_daily_limit_429_marks_exhausted(tmp_path: Path) -> None:
    t = tracker(tmp_path)
    t.mark_daily_exhausted("groq/qwen/qwen3.8-27b")
    assert t.is_exhausted("qwen/qwen3.8-27b") is True  # normalized
    assert t.check_tpd("qwen/qwen3.8-27b", 1) is False


def test_daily_limit_message_detection() -> None:
    assert is_daily_limit_error("Rate limit reached for model on tokens per day (TPD)")
    assert is_daily_limit_error("Limit 1000 requests per day (RPD) exceeded")
    assert not is_daily_limit_error("Rate limit reached: tokens per minute (TPM)")
    assert not is_daily_limit_error("server overloaded")




def test_probe_clears_exhaustion_on_success(tmp_path: Path, monkeypatch) -> None:
    t = tracker(tmp_path)
    t.mark_daily_exhausted("qwen/qwen3.8-27b")

    import httpx as _httpx

    class FakeResp:
        status_code = 200
        headers = {}
        text = "{}"

    monkeypatch.setattr(_httpx, "post", lambda *a, **k: FakeResp())
    monkeypatch.setattr(t, "exhausted_until", {})  # allow immediate probe
    # bypass the hourly throttle by pre-dating
    import time

    t.exhausted_until["qwen/qwen3.8-27b"] = time.time() - 7200
    assert t.probe("qwen/qwen3.8-27b") is True
    assert not t.is_exhausted("qwen/qwen3.8-27b")


def test_probe_hourly_throttle(tmp_path: Path, monkeypatch) -> None:
    t = tracker(tmp_path)
    t.mark_daily_exhausted("qwen/qwen3.8-27b")
    calls = {"n": 0}

    import httpx as _httpx

    def fake_post(*a, **k):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        raise AssertionError("probe should be throttled")

    monkeypatch.setattr(_httpx, "post", fake_post)
    assert t.probe("qwen/qwen3.8-27b") is False  # throttled: no HTTP call
    assert calls["n"] == 0


def test_merge_sums_split_counters_not_max(tmp_path: Path) -> None:
    """WP14: the split keys recorded DIFFERENT calls, so the merge must SUM.
    (40,771 + 162,261 = 203,032 for openai/gpt-oss-20b on 2026-11-14.)"""
    data = {"date_utc": "2026-11-14", "models": {
        "openai/gpt-oss-20b": {"tokens_today": 40771, "requests_today": 34},
        "groq/openai/gpt-oss-20b": {"tokens_today": 162261, "requests_today": 66},
    }}
    _merge_split_keys(data)
    merged = data["models"]["openai/gpt-oss-20b"]
    assert merged["tokens_today"] == 40771 + 162261
    assert merged["requests_today"] == 34 + 66


def test_merged_sum_exceeds_tpd_stops(tmp_path: Path) -> None:
    t = tracker(tmp_path)
    t.record_usage("groq/openai/gpt-oss-20b", 162261)
    t.record_usage("openai/gpt-oss-20b", 40771)  # same model, other code path
    assert t.check_tpd("openai/gpt-oss-20b", 0) is False  # 203K > 170K stop


def test_no_double_recording_for_one_call(tmp_path: Path) -> None:
    """A call is recorded exactly once by its own code path: recording the same
    call under both key spellings is a caller bug the tracker cannot dedupe —
    document via this guard test (two records = two calls counted)."""
    t = tracker(tmp_path)
    t.record_usage("groq/openai/gpt-oss-20b", 100)
    t.record_usage("openai/gpt-oss-20b", 100)
    assert t.check_tpd("openai/gpt-oss-20b", 0) is True  # 200 tok: two calls counted
    d = json.loads((tmp_path / "quota.json").read_text(encoding="utf-8"))
    assert d["models"]["openai/gpt-oss-20b"]["tokens_today"] == 200


def test_headers_are_tpm_only_never_used_for_tpd(tmp_path: Path) -> None:
    """Groq x-ratelimit-* headers expose the 8K per-minute window: feeding them
    into the DAILY check would undercount (7927 remaining == 73 used)."""
    t = tracker(tmp_path)
    t.record_usage("openai/gpt-oss-20b", 190000)
    t.read_headers("openai/gpt-oss-20b", {
        "x-ratelimit-remaining-tokens": "7927",
        "x-ratelimit-limit-tokens": "8000",
    })
    # despite the header saying "7927 remaining", the local daily sum rules
    assert t.check_tpd("openai/gpt-oss-20b", 0) is False


def test_gemini_free_tier_uses_rpd_cap_not_groq_tpd(tmp_path: Path) -> None:
    from evals.quota import GEMINI_RPD_THRESHOLD

    t = tracker(tmp_path)
    # 300K tokens over 100 requests: exceeds Groq 170K TPD, but well under Gemini 450 RPD
    t.record_usage("gemini/gemini-3.5-flash-lite", 300_000)
    assert t.check_tpd("gemini/gemini-3.5-flash-lite", 5_000) is True
    # Reaching Gemini RPD threshold stops cleanly (and gemini/ + bare ID share one counter)
    assert normalize_key("gemini/gemini-3.5-flash-lite") == "gemini-3.5-flash-lite"
    d = json.loads((tmp_path / "quota.json").read_text(encoding="utf-8"))
    d["models"]["gemini-3.5-flash-lite"]["requests_today"] = GEMINI_RPD_THRESHOLD
    t.data = d
    t._save()
    assert t.check_tpd("gemini/gemini-3.5-flash-lite", 1) is False


def test_runner_stops_cleanly_on_daily_429_and_saves_progress(tmp_path: Path, monkeypatch) -> None:
    from app.gateway.base import GatewayRateLimited

    import evals.runner as runner

    out_file = tmp_path / "e1_e2_gemini_lite.json"
    quota_file = tmp_path / "quota.json"
    calls = {"n": 0}

    def fake_analyzer(gw, idea):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] >= 2:
            exc = GatewayRateLimited("rate limited after 7 attempts on gemini/gemini-3.5-flash-lite")
            exc.__cause__ = RuntimeError("429 Quota exceeded: requests per day (RPD)")
            raise exc
        from types import SimpleNamespace

        usage = SimpleNamespace(total_tokens=100)
        return (
            SimpleNamespace(),
            SimpleNamespace(model="gemini/gemini-3.5-flash-lite", usage=usage, cost_usd=0.0),
        )

    def fake_classifier(gw, analysis):  # type: ignore[no-untyped-def]
        from types import SimpleNamespace

        usage = SimpleNamespace(total_tokens=50)
        return (
            SimpleNamespace(labels=[]),
            SimpleNamespace(model="gemini/gemini-3.5-flash-lite", usage=usage, cost_usd=0.0),
        )

    def fake_gate(analysis, labels, max_questions=3):  # type: ignore[no-untyped-def]
        from types import SimpleNamespace

        return SimpleNamespace(questions=[])

    def fake_pipeline(gw, sid, idea, answers=None, max_questions=3):  # type: ignore[no-untyped-def]
        from types import SimpleNamespace

        pkg = SimpleNamespace(
            validation=SimpleNamespace(schema_ok=True, openapi_lint_ok=True, consistency_ok=True, warnings=[])
        )
        res = SimpleNamespace(
            model="gemini/gemini-3.5-flash-lite",
            usage=SimpleNamespace(total_tokens=200),
            cost_usd=0.0,
        )
        return pkg, SimpleNamespace(results={"spec_writer": res})

    monkeypatch.setenv("ACTIVE_CONFIG", "gemini_free")
    monkeypatch.setattr(runner, "QuotaTracker", lambda: QuotaTracker(quota_file=quota_file))
    monkeypatch.setattr(runner, "run_analyzer", fake_analyzer)
    monkeypatch.setattr(runner, "run_classifier", fake_classifier)
    monkeypatch.setattr(runner, "run_question_gate", fake_gate)
    monkeypatch.setattr(runner, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "runner",
            "--prompts",
            "3",
            "--pace-s",
            "0",
            "--call-pace-s",
            "0",
            "--output",
            str(out_file),
        ],
    )

    assert runner.main() == 0
    saved = json.loads(out_file.read_text(encoding="utf-8"))
    assert saved["active_config"] == "gemini_free"
    assert saved["primary_model"] == "gemini/gemini-3.5-flash-lite"
    assert saved["completed"] == 1
    assert saved["infra_aborted"] == 1
    assert saved["ran"] == 2  # stopped cleanly after daily 429; did NOT attempt P03
    assert saved["per_prompt"][0]["stamp"]["content"]
