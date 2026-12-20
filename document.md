# OptiSpec (Query Optimizer) — Plain-English Complete Guide

> **Who this guide is for:** Anyone who wants to understand how OptiSpec works from the ground up — no prior AI, proxy, or backend engineering experience required. Technical terms are explained in plain English the first time they appear. Exact file paths and function names appear in small subtle references like *(ref: `server/app/...`)* so developers can verify every single claim directly against the real code.

---

## 1. What OptiSpec Is (The Big Picture)

Think of OptiSpec like **a smart editor and a blueprint desk sharing one front office**:

- Every time an AI coding tool (like Cursor, Claude Code, or a custom app) sends a big message to an AI model, it pays in **tokens** — tiny chunks of text, roughly 4 characters each. Most real developer messages are packed with repetitive noise: hundreds of lines of "compiling... ok" build logs, old conversation turns that no longer matter, and color-code formatting characters meant only for human eyes.
- Sending all that clutter to an AI is like mailing a 40-page phone book every time you want to ask about one broken line. **OptiSpec sits in the middle as a smart mailroom**: it trims out the clutter while keeping every error message and important rule intact, remembers exact answers so repeat questions cost zero extra AI calls, and forwards the clean message to the AI you already pay for (or use on a free tier).

OptiSpec actually solves **two problems inside one service**:

1. **Token Optimization Proxy** — Sits between your AI tool and providers like Gemini, Groq, OpenAI, or Anthropic. It accepts drop-in requests at `/v1/chat/completions` (OpenAI format) and `/v1/messages` (Anthropic format), shrinks wasteful input using an ordered chain of cleanup rules ("passes"), checks an exact-match answer cache, records honest before-vs-after numbers, and **fails open** (if anything ever goes wrong, your original untouched message is sent through instead).
2. **Engineering Spec Agent** — Turns a rough product idea or dictated meeting transcript into a build-ready engineering package: a structured specification, clarifying questions (only when a choice genuinely cannot be guessed), an OpenAPI 3.1 API contract, role-tailored sub-specs, and — for longer descriptions/transcripts (`80+` characters) — a 12-section Markdown specification, BDD test cases, Mermaid flowcharts/ER diagrams, and copy-ready prompts ("build pack") for coding agents.

### Who Uses It?
- **Developers & coding agents** wanting fewer wasted prompt tokens on bulky tool outputs, logs, and long chats.
- **Builders & founders** wanting to turn rough notes or voice transcripts into structured specs, test cases, and diagrams before writing code.
- **Anyone evaluating it for free (₹0)** using the key-free `/v1/optimize` preview or their own Bring-Your-Own-Key (BYOK) free-tier API key.

### Honest Limits of v1.0
- **Single-region, free-tier deployment:** Hosted on Vercel Hobby + Neon Free Postgres. Vercel Hobby enforces a **4.5 MB** request body limit and a **300-second** maximum function duration *(ref: `vercel.json`)*.
- **No stored server API keys in live BYOK mode:** When `AUTH_MODE=byok` and `ALLOW_SERVER_KEY=false`, the server never stores or pays for AI calls. Callers bring their own key per request *(ref: `server/app/security.py`)*.
- **Small synthetic proxy benchmark:** Live proxy savings (`65.6%` actual-to-actual) were measured on **3 synthetic bulky presets** in a single run — short, clean prose prompts will compress much less.
- **No dollar-cost savings or automated quality-equivalence eval claimed yet:** Unless a provider reports a price, cost is shown honestly as `unpriced`.
- **Pass `P10` (prose compression) is intentionally unimplemented** in v1.0 because aggressive rewriting of prose needs dedicated quality evaluation first *(ref: `server/app/optimizer/chain.py`)*.
- **Full `E4b`, `E5` ablation, and `E3b` multi-file lift matrices** are marked `NOT MEASURED` in the ₹0 free-tier scope *(ref: `evals/REPORT.md`)*.

---

## 2. How All the Pieces Fit Together (Architecture)

OptiSpec has six main building blocks that cooperate cleanly:

1. **Browser UI** *(ref: `server/app/ui/index.html`, `app.js`, `styles.css`)* — Plain HTML, CSS, and vanilla JavaScript (no build step, hand-written SVG charts). Contains five tabs: **Overview**, **Try it**, **Specs**, **New spec**, and **Connect**.
2. **FastAPI Backend on Vercel** *(ref: `server/app/main.py`)* — The traffic controller that serves the UI at `/ui/`, the proxy at `/v1/*`, spec sessions at `/sessions/*`, transcript linting at `/speech/lint`, dashboard JSON at `/ui/api/*`, Prometheus metrics at `/metrics`, and health checks at `/healthz`.
3. **Neon PostgreSQL Database** *(ref: `server/app/storage/migrations/001_init.sql`–`007_byok_tenant.sql`)* — The filing cabinet that stores sessions, pipeline jobs, cached stage outputs, versioned specs, unanswered questions, event logs, `proxy_requests` (the savings ledger), `proxy_cache` (saved AI replies), and `daily_spend`.
4. **LiteLLM Gateway** *(ref: `server/app/gateway/litellm_gateway.py`, `proxy_gateway.py`)* — The **only** place in the entire codebase allowed to import a provider SDK (`litellm`). It talks to Gemini, Groq, OpenAI, or Anthropic, handles rate-limit (`429`) retries with exponential backoff, and extracts real token counts.
5. **BYOK Key Routing & Tenant Isolation** *(ref: `server/app/security.py`)* — Reads the caller's API key from request headers in memory, turns it into a one-way scrambled `tenant_id` (`tnt_<24 hex chars>`) using HMAC-SHA256 so each user only sees their own specs and cache, and throws the raw key away when the request ends.
6. **Streamable HTTP MCP Server** *(ref: `server/app/mcp_server.py`)* — Mounted at `/mcp` (also runnable locally over stdio). Lets MCP-compatible AI assistants call 7 OptiSpec tools directly (`create_spec`, `answer_questions`, `revise_spec`, `get_contract`, `diff_versions`, `get_context`, `savings_report`).

### End-to-End Request Flow

```mermaid
flowchart LR
    User["Browser UI / Coding Agent / MCP Client"] --> API["FastAPI Backend (Vercel)\nmain.py"]
    API --> Auth["BYOK Security Layer\nin-memory key + HMAC tenant_id\nsecurity.py"]
    Auth --> Proxy["Token Proxy (/v1/*)\nrouter.py"]
    Auth --> Spec["Spec Pipeline (/sessions/*)\norchestrator.py"]
    Auth --> MCP["MCP Server (/mcp)\nmcp_server.py"]

    Proxy --> Cache[("Neon Postgres\nproxy_cache & proxy_requests")]
    Proxy --> Chain["Optimizer Pass Chain\nP9 -> P4 -> P5 -> P2 -> P3 -> P10 -> P1 -> P7 -> P6\nchain.py"]
    Chain --> Guard["Validity Guard\nvalidate.py"]
    Guard --> GW["LiteLLM Gateway\nproxy_gateway.py"]

    Spec --> DB[("Neon Postgres\nsessions, stages, versions, events")]
    Spec --> GW

    MCP -. "in-process ASGI calls" .-> API
    GW --> LLM["AI Provider (BYOK)\nGemini / Groq / OpenAI / Anthropic"]
```

---

## 3. The Token Optimization Pipeline & Every Pass Explained

When a message arrives at `/v1/chat/completions` (or `/v1/messages`, which is translated into the same internal shape by `from_anthropic` in `server/app/optimizer/anthropic.py`), OptiSpec looks up a **policy** based on the `x-optimizer-mode` header *(ref: `server/app/optimizer/policy.py`)*.

### Optimizer Modes & Kill Switches

There are **4 modes** (default is `balanced`):

| Mode | What Runs |
| :--- | :--- |
| **`off`** | **Nothing changes.** Request is forwarded straight to the AI provider and logged as a passthrough baseline. |
| **`safe`** | Lossless/low-risk passes: `P9`, `P4`, `P7`. |
| **`balanced`** *(default)* | Adds conversation & coding passes: `P9`, `P4`, `P5`, `P2`, `P3`, `P7`, `P6`. |
| **`aggressive`** | Enables `P1` (message reordering) and unlocks `P10`'s mode slot (though `P10` is not implemented yet). |

Every single pass also has an **emergency kill switch** via environment variable `QO_PASS_P<N>=0` (for example, `QO_PASS_P4=0` turns off `P4` instantly without redeploying code). And callers can protect any exact text using `x-optimizer-protect: <substring1>,<substring2>`. The **last user message** (your actual current instruction) is *always* protected.

### Exact Execution Order

In `server/app/optimizer/chain.py`, `run_chain()` loops through this exact ordered list:

```text
P9 -> P4 -> P5 -> P2 -> P3 -> P10 -> P1 -> P7 -> P6
```

*(Note: `P9` is checked by the router **before** calling `run_chain()` so a cache hit returns immediately with 0 AI calls. Inside `run_chain()`, `P9` is listed first in `PASS_ORDER` and is not in `REGISTRY`, so `run_chain()` records it as skipped when called directly.)*

Two extra modules exist alongside the chain:
- **`P8` (Routing / Cascade)** in `server/app/optimizer/routing.py` — helper function `route()` used outside the proxy message chain.
- **`P11` (Budget Governor + Circuit Breakers)** in `server/app/optimizer/routing.py` — `BudgetGovernor` and `BreakerBoard` helper classes.

---

### Every Pass in Detail

#### 1. `P9` — Exact-Match Response Cache
*(ref: `server/app/optimizer/cache.py` — `ResponseCache`, `server/app/optimizer/passes.py` — `cache_key`)*
- **What messy problem it solves:** Asking the AI the exact same question twice wastes time and tokens waiting for an answer you already got. *Analogy:* Checking if a question is already answered on a sticky note by your desk before dialing an expert.
- **Exact method / algorithm:** Builds a canonical JSON blob containing namespace (`QO_CACHE_NS`, default `"v1"`), `tenant_id`, `model`, `cache_version`, `messages`, `tools`, `max_tokens`, `stop`, and `temperature`. Computes a **SHA-256 cryptographic hash** (a unique digital fingerprint) and looks it up in PostgreSQL table `proxy_cache`. On hit, returns the saved response immediately with `cache_hit: true` and **0 upstream LLM calls**. `invalidate_model()` deletes rows and increments the in-memory version counter so stale entries cannot be served.
- **Before → After:**
  - *Call #1:* `CI build log prompt` → cache MISS → calls Gemini (`~1,901 ms`) → saves reply in `proxy_cache`.
  - *Call #2:* exact same prompt → cache HIT → returns saved reply (`~799 ms`, **0 AI calls**).
- **When it runs / skips:** Runs in `safe`, `balanced`, and `aggressive` modes for **non-streaming** requests only. Skipped in `off` mode and when `stream: true`.

#### 2. `P4` — Tool & Log Output Compaction
*(ref: `server/app/optimizer/passes.py` — `p4_tool_output_compaction`)*
- **What messy problem it solves:** Command-line tools and APIs dump walls of color codes, repeated "compiling... ok" lines, and boilerplate logs — burying the 3 lines that actually explain a failure. *Analogy:* Using a highlighter to keep the top, bottom, and every red error line from a 100-page printout while tossing identical "all good" pages.
- **Exact method / algorithm:**
  1. Strips ANSI terminal color codes using regex `ANSI_RE` (`\x1b\[[0-9;]*[A-Za-z]`).
  2. If the tool message has **more than 40 lines**: keeps the **first 10 lines** (head), the **last 10 lines** (tail), and **every line matching `ERROR_LINES_ML`** (`error`, `ERROR`, `Error`, `failed`, `FAILED`, `Failure`, `Traceback`, `Exception`, `FATAL`, `panic`, or stack-trace `at ...(...:123)`), deduplicates while preserving order (`dict.fromkeys`), and appends `[N lines compacted]`.
  3. If **40 lines or fewer**: removes duplicate non-empty lines *except* error lines (those are always kept).
- **Before → After:**
  - *Before:* 88 lines with ANSI codes, 54 `INFO compiling module_X.py ... ok` lines, 4 error/traceback lines, 30 `WARN deprecation` lines.
  - *After:* ANSI stripped; first 10 + last 10 + the 4 error/traceback lines kept; appends `[64 lines compacted]`.
- **When it runs / skips:** Runs in `safe`, `balanced`, and `aggressive`. Only touches messages where `role == "tool"` and content is not protected and not the last user message.

#### 3. `P5` — Conversation History Compaction
*(ref: `server/app/optimizer/passes_c.py` — `p5_history_compaction`)*
- **What messy problem it solves:** Long back-and-forth chats re-send old filler replies over and over ("Sure, acknowledged note #2!"). *Analogy:* Keeping the meeting agenda, the last few minutes of chat, and every sentence that says "we decided" or "open bug", while setting aside older small talk.
- **Exact method / algorithm:** If there are `<= 6` messages, does nothing. Otherwise, keeps:
  1. All `system` messages,
  2. The **last user message**,
  3. The **last 4 messages** (`i >= len(messages) - 4`),
  4. Any older message whose text contains decision/error keywords (fast lowercase substring prefilter + regex `DECISION_MARKERS`: `decision`, `decided`, `we will`, `constraint`, `must`, `open error`, `failing`, `TODO`).
  Everything else is dropped.
- **Before → After:**
  - *Before:* 12 messages (system + 5 verbose review turn pairs + final user question).
  - *After:* System message + last 4 messages (plus any older message containing a decision/error keyword). Superseded filler turns dropped.
- **When it runs / skips:** Runs in `balanced` and `aggressive` only. Skipped in `off` and `safe`, or when `len(messages) <= 6`.

#### 4. `P2` — Spec-as-Context Substitution
*(ref: `server/app/optimizer/passes_c.py` — `p2_spec_as_context`)*
- **What messy problem it solves:** Agents often re-paste a massive raw product description on every request instead of only the slice relevant to their job. *Analogy:* Handing a plumber the plumbing page of a blueprint instead of the entire house binder.
- **Exact method / algorithm:** Looks for `role == "user"` messages containing `[IDEA]`. If a `spec_package` is provided and has a matching `sub_specs[role]` (default role `"backend"`), replaces `[IDEA]...` up to the next newline `[` marker (or end of string) with a compact summary: `[SPEC vN role] entities: ...; endpoints: ...`.
- **Before → After:**
  - *Before:* `[IDEA] Build a huge 400-word description of every feature, screen, and role...`
  - *After:* `[SPEC v2 backend] entities: Link, ClickEvent; endpoints: createLink, redirectLink`
- **When it runs / skips:** Mode floor is `balanced`. In the default HTTP proxy chain (which does not pass a `spec_package`), it cleanly skips with `"no spec"`.

#### 5. `P3` — Context Selection (BM25-lite File Ranking)
*(ref: `server/app/optimizer/passes_c.py` — `p3_context_selection`)*
- **What messy problem it solves:** Stuffing entire source files into every prompt explodes token counts. *Analogy:* Giving a librarian a shortlist of the 5 best book titles to pull instead of dumping the whole shelf on your desk.
- **Exact method / algorithm:** Extracts words of 3+ letters (`[a-zA-Z_]{3,}`) from the latest user message. Scores each file in `file_index` by adding `+1.5` for each exact whitespace-token match or `+0.5` for a substring match. Picks the **top 5 paths** and inserts a compact `system` hint: `"Relevant files (request contents via tool): path1, path2, ..."`. Never inlines full file contents.
- **Before → After:**
  - *Before:* No file hints (or whole-repo dump).
  - *After:* Adds 1 short system line listing up to 5 highest-scoring file paths.
- **When it runs / skips:** Mode floor is `balanced`. When called without a `file_index` (default HTTP proxy calls), it skips with `"no repo index"`.

#### 6. `P10` — Prose Compression *(Placeholder — Not Implemented)*
*(ref: `server/app/optimizer/chain.py` — `KNOWN_UNIMPLEMENTED = {"P10"}`)*
- **What it is:** Reserved slot for future aggressive prose rewriting. Intentionally **not implemented** in v1.0 because summarizing ordinary human prose risks changing subtle meaning without an automated quality evaluation first.
- **When it runs / skips:** Always skipped with `"mode or kill switch"` (`off`/`safe`/`balanced`) or `"not implemented in this release"` (`aggressive`).

#### 7. `P1` — Cache-Aware Prefix Assembly
*(ref: `server/app/optimizer/passes.py` — `p1_cache_aware_assembly`, `_units`)*
- **What messy problem it solves:** AI providers give faster/cheaper prefix matching when the unchanging part of a prompt stays byte-for-byte identical at the start. *Analogy:* Always putting the standard letter header first and the new postscript last.
- **Exact method / algorithm:** Groups messages into **atomic units** so an `assistant` message with `tool_calls` stays glued to every `tool` reply immediately following it (never breaking tool pairing!). Places `system` units first, older context in the middle, and the unit containing the latest `user` message at the very end. Also exposes `canonical_prefix_bytes()` for deterministic JSON prefix serialization.
- **Before → After:**
  - *Before:* `[user_old, system, assistant+tool_call, tool_result, user_latest, assistant_note]`
  - *After:* `[system, user_old, assistant+tool_call, tool_result, assistant_note, user_latest]`
- **When it runs / skips:** **Aggressive mode only** (`PASS_MODE_FLOOR["P1"] = "aggressive"`). Kept off in `safe` and `balanced` because reordering can confuse older proxies/tool-call expectations.

#### 8. `P7` — Output Controls & No-Preamble Style Line
*(ref: `server/app/optimizer/passes.py` — `p7_output_controls`)*
- **What messy problem it solves:** AI models love wasting output tokens on filler ("Sure! I'd be happy to help. First, let's review your plan...") and sometimes run longer than needed. *Analogy:* Adding "Just give me the answer, no small talk" at the top of a memo.
- **Exact method / algorithm:** If `stage_cfg` supplies `max_tokens` or `stop` sequences for `metadata.optimizer_stage` (and the request doesn't already set them), injects them. Always ensures the system message includes `"Respond directly: no preamble, no restating the plan."` (prepending it to the first `system` message, or inserting a new `system` message at index 0 if none exists).
- **Before → After:**
  - *Before:* `{"role": "system", "content": "You are a concise DevOps assistant."}`
  - *After:* `{"role": "system", "content": "Respond directly: no preamble, no restating the plan.\nYou are a concise DevOps assistant."}`
- **When it runs / skips:** Runs in `safe`, `balanced`, and `aggressive`. Skipped in `off`.

#### 9. `P6` — Edit-Format Enforcement (Search/Replace Blocks)
*(ref: `server/app/optimizer/passes_c.py` — `p6_edit_format_enforcement`)*
- **What messy problem it solves:** When changing 3 lines in a 300-line file, AI models often print all 300 lines back — wasting time and output tokens. *Analogy:* Saying "tell me which sentence to swap" instead of retyping the whole chapter.
- **Exact method / algorithm:** Scans prior `assistant` messages (never the last user message). If one contains a code fence (```` ``` ````) **and** more than `threshold_lines` (**40 newlines**) and isn't protected, appends a rejection marker telling the model to use `SEARCH/REPLACE` blocks instead. Also inserts a concise `system` instruction right before the last user message showing the `<<<<<<< SEARCH / ======= / >>>>>>> REPLACE` format.
- **Before → After:**
  - *Before:* No edit-format guardrail (and huge whole-file code fences go unchallenged).
  - *After:* Injects the `SEARCH/REPLACE` system instruction before the latest user message (and tags any >40-line prior whole-file rewrite).
- **When it runs / skips:** Runs in `balanced` and `aggressive`. Skipped in `off` and `safe`.

*(Note: Notice that `P7` and `P6` actually add a few short instruction tokens on the input side in order to cut bloated AI output tokens and prevent whole-file rewrites — so on short prompts with little clutter, total input tokens can stay similar or rise slightly unless `P4`/`P5` trim more than `P7`/`P6` add.)*

---

### Companion Helper Mechanisms (`P8` & `P11`)
*(ref: `server/app/optimizer/routing.py`)*
- **`P8` — Cheap-First Routing Cascade (`route()`):** Chooses `CHEAP` model (default `groq/openai/gpt-oss-20b`, env `QO_ROUTER_CHEAP_MODEL`) unless the conversation mentions hard-task words (`architect`, `migrat`, `security`, `payment`, `concurr`, `race`, `schema design`, `refactor`) or a validation/build failure (`schema validation failed`, `lint failed`, `build failed`, `test(s) failed`), in which case it escalates to `STRONG` (default `groq/openai/gpt-oss-120b`, env `QO_ROUTER_STRONG_MODEL`).
- **`P11` — Budget Governor & Per-Pass Circuit Breakers (`BudgetGovernor`, `BreakerBoard`):**
  - `BudgetGovernor` tracks session spend (default cap `$0.50`). Once spend hits **80%** (`0.8 * session_budget_usd`), it switches into **degraded mode** (downgrading `STRONG` requests to `CHEAP` rather than abruptly refusing work) until it reaches 100%.
  - `PassBreaker` watches failures inside a **60-second sliding window**. After **3 failures**, it trips open to temporarily bypass that pass, then enters a half-open retry after 60 seconds.

---

## 4. How the Spec-Generation Pipeline Works (Step by Step)

When you click **New spec** and describe what you want to build (or paste a meeting transcript), OptiSpec drives the session through a strict **state machine** *(ref: `server/app/pipeline/states.py`)*:

```text
queued -> analyzing -> awaiting_user (optional) -> analyzing -> drafting -> validating -> ready
                                                                                          |
                                                                      revising <----------+
```
*(Any non-terminal state can also move to `failed` or `cancelled`, and `validating` can loop back to `drafting` if needed.)*

### Every Stage in Order
*(ref: `server/app/pipeline/orchestrator.py`)*

1. **Transcript / Idea Input & Optional Pre-Lint** *(ref: `server/app/speech/lint.py`, `readiness.py`)*
   - If the text is **80–12,000 characters** (the UI automatically sets `input_type="transcript"` at `80+` chars), it unlocks the full speech-to-spec pipeline!
   - Optional pre-lint (`POST /speech/lint`) highlights constraint cues (`must`, `never`, `offline`, `no login`, etc.) and self-correction cues (`actually wait`, `scratch that`, `instead`) and scores **Spec Readiness (0–100)**:
     - High-severity contradiction: **−15 pts**
     - Medium-severity contradiction: **−8 pts**
     - Missing decision: **−4 pts**
     - Answering a linked question reduces its penalty to **0**; picking *"You decide (use the conservative default)"* cuts it in half (**0.5**).
2. **Lint Stage (`lint`)** *(transcript sessions only)*
   - Finds contradictions (with verbatim `quote_a` / `quote_b`), self-corrections (`earlier_quote` superseded by `final_quote`), missing decisions, and clarifying questions.
   - If there are questions, the session pauses in **`awaiting_user`**.
3. **Single-Round Question Gate & Smart Defaults** *(ref: `server/app/stages/question_gate.py`, `server/app/speech/brief.py`)*
   - In `New spec`, the UI passes `single_round_questions: true` (capping the round at **5 questions**; default backend cap is **3**).
   - You can pick suggested options, type a short answer, or click **Skip & use smart defaults** (which fills unanswered questions with `"You decide (use the conservative default)"`).
   - In single-round mode, the pipeline **never pauses a second time** — any extra ambiguities raised later are converted into explicit, visible `Assumptions`.
4. **Resolved Brief Assembly (`build_brief`)** *(ref: `server/app/speech/brief.py`)*
   - Merges the original transcript, self-corrections, and your answers (answers **strictly overwrite** the transcript where they disagree). Uncovered items go under **`## Still open`** with a recommended default instead of being silently guessed.
5. **Analyzer (`analyzer`)** *(ref: `server/app/stages/analyzer.py`)*
   - Reads the idea or resolved brief and lists structured requirements and ambiguities.
6. **Classifier (`classifier`)** *(ref: `server/app/stages/classifier.py`)*
   - Labels each ambiguity as either **`blocking`** (genuinely cannot be guessed safely) or **`defaultable`** (safe to pick a standard default), with a confidence score (`0.0`–`1.0`).
7. **Deterministic Question Gate (`run_question_gate`)** *(ref: `server/app/stages/question_gate.py` — pure code, zero LLM)*
   - Sorts blocking items by highest confidence first. Anything over the question cap becomes a flagged `suppressed_blocking` assumption instead of nagging the user. Defaultable items always become overridable assumptions.
8. **Spec Writer (`spec_writer`)** *(ref: `server/app/stages/spec_writer.py`)*
   - Produces the structured `MasterSpec` (summary, user flows, features with acceptance criteria, non-functional requirements).
9. **API Contract (`contract`)** *(ref: `server/app/stages/contract.py`)*
   - Generates a versioned **OpenAPI 3.1** specification describing every HTTP endpoint and schema.
10. **Decomposer (`decomposer`)** *(ref: `server/app/stages/decomposer.py`)*
    - Splits the master spec into role-tailored `sub_specs` (so a backend agent only reads backend entities/endpoints and a frontend agent only reads pages/flows).
11. **Deterministic Validators** *(ref: `server/app/validators/openapi_lint.py`, `consistency.py`)*
    - Checks OpenAPI validity and cross-checks consistency across the spec package.
12. **Enrichment Stages (Transcript / 80+ Char Sessions Only)** *(ref: `server/app/speech/enrich.py`, `build_pack.py`)*
    - **`speech_spec`:** Writes the full **12-section Markdown Engineering Specification** (`Overview`, `Goals`, `Non-goals`, `Users`, `Core features`, `Data and storage`, `Screens and flows`, `Rules and edge cases`, `Assumptions`, `Open Items`, `Decisions log`, and `Acceptance checklist` with `- [ ]` boxes) plus checks for any `answer_conflicts`.
    - **`test_cases`:** Generates up to **12 BDD test cases** (`Given / When / Then`). Malformed individual items are safely dropped instead of crashing the session.
    - **`diagrams`:** Generates a Mermaid **flowchart** and **ER diagram**, then runs deterministic cleanup (`clean_flowchart` splits smashed single-line statements and fills empty node labels; `clean_er_diagram` converts invalid array syntax like `string[]` into `string_array`).
    - **`build_pack`:** Pure code (zero LLM) that packages the spec, tests, and diagrams into ready-to-paste prompts tailored for **Antigravity**, **Cursor**, and **Claude Code**.
    - Enrichment is **best-effort**: if one enrichment call fails permanently, OptiSpec keeps going and adds a validation warning note instead of losing the whole spec (rate-limit errors still propagate for retry).
13. **Revisions & Diffing (`revising`)** *(ref: `server/app/stages/revision.py`, `server/app/diffing/diff.py`)*
    - Submitting a `change_request` or `failure_report` via `POST /sessions/{id}/revisions` creates `v2`, `v3`, etc., computes a structured diff from the previous version, and flags **breaking changes**.

### Live Progress Streaming (SSE) & Serverless Resume
*(ref: `server/app/api_sse.py`, `server/app/pipeline/hashing.py`, `server/app/main.py`)*

- **Server-Sent Events (SSE):** The UI subscribes to `GET /sessions/{id}/events` *(using `fetch()` streaming with headers when a BYOK key is active, or native `EventSource` otherwise)*. Every **0.5 seconds** the server polls the `events` table in Postgres and pushes new events (`session_created`, `lint_completed`, `state_changed`, `answers_received`, `version_created`), sending a `: heartbeat` comment every **15 seconds** so proxies keep the connection alive. Reconnecting with `Last-Event-ID` replays missed events from where you left off.
- **Serverless Mode (`SERVERLESS_PIPELINE=true` or `VERCEL=1`):** Free serverless platforms like Vercel don't run a permanent background worker process. So when the client opens the SSE stream, FastAPI runs the pipeline job right inside that request (`asyncio.create_task(_run_serverless())`), flushing events to Postgres as it goes *(ref: `server/app/main.py`)*.
- **Stage Hashing & Crash-Safe Resume:** Every stage computes a SHA-256 `input_hash` covering `hash_version` (`"h1"`), `stage_key`, `prompt_version`, `model`, `config_version`, upstream stage hashes, and payload *(ref: `server/app/pipeline/hashing.py`)*. If a stage already finished (`status = 'done'`) with the exact same hash, **`run_stage()` skips re-calling the AI and reuses the saved Postgres output** — so resuming after an interruption never repeats paid work.

---

## 5. Algorithms, Safeguards & Engineering Mechanics Under the Hood

Here are the real engineering mechanisms protecting accuracy, reliability, and safety:

1. **`chars/4` Estimation vs. Real Provider Tokenization** *(ref: `server/app/optimizer/passes.py` — `_est_tokens`)*
   - Before calling an AI, OptiSpec estimates tokens deterministically as `max(1, len(text) // 4)` (labelled `_est` everywhere).
   - **Why estimates differ from real counts:** Ordinary English prose averages ~4 characters per token, whereas structured JSON, UUIDs, timestamps, punctuation, and ANSI escape codes split into *more* tokens (denser tokenization) — or occasionally fewer depending on the model's tokenizer. That's why OptiSpec records the **provider-reported** `prompt_tokens_actual` alongside `tokens_baseline_est` in Postgres.

2. **Validity Guard & Automatic Rollback** *(ref: `server/app/optimizer/validate.py`, `chain.py`, `router.py`)*
   - Think of it like a spell-checker on outgoing messages. Before the chain runs, `validate_internal()` checks every message: non-empty list, valid role (`system`/`user`/`assistant`/`tool`), non-empty content for system/user/tool, every `tool` message's `tool_call_id` matching the immediately preceding `assistant` message's `tool_calls`.
   - After **every single pass**, the guard runs again. If a pass broke structure, **that pass is reverted**, stamped with `invalid_after_pass: true`, the chain stops, and the proxy **forwards the original unmodified request** instead of failing your app.
   - If the *original* request was already invalid, no passes run at all (`invalid_original`).

3. **Router-Level Fail-Open** *(ref: `server/app/optimizer/router.py`)*
   - Even if the guard passes, if calling the AI with the *optimized* payload throws an exception, the router automatically retries once with the **original untouched request** and counts it as a passthrough.

4. **BYOK Key-Prefix Provider Detection & Error Redaction** *(ref: `server/app/security.py`, `server/app/ui/app.js`)*
   - Recognizes provider formats automatically from the key prefix so users don't have to guess model names:
     - `AQ.` or `AIza` → **Gemini** (`gemini/gemini-3.5-flash-lite`)
     - `gsk_` → **Groq** (`groq/llama-3.1-8b-instant`)
     - `sk-ant-` → **Anthropic** (`anthropic/claude-3-5-haiku-latest`)
     - `sk-` → **OpenAI** (`openai/gpt-4o-mini`)
   - Unknown key prefixes without an explicit `x-model` header are rejected cleanly with HTTP `400`.
   - `redact_secrets()` scrubs `Bearer ...`, `api_key=...`, and raw key prefixes (`AIza...`, `AQ....`, `sk-ant-...`, `sk-...`, `gsk_...`) out of errors and logs before anything leaves the server. `friendly_upstream_error()` replaces confusing auth stack traces with a plain message.

5. **Added Latency `p50` / `p95` Calculation** *(ref: `server/app/optimizer/cache.py` — `SavingsLedger.series` & `summary`)*
   - **p50 (median):** Half of requests had less proxy overhead than this; half had more.
   - **p95:** 95% of requests were faster than this — useful for spotting rare slowdowns instead of hiding them in an average.
   - Calculated directly in PostgreSQL using `percentile_cont(0.5)` and `percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)` over **added proxy overhead** (policy + cache lookup + pass chain, excluding upstream AI generation time).

6. **`insights_cache` Keying & Invalidation** *(ref: `server/app/ui_api.py` — `daily_insights`)*
   - The **Daily insight** card caches its summary in memory (`app.state.insights_cache`) keyed by `(tenant_id, today_date, range, demo_flag, request_count)`.
   - Notice **`request_count` is part of the key**: as soon as new traffic arrives (or the day changes, or you switch `1h`/`24h`/`7d`), the cache key changes automatically so stale summaries are never shown.

7. **XSS-Safe Markdown & Mermaid Rendering** *(ref: `server/app/ui/app.js`)*
   - LLM output is treated as untrusted. `renderMarkdownToDom()` builds real DOM nodes via `document.createElement` and `textContent` (never unsafe `innerHTML` injection).
   - Mermaid renders with `securityLevel: "strict"`, `htmlLabels: false`, and `flowchart: { htmlLabels: false }` so text stays native SVG `<text>` instead of embedded HTML.
   - Before attaching the SVG to the page, `sanitizeMermaidSvg()` parses it with `DOMParser`, strips any `<script>`, `<foreignObject>`, `<iframe>`, `<object>`, or `<embed>` tags, removes all `on*` event attributes and `javascript:` links, and explicitly preserves crisp SVG text attributes.

8. **Rate Limiting & Daily Spend Cap** *(ref: `server/app/security.py`)*
   - `SlidingWindowRateLimiter` tracks request timestamps per IP in a 60-second rolling deque (default **30 req/min**, returning HTTP `429`).
   - `enforce_daily_spend()` checks per-tenant daily spend in Postgres (returning HTTP `402` if exceeded).

9. **Retry with Exponential Backoff & Jitter** *(ref: `server/app/gateway/litellm_gateway.py`)*
   - On HTTP `429` rate limits, retries up to **4 extra times** (5 total calls) waiting `0.5s * 2^attempt + random(0, 0.5s)`, then tries the configured `fallback_model` if no explicit `model_override` was requested.

10. **Spec Validation & JSON Repair** *(ref: `server/app/gateway/repair.py`)*
    - Structured pipeline stages use `complete_validated()` to parse and validate AI outputs against strict Pydantic schemas (catching malformed JSON cleanly).

---

## 6. How Metrics & Honest Accounting Work

OptiSpec separates **estimates**, **real provider counts**, and **cache reuse** so numbers are never inflated.

### Reading the Overview Funnel
*(ref: `server/app/optimizer/cache.py` — `SavingsLedger.summary`, `server/app/ui/app.js` — `renderFunnel`)*

- **Baseline est.:** Estimated prompt tokens of your *original* message (`chars/4` of serialized JSON).
- **After passes:** `Baseline est. - pass_tokens_saved_est` (what compaction passes trimmed).
- **Actual prompt:** Real `prompt_tokens` reported back by the AI provider (input only — *not* mixed with output tokens!).
- **Cached reads:** Baseline-estimated prompt tokens served by `P9` exact-match cache hits.

Below the funnel, total estimated delta splits cleanly into three parts that always add up:

```text
Total est saved = (P9 cache est saved) + (Compaction passes est saved) + (Tokenizer/residual)
```

- **`P9 cache est saved`:** Prompt tokens avoided because an exact duplicate hit `proxy_cache`.
- **`Passes`:** Prompt tokens trimmed by active passes like `P4` or `P5`.
- **`Tokenizer/residual`:** The gap between our `chars/4` JSON estimate and the AI provider's real tokenizer count (plus small additions from `P7`/`P6` instructions).
- **`Actual prompt (<total> tot)`** *(in Recent requests)*: Shows the provider's input-only prompt tokens prominently, with total tokens (`input + output`) muted in parentheses so **Saved %** always compares apples to apples (prompt vs. prompt).

### Why a Negative Residual on Raw `mode=off` Runs Proves Honesty
When you send a raw JSON-heavy message with **`x-optimizer-mode: off`**, zero passes run — yet `Baseline est.` (`chars/4`) might say `1,576` tokens while Gemini's real tokenizer reports `3,093` prompt tokens. That gives a **negative** delta (`-1,517` tokens / negative residual). Instead of hiding or clamping negative numbers to `0`, OptiSpec displays them honestly — proving the ledger is measuring real differences instead of faking savings!

---

### Verified 2026-12-20 Benchmark Results
*(Exact match with [`README.md`](README.md), [`evals/results/proxy_proof_20261220.json`](evals/results/proxy_proof_20261220.json), and `scripts/demo_proof.py`)*

Target: `https://spectrim1010.vercel.app` · Model: `gemini/gemini-3.5-flash-lite` · Date: `2026-12-20`

#### 1. Live Actual-to-Actual Benchmark (Provider-Reported Prompt Tokens)

Each preset uses a fresh nonce: 1 unoptimized call (`mode=off`), 1 optimized call (`mode=balanced`), and 1 separate repeated optimized call to verify `P9` full-response caching (`0` upstream AI calls on hit).

| Preset | Unopt Prompt | Opt Prompt | Saved | % Saved | Passes Applied | P9 Cache-Hit Check* | Optimized Call RTT |
| :--- | ---: | ---: | ---: | ---: | :--- | :--- | ---: |
| 1. CI Build Log | 2,202 | 551 | 1,651 | 75.0% | `P4, P7, P6` | Yes (799 ms) | 1,901 ms |
| 2. Multi-Turn Review | 747 | 282 | 465 | 62.2% | `P5, P7, P6` | Yes (769 ms) | 1,405 ms |
| 3. API Trace JSON | 3,093 | 1,245 | 1,848 | 59.7% | `P4, P7, P6` | Yes (903 ms) | 27,501 ms |
| **TOTAL (3 distinct presets)** | **6,042** | **2,078** | **3,964** | **65.6%** | `P4–P7` | — | — |

*\*The repeated `P9` cache-hit check is excluded from `TOTAL` so cache reuse is not conflated with compaction. End-to-end RTT includes network latency to Vercel, Neon lookup, and upstream Gemini generation (the `27,501 ms` spike on Preset 3 reflects upstream/network latency, not compaction overhead).*

#### 2. Deterministic Key-Free Proof (`POST /v1/optimize`, 0 LLM Calls)

| Preset | Before (est) | After (est) | Saved (est) | % Saved | Passes Applied |
| :--- | ---: | ---: | ---: | ---: | :--- |
| 1. CI Build Log | 1,609 | 472 | 1,137 | 70.7% | `P4, P7, P6` |
| 2. Multi-Turn Review | 912 | 324 | 588 | 64.5% | `P5, P7, P6` |
| 3. API Trace JSON | 1,576 | 714 | 862 | 54.7% | `P4, P7, P6` |
| **TOTAL** | **4,097** | **1,510** | **2,587** | **63.1%** | `P4–P7` |

**Honest scope note:** `n = 3` synthetic bulky presets (CI build logs, multi-turn code review, JSON API traces), single run. Compaction ratios on short, clean prose prompts will be lower. Automated answer-quality equivalence evaluations and dollar-cost savings are not yet claimed.

---

## 7. Security, Privacy & ₹0 Hosting Design

OptiSpec is designed so you can safely test it with zero infrastructure spend and zero stored API keys:

- **Keys stay strictly in memory per request:** In `AUTH_MODE=byok` with `ALLOW_SERVER_KEY=false`, the browser keeps your key only inside tab-scoped **`sessionStorage`** (cleared when you close the tab). On the server, `resolve_byok_context()` passes it straight into the gateway call without ever mutating `os.environ` or writing it to PostgreSQL *(ref: `server/app/security.py`)*. For serverless SSE spec runs, `app.state.ephemeral_keys` holds it temporarily in memory and explicitly pops/deletes it in a `finally:` block once the run completes *(ref: `server/app/main.py`)*.
- **Isolated tenants without user accounts:** Each key is hashed with `HMAC-SHA256(SERVER_TENANT_SALT, api_key)` into `tnt_<24 hex>`. Two different users never see each other's specs, caches, or ledger metrics *(ref: `007_byok_tenant.sql`)*.
- **Automatic secret redaction:** `redact_secrets()` and `redact_headers()` strip `Authorization`, `x-api-key`, `x-provider-api-key`, and raw key prefixes before errors reach logs or responses.
- **No unsafe HTML/SVG injection:** All rendered spec markdown uses safe DOM APIs (`createElement` + `textContent`). Mermaid SVGs run with `securityLevel: "strict"`, `htmlLabels: false`, and pass through `sanitizeMermaidSvg()`.
- **Key-free dry runs:** `POST /v1/optimize` runs the deterministic pass chain with **0 AI calls** and **no API key needed**, letting anyone verify compaction math safely.
- **MCP DNS-rebinding protection:** `build_transport_security()` enforces `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` (auto-adding `VERCEL_PROJECT_PRODUCTION_URL` and `VERCEL_URL` on Vercel) *(ref: `server/app/mcp_server.py`)*.
- **₹0 Hosting Stack:**
  - **Vercel Hobby** runs the FastAPI app + static UI + Streamable HTTP `/mcp` as a single serverless function (`maxDuration: 300`, excluding tests/evals/docs to keep bundles small via `vercel.json`).
  - **Neon Free PostgreSQL** stores all persistent data via the `-pooler` connection string (migrations run once offline against the direct DSN with `RUN_MIGRATIONS_ON_STARTUP=false`).
  - **BYOK AI Providers** (such as Gemini free tier) keep server AI bill at **₹0**.

---

## 8. Two Full Mini Walkthroughs (From Click to Result)

### Story A: A Bloated CI Build Log Hits `/v1/chat/completions` Twice

1. **Request #1 (Cache Miss):** A developer sends a CI build tool output (88 lines full of green ANSI codes, 54 `compiling... ok` lines, 4 red error/traceback lines, and 30 warnings) with `x-optimizer-mode: balanced` and their Gemini BYOK key.
2. **Auth & Tenant Check:** `resolve_byok_context()` reads the key in memory, computes `tenant_id = tnt_...`, and verifies the key starts with a recognized prefix (`AQ.` / `AIza`).
3. **P9 Cache Lookup:** `cache_key()` hashes `(ns, tenant_id, model, version, messages, ...)` and queries `proxy_cache`. **Miss!**
4. **Optimizer Chain Runs:**
   - `P4` strips ANSI color codes, keeps the first 10 lines, last 10 lines, and all 4 error/traceback lines, collapsing 64 noisy lines into `[64 lines compacted]`.
   - `P5` sees fewer than 7 messages, so it skips. `P2` and `P3` skip (no spec/repo index). `P10` and `P1` skip.
   - `P7` prepends `"Respond directly: no preamble, no restating the plan."` to the system prompt.
   - `P6` adds the `SEARCH/REPLACE` edit guardrail before the final user message.
5. **Validity Guard:** `validate_internal()` confirms every role, content field, and `tool_call_id` pair is intact.
6. **Upstream AI Call:** `proxy_gateway.raw_completion()` sends the clean prompt to Gemini. Gemini reports **551 prompt tokens** (down from **2,202** unoptimized — **75.0% saved!**).
7. **Save & Log:** The reply is stored in `proxy_cache`, and one row is inserted into `proxy_requests` with `tokens_baseline_est`, `prompt_tokens_actual=551`, `pass_reports`, `cache_hit=false`, and added proxy overhead ms.
8. **Request #2 (Instant Cache Hit):** The exact same request arrives again. `P9` finds the exact SHA-256 fingerprint in `proxy_cache`, returns the saved reply in **~799 ms** with `cache_hit: true` and **0 AI calls**, and logs the hit separately in the ledger.

### Story B: A Rough Concert-Ticketing Description Becomes a 12-Section Spec

1. **Describe:** On **New spec**, you paste an 80+ character description: *"Build a concert-ticketing app with event listings, seat holds for 10 minutes, QR code tickets, no guest checkout, and organizer sales reports. Actually wait — allow guest email lookup for ticket downloads."*
2. **Start Session:** Clicking **Generate specification** sends `POST /sessions` with `input_type="transcript"` and `single_round_questions=true`, returning a session ID (`201 Created`) and opening the SSE stream (`GET /sessions/{id}/events`).
3. **Step `1 Describe` → `2 Quick Questions`:** The `lint` stage spots the self-correction (guest lookup) and a missing decision (payment/refund policy), generates up to 5 concise questions, and pauses in `awaiting_user`. Step `1 Describe` shows a green **`✓`**.
4. **Answer or Skip:** You pick option chips (or click **Skip & use smart defaults**) → `POST /sessions/{id}/answers`.
5. **Step `3 Your Spec`:** `build_brief()` merges your answers with the transcript. The pipeline runs `analyzer` → `classifier` → `question_gate` → `spec_writer` → `contract` (OpenAPI 3.1) → `decomposer` (sub-specs) → validators → `speech_spec` (12-section Markdown) → `test_cases` (up to 12 BDD tests) → `diagrams` (cleaned flowchart + ER diagram) → `build_pack` (Antigravity/Cursor/Claude prompts).
6. **Persist & View:** Every stage saves its `input_hash` + output to Postgres. When `version_created` fires on SSE, the UI opens the **Specs** viewer automatically showing the **Specification** (with `ON THIS PAGE` sidebar on desktop), **Test cases**, **Diagrams**, **Build pack**, **Contract**, **Sub-specs**, **Assumptions**, and **Master spec**.

---

## 9. Plain-English Glossary & Codebase Map

### Glossary (Beginner-Friendly)

| Term | Plain-English Meaning |
| :--- | :--- |
| **API** | A structured doorway allowing two programs to talk over the internet using standard requests and responses. |
| **Token** | A small chunk of text an AI model reads or writes — roughly 4 English characters (though code/JSON often splits into more). |
| **Proxy** | A middleman server that receives your request, optionally cleans or caches it, and forwards it to the real destination. |
| **Hash** | A fixed-length digital fingerprint (like SHA-256) computed from data; changing even one letter produces a completely different hash. |
| **Cache Hit** | Finding an exact pre-saved answer in storage so you return it immediately without calling the AI again. |
| **Passthrough** | Sending the user's original message untouched (either because mode is `off` or as a safety fallback). |
| **Latency p95** | The speed that 95 out of 100 requests beat — a realistic measure of worst-case everyday slowdowns. |
| **SSE** | *Server-Sent Events*: a one-way live stream letting the server push step-by-step progress updates to your browser. |
| **MCP** | *Model Context Protocol*: a standard way for AI editors/agents (Cursor, Claude) to discover and call external tools. |
| **BYOK** | *Bring Your Own Key*: users supply their own AI provider API key per request so the host never stores or pays for keys. |
| **Serverless** | Cloud hosting that wakes up code only when a request arrives instead of running a 24/7 idle computer. |
| **Tokenizer** | The AI provider's specific dictionary rulebook for chopping text into numeric tokens. |
| **Schema** | A strict blueprint describing which fields, types, and formats are allowed inside a JSON message or database table. |
| **OpenAPI** | An industry-standard YAML/JSON file describing every endpoint, parameter, and response of a web API. |
| **Mermaid** | A simple text format that turns lines like `A --> B` into clean flowcharts and database ER diagrams. |

### Codebase Map

| Path | Responsibility |
| :--- | :--- |
| `server/app/main.py` | FastAPI app entrypoint, middleware, `/sessions/*`, `/speech/lint`, `/healthz`, `/metrics`, static UI & `/mcp` mounts. |
| `server/app/ui_api.py` | Read-only dashboard APIs under `/ui/api/*`, daily insights cache, grounded `/ask`, and `/benchmarks`. |
| `server/app/api_sse.py` | SSE live event stream with `Last-Event-ID` replay, heartbeats, and serverless runner integration. |
| `server/app/security.py` | BYOK header parsing, HMAC `tenant_id` derivation, prefix detection, secret redaction, rate limiter, spend cap. |
| `server/app/settings.py` | Environment-driven configuration (`Settings`). |
| `server/app/mcp_server.py` | 7 MCP tools over Streamable HTTP (`/mcp`) or stdio, with DNS-rebinding host/origin protection. |
| `server/app/optimizer/` | `policy.py`, `chain.py`, `passes.py` (`P4`/`P1`/`P7`/`cache_key`), `passes_c.py` (`P5`/`P6`/`P3`/`P2`), `cache.py` (`P9` & `SavingsLedger`), `validate.py`, `router.py`, `routing.py` (`P8`/`P11`), `anthropic.py`. |
| `server/app/pipeline/` | `states.py` (state machine), `orchestrator.py` (runner & resume), `hashing.py` (`input_hash`), `prompts.py`. |
| `server/app/stages/` | `analyzer.py`, `classifier.py`, `question_gate.py`, `spec_writer.py`, `contract.py`, `decomposer.py`, `revision.py`. |
| `server/app/speech/` | `lint.py`, `readiness.py`, `brief.py`, `enrich.py`, `build_pack.py`, `schemas.py`, `validate.py`. |
| `server/app/gateway/` | `base.py`, `config.py`, `litellm_gateway.py`, `proxy_gateway.py`, `repair.py`, `fake.py` (only place `litellm` is imported). |
| `server/app/validators/` | `openapi_lint.py` and `consistency.py`. |
| `server/app/storage/` | `db.py`, `migrate.py`, `repos.py`, and SQL migrations `001_init.sql` through `007_byok_tenant.sql`. |
| `server/app/ui/` | `index.html`, `app.js`, `styles.css` (vanilla JS glassmorphic UI, hand-written SVG charts, safe Mermaid rendering). |
| `server/app/benchmarks/` | Bundled `proxy_proof_20261220.json` served when `evals/` is excluded by Vercel. |
| `evals/results/` | Canonical benchmark JSON outputs (including `proxy_proof_20261220.json`). |
| `prompts/` | Versioned Markdown system prompts (`<stage>/vN.md`) included in stage input hashes. |
| `scripts/demo_proof.py` | Reproducible key-free and live actual-to-actual 3-preset proof script. |
| `scripts/smoke_deploy.sh` | Automated live deployment smoke check (no keys required). |
