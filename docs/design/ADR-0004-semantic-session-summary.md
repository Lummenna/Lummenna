# ADR-0004: Semantic Session Summary (MA-S3)

- **Status:** Accepted — **implemented** (Community, shipped 2026-12-10)
- **Date:** 2026-12-10
- **Implements:** `docs/MULTI-AGENT-PLAN.md`, phase MA-S3
- **Supersedes:** none
- **Related:** ADR-0002 (MA-S session persistence); ADR-0003 (MA-S2 autonomous checkpoint — this ADR's extractive counterpart); MA-6 (relevance routing — where per-agent semantic routing belongs)
- **Code:** `lummenna/sessions.py` (`session_focus_vector`, `build_semantic_digest`, `checkpoint_semantic`), `lummenna/api/server.py` (`POST /v1/sessions/{id}/summarize`), `lummenna/integrations/mcp_server.py` (`lummenna_session_summarize`), `lummenna/cli/main.py` (`lummenna session summarize`)
- **Tests:** `tests/test_agent_sessions.py` (`TestSemanticDigest`), `tests/test_sessions_api.py`, `tests/test_mcp_integration.py`

---

## Context

MA-S2 gave sessions a summary, but the summary it writes is **chronological**: the
newest N turns. That is a reasonable default for continuity and it is cheap, but
it answers the wrong question once a session runs long. An agent that spent forty
turns on pricing and finished with three turns about lunch gets a summary about
lunch. The field whose entire purpose is "what was this session about" ends up
describing whatever was said last.

The requirement is therefore precise: **the session summary should be influenced
by semantic understanding of the conversation**, not only by its recency.

The obvious instruments are an embedding model or an LLM, and they are not
interchangeable here:

- An **embedding model** maps text to a vector. It can rank, select, and
  centre; it cannot write prose. It therefore changes *which* turns represent
  the session, while every quoted line stays verbatim text the agent wrote.
- An **LLM** generates text. It can produce a genuinely abstractive summary —
  and in doing so makes a *claim about what the agent concluded*, which
  ADR-0002/0003's rule reserves to the agent.

## Decision

### D1 — Semantic selection, not semantic generation

`build_semantic_digest()` ranks the session's turns by cosine similarity to a
**focus vector** and quotes the most representative ones:

- **Session focus** (default): the mean of the session's own turn vectors — its
  semantic centroid. This is what the session has been *about*, computed from
  text the agent already wrote. Exposed as `session_focus_vector()` so callers
  can bias retrieval or context assembly toward the session's subject instead of
  its most recent words.
- **Caller focus** (`query`): rank against the question instead, so a restarted
  agent can ask "what were we doing on pricing?" and be shown the pricing turns
  rather than whatever came last.

Selected turns are rendered in chronological order and truncated per line
exactly as the chronological digest. The marker names the rule and its
limitation:

```
[auto-digest · semantic] 2026-12-10T12:53:16+00:00 selected=4 of 10 candidate(s)
by relevance to the query; excerpts, not a conclusion. query=pricing cap discount
1. [user] the pricing cap should be 20 percent on every tier
...
```

**Nothing is generated.** A line either is verbatim stored text or it is
`[content no longer stored]`. This is the same excerpt-only contract as MA-S2,
and it is what allows a semantic summary to exist without making a claim about
conclusions: the selection is mechanical, the words are the agent's.

### D2 — The mechanism is reported, never assumed

`checkpoint_semantic()` returns a `SemanticSummaryResult` whose `mode` states
which rule actually ran:

| `mode` | Meaning |
|---|---|
| `semantic` | turns were ranked by embedding similarity and selected |
| `extractive` | no embedder was available (or `semantic=False` was requested), so nothing was ranked |
| `empty` | no body was available to quote; nothing was written |

A caller can therefore never be told "semantic" when a chronological rule ran,
or shown a summary when none was written. This is the honesty requirement that
makes the feature safe to describe externally: the claim and the artefact cannot
drift apart.

### D3 — The embedder is injected, and the semantic paths are the ones that already have one

`AgentSessionStore` takes an optional `embedder`, used **only** by the semantic
methods. It is never constructed by the store: loading a 33 MB ONNX model is a
standing cost that a structural store (`restore`, `list`) must not pay.

Consequently the semantic summary is available exactly where an embedder is
already resident:

- `POST /v1/sessions/{id}/summarize` — the API server holds one per process.
- `lummenna_session_summarize` — the MCP server holds one per process.
- `lummenna session summarize` — loads one on demand, and says so.

The **autonomous maintenance pass stays model-free** (ADR-0003). Running
embedding inference inside `SleepScheduler` on a single-board device would be a
standing memory and CPU cost for a summary, and the pass already has a bounded,
honest, extractive rule. Semantic summaries are therefore an *interactive*
capability, and the pass deliberately does not silently upgrade to one.

### D4 — Bounds

- Candidate pool ≤ `MAX_SEMANTIC_TURNS` (200) recent turns — one summary cannot
  embed an unbounded history.
- Per candidate ≤ `SEMANTIC_BODY_CHARS` (1200) fed to the embedder — the front
  of a message carries its topic; the digest still quotes the truncated body.
- The digest total is bounded by `digest_chars` (default 6000, clamped to
  `MAX_SUMMARY_CHARS`) **including the marker line**, with the oldest lines
  dropped and the omission count stated. (The marker-inclusive accounting was
  fixed in this ADR for both digest paths: the earlier code budgeted only the
  quoted lines, so a "bounded" digest could exceed its bound by exactly its own
  header.)
- Encodes run in batches of `SEMANTIC_BATCH` (16) to keep peak memory flat.

### D5 — No LLM tier in this ADR

An abstractive summary via `LocalLLM` remains available in the codebase
(`enable_local_llm`) but is **not wired to session summaries**. Reasons,
recorded so the decision is revisit-able rather than forgotten:

1. It would make a claim about what the agent concluded — the one thing
   ADR-0002/0003 reserve to the agent.
2. Its cost on a constrained device needs a committed benchmark artifact before
   any performance statement (the MA-6 evidence bar).
3. A generated summary would need its own provenance marker distinct from the
   excerpt markers, plus a policy for when it supersedes an authored one.

If it is built, it must be opt-in, self-labelled (e.g. `[auto-abstract]`), and
must never silently overwrite either an authored summary or a semantic excerpt.

## Consequences

**Positive**

- A session's summary describes what the session was about, verified end-to-end
  against the real bge-small embedder (pricing turns selected, weather and lunch
  not).
- `state`/`tfc` are still never written by any summary path, and no text is
  generated, so the honest-reporting contract of MA-S2 is preserved and extended.
- Callers gain `session_focus_vector()` — a semantic profile of a session they
  can use to bias retrieval and context assembly, which is the raw material
  MA-S6/MA-6 relevance routing would build on.

**Negative / accepted risks**

- **Cost is per-interactive-call, not free.** A semantic summary costs one
  bounded embedding pass over ≤200 bodies. The autonomous pass does not pay it,
  which also means a session nobody asks about never gets a semantic summary —
  only the chronological digest on idle.
- **Relevance ≠ importance.** The centroid-focus rule favours *representative*
  turns; a session whose decisive turn was a single sentence in an otherwise
  uniform conversation may rank it mid-pack. A `query`-focused call is the
  remedy, and the agent remains free to author the summary itself.
- **Embedder-dependent behaviour.** Selection quality is the model's quality;
  with the mock embedder in tests the ranking is meaningful only because the test
  double is built with real semantic structure (bag-of-words), which is stated
  in the test itself rather than assumed.
- **Marker length is inside the bound.** The `[auto-digest · semantic]` header
  consumes part of the digest budget, so a very small `digest_chars` yields fewer
  quoted lines than the chronological digest would. Accepted: the honesty marker
  is not optional, and the fallback is fewer-excerpts, not a smaller marker.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Abstractive summary via `LocalLLM` now | Makes claims about conclusions; cost unmeasured; needs its own provenance marker and supersede policy. Deferred with an explicit bar. |
| Select by recency × relevance blend | A blend hides which rule produced a summary; two labelled modes are more honest than one uninterpretable score. |
| Store a focus vector column per session | Needs migration 0008 (ADR-0001's MA-1 reservation). The vector is cheap to recompute from the turns that are already there, and the compute is bounded per call. |
| Semantic ranking inside the autonomous pass | Would load a model in a background maintenance pass on constrained devices; the pass keeps an honest extractive rule instead. |
| Re-rank the *resume window* rather than the summary | Tempting, but the resume window is the transcript-continuity path: reordering it would break "the last N messages" semantics an agent relies on. Semantics belong in the summary, where they are a statement about the session. |

## Acceptance criteria — implementation gate

All criteria are met and covered by tests:

- [x] Semantic selection beats recency for a session whose topic differs from its
      last messages (unit + API + MCP), verified against the real bge-small model.
- [x] Focus vector is exposed, normalised, and `None` without an embedder.
- [x] `mode` reports `semantic` / `extractive` / `empty` honestly; no summary is
      written in the `empty` case and none is claimed in the `extractive` case.
- [x] Nothing is generated: every quoted line is verbatim or
      `[content no longer stored]`.
- [x] `state` and `tfc` are never written by any summary path; inactive sessions
      are refused.
- [x] Bounds hold, **including the marker line**, in both digest paths.
- [x] REST, MCP, and CLI surfaces exist with validation, audit rows, and a
      model-free fallback message.
- [x] `python -m lummenna.dev`, `ruff check`, `mypy`, and the suite are clean;
      docs (this ADR, the plan, README, CHANGELOG) updated in the same change.