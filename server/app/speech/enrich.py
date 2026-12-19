"""Enrichment stages (ports of lib/spec.ts, lib/test-cases.ts, lib/diagrams.ts).

Each stage is one validated gateway call: an engineering spec in markdown from
the resolved brief, then BDD test cases and Mermaid diagrams from that spec.
Enrichment is best-effort: a permanent failure leaves the speech section
lighter and adds a validation warning instead of failing the session, while a
rate limit still propagates so the job is retried.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import TypeVar

from pydantic import ValidationError

from app.gateway.base import CompletionResult, Gateway, GatewayError, GatewayRateLimited
from app.gateway.repair import complete_validated
from app.pipeline.prompts import render
from app.schemas.package import MasterSpec, SpecPackage
from app.speech.build_pack import build_pack
from app.speech.readiness import calculate_readiness_score
from app.speech.schemas import (
    Diagrams,
    LintResult,
    SpeechSection,
    SpeechSpec,
    TestCase,
    TestCases,
    TestCasesEnvelope,
)

MAX_TEST_CASES = 12
T = TypeVar("T")

_FENCE_OPEN = re.compile(r"^```mermaid\s*", re.IGNORECASE)
_FENCE_ANY = re.compile(r"^```\s*")
_FENCE_CLOSE = re.compile(r"```$")
# Statements smashed onto one line, e.g. End1[""] Home --> ...
_SMASHED = re.compile(r"(\]|[\}\)])\s+([a-zA-Z0-9_-]+\s*-->)")
_EMPTY_NODE_FIXES = (
    (re.compile(r"([a-zA-Z0-9_-]+)\[\s*[\"']?\s*[\"']?\s*\]"), r'\1["End"]'),
    (re.compile(r"([a-zA-Z0-9_-]+)\(\s*[\"']?\s*[\"']?\s*\)"), r'\1("End")'),
    (re.compile(r"([a-zA-Z0-9_-]+)\{\s*[\"']?\s*[\"']?\s*\}"), r'\1{"End"}'),
)
# Array types such as string[] are invalid in an erDiagram.
_ER_ARRAY = re.compile(r"([a-zA-Z0-9_]+)\[\s*[\"']?.*?[\"']?\s*\]\s+([a-zA-Z0-9_]+)")
_ER_ARRAY_EMPTY = re.compile(r"([a-zA-Z0-9_]+)\[\]\s+([a-zA-Z0-9_]+)")


def _messages(stage: str, payload: str) -> list[dict[str, str]]:
    _, system = render(stage)
    return [{"role": "system", "content": system}, {"role": "user", "content": payload}]


def run_speech_spec(gateway: Gateway, brief: str) -> tuple[SpeechSpec, CompletionResult]:
    return complete_validated(
        gateway, "speech_spec", _messages("speech_spec", brief), SpeechSpec
    )


def run_test_cases(gateway: Gateway, spec_markdown: str) -> tuple[TestCases, CompletionResult]:
    envelope, result = complete_validated(
        gateway, "test_cases", _messages("test_cases", spec_markdown), TestCasesEnvelope
    )
    cases: list[TestCase] = []
    for item in envelope.test_cases:
        try:
            cases.append(TestCase.model_validate(item))
        except ValidationError:
            continue  # like the original: a malformed case is dropped, never fatal
    return TestCases(test_cases=cases[:MAX_TEST_CASES]), result


def run_diagrams(gateway: Gateway, spec_markdown: str) -> tuple[Diagrams, CompletionResult]:
    raw, result = complete_validated(
        gateway, "diagrams", _messages("diagrams", spec_markdown), Diagrams
    )
    return (
        Diagrams(
            flowchart=clean_flowchart(raw.flowchart) or raw.flowchart,
            er_diagram=clean_er_diagram(raw.er_diagram) or raw.er_diagram,
        ),
        result,
    )


def master_spec_markdown(master: MasterSpec) -> str:
    """Fallback engineering spec when the speech_spec stage fails: the master spec as markdown."""
    lines = [f"# {master.summary}", "", "## User flows", ""]
    lines += ([f"- {g}" for g in master.user_flows] or ["- (see summary)"]) + [""]
    lines += ["## Features", ""]
    for f in master.features:
        lines.append(f"### {f.id}: {f.title}")
        lines += [f"- [ ] {a}" for a in f.acceptance]
        lines.append("")
    if master.non_functional:
        lines += ["## Non-functional requirements", ""] + [f"- {n}" for n in master.non_functional]
        lines.append("")
    return "\n".join(lines)


def spec_source(master: MasterSpec, speech_spec: SpeechSpec | None) -> str:
    """What the test-case and diagram stages read: the engineering spec, else the master spec as markdown."""
    return speech_spec.spec_markdown if speech_spec else master_spec_markdown(master)


def assemble_section(
    lint: LintResult,
    master: MasterSpec,
    speech_spec: SpeechSpec | None,
    test_cases: list[TestCase],
    diagrams: Diagrams | None,
) -> SpeechSection:
    spec_markdown = spec_source(master, speech_spec)
    return SpeechSection(
        lint=lint,
        readiness_baseline=calculate_readiness_score(
            lint.contradictions, lint.missing_decisions
        ).baseline,
        spec_markdown=spec_markdown,
        answer_conflicts=speech_spec.answer_conflicts if speech_spec else [],
        test_cases=test_cases,
        diagrams=diagrams,
        build_pack=build_pack(spec_markdown, test_cases, diagrams),
    )


def _attempt(
    warnings: list[str],
    results: dict[str, CompletionResult],
    stage: str,
    fn: Callable[[], tuple[T, CompletionResult]],
) -> T | None:
    """One best-effort stage: permanent failures become warnings, rate limits propagate."""
    try:
        model, result = fn()
    except GatewayError as exc:
        if isinstance(exc, GatewayRateLimited):
            raise
        warnings.append(f"{stage} skipped: {str(exc)[:200]}")
        return None
    results[stage] = result
    return model


def enrich_speech(
    gateway: Gateway, brief: str, package: SpecPackage, lint: LintResult
) -> dict[str, CompletionResult]:
    """In-memory variant (CLI/evals): fill package.speech. Returns the stage results."""
    results: dict[str, CompletionResult] = {}
    warnings: list[str] = []
    speech_spec = _attempt(
        warnings, results, "speech_spec", lambda: run_speech_spec(gateway, brief)
    )
    source = spec_source(package.master_spec, speech_spec)
    tests = _attempt(warnings, results, "test_cases", lambda: run_test_cases(gateway, source))
    diagrams = _attempt(warnings, results, "diagrams", lambda: run_diagrams(gateway, source))
    package.speech = assemble_section(
        lint,
        package.master_spec,
        speech_spec,
        tests.test_cases if tests else [],
        diagrams,
    )
    package.validation.warnings.extend(warnings)
    return results


def _unfence(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```mermaid"):
        cleaned = _FENCE_OPEN.sub("", cleaned, count=1)
    elif cleaned.startswith("```"):
        cleaned = _FENCE_ANY.sub("", cleaned, count=1)
    if cleaned.endswith("```"):
        cleaned = _FENCE_CLOSE.sub("", cleaned)
    return cleaned.strip()


def clean_flowchart(raw: str) -> str:
    """Sanitize model Mermaid: split smashed statements, label empty nodes."""
    cleaned = _SMASHED.sub(r"\1\n  \2", _unfence(raw))
    for pattern, replacement in _EMPTY_NODE_FIXES:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def clean_er_diagram(raw: str) -> str:
    """Sanitize model Mermaid erDiagram: array types become *_array."""
    cleaned = _unfence(raw)
    cleaned = _ER_ARRAY.sub(r"\1_array \2", cleaned)
    return _ER_ARRAY_EMPTY.sub(r"\1_array \2", cleaned)
