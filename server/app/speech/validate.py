"""Quote verification and finding validation (port of lib/validate.ts).

The lint model's output is untrusted. Every quote must be a verbatim substring
of the transcript (max 25 words) or its finding is dropped, and a contradiction
that merely restates a self-correction is dropped deterministically: the later
statement won, so it is not a conflict. Questions may only relate to findings
that survived.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.speech.schemas import (
    Contradiction,
    LintAnalysis,
    LintQuestion,
    LintResult,
    MissingDecision,
    SelfCorrection,
)

MAX_QUOTE_WORDS = 25
MAX_QUESTIONS = 5
SEVERITIES = ("high", "medium")
_WHITESPACE = re.compile(r"\s+")


def normalize_text(text: Any) -> str:
    """Lowercase; punctuation and symbols become spaces; whitespace collapses."""
    if not isinstance(text, str) or not text:
        return ""
    unpunctuated = "".join(
        " " if unicodedata.category(ch)[0] in "PS" else ch for ch in text.lower()
    )
    return _WHITESPACE.sub(" ", unpunctuated).strip()


def verify_quote(quote: Any, normalized_transcript: str) -> bool:
    """True when the quote is 1-25 words and appears verbatim (normalized) in the transcript."""
    if not isinstance(quote, str) or not quote.strip():
        return False
    if len(quote.strip().split()) > MAX_QUOTE_WORDS:
        return False
    normalized_quote = normalize_text(quote)
    return bool(normalized_quote) and normalized_quote in normalized_transcript


@dataclass
class ValidationOutput:
    validated: LintResult
    everything_dropped: bool
    raw_finding_count: int
    dropped_self_corrections: int
    dropped_contradictions: int


def _items(raw: dict[str, Any], key: str) -> list[Any]:
    value = raw.get(key)
    return value if isinstance(value, list) else []


def _text(value: Any) -> str | None:
    """A non-empty trimmed string, else None."""
    return value.strip() if isinstance(value, str) and value.strip() else None


def _overlaps(a: str, b: str) -> bool:
    return a == b or a in b or b in a


def _strings(raw: dict[str, Any], key: str) -> list[str]:
    return [s for s in (_text(v) for v in _items(raw, key)) if s]


def validate_lint_result(raw: Any, transcript: str) -> ValidationOutput:
    normalized_transcript = normalize_text(transcript)
    raw = raw if isinstance(raw, dict) else {}

    # 1. Self-corrections: both quotes must appear verbatim.
    self_corrections: list[SelfCorrection] = []
    dropped_self_corrections = 0
    for item in _items(raw, "self_corrections"):
        item = item if isinstance(item, dict) else {}
        item_id = _text(item.get("id"))
        earlier, final = _text(item.get("earlier_quote")), _text(item.get("final_quote"))
        resolution = _text(item.get("resolution"))
        if (
            item_id and earlier and final and resolution
            and verify_quote(earlier, normalized_transcript)
            and verify_quote(final, normalized_transcript)
        ):
            self_corrections.append(
                SelfCorrection(
                    id=item_id, earlier_quote=earlier, final_quote=final, resolution=resolution
                )
            )
        else:
            dropped_self_corrections += 1

    # 2. Contradictions: both quotes verbatim, severity high|medium.
    verified: list[Contradiction] = []
    dropped_contradictions = 0
    for item in _items(raw, "contradictions"):
        item = item if isinstance(item, dict) else {}
        item_id = _text(item.get("id"))
        quote_a, quote_b = _text(item.get("quote_a")), _text(item.get("quote_b"))
        why, severity = _text(item.get("why")), item.get("severity")
        if (
            item_id and quote_a and quote_b and why and severity in SEVERITIES
            and verify_quote(quote_a, normalized_transcript)
            and verify_quote(quote_b, normalized_transcript)
        ):
            verified.append(
                Contradiction(
                    id=item_id, severity=severity, quote_a=quote_a, quote_b=quote_b, why=why
                )
            )
        else:
            dropped_contradictions += 1

    # 3. A contradiction that restates a self-correction is not a conflict.
    contradictions: list[Contradiction] = []
    for c in verified:
        norm_a, norm_b = normalize_text(c.quote_a), normalize_text(c.quote_b)
        superseded = False
        for sc in self_corrections:
            earlier, final = normalize_text(sc.earlier_quote), normalize_text(sc.final_quote)
            restates_earlier = bool(earlier) and (
                _overlaps(norm_a, earlier) or _overlaps(norm_b, earlier)
            )
            restates_pair = bool(earlier and final) and (
                (norm_a == earlier and norm_b == final) or (norm_a == final and norm_b == earlier)
            )
            if restates_earlier or restates_pair:
                superseded = True
                break
        if superseded:
            dropped_contradictions += 1
        else:
            contradictions.append(c)

    # 4. Missing decisions carry no quotes; require id, topic and why.
    missing_decisions: list[MissingDecision] = []
    for item in _items(raw, "missing_decisions"):
        item = item if isinstance(item, dict) else {}
        item_id, topic = _text(item.get("id")), _text(item.get("topic"))
        why = _text(item.get("why_it_matters"))
        if item_id and topic and why:
            missing_decisions.append(MissingDecision(id=item_id, topic=topic, why_it_matters=why))

    allowed_ids = {c.id for c in contradictions} | {m.id for m in missing_decisions}

    # 5. Questions: 2-3 options, tied to at least one surviving finding.
    questions: list[LintQuestion] = []
    for item in _items(raw, "questions"):
        item = item if isinstance(item, dict) else {}
        item_id, question = _text(item.get("id")), _text(item.get("question"))
        if not item_id or not question:
            continue
        options = _strings(item, "options")[:3]
        relates_to = [r for r in _items(item, "relates_to") if isinstance(r, str) and r in allowed_ids]
        if len(options) < 2 or not relates_to:
            continue
        questions.append(
            LintQuestion(id=item_id, question=question, relates_to=relates_to, options=options)
        )

    raw_analysis = raw.get("analysis")
    analysis = raw_analysis if isinstance(raw_analysis, dict) else {}
    raw_finding_count = (
        len(_items(raw, "self_corrections"))
        + len(_items(raw, "contradictions"))
        + len(_items(raw, "missing_decisions"))
    )
    valid_count = len(self_corrections) + len(contradictions) + len(missing_decisions)
    return ValidationOutput(
        validated=LintResult(
            summary=_text(raw.get("summary")) or "",
            analysis=LintAnalysis(
                constraints=_strings(analysis, "constraints"),
                requirements=_strings(analysis, "requirements"),
            ),
            self_corrections=self_corrections,
            contradictions=contradictions,
            missing_decisions=missing_decisions,
            questions=questions[:MAX_QUESTIONS],
        ),
        everything_dropped=valid_count == 0,
        raw_finding_count=raw_finding_count,
        dropped_self_corrections=dropped_self_corrections,
        dropped_contradictions=dropped_contradictions,
    )
