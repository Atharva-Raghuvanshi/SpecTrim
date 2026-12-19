"""Agent-ready prompts from a finished package (port of components/BuildPack.tsx). Pure code, no LLM."""
from __future__ import annotations

from app.speech.schemas import Diagrams, TestCase

HEADER_TEXT = (
    "Build this application exactly as specified below. Do not add features that are not in the spec. "
    "For every item under Open items, use its recommended default. Do not ask questions. "
    "Treat the Acceptance checklist as the definition of done.\n\n"
)
AGENT_INSTRUCTIONS = {
    "antigravity": "# Antigravity Workspace Instruction\n\n",
    "cursor": "# Cursor Rules / System Instruction\n\n",
    "claude": "# Claude Code Instruction\n\n",
}


def build_pack(
    spec_markdown: str,
    test_cases: list[TestCase] | None = None,
    diagrams: Diagrams | None = None,
) -> dict[str, str]:
    """One prompt per coding agent: instruction header, spec, BDD tests, diagrams."""
    parts = [spec_markdown.rstrip()]
    if test_cases:
        lines = ["", "## BDD test cases", ""]
        for t in test_cases:
            lines += [
                f"### {t.id}: {t.title}",
                f"- Given: {t.given}",
                f"- When: {t.when}",
                f"- Then: {t.then}",
                "",
            ]
        parts.append("\n".join(lines).rstrip())
    if diagrams and diagrams.flowchart:
        parts.append(f"## Flowchart\n\n```mermaid\n{diagrams.flowchart}\n```")
    if diagrams and diagrams.er_diagram:
        parts.append(f"## Entity relationship diagram\n\n```mermaid\n{diagrams.er_diagram}\n```")
    body = "\n\n".join(parts) + "\n"
    return {agent: f"{prefix}{HEADER_TEXT}{body}" for agent, prefix in AGENT_INSTRUCTIONS.items()}
