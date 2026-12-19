"""Spec-readiness heuristic (port of lib/readiness.ts). Pure code, no LLM.

Penalties: high contradiction 15, medium contradiction 8, missing decision 4.
A finding's penalty is scaled by how many of its tied questions are answered
(answered 0, "you decide" 0.5, unanswered 1), so the gauge moves as the user
answers the clarifying questions.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

from app.speech.schemas import Contradiction, LintQuestion, MissingDecision

PENALTY_HIGH = 15
PENALTY_MEDIUM = 8
PENALTY_MISSING = 4
# Answer text that delegates the decision to the implementer (conservative default).
YOU_DECIDE_ANSWER = "You decide (use the conservative default)"


def is_you_decide(answer: str | None) -> bool:
    return answer is not None and answer.strip().casefold() == YOU_DECIDE_ANSWER.casefold()


@dataclass(frozen=True)
class ReadinessScore:
    baseline: int
    current: int


def calculate_readiness_score(
    contradictions: Iterable[Contradiction] = (),
    missing_decisions: Iterable[MissingDecision] = (),
    questions: Iterable[LintQuestion] = (),
    answers: dict[str, str | None] | None = None,
) -> ReadinessScore:
    contradictions = list(contradictions)
    missing_decisions = list(missing_decisions)
    questions = list(questions)
    answers = answers or {}

    def penalty_of(c: Contradiction) -> int:
        return PENALTY_HIGH if c.severity == "high" else PENALTY_MEDIUM

    def unanswered_factor(finding_id: str) -> float:
        tied = [q for q in questions if finding_id in q.relates_to]
        if not tied:
            return 1.0
        total = 0.0
        for q in tied:
            answer = answers.get(q.id)
            if is_you_decide(answer):
                total += 0.5
            elif answer and answer.strip():
                total += 0.0
            else:
                total += 1.0
        return total / len(tied)

    baseline_penalty = sum(penalty_of(c) for c in contradictions)
    baseline_penalty += len(missing_decisions) * PENALTY_MISSING
    penalty = sum(penalty_of(c) * unanswered_factor(c.id) for c in contradictions)
    penalty += sum(PENALTY_MISSING * unanswered_factor(m.id) for m in missing_decisions)
    # JS Math.round (half up), then clamp to 0..100
    current = int(math.floor(max(0.0, min(100.0, 100 - penalty)) + 0.5))
    return ReadinessScore(baseline=max(0, 100 - baseline_penalty), current=current)
