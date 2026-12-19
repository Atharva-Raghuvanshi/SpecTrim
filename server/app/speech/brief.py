"""Glue between the lint result and the existing analyzer -> gate -> spec_writer pipeline.

The lint's clarifying questions (ordered by impact) become the session's
questions Q1..Qk. Once answered, the transcript and the answers are folded
into a resolved brief that is fed to the unchanged analyzer, classifier and
spec writer stages.
"""
from __future__ import annotations

from app.schemas.package import Assumption, Question
from app.speech.readiness import is_you_decide
from app.speech.schemas import LintQuestion, LintResult
from app.stages.question_gate import GateOutcome

LINT_CATEGORY = "lint"


def question_text(q: LintQuestion) -> str:
    return f"{q.question} Options: {' | '.join(q.options)}"


def asked_questions(lint: LintResult, max_questions: int) -> list[LintQuestion]:
    """The lint questions that become session questions (Q1.. in impact order)."""
    return lint.questions[:max_questions]


def gate_from_lint(lint: LintResult, max_questions: int) -> GateOutcome:
    """Lint questions become Q1..Qk; past the cap they become flagged, non-overridable assumptions
    exactly like the existing question gate's cap behaviour."""
    outcome = GateOutcome()
    for i, q in enumerate(lint.questions):
        if i < max_questions:
            outcome.questions.append(
                Question(id=f"Q{i + 1}", text=question_text(q), category=LINT_CATEGORY)
            )
        else:
            outcome.assumptions.append(
                Assumption(
                    id=f"A{i - max_questions + 1}",
                    text=question_text(q),
                    rationale="lint question but question cap reached; left open with a recommended default",
                    category="suppressed_blocking",
                    overridable=False,
                )
            )
    return outcome


def merge_gate(lint_gate: GateOutcome, analyzer_gate: GateOutcome) -> GateOutcome:
    """Continue the numbering after the lint round so analyzer-derived questions
    (a possible second round) never collide with the lint questions Q1..Qk."""
    q_offset, a_offset = len(lint_gate.questions), len(lint_gate.assumptions)
    return GateOutcome(
        questions=[
            *lint_gate.questions,
            *(
                q.model_copy(update={"id": f"Q{q_offset + i}"})
                for i, q in enumerate(analyzer_gate.questions, 1)
            ),
        ],
        assumptions=[
            *lint_gate.assumptions,
            *(
                a.model_copy(update={"id": f"A{a_offset + i}"})
                for i, a in enumerate(analyzer_gate.assumptions, 1)
            ),
        ],
    )


def build_brief(
    transcript: str,
    lint: LintResult,
    answers_by_id: dict[str, str],
    max_questions: int,
    change_request: str | None = None,
) -> str:
    """The resolved brief: transcript plus everything the clarifications settled.

    Findings a question covered count as resolved (also when delegated with
    "you decide"); the rest stay under "Still open" and are, per the original
    app's rule, never silently decided: the spec lists them as open items with a
    recommended default.
    """
    resolved_ids: set[str] = set()
    decisions: list[str] = []
    for i, q in enumerate(asked_questions(lint, max_questions), 1):
        answer = answers_by_id.get(f"Q{i}")
        if not answer:
            continue
        resolved_ids.update(q.relates_to)
        if is_you_decide(answer):
            decisions.append(
                f'- Delegated ("{q.question}"): the implementer decides; use a conservative, '
                "production-ready default and record it as an assumption."
            )
        else:
            decisions.append(f'- Decided ("{q.question}"): {answer}')

    open_contradictions = [c for c in lint.contradictions if c.id not in resolved_ids]
    open_decisions = [m for m in lint.missing_decisions if m.id not in resolved_ids]

    lines = [
        "The requirement below was dictated, transcribed and linted. Where the Clarifications",
        "disagree with the Transcript, the Clarifications win.",
        "",
        "## Summary",
        lint.summary or "- (none)",
        "",
        "## Constraints",
        *([f"- {c}" for c in lint.analysis.constraints] or ["- none"]),
        "",
        "## Requirements",
        *([f"- {r}" for r in lint.analysis.requirements] or ["- none"]),
        "",
        "## Clarifications",
        *(
            f'- Self-correction: "{sc.earlier_quote}" was superseded by "{sc.final_quote}". '
            f"{sc.resolution}"
            for sc in lint.self_corrections
        ),
        *decisions,
        *(["- none"] if not lint.self_corrections and not decisions else []),
        "",
        "Still open items are knowingly undecided: treat each as a defaultable open item with a",
        "recommended default, never as a blocking ambiguity.",
        "## Still open",
        *(
            f'- Contradiction ({c.severity}): "{c.quote_a}" conflicts with "{c.quote_b}". {c.why}'
            for c in open_contradictions
        ),
        *(f"- Undecided: {m.topic}. {m.why_it_matters}" for m in open_decisions),
        *(["- none"] if not open_contradictions and not open_decisions else []),
    ]
    if change_request:
        lines += ["", "## Revision request", change_request]
    lines += ["", "## Transcript", transcript]
    return "\n".join(lines)
