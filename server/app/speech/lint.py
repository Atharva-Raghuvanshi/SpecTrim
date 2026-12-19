"""Transcript lint stage (port of lib/llm.ts).

Finds self-corrections, contradictions, missing decisions and clarifying
questions in a dictated transcript. Retries once when the reply is unusable.
A transcript the model twice reports as clean is accepted as clean; a reply
whose findings all fail quote verification twice is a permanent GatewayError.
Never logs transcripts.
"""
from __future__ import annotations

import json
from typing import Any

from app.gateway.base import CompletionResult, Gateway, GatewayError
from app.gateway.repair import extract_json
from app.pipeline.prompts import render
from app.speech.schemas import LintResult
from app.speech.validate import ValidationOutput, validate_lint_result

# Same bounds as the original app's INVALID_TRANSCRIPT rule.
MIN_TRANSCRIPT_CHARS = 80
MAX_TRANSCRIPT_CHARS = 12_000

NOT_JSON_REPAIR = (
    "Your previous reply was not a valid JSON object. Reply again with STRICT JSON only "
    "(no prose, no code fences) in the required shape."
)
NO_FINDINGS_REPAIR = (
    "Your previous reply listed no findings. Reply again: list the constraints and requirements, "
    "4 to 6 missing decisions where they apply, and 3 to 5 questions tied to them."
)
DROPPED_REPAIR = (
    "Your previous reply contained no usable findings: quotes failed verification. Reply again. "
    "Every quote must be copied exactly from the transcript (at most 25 words), and each "
    "question must relate to a finding whose quotes are verbatim."
)


def transcript_problem(text: str) -> str | None:
    """Why a transcript is not acceptable, or None when it is."""
    length = len(text.strip())
    if length < MIN_TRANSCRIPT_CHARS:
        return f"transcript must be at least {MIN_TRANSCRIPT_CHARS} characters (got {length})"
    if length > MAX_TRANSCRIPT_CHARS:
        return f"transcript must be at most {MAX_TRANSCRIPT_CHARS} characters (got {length})"
    return None


def lint_messages(transcript: str) -> list[dict[str, str]]:
    _, system = render("lint")
    return [{"role": "system", "content": system}, {"role": "user", "content": transcript}]


def lint_transcript(gateway: Gateway, transcript: str) -> tuple[LintResult, CompletionResult]:
    messages = lint_messages(transcript)
    result: CompletionResult | None = None
    outcome: ValidationOutput | None = None
    for attempt in range(2):
        result = gateway.complete("lint", messages)
        try:
            raw: Any = extract_json(result.text)
        except json.JSONDecodeError:
            raw = None
        if not isinstance(raw, dict):
            feedback = NOT_JSON_REPAIR
        else:
            outcome = validate_lint_result(raw, transcript)
            if not outcome.everything_dropped:
                return outcome.validated, result
            feedback = NO_FINDINGS_REPAIR if outcome.raw_finding_count == 0 else DROPPED_REPAIR
        if attempt == 0:
            messages = messages + [
                {"role": "assistant", "content": result.text},
                {"role": "user", "content": feedback},
            ]
    assert result is not None
    if outcome is not None and outcome.raw_finding_count == 0:
        return outcome.validated, result  # clean transcript: nothing to flag, twice
    raise GatewayError("permanent: lint quotes failed verification against the transcript after retry")
