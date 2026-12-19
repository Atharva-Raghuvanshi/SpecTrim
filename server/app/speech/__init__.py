"""Speech-to-spec port of github.com/bitmorphic/speech-to-spec (MIT).

A dictated requirement arrives as a pasted transcript. The lint stage finds
self-corrections, contradictions and missing decisions in the speaker's own
words and asks clarifying questions; the answers then drive the existing
analyzer -> gate -> spec_writer pipeline through a resolved brief, and the
package is enriched with an engineering spec, BDD test cases and Mermaid diagrams.

Adapted from the original TypeScript (lib/validate.ts, lib/llm.ts, lib/spec.ts,
lib/test-cases.ts, lib/diagrams.ts, lib/readiness.ts, components/BuildPack.tsx)
to this project's Gateway boundary: every LLM call goes through the gateway.
"""
