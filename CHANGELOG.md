# Changelog

All notable changes to Lummenna will be documented in this file.

> Note: the `datasets/` directory referenced by older entries was renamed to
> `seed_datasets/` (it shadowed the HuggingFace `datasets` package and broke
> MS MARCO/BEIR loading). Use `python -m seed_datasets.seed` and
> `seed_datasets/domain_corpus.json`.

## [Unreleased]

### Added
- **Retrieval decision log (Move 1).** `lummenna/decisions.py` records one
  `retrieval_decided` audit row per assembly: the chunk ids actually injected,
  the ranked candidates dropped, which bodies were truncated, and the measured
  prompt and memory-body token cost. It is the ground truth any memory-quality
  measurement has to learn from, recorded at the moment of the decision rather
  than reconstructed afterwards. Three rules keep it honest: the query is
  truncated before storage (the PII policy covers chunks, not an echoed query);
  a missing token counter yields `counted: false` and `None`, never `0`; and a
  logging failure is reported and swallowed, so retrieval never breaks to a log
  write. Wired into `ConversationMemory.retrieve_and_assemble` and the API
  `/v1/search` endpoint. `decision_summary()` totals the committed rows.
- **`AssemblyResult` and measured assembly cost.**
  `lummenna.force.contextual.assembly.assemble_context` now returns an
  `AssemblyResult(prompt, token_count, chunk_token_count)` instead of a bare
  string. The tokenisation already paid for on the packing path is returned
  with the prompt, so no caller has to re-count to know what a window cost.
- **Per-turn implicit feedback and abandonment negatives (Move 2).**
  `store_turn` previously wrote one implicit `+1` per retrieval, so a chunk's
  weight grew with how often it happened to rank at the top and
  `learn_weights_from_feedback` saw only positive labels — its loss had no
  negative class and could only push V(m) up. Two changes: feedback is now one
  row per chunk per turn, attributed through the schema's existing
  `session_id`/`turn_id` columns (present since the original D3 schema and
  unused until now); and `lummenna/force/mnemonic/feedback_decay.py` labels a
  chunk injected and never used again as `positive = 0`, running model-free in
  the sleep cycle. Refutations are measured and conservative: a chunk retrieved
  *beyond* its injections (`access_count > injections`), or carrying an
  explicit rating, is never judged abandoned — and a superseded or forgotten
  chunk is the palace's own lifecycle decision, not the agent's, so abandonment
  does not apply.
- **Marked room digests (Move 3).** `lummenna/force/mnemonic/digest.py` replaces
  the unmarked narrative stage in consolidation. Every generated digest carries
  its marker and model identity *inside the stored body* (`[model-digest]
  <model> — generated from stored facts; not an authored conclusion.`), so no
  reader — retrieval, session restore, a digest of a digest — can lose it. Each
  outcome reports its own measured cost, and `cost_provenance()` writes model,
  latency and token count into the provenance row via the new
  `store_memory(extraction_method=...)` parameter, so a generated chunk can be
  audited for what it cost. `mode` is `"model"` only when a model produced text;
  every other case is `"skipped"` with its reason, and any LLM failure is
  contained rather than aborting the maintenance pass.
- **Cost benchmark (`benchmarks/cost/`).** The committed artifact ADR-0003 and
  ADR-0004 both require before a model may be wired into a background pass. It
  measures prompt/memory-body tokens, assembly latency, decision-log totals and
  the digest stage's generation cost, with the standard provenance envelope.
  The digest stage is reported `measured: false` with a reason when no GGUF
  model is provisioned — an unmeasured number is reported as unmeasured, never
  estimated.

### Changed
- `assemble_context` returns `AssemblyResult` rather than `str`. Callers that
  assert on the assembled text use `.prompt`; deliberate part of the contract
  change so a caller cannot silently discard the measured cost.

### Fixed
- README "State of the Project": the MA-1 row still claimed the scope gate was
  `xfail` with an unlanded implementation. `lummenna/scope.py` and migration
  0008 are in the working tree and `tests/test_scope_matrix.py` is 29/29 green;
  the row now states that, and states the real limitation (read-scope
  enforcement is applied at the API boundary; MCP and library write paths do
  not yet resolve a principal).
- **Agent principals and the scope ladder (MA-1, Community).** `lummenna/scope.py`
  makes an *agent* a first-class palace principal and enforces a three-tier read
  ladder **inside the SQL** — a `WHERE` fragment every chunk-reading path applies,
  not a per-endpoint Python filter — so a chunk outside the caller's ladder is
  indistinguishable from a nonexistent one. That structural rule is what makes
  direct GET-by-id safe; it replaces the forget-one-endpoint filter class that
  produced a live sub-tenant IDOR in a governed-memory research deployment.
  Writes bind the author, run and on-behalf-of at INSERT time, and
  `authorize_write()` gates shared visibilities before anything is written, so a
  denied write leaves no trace.
  Design authority: `docs/design/ADR-0001-multi-agent-scope-ladder.md`.
  Backward compatibility is structural: migration 0008 backfills every existing
  chunk to the `default_agent` sentinel with `agent_private` visibility, so the
  single-operator view is bit-identical and the existing corpus passes unchanged.
  A store that has not walked 0008 yet keeps its pre-MA-1 write and read
  behaviour, so a 1.0.x palace upgrades in place.
  Release gate `tests/test_scope_matrix.py` now passes (29 tests).

### Fixed
- **`tests/test_conversation_edge.py::test_feedback_for_unknown_chunk_is_rejected`**
  asserted a *union* of `sqlite3.IntegrityError` / `FeedbackLogError`, so the
  contract was unpinned: a regression back to a raw FK violation — or a
  silently-skipped write — would still have passed. It now asserts
  `FeedbackLogError` exactly and that no `feedback_log` row was written. The
  pre-existing failure it replaces came from schema evolution: migration 0002
  added `tenant_id` to `chunk`, so the write path checks chunk ownership before
  inserting and the clearer error wins.
- **`tests/test_dev_cli.py::TestFailAtThreshold::test_fail_at_blocker_passes_high_findings`**
  used a variable named `api_aaa_key`, which the guardrail's `api[_-]?key`
  pattern cannot match, so the finding the test exists to assert never fired.
  The detector is correct — a secret-shaped value in a variable called
  `api_aaa_key` should not be flagged — so the fixture was renamed to
  `api_key`, keeping the "build the literal from parts" trick that stops the
  guardrail flagging the test file itself.
- **`tests/test_scope_matrix.py` no longer turns CI red.** The MA-1 release
  gate imported `lummenna.scope` unguarded, so the module failed at
  *collection* — 29 tests collapsed into 1 error on every push. The MA-1 seams
  are now imported defensively and the module carries an `ma1_gate` marker
  (registered in `pyproject.toml`) plus a non-strict `xfail` derived from that
  import, so the suite collects, reports 29 `xfailed`, and self-clears the
  moment MA-1 lands. CI runs `--deselect ma1_gate` with a comment pointing at
  ADR-0001; run the gate explicitly with `pytest -m ma1_gate`.
  - Also fixed while there: `MA1_SCHEMA_VERSION` was `7` (the MA-S version) so
    the gate would have believed MA-1 had already landed. It is now `8`, matching
    the migration MA-1 reserves.

### Changed
- README "State of the Project": the test row claimed "662 passing, 11 skipped
  | 78.7% coverage" — stale on the count and silent on the MA-1 gate. Now
  "1190 passing, 11 skipped" with a coverage pointer, plus a new row for the
  MA-1 gate stating that it is a written contract with an unimplemented
  implementation.

### Added
- **Agent sessions — durable, resumable working context (MA-S, Community).**
  `lummenna/sessions.py` persists what an agent is doing so a restart continues
  instead of starting cold: a session header (agent identity, status, rolling
  summary, checkpointed state blob, equilibrium/TFC snapshot, retention horizon)
  plus ordered, message-level turn records that reference the palace chunks the
  messages became. Schema migration 0007 (`agent_session`,
  `agent_session_turn`) is additive and idempotent; an existing corpus upgrades
  in place untouched.
  - **Bounded resume.** `AgentSessionStore.restore()` returns the header, the
    recent window, the summary and the state in four indexed queries; window size
    is `LUMMENNA_AGENT_SESSION_WINDOW_TURNS` (default 20, capped at 500).
    Deeper history stays in the palace and is reached by normal hybrid
    retrieval — resume is O(window), not O(history).
  - **No duplicated bodies.** Turn records carry references, not text. An
    erasure (compliance RTBF) removes the body everywhere and the turn is
    reported as *missing*; it is never reconstructed. Forgetting degrades the
    body in exactly one place.
  - **Lifecycle.** `active` → `closed` / `expired`; writes are refused on a
    non-active session with an explicit status error; closed and expired
    sessions stay readable and are reopenable with a fresh horizon.
  - **Autonomous retention.** `LUMMENNA_AGENT_SESSION_TTL_DAYS` (default 30) is
    the horizon; the sleep cycle sweeps lapsed sessions to `expired`
    (retained, reopenable — not deleted), and the sweep is idempotent.
  - **Surfaces.** REST `POST/GET /v1/sessions/*` (create, list, get, restore,
    turns, checkpoint, close, reopen, sweep) with tenant scoping and audit rows;
    MCP tools `lummenna_session_start|list|resume|turn|checkpoint|close|reopen`;
    CLI `lummenna session start|list|resume|checkpoint|close|reopen|sweep`.
    `lummenna_turn` gains an optional `session_id`.
  - **Scoping and limits.** Sessions are tenant-scoped like every other write
    (non-default tenants require the existing `multi_tenant` entitlement);
    cross-tenant reads are indistinguishable from "does not exist". A session id
    is an opaque capability inside its tenant — the same boundary as the shared
    `X-API-Key`; Community identifies agents but does not authenticate them
    (that is MA-1 / EP-P3, unbuilt).
  - Design authority: `docs/design/ADR-0002-agent-session-persistence.md`;
    phase MA-S of `docs/MULTI-AGENT-PLAN.md`.
- **Autonomous session checkpointing (MA-S2, Community).** The idle maintenance
  pass checkpoints finished, un-checkpointed agent work with no caller involved,
  closing the two operational gaps MA-S left: sessions expiring at the TTL while
  the transcript was intact, and `summary` staying empty because only the agent
  could write it. Design authority:
  `docs/design/ADR-0003-autonomous-session-checkpointing.md`.
  - **Trigger:** a session is due when it is `active`, has turns no checkpoint has
    captured (`last_turn_at >= updated_at`, an exact signal off the write path),
    has been quiet for `LUMMENNA_AGENT_SESSION_CHECKPOINT_IDLE_MINUTES` (default
    15, ≤1440), and its summary is absent or an earlier automatic digest.
  - **It never overwrites an authored summary.** The policy fills a gap; a
    conclusion written by a human or the agent is left alone, which is also what
    makes the second-granularity pending signal safe.
  - **It generates no text.** The digest is an extractive excerpt of turns the
    agent already wrote, prefixed `[auto-digest] … excerpts, not a conclusion`,
    bounded three ways (`LUMMENNA_AGENT_SESSION_DIGEST_TURNS` default 8 ≤100,
    per-line 500 chars, `LUMMENNA_AGENT_SESSION_DIGEST_CHARS` default 6000 clamped
    to the summary cap). Omitted turns are counted in the marker, never silent; a
    turn whose chunk was erased renders `[content no longer stored]` rather than
    being reconstructed.
  - **It writes only what the agent wrote.** `state` and `tfc` are never set by
    the policy; `LUMMENNA_AGENT_SESSION_DIGEST_TURNS=0` gives the heartbeat only
    (renew + `updated_at`, summary untouched).
  - **Bounded and ordered.** At most
    `LUMMENNA_AGENT_SESSION_CHECKPOINT_MAX_PER_PASS` sessions per pass (default 3,
    ≤50), oldest-activity first; the retention sweep runs before the checkpoint
    stage, so a lapsed session is expired rather than resurrected. Each stage is
    individually failure-guarded and an audit row
    (`session_auto_checkpointed`) is written per checkpoint, so autonomous and
    caller-initiated writes stay distinguishable.
  - **Deterministic parity:** `lummenna session auto-checkpoint [--dry-run]`.
  - No new dependency and no model: the digest is extractive. An abstractive
    tier via the existing local LLM is deliberately not in this change — it would
    make claims about conclusions and needs a committed cost artifact first.
- **Semantic session summaries (MA-S3, Community).** The chronological digest
  answers "what was said last"; this answers "what was the session about". The
  session's turns are ranked by the local embedder (`bge-small`) against a focus
  vector — the session's own semantic centroid, or a caller-supplied question —
  and the most representative turns are quoted. Design authority:
  `docs/design/ADR-0004-semantic-session-summary.md`.
  - Verified end-to-end against the real model: a session whose topic is pricing
    is summarised by its pricing turns; the weather and lunch turns are not
    selected.
  - **Excerpts, never conclusions.** Nothing is generated; every quoted line is
    verbatim text the agent wrote, and the marker reads
    `[auto-digest · semantic] … excerpts, not a conclusion`. A summary that
    states what the agent concluded stays the agent's to write.
  - **The mechanism is reported.** `mode` is `semantic` (ranked and selected),
    `extractive` (no embedder or `semantic=False` — nothing ranked), or `empty`
    (no body left to quote, nothing written). A caller is never told "semantic"
    when a chronological rule ran.
  - `state` and `tfc` are still never written by any summary path.
  - Bounds: ≤200 recent candidates, ≤1200 chars per body, total ≤
    `LUMMENNA_AGENT_SESSION_DIGEST_CHARS` **including the marker line**, with
    oldest-first omission and a stated count. (The marker-inclusive accounting
    also fixes the MA-S2 digest, which previously budgeted only the quoted lines
    and could therefore exceed its bound by exactly its own header.)
  - Surfaces: `POST /v1/sessions/{id}/summarize`, MCP `lummenna_session_summarize`,
    CLI `lummenna session summarize [--query] [--turns] [--extractive]`. The
    embedder is injected, never loaded by the structural store, and the
    autonomous maintenance pass stays model-free by design — semantic summaries
    are an interactive capability.
  - Not delivered, deliberately: abstractive (LLM) summarisation. It would claim
    what the agent concluded, needs a committed cost artifact first, and requires
    its own provenance marker and supersede policy — all recorded in ADR-0004.
  - Migration numbering: MA-S takes 0007, so MA-1 (ADR-0001) moves to 0008,
    MA-3/MA-4 to 0009, MA-7 to 0010. ADR-0001 and the plan are renumbered in the
    same change; `tests/test_scope_matrix.py` stays failing-first until MA-1.

## [1.0.1rc1] (prepared 2026-09-04, pending website deployment)

### Added
- Community distribution through PyPI and lummenna.com as a versioned wheel and
  corresponding source archive, with published SHA-256 checksums.
- A checksum-pinned Community sidecar Dockerfile that requires API
  authentication and runs as a non-root user.
- A public Community deployment page that requires no source repository access.
- **Durable replay-nonce store for the Beam P2P transport** (Pro, `advanced_p2p`).
  `LUMMENNA_P2P_REPLAY_STORE=persistent` keeps the set of already-accepted frame
  nonces in the Lummenna database (`lummenna/p2p/replay.py`, schema migration
  0006) instead of in process memory, so a restart no longer empties it. Until
  now a frame captured shortly before a restart could be replayed once
  afterwards, for whatever remained of its timestamp window. Uniqueness is
  decided by a SQLite primary-key conflict rather than a read-then-write, so
  concurrent deliveries of the same frame — including from separate processes —
  cannot both be accepted.
  - Retention is exact rather than heuristic: a nonce is kept until
    `frame_timestamp + LUMMENNA_P2P_REPLAY_WINDOW_SECONDS`, past which the
    timestamp check rejects the frame regardless. Expired rows are swept on an
    amortised schedule, off the per-frame path.
  - `LUMMENNA_P2P_REPLAY_MAX_ENTRIES` (default 100,000) caps the set under flood,
    evicting nearest-expiry first and logging at WARNING.
  - Fail-closed: if the store cannot be consulted, the frame is rejected and the
    failure is logged at ERROR. Replay checking is never skipped.
  - Community is unaffected and ungated: the default remains the process-local
    store, whose restart limitation is documented in SECURITY.md.
- `LUMMENNA_P2P_REPLAY_WINDOW_SECONDS` now makes the Beam replay window
  configurable; it was previously fixed at 30 seconds and unreachable from config.

### Changed
- **BREAKING (read scope): `tenant_id="default"` is now an ordinary tenant, not
  an administrator wildcard.** `SearchPipeline._filter_by_tenant` previously
  returned early whenever the caller was the default tenant, so a default-scoped
  search skipped the ownership check entirely and could return chunks belonging
  to *every* tenant. It now validates every result against `chunk.tenant_id` for
  the default scope too, and only rows genuinely owned by `default` are
  returned. The licence gate is unchanged: `default` remains ungated for
  Community, and a named tenant still requires the `multi_tenant` Pro feature.
  Single-tenant deployments see no difference, because in them every row already
  carries `default`. Callers that relied on the old behaviour to read across
  tenants were relying on a tenant-isolation defect.
- The repair loop now preserves tenant scope. `SearchRepair.attempt_repair`
  takes `tenant_id` and forwards it to the retried `execute` call. Previously the
  retry dropped the scope and fell back to `default`, so a failed search inside a
  named tenant could return another tenant's chunks on its second attempt.
- The replay-nonce set moved behind a `ReplayNonceStore` interface with two
  implementations (`InMemoryNonceStore`, `SqliteNonceStore`). `P2PSign` takes a
  `nonce_store` argument in place of `max_seen_nonces`, and its process-local
  ceiling default rose from 10,000 to 100,000 now that it is configurable.
- A replayed or malformed Beam frame is now logged distinctly from an internal
  handler error, and a replay-store outage is logged at ERROR rather than being
  absorbed into a generic warning.

### Fixed
- `BeamNode.rotate_key` no longer discards the P2P replay-nonce set. It rebuilt
  the signer from scratch, which silently cleared every recorded nonce and
  reopened the replay window for frames still inside it. The signer is now
  rekeyed in place (`P2PSign.rekey`), which is sound because a nonce is derived
  from the frame's HMAC and is therefore already bound to the key that produced
  it — nonces recorded under the old key cannot collide with new-key nonces.
- Replay-nonce eviction is now expiry-ordered. The previous cap rebuilt the set
  from `set(list(...)[-5000:])`; `set` iteration order is hash-dependent, so it
  could discard freshly-recorded nonces while retaining already-expired ones.
  Nonces are now retired once their frame falls outside the replay window — past
  that point the timestamp check rejects the frame regardless — and the ceiling
  only binds under flood, evicting nearest-expiry first.

## [1.0.0] (prepared 2026-08-07, NOT RELEASED)

### Overview

> **This version was prepared but never released.** No `v1.0.0` tag exists, no
> distribution was published to PyPI, and no container image was pushed. The
> entries below record the work done under that version number in
> `pyproject.toml`; they do not record a shipped release. Treat this section as
> the contents of the pending first release, not as history.

Lummenna v1.0.0 consolidates the beta-phase development into a documented,
benchmark-validated, integration-ready system.

### Added
- Consolidated introductory whitepaper. Held internally and not tracked in this
  repository; `docs/` is excluded because it holds commercially sensitive
  material. Request it directly rather than looking for it in the tree.
- Unified version numbering across source code, documentation, and APIs.

### Changed
- Version number advanced from `0.2.0-beta` to `1.0.0` to denote feature
  completeness of the intended first release. This is a version-string change
  only; it does not assert that a release was published or that the API has been
  held stable, since neither version was ever tagged or distributed.
- Version bumped from `0.2.0-beta` to `1.0.0` across `pyproject.toml`, package `__version__`, API server, MCP server, and all documentation.

### Known Limitations (from v0.2.0-beta, still applicable)
- Encryption-at-rest partially implemented — SQLCipher schema support exists; use OS-level disk encryption as stopgap.
- Full-corpus BEIR leaderboard submission remains future work.
- P2P Beam protocol is hardened for trusted LANs but not adversarial WANs.

## [0.2.0-beta] — 2026-08-05

### Added
- Domain corpus dataset (`datasets/domain_corpus.json`) — a hand-crafted knowledge corpus with 111 fact chunks across 8 rooms (machine_learning, nlp, cybersecurity, distributed_systems, healthcare_ai, quantum_computing, open_source, climate_tech), each with 4 structured loci. Designed for both palace seeding (`python -m datasets.seed`) and benchmarking.
- Palace seed script (`datasets/seed.py`) populates a Lummenna instance from the domain corpus JSON with real embeddings, creating a populated, queryable knowledge base in ~2 seconds.
- Palace Navigation Efficiency (PNE) benchmark (`benchmarks/navigation/`) — proprietary evaluation suite measuring latency speedup, recall retention, intent-routing accuracy, and pruning efficiency of Lummenna's room/locus topology vs. flat global search. Outputs JSON + Markdown.
- End-to-End Memory Quality benchmark (`benchmarks/e2e/`) — multi-turn conversational memory persistence benchmark with 7 agent personas, 28 queries across 7 sessions. Measures R@k recall, similarity scores, and per-query latency using embedding-similarity self-grading (no LLM judge, no comparison against MemGPT/Mem0/Zep).
- LangGraph integration (`lummenna.integrations.langgraph`) provides `LummennaCheckpointSaver` for graph state persistence and `LummennaGraphStore` for cross-thread long-term memory. Installable via `pip install -e '.[langgraph]'`. Includes 9 test cases.
- Centralized logging helper (`lummenna.logging`) — `get_console_logger()` with structlog preference and stdlib `logging` fallback, eliminating the project-wide `except Exception: pass` anti-pattern from 32 modules.
- API versioning (`/v1/` prefix) for all operational endpoints with backward-compatible public paths (`/health`, `/dashboard`, `/metrics`).
- Subresource Integrity (SRI) hash for Chart.js CDN resource in dashboard HTML.
- PGP key for `security@lummenna.ai` published in `SECURITY.md`.
- Optical degradation benchmark (`benchmarks/optical/run.py`) — evaluates retrieval quality at FP32, FP16, INT8, and BINARY quantization levels.
- TFC sensitivity benchmark (`benchmarks/tfc/run.py`) — grid search across Twin-Force Controller parameters.
- Stress test benchmark (`benchmarks/stress/run.py`) — 100k+ chunk ingestion, multi-threaded query throughput, and L3 budget eviction validation.

### Changed
- Roadmap in README updated to reflect M1–M3 completion and M4 in-progress status.
- Full codebase reformatted with `ruff format` for consistent style.
- `benchmarks/run_all.py` now includes the `navigation` and `e2e` suites in the unified orchestrator.
- Dashboard retrieval metrics (`mcp_server.py`) now load benchmark values dynamically from JSON result files instead of hardcoded constants.
- Upgraded from alpha to beta status with API stability commitment.
- `SECURITY.md` updated with supported versions, PGP key, and beta-period limitations.

### Fixed
- **CRITICAL**: USearch vector backend now gracefully falls back to brute-force (FakeSqliteVecBackend) when the `usearch` package is unavailable, instead of crashing with `NotImplementedError`.
- **CRITICAL**: `SqliteVecBackend.degrade()` no longer silently swallows quantization failures — errors are logged before fallback removal.
- **CRITICAL**: `USearchBackend.degrade()` now properly logs warnings and removes vectors rather than silently doing nothing before removal.
- L2 interference checking (`forgetting_l2_interference.py`) now reads embeddings from `vec_chunks` when `vec_fallback` is empty, fixing a blind spot for sqlite-vec-only deployments.
- API `/turn` endpoint (`server.py`) now resolves real `room_name`, `locus_name`, `vm_score`, and `age_hours` from the database instead of using hardcoded placeholder values.
- LangGraph `alist()` async method now yields items as a proper async generator instead of returning a sync Iterator.
- Removed trailing whitespace in `lummenna/api/server.py` docstring.
- Removed unused `os` import in `lummenna/api/server.py`.
- Replaced unused local variable assignments with `_` in `tests/test_beam.py` and `tests/test_core.py`.
- Sorted and cleaned import blocks across multiple test files (auto-fixed by ruff).
- Removed dead `pass` in `benchmarks/beir/run.py` except block.
- Removed empty `if TYPE_CHECKING: pass` block in `lummenna/curiosity.py`.
- Fixed FTS5 lexical search failing on apostrophes, periods, and other punctuation characters in query strings (`retrieval_lexical.py`).
- Fixed benchmark scripts failing when `_enforce_permissions` attempted to chmod `/tmp` by ensuring store paths are nested under temp directories.

## [0.1.0] — 2026-07-20

### Added — Milestone 1 (Store & Retrieve)
- A1: SQLite Palace Schema with WAL mode
- A2: BM25 lexical channel (FTS5 bridge)  
- A3: Vector channel (sqlite-vec + USearch adapter)
- A4: FRQAD distance metric
- A5: Provenance tracking
- A6: Write path (store_memory) with dedup + interference
- A7: Interference-based forgetting (L2)
- A8: Ebbinghaus passive decay (L1)
- A9: V(m) value model with learnable weights
- A10: Budget-curated eviction (L3) with optical degradation chain
- A11: Consolidation pass runner
- B1: Intent router
- B2: Mock/ONNX embedder with local model support
- B3: Context assembly with Jinja2 templates + token budget
- C1: Palace onboarding wizard (Illuminate)
- C2: Multi-channel RRF fusion engine with FRQAD rerank
- C3: Epistemic state tracker
- C4: Goal tree with SQLite persistence
- C5: Twin-Force Controller (TFC)
- C6: Sleep-phase consolidation scheduler
- C7: Conversation memory with search→store→feedback loop
- C8: Search repair loop (self-healing)
- C9: Full Typer CLI
- C10: P2P memory sharing (Beam protocol)
- D1: Pydantic-settings based config with device profiles
- D2: FastAPI server with search/store/feedback/assemble/turn endpoints
- D3: Feedback log schema
- D8: Model download & ONNX export pipeline
- D12: Search repair with feedback-driven widening
- D13: Wear-aware batch writer for SD/eMMC endurance
- LangChain integration (`LummennaChatMemory` + `LummennaStore`)
- 24 test suites with 177 tests
- Retrieval, forgetting, and performance benchmarks
- GitHub Actions CI workflow (lint, typecheck, test, coverage)
- Dockerfile + docker-compose for production deployment

### Fixed — Production Blocker Resolution
- Lazy imports for apscheduler/zeroconf so CLI loads without optional deps
- BM25 retrieval benchmark pid/chunk_id mismatch (was returning 0 recall)
- Forgetting eviction optical_level overflow that permanently hid chunks from the release cycle
- 9 silent `except Exception: pass` blocks replaced with structured logging
- MockEmbedder silent fallback replaced with logged ModelNotAvailableError in production paths
- 59 uncommitted files committed to create a clean reproducible state

### Added — Enterprise Readiness
- Apache-2.0 LICENSE file
- pyproject.toml metadata (license, authors, classifiers, URLs, readme)
- API key authentication middleware with configurable `LUMEN_API_KEY`
- Rate limiting via slowapi with configurable `LUMEN_API_RATE_LIMIT`
- CORS middleware with configurable `LUMEN_ALLOWED_ORIGINS`
- Request ID header propagation (`X-Request-ID`)
- Request body size limit (configurable, default 1 MB)
- Proper pydantic-settings TOML config file support
- TurnRequest Pydantic model replacing bare `dict` endpoint
- Global unhandled exception handler (no stack traces in responses)
- Structured logging for all API operations
- Health check endpoint improved with proper 503 handling
- Coverage measurement (pytest-cov, 75% baseline, 50% CI threshold)
- pre-commit config (ruff + ruff-format + general hooks)
- `.dockerignore` for efficient Docker builds
- Healthcheck instructions in Dockerfile and docker-compose

### Changed
- `LummennaConfig.model_post_init` replaced with explicit `resolve_device_defaults()`
- `FallbackEmbedder` is now `MockEmbedder` with a compatibility alias
- `budget_curated_eviction` no longer increments `optical_level` per degradation step
- API server `_state` dict access guarded with null checks
- `/turn` endpoint upgraded from bare `req: dict` to validated `TurnRequest` model
