"""Schemas for the speech-to-spec stages (port of lib/types.ts and lib/schema.ts).

Self-contained on purpose: app.schemas.package imports SpeechSection from here.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    """Same contract as app.schemas.package.Strict, declared here to avoid an import cycle."""

    model_config = ConfigDict(extra="forbid")


class Tolerant(BaseModel):
    """Model output envelope: unknown keys are ignored instead of failing the stage."""

    model_config = ConfigDict(extra="ignore")


class SelfCorrection(Strict):
    id: str = Field(min_length=1)
    earlier_quote: str = Field(min_length=1)
    final_quote: str = Field(min_length=1)
    resolution: str = Field(min_length=1)


class Contradiction(Strict):
    id: str = Field(min_length=1)
    severity: Literal["high", "medium"]
    quote_a: str = Field(min_length=1)
    quote_b: str = Field(min_length=1)
    why: str = Field(min_length=1)


class MissingDecision(Strict):
    id: str = Field(min_length=1)
    topic: str = Field(min_length=1)
    why_it_matters: str = Field(min_length=1)


class LintQuestion(Strict):
    id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    relates_to: list[str] = Field(min_length=1)
    options: list[str] = Field(min_length=2, max_length=3)


class LintAnalysis(Strict):
    constraints: list[str] = []
    requirements: list[str] = []


class LintResult(Strict):
    """Validated lint output: every quote is a verbatim substring of the transcript."""

    summary: str = ""
    analysis: LintAnalysis = Field(default_factory=LintAnalysis)
    self_corrections: list[SelfCorrection] = []
    contradictions: list[Contradiction] = []
    missing_decisions: list[MissingDecision] = []
    questions: list[LintQuestion] = []


class AnswerConflict(Tolerant):
    question_ids: list[str] = []
    description: str = ""
    suggested_fix: str = ""


class SpeechSpec(Tolerant):
    spec_markdown: str = Field(min_length=1)
    answer_conflicts: list[AnswerConflict] = []


class TestCase(Tolerant):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    given: str = Field(min_length=1)
    when: str = Field(min_length=1)
    then: str = Field(min_length=1)
    related_checklist_item: str = Field(min_length=1)


class TestCasesEnvelope(Tolerant):
    test_cases: list[dict[str, Any]]


class TestCases(Tolerant):
    """The validated cases (malformed ones dropped, capped at 12)."""

    test_cases: list[TestCase] = []


class Diagrams(Tolerant):
    flowchart: str = Field(min_length=1)
    er_diagram: str = Field(min_length=1)


class SpeechSection(Strict):
    """What the speech-to-spec port adds to a SpecPackage (transcript sessions only)."""

    lint: LintResult
    readiness_baseline: int = Field(ge=0, le=100)
    spec_markdown: str = ""
    answer_conflicts: list[AnswerConflict] = []
    test_cases: list[TestCase] = []
    diagrams: Diagrams | None = None
    build_pack: dict[str, str] = Field(default_factory=dict)
