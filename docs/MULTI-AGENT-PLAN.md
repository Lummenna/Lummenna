# Multi-Agent Memory & Context Framework — Development Plan

**Status:** Phases MA-S (agent session persistence), MA-S2 (autonomous checkpoint policy), and MA-S3 (semantic session summary) are **shipped in Community** (2026-12-09/10). Every other item is roadmap work, governed by `AGENTS.md` Rules 1–3 (No Vaporware, No False Claims, Roadmap ≠ Present Capability). Shipped capability is marked as such and is the ONLY thing that may be described externally; everything else remains directional.
**Owner:** Engineering
**Depends on:** `ROADMAP.md` (Phase 4 open item; Enterprise Pro Roadmap), `AGENTS.md`, `lummenna/licensing.py` registries, `COMMERCIAL-LICENSE.md` §3.
**Design authority:** `docs/design/ADR-0001-multi-agent-scope-ladder.md` (MA-1 semantics; where this plan and the ADR conflict, the ADR wins); `docs/design/ADR-0002-agent-session-persistence.md` (MA-S, **implemented**); `docs/design/ADR-0003-autonomous-session-checkpointing.md` (MA-S2, **implemented**); `docs/design/ADR-0004-semantic-session-summary.md` (MA-S3, **implemented**).
**Supersedes:** nothing. Extends `ROADMAP.md` with a multi-agent execution track (MA-series).

> **Claim posture.** When this track is complete, the claim-safe description becomes:
> *"Lummenna extends its local-first memory palace to fleets: agents are first-class
> principals with write-time scope binding, single-writer typed records with
> claim/lease semantics, supersede chains that record contradictions instead of
> overwriting them, and directed time-boxed grants between agents."* Until each
> phase ships, that sentence is false and must not be published in any form
> (README, website, MARKETING-BIBLE, sales decks). Per-phase claim rows are listed
> in §9 and are the only permitted external language for their phase. **MA-S's row is
> the sole released sentence today**; it says nothing about scopes, principals, or
> concurrency, because those phases have not shipped.

---

## 1. Objective

Turn Lummenna from a single-agent memory store into a **multi-agent collaboration
memory and context framework**: several agents — possibly from different teams,
users, or tenants — read and write one palace without contradicting, overwriting,
or leaking across scopes, while preserving the existing local-first, single-writer
SQLite architecture.

The governing insight from the 2026 evidence base (sources listed in §12):
multi-agent failures are overwhelmingly
**coordination failures**, not model failures, and the two dominant failure classes
are (a) concurrent overwrites in shared scopes and (b) silent cross-scope leakage.
This plan attacks both first.

## 2. Current baseline — verified against code today

What exists (all shipped in Community 1.0.1rc1 unless noted):

| Primitive | Where | Multi-agent value |
|---|---|---|
| `room` / `locus` / `chunk` hierarchy | `lummenna/data/schema.sql` | Natural scope tree: tenant → room → locus → chunk |
| `chunk.valid_from` / `valid_to` | schema | Bi-temporal record validity (partial; semantics unwired for multi-writer) |
| `chunk.superseded_by` | schema | Supersede-chain column (partial; no writer/policy semantics yet) |
| `provenance` table w/ `source_type IN ('user_input','agent_reasoning','consolidation','import','p2p_share')`, `parent_provenance` chain | schema | Agent-attributable writes already have a data model |
| `tenant_id` on room/locus/chunk/provenance/feedback_log; tenant-scoped uniqueness | migrations 0002, 0004 | Storage-layer tenant isolation exists (Pro-gated `multi_tenant`) |
| `audit_log` (actor, resource, action, request_id) | migration 0002, `lummenna/audit.py` | Authz-decision audit substrate exists |
| Advisory locks, single-writer SQLite | `lummenna/data/locks.py` | Serialization point — the enforcement boundary for MA-3 |
| X-API-Key + X-Tenant-ID REST auth | `lummenna/api/server.py` | Current, single-shared-key trust boundary (Pro RBAC is EP-P3 roadmap) |
| MCP stdio server, 14 tools (7 memory + 7 agent-session) | `lummenna/integrations/mcp_server.py` | Agent-facing interface; remote transport is Phase 4 roadmap |
| P2P Beam: AES-256-GCM, HMAC-SHA256, replay store, key rotation (Pro `advanced_p2p`) | `lummenna/p2p/` | Federation substrate; mesh routing is EP-P6+ roadmap |
| Three-layer forgetting, hybrid RRF retrieval, token-budgeted assembly, intent router | `search.py`, decay paths | Lifecycle + retrieval primitives multi-agent routing will reuse |
| **Agent sessions** — `agent_session` / `agent_session_turn` (migration 0007), REST `/v1/sessions/*`, 7 MCP tools, CLI `lummenna session ...`, autonomous idle-triggered checkpointing (ADR-0003) | `lummenna/sessions.py`, ADR-0002 / ADR-0003 | **Shipped (MA-S + MA-S2).** Durable per-agent working context: identity, ordered turns, checkpointed state/summary/TFC, bounded resume window, TTL retention, an idle-triggered digest that never overwrites an authored summary, and a semantic (embedding-ranked) summary that selects the turns the session was actually about. No scope enforcement, no concurrency control, no agent authentication |

**Known gaps this plan closes:** no agent principal identity; no write-time scope
binding (scope is implicit in which room you write to); no concurrent-write
conflict semantics on shared loci; no claim/lease coordination; no grants;
single-writer record typing absent; relevance routing is global (an agent cannot
ask "what did runs like mine learn"); the MCP **Streamable HTTP transport is
reachable but unhardened** — it is unauthenticated, has no per-session state and
no `Origin` validation, so it is not a supported remote-agent path yet
(ROADMAP Phase 4 / MA-5).

**Gap that MA-S closes now:** an agent's *working context* (which session it is,
what it concluded, what the last turns were) died with the process. MA-S makes it
durable and resumable. What MA-S deliberately does **not** do is scope that context
between agents: a session id is a capability inside its tenant, exactly like the
shared `X-API-Key` today. Enforcement between agents is MA-1 (and EP-P3 for real
authentication), and nothing in MA-S may be read as delivering it.

## 3. Capability map — enterprise requirement → Lummenna status

Legend: **S** = shipped today, **P** = partial (columns/exists, semantics absent), **R** = roadmap, **Px** = roadmap under its existing Pro key.

| # | Enterprise requirement | Status | Phase |
|---|---|---|---|
| A1 | Agent identity as first-class principal | R | MA-1 |
| A2 | Write-time scope assignment (not read-time filters) | P | MA-1 |
| A3 | One-directional scope composition (ADR-0001: tenant → room_shared → agent_private; run/locus tier deferred to MA-6) | R | MA-1 |
| A4 | Acting-on-behalf-of attribution | R | MA-1 |
| A5 | Server-side deny-by-default authorization on every read/write | R | MA-1 |
| A6 | Directed, time-boxed, read-only grants between agents | R | MA-7 |
| C1 | Typed, schema-validated single-writer records | R | MA-3 |
| C2 | Claim-once / lease semantics on shared tasks | R | MA-3 |
| C3 | Compare-and-swap / optimistic concurrency on contested writes | P (locks exist; semantics absent) | MA-3 |
| C4 | Contradiction tracked (supersede chain), not overwritten | P (column exists; policy absent) | MA-4 |
| D1 | Full provenance on every write (who, when, source, evidence, confidence, scope) | P | MA-4 |
| D2 | Retrospective permission verification (audit joins) | P | MA-4 |
| D3 | Write policies: default-deny writes to shared scopes, per-grant elevation | R | MA-1 |
| E1 | Consolidation as first-class op (run-to-durable promotion) | S (decay) / R (promotion policy) | MA-6 |
| F1 | Relevance routing instead of global history | R | MA-6 |
| F2 | Per-agent context budgeting | P (global budget exists) | MA-6 |
| G1 | Remote agent transport (Streamable HTTP MCP, per-session state) | R (ROADMAP Phase 4) | MA-5 |
| G2 | Agent session continuity across restarts (identity, ordered turns, checkpoint, bounded resume) | **S (MA-S, 2026-12-09)** | MA-S |
| H1 | Multi-tenant Pro extensions (RBAC/OIDC, scale-out, analytics, DR, HA, KMS, SSO) | Px (EP-P3/P5/V1–V7) | MA-8 |

## 4. Architecture decisions

**D1 — Scopes are a write-time property, never a read-time filter.**
Every `chunk` gains `agent_id`, `run_id`, `on_behalf_of`, `scope_level`, and
`grant_id` (nullable). Enforcement lives in the storage layer: a read resolves the
caller's permitted scope set and the query itself returns nothing outside it.
Rationale: read-time filters are the documented failure class (a filter you forget
on one endpoint is an IDOR). Scope is bound at INSERT with database constraints;
reads fail closed by construction.

**D2 — Scope ladder is the palace hierarchy, extended.**
Per ADR-0001: `tenant → room_shared → agent_private` (three tiers; locus/run-scoped
visibility deferred to MA-6, with `run_id` captured for attribution and routing
meanwhile). Reads compose **upward only**: a room read sees shared-room chunks plus
its own private chunks; a private read never sees another agent's notes. The ladder
is enforced as a SQL predicate emitted by one authorize module
(`lummenna/scope.py`), with the parametrized test matrix (§7.1) as the release gate.

**D3 — Single-writer records + claim/lease, enforced at the SQLite serialization point.**
Shared loci hold **typed records** (D4) with exactly one writer identified by
`operation_key` (idempotency). Coordination objects (claims, assignments, statuses)
carry a lease with heartbeat/renewal and expiry; a crashed writer's lease expires
and its claim is reclaimable. Optimistic concurrency via `expected_version`
(compare-and-swap) on top of the existing advisory locks. This mirrors the
empirically-observed rule: typed records with one writer survive concurrent
multi-agent work; shared scratchpads do not.

**D4 — Chunk typing is additive and validated.**
New `record_type` column (NULL for legacy chunks = untyped) with a
JSON-schema-validated `payload_json` for typed records (`claim`, `finding`,
`decision`, `outcome`, `reference`). Legacy untyped chunks keep working; typed
records are required only where a write policy demands them.

**D5 — Contradiction is a first-class state.**
A write that conflicts with a current valid record in the same scope does not
overwrite. It either (a) supersedes it — recording `superseded_by`, the replacing
writer, evidence, and confidence, closing the old record's `valid_to` — or
(b) enters a recorded contradiction pair awaiting reconciliation. Consolidation
(sleep cycle) reconciles or preserves. Never silently drop the losing fact.

**D6 — Grants are capability tokens, not roles.**
A grant is `(grantor_agent, grantee_agent, scope, permission='read', expires_at,
reason)`, persisted, revocable, and evaluated per query. Agents act under
delegated authority; `on_behalf_of` records the ultimate principal (human user or
org). This keeps enterprise principals (EP-P3 RBAC/OIDC) orthogonal to
in-palace agent grants.

**D7 — Remote transport reuses Phase 4 acceptance criteria verbatim.**
MA-5 implements ROADMAP Phase 4 (Streamable HTTP). Per-session state resolves from
the lifespan context, never the module-level singleton; concurrent sessions
serialize through `lummenna/data/locks.py` with a bounded timeout and an explicit
error; auth is mandatory on non-loopback binds; Origin validation blocks DNS
rebinding. The Streamable-HTTP transport is then the multi-agent wire, and MA-1's
scope enforcement applies to every session identity.

**D8 — Community/Pro boundary follows the existing registries.**
Capability semantics (identity, scope, records, grants, transport, routing) are
**Community** — they are the product thesis, and the single-node local-first
posture already bounds the trust domain. **Enterprise principals and scale**
remain Pro under existing keys: `advanced_auth` (RBAC/OIDC/JWT/per-user keys,
extended to agent principals), `scale_out`, `team_analytics`, `key_vault`,
`compliance_reporting`, `sso_directory_sync`, `backup_pitr`, `ha_topology`.
No new Pro keys are invented by this plan; a genuinely new Pro capability
(e.g. cross-org federation) must first be registered in `PLANNED_PRO_FEATURES`
and is out of scope here.

**D9 — Migration discipline.** New schema lands as migrations `0007+`,
idempotent-by-construction per the 0004 precedent, with `test_migrations.py`
coverage on populated databases (up-path and rollback-path where applicable).
rc1 users upgrading in place must be covered by an upgrade test.

> **Numbering update (2026-12-09).** MA-S (ADR-0002) shipped and consumed **0007**,
> because the migration runner requires contiguous versions and a delivered
> Community capability cannot queue behind unbuilt phases. MA-1 therefore lands at
> **0008**, MA-3/MA-4 at **0009**, MA-7 at **0010**. ADR-0001's sketch is renumbered
> to match; `tests/test_scope_matrix.py` asserts the same contract and stays
> failing-first until MA-1 lands.

---

## 5. Phase plan

Each phase states scope, acceptance criteria (definition of done for the phase),
tests, docs updates due in the same change, and license impact. Sizes are relative
(S < 6 working days, M < 15, L < 30) and non-binding; correctness outranks speed.

### MA-S — Agent session persistence & context resume (Community, S) — **SHIPPED 2026-12-09**

Design authority: **ADR-0002** (`docs/design/ADR-0002-agent-session-persistence.md`).
Implemented in `lummenna/sessions.py`; schema in migration 0007
(`agent_session`, `agent_session_turn`); REST surface `POST/GET /v1/sessions/*`;
MCP tools `lummenna_session_start|list|resume|turn|checkpoint|close|reopen`;
CLI group `lummenna session ...`; retention sweep wired into the sleep cycle
(`lummenna/sleep.py`); config bounds `LUMMENNA_AGENT_SESSION_WINDOW_TURNS` and
`LUMMENNA_AGENT_SESSION_TTL_DAYS`.

Acceptance criteria — all met, each with test coverage in
`tests/test_agent_sessions.py`, `tests/test_sessions_api.py`, and
`tests/test_mcp_integration.py`:

- [x] Session header persists agent identity, status, rolling summary, checkpointed
      state blob, TFC snapshot, and retention horizon (additive migration 0007,
      idempotent re-run proven).
- [x] Ordered, message-level turn records reference palace chunks (no body
      duplication): restore resolves the window in one join; erased chunks are
      reported as missing, never reconstructed.
- [x] Resume is bounded (`LUMMENNA_AGENT_SESSION_WINDOW_TURNS`, ≤ 500) and returns
      header + window + summary + state; a **restart** (new store over the same
      database) returns an identical payload — asserted against a reopened
      on-disk store.
- [x] Lifecycle: `active` → `closed`/`expired`; writes refused on non-active with
      an explicit status error; reopen with a fresh horizon; TTL sweep is
      idempotent and runs autonomously in the sleep cycle.
- [x] Tenant-scoped like every other write; non-default tenants require the
      existing `multi_tenant` entitlement; cross-tenant reads are
      indistinguishable from "does not exist".
- [x] Deliberately **not** delivered (documented, not stubbed): agent
      authentication of session ids (EP-P3), multi-agent scope enforcement
      (MA-1), typed/claim records (MA-3). Sessions are Community-identified, not
      authenticated — see ADR-0002 §Consequences. Autonomous checkpointing was
      listed here as future work when MA-S shipped; it is now delivered as
      **MA-S2** (ADR-0003, 2026-12-10) and its limitations are stated there.

---

### MA-S2 — Autonomous session checkpoint policy (Community, S) — **SHIPPED 2026-12-10**

Design authority: **ADR-0003** (`docs/design/ADR-0003-autonomous-session-checkpointing.md`).
Runs inside the existing idle maintenance pass (`lummenna/sleep.py`), bounded per pass,
with no LLM and no new dependency.

Acceptance criteria — all met, each with test coverage:

- [x] Trigger: `active` AND un-checkpointed turns (`last_turn_at >= updated_at`) AND
      idle ≥ `LUMMENNA_AGENT_SESSION_CHECKPOINT_IDLE_MINUTES` (default 15) AND the stored
      summary is absent or is itself an autonomous digest.
- [x] The policy **never overwrites an authored summary** — it fills a gap only; a stale
      digest is refreshed. (This is what makes the one-second-granularity pending signal
      safe.)
- [x] Digest: extractive, bounded (window / per-line / total), labelled
      `[auto-digest] … excerpts, not a conclusion`, chronological, oldest-first omission
      with a stated count; missing bodies reported, never fabricated.
- [x] `state` and `tfc` are never written by the policy; `LUMMENNA_AGENT_SESSION_DIGEST_TURNS=0`
      performs the heartbeat only (renew + `updated_at`, summary untouched).
- [x] Bounded work per pass (`LUMMENNA_AGENT_SESSION_CHECKPOINT_MAX_PER_PASS`, default 3),
      oldest-activity first; a backlog drains across passes; a second pass is a no-op.
- [x] Ordering: the sweep runs before the checkpoint stage, so a lapsed session is
      expired rather than resurrected.
- [x] Observability: structured log event plus an audit row
      (`session_auto_checkpointed`) per autonomous checkpoint, distinguishable from
      caller-initiated ones.
- [x] Deterministic CLI parity: `lummenna session auto-checkpoint [--dry-run]`.
- [x] Documented limitations: no abstractive summarization (no claim about conclusions),
      requires `apscheduler` for the autonomous path, store-wide maintenance scope.

---

### MA-S3 — Semantic session summary (Community, S) — **SHIPPED 2026-12-10**

Design authority: **ADR-0004** (`docs/design/ADR-0004-semantic-session-summary.md`).
The chronological summary describes what was said last; this one describes what
the session was *about*, using the embedder every surface already holds.

Acceptance criteria — all met, each with test coverage:

- [x] Turns are ranked by cosine similarity to a **focus vector** — the session's
      own semantic centroid, or a caller-supplied ``query`` — and the most
      representative are quoted, chronological order, excerpts only (nothing
      generated, nothing claimed about conclusions).
- [x] Verified against the real bge-small model: a session whose topic is pricing
      is summarised by its pricing turns, not its last three messages.
- [x] ``mode`` reports ``semantic`` / ``extractive`` / ``empty``; no summary is
      written when there is none to write, and none is claimed when no embedding
      ran.
- [x] ``state`` and ``tfc`` are never written by any summary path.
- [x] Bounds: candidate pool ≤200, per-body ≤1200 chars, total ≤ ``digest_chars``
      **including the marker line**, oldest-first omission with a stated count.
- [x] Surfaces: ``POST /v1/sessions/{id}/summarize``, ``lummenna_session_summarize``,
      ``lummenna session summarize``; the embedder is injected (never loaded by the
      structural store) and the autonomous pass stays model-free by design.
- [x] Not delivered, deliberately: abstractive (LLM) summarisation, which would
      claim conclusions and needs a committed cost artifact first.

---

### MA-1 — Agent principals & write-time scope enforcement (Community, M; **prerequisite for all later phases**)

Design authority: **ADR-0001** (`docs/design/ADR-0001-multi-agent-scope-ladder.md`) —
`agent` table, `room.owner_agent_id`, `room_membership`, write-time binding on chunks
(`agent_id`/`run_id`/`on_behalf_of`/`visibility`), `lummenna/scope.py` single
authorize entry point with SQL-level predicate, migration **0008** sketch (renumbered
from 0007 by MA-S), and the scope-matrix release-gate suite.

Acceptance criteria: **as ADR-0001's acceptance gate** (migration 0008 with
populated-DB upgrade test; `lummenna/scope.py` resolve/authorize/predicate wired
into every chunk SELECT with an enumerated-path audit checklist in the PR;
`tests/test_scope_matrix.py` green across the documented matrix incl. FTS paths;
`ScopeDeniedError` + audit rows; full legacy suite green untouched; limitations
register row for Community identification-not-authentication; guardrail/ruff/mypy
clean; README/DEPLOYMENT/INTEGRATIONS updated in the same change). **MA-1 must also
extend the session model**: a session gains its author principal and obeys the scope
ladder on read/write, and the session endpoints resolve the same principal the REST
middleware does.

### MA-2 — Authorization core: `advanced_auth` (Pro `advanced_auth`, L; may run in parallel after MA-1 design freeze)

Scope: ROADMAP EP-P3 to acceptance — role model persisted and migration-managed, per-user API keys (salted-hash storage, issue/rotate/revoke), OIDC/JWT validation (issuer/audience/expiry/JWKS, clock-skew), deny-by-default at every route, audit entry per auth decision, with **agent principals** as first-class issuable principals alongside humans.

Acceptance criteria: EP-P3's existing criteria in ROADMAP.md, plus:

- [ ] Agent-scoped credentials issue/revoke independently of user credentials; revocation denies immediately (test: revoked agent's in-flight MCP session fails on next call).
- [ ] Community keeps today's single-shared-key path with MA-1 identity semantics — no regression, no gate on MA-1 behavior.
- [ ] Tests prove each route rejects insufficient scope (route-by-route table test), and seat semantics remain `multi_tenant`-gated.

### MA-3 — Typed records, claims & leases (Community, M)

Scope: `record_type` + `payload_json` validation; `operation_key` idempotency (a retry replaces its earlier attempt — same key, never a duplicate); `claim` records with lease (expiry, renewal, reclaim-after-expiry); compare-and-swap via `expected_version` on contested records; conflicting concurrent write attempts fail with explicit `ConcurrentWriteError`, never silent overwrite.

Acceptance criteria:

- [ ] Typed record writes validate against the registered schema; malformed payloads rejected with the field path in the error.
- [ ] Claim lifecycle test: acquire → renew → expire → reclaim by a different agent; crash-mid-write leaves no zombie claim (process kill test).
- [ ] Two agents racing the same `operation_key`: exactly one record persists; the loser receives a deterministic error; replay after ack is a no-op replace, not a duplicate.
- [ ] `expected_version` mismatch aborts the write (no last-writer-wins); conflict surfaces as `ConcurrentWriteError` carrying both versions for reconciliation (feeds MA-4).
- [ ] Adversarial interleaving tests on the real storage layer, not a mock: N threads × K operations over shared loci; post-run invariant check (one-writer-per-key, no lost acknowledged writes).
- [ ] Contention metrics emitted (retries, conflicts) feeding MA-6 budgeting; no silent throttling.

### MA-4 — Supersede chains, contradiction policy & provenance completion (Community, M)

Scope: supersede semantics on the existing `superseded_by`/`valid_*` columns: a conflicting write closes the prior record (`valid_to`), records the replacing writer, evidence reference, and confidence; unresolved contradictions persist as a linked pair awaiting reconciliation; provenance rows carry the full field set (agent, run, on_behalf_of, source, evidence, confidence, scope); retrospective-verification query (given a past write, reconstruct the permissions in force at write time).

Acceptance criteria:

- [ ] Superseded facts remain retrievable as history with the chain `old → new`, the writer, and the reason; no consolidation path drops superseded rows while within retention.
- [ ] Contradiction-pair test: two agents assert incompatible facts in one scope → both retained, linked, status `contested`; reconciliation via promotion to supersede or explicit dismissal; pick-one silently is a failure.
- [ ] Retrospective permission verification query implemented and tested: for any write, the audit join returns the scope ladder and grant state at `valid_from`.
- [ ] Consolidation (sleep cycle) runs a reconciliation pass over contested pairs with a documented, tested policy; no consolidation path "resolves" a pair without evidence.
- [ ] Migration 0008 (or folded into 0007/0009 where cohesive); populated-DB upgrade test; docs: schema documentation updated the same change.

### MA-5 — Streamable HTTP MCP transport for fleets (Community, L; **identical to ROADMAP Phase 4 — merged here, do not duplicate**)

Scope: ROADMAP Phase 4 §4.1 acceptance criteria, verbatim, under this plan's ownership.

Acceptance criteria:

- [ ] `lummenna mcp --transport streamable-http` serves the identical tool/resource surface as stdio; parity test asserts same tool names, schemas, resource URIs.
- [ ] Per-session state resolved from lifespan context; test proves two concurrent sessions cannot observe each other's request state.
- [ ] Concurrent sessions serialize through `lummenna/data/locks.py`; bounded timeout; explicit error, never silent `database is locked`.
- [ ] Startup fails closed on non-loopback bind without auth; Origin validation test with forged Origin; loopback default documented.
- [ ] MA-1 scope enforcement applies to every session principal; unauthenticated/unauthorized session gets 401/403 explicitly, not an empty result.
- [ ] Docs: INTEGRATIONS.md worked remote/Docker example; the "stdio-only" limitation removed in the same change in README/docs/website copy; ROADMAP Phase 4 checked.

### MA-6 — Relevance routing & per-agent context budgeting (Community, M)

Scope: routing that selects relevant prior runs/clusters instead of the global history; per-agent token budgets across scope tiers (agent-private first, then room, then global); MA-3 conflict metrics exposed as routing signals; consolidation promotion policy (who promotes run notes to durable room/tenant scope at run end, what expires).

Acceptance criteria:

- [ ] Routing benchmark harness in `benchmarks/multiagent/` with a **committed artifact and methodology disclosure** (scenario definition, seeds, grading); results cited only with scope lines.
- [ ] Claim held to the same evidence bar as existing benchmarks: no improvement is stated in docs/marketing unless the committed artifact demonstrates it. Publish the null result if that is what it says.
- [ ] Token budget enforced per assembly call: over-budget requests truncate in tier order with explicit truncation markers; test fails if any tier silently exceeds its cap.
- [ ] Consolidation promotion policy implemented and tested; promotion decisions recorded in `audit_log` (what moved, from which run, to which scope).
- [ ] p50/p95 latency regression check against the committed `benchmarks/perf/` artifacts on the same corpus shapes; regressions beyond noise block the change.

### MA-7 — Directed grants (capability tokens) (Community, S)

Scope: grant records `(grantor, grantee, scope, 'read', expires_at, reason)`; create/revoke/list; evaluated inside the MA-1 authorize module; grant use audited.

Acceptance criteria:

- [ ] Grant grants exactly the scoped read and nothing else; matrix test: grantee without grant denied; grantee with expired grant denied; revocation applies on next query (no cache window beyond the documented one).
- [ ] Grants are non-delegable by default; `on_behalf_of` never inherits a grant silently.
- [ ] Audit rows for grant create/revoke/use; compliance RTBF path erases grant history consistently (joins the Pro `compliance` flow — tested in Community with the flag path where applicable).

### MA-8 — Enterprise multi-agent extensions (Pro; uses existing keys only)

Scope: extend existing EP-P3/P5/V1–V7 items with multi-agent acceptance criteria. No new Pro keys.

Additions to existing items:

- [ ] EP-P5 `scale_out`: schema parity includes MA-1/3/4 columns (agent, run, scope_level, record_type, claim/lease, supersede chain); pgvector recall parity on the **same committed benchmark set** as MA-6, delta ≤ agreed threshold, documented.
- [ ] EP-V1 `team_analytics`: per-agent, per-scope metrics; MA-3 conflict/retry rates; tenant-scoped endpoints only (EP-P3 dependency respected).
- [ ] EP-V3 `compliance_reporting`: DSAR export includes agent-scoped writes with `on_behalf_of` attribution; RTBF covers grant and lease rows, not just chunks; join-tested.
- [ ] EP-V6 `backup_pitr`: lease/claim state round-trips through restore (a restored node must not resurrect expired claims as valid); tested.
- [ ] EP-V7 `ha_topology`: replica lag bounds stated for the scope ladder; stale-read test across tiers.
- [ ] EP-P6+ `advanced_p2p`: mesh routing preserves scope labels and MA-1 authorize applies on delivery (a received frame must not escape its sender's scope grant); handshake negotiates keys without weakening MA-4 provenance.

---

## 6. Schema & migration plan (illustrative — finalized per phase)

Next free migration numbers: **0008+** (0007 is taken by MA-S). All migrations
idempotent-by-construction following the 0004 precedent, each with a populated-DB test.

- `0007` — **MA-S (shipped)**: `agent_session`, `agent_session_turn`; ADR-0002.
- `0008` — MA-1: `agent` table; chunk/provenance columns `agent_id`, `run_id`, `on_behalf_of`, `scope_level`; indexes for ladder reads; default-principal backfill for existing rows; session rows bound to the author principal.
- `0009` — MA-3/MA-4: `record_type`, `payload_json`, `operation_key` (unique per scope+writer+key), `expected_version`, claim/lease columns or `claim` table, supersede bookkeeping columns.
- `0010` — MA-7: `grant` table + indexes; grant-use audit columns if required.

## 7. Test & benchmark strategy

**7.1 Security matrix as a first-class test suite** — `tests/test_scope_matrix.py`:
parametrized over every (writer scope, reader scope, operation) pair with
allow/deny expectations from D2, run against real SQLite (not mocks), including
direct-by-id and direct-endpoint attempts, stale grants, and revoked grants.
This suite is the release gate for MA-1/MA-7; a red scope test blocks release.

**7.2 Concurrency suite** — real threads/processes on the real store; assertion of
post-run invariants (single-writer-per-operation-key, no lost acks, no zombie
leases); includes kill-mid-write recovery.

**7.3 Transport suite** — dual-transport MCP parity, concurrent session isolation,
lock-contention bounded-timeout, forged-Origin rejection, fail-closed non-loopback
bind.

**7.4 Multi-agent benchmark harness** (`benchmarks/multiagent/`) — scenario set
(n-agent shared-room writes, contradiction injection, relevance routing,
scope-budgeted assembly); committed artifacts + methodology file; scope lines
mandatory in any citation. Independent/leaderboard evaluation is a separate,
undated decision — never assumed.

**7.5 Migration suite** — each migration run against populated DBs built by the
previous schema; upgrade test for rc1 → current on every migration.

## 8. Definition of Done (every item, every phase)

1. `python -m lummenna.dev` clean on changed `.py` files (no HIGH/BLOCKER).
2. `ruff check` and `mypy` clean on changed files.
3. Tests: happy path, boundaries, error paths; security matrix green; concurrency green.
4. Docs updated **in the same change**: ROADMAP.md item moved to done, COMMERCIAL-LICENSE.md §3 tables, MARKETING-BIBLE claim ledger (shipped behavior only), README/DEPLOYMENT/INTEGRATIONS as applicable.
5. Community/Pro gating correct: `assert_licensed` at real boundaries for Pro items; Community paths ungated; new unbuilt Pro keys registered in `PLANNED_PRO_FEATURES` first.
6. No claim of availability beyond code: phase claim posture in §9 updated (strike shipped rows).

## 9. Phase claim ledger (external language permitted only after the phase ships)

| Phase | Claim permitted once shipped | Until then, permitted language |
|---|---|---|
| MA-S3 (**shipped**) | "A session summary that reflects what the session was about: turns are ranked by the local embedder's similarity to the session's semantic focus (or to your question) and the most representative are quoted — excerpts, never generated conclusions." | Released. Do not extend it to summarising *conclusions*, to autonomous semantic summaries in the background pass, or to authentication/scoping: all unbuilt. |
| MA-S2 (**shipped**) | "Finished, idle agent work is checkpointed automatically: the maintenance pass writes a bounded excerpt of recent turns as the session's summary and renews its retention horizon — no agent call required, no model involved, and never over an authored summary." | Released. Do not extend the claim to summarising *conclusions*, to authentication, or to multi-agent scoping: all unbuilt. |
| MA-S (**shipped**) | "Agents keep durable, resumable working context: an agent session survives a restart with its identity, ordered transcript window, checkpointed state and equilibrium — bounded, tenant-scoped, and Community." | Released. Do not extend it to scopes/authorization/authentication: those are MA-1/EP-P3, unbuilt. |
| MA-1 | "Agents are first-class principals; every memory is scoped and attributed at write time." | Directional: "agent-scoped memory is our next major track." |
| MA-3 | "Shared memory is single-writer per record, with claims and leases — no silent overwrites." | Directional only. |
| MA-4 | "Contradictions are recorded and reconciled, not overwritten." | Directional only. |
| MA-5 | "Remote agents connect over Streamable HTTP MCP with per-session state." | Existing limitation language ("stdio-only") must stay verbatim until shipped. |
| MA-6 | Performance/routing claims **only** with the committed artifact + scope line. | None. |
| MA-7 | "Directed, time-boxed, read-only grants between agents." | Directional only. |

## 10. Risk register

| Risk | Impact | Mitigation |
|---|---|---|
| Scope enforcement bypass on one endpoint = cross-agent data leak (the class that bit a live multi-tenant service) | Critical | Single authorize entry point; matrix suite as release gate; code-audit checklist enumerating every read/write path |
| SQLite write contention with many concurrent agents | Availability | Advisory locks + bounded timeouts + explicit errors; EP-P5 scale-out as the escape hatch; contention metrics from MA-3 |
| Lease correctness under crash/restart | Coordination errors | Kill-mid-write tests; expiry-based reclaim is the default, renewal is optimization |
| Supersede policy silently losing facts | Trust collapse | Contested-pair persistence until explicit reconciliation; retention test |
| rc1 in-place upgrade breakage | Adoption | 0004-style idempotent migrations; populated-DB upgrade tests per phase |
| Behavior regression for single-agent users | Core product | "No agent_id → default principal" path; full existing suite must stay green each phase |
| Marketing overclaiming unbuilt phases | Legal/brand (Rule 2) | §9 claim ledger; canonical sentences; marketing calendar gates on delivery (§4 of the marketing plan) |
| Community/Pro boundary friction (scope semantics in AGPL vs enterprise RBAC in Pro) | Revenue | D8 rationale: semantics Community, enterprise principals Pro; AGPL conversation playbook updated before MA-2 sales motion |

## 11. Out of scope (explicit)

- Mesh routing / key-rotation handshake for P2P (EP-P6+, separate track).
- Postgres backend, HA, analytics, KMS, SSO/SCIM, PITR (EP-series; MA-8 only adds criteria).
- Cross-organization memory federation (a new Pro capability; must be registered in `PLANNED_PRO_FEATURES` before any design/build).
- Any second MCP transport implementation beyond Streamable HTTP.
- Editing shared memory without an agent principal identity.
- Anything implying MA-S's session continuity is an authorization, scoping, or
  authentication feature — it is continuity only.

## 12. Evidence sources informing this design

- Google DeepMind multi-agent shared-memory run (arXiv 2610.22319): private+shared split replaced a planner.
- Meta FAIR routed continual learning (arXiv 2610.38796): global history ≈ no memory; routing to related past runs cut cost 65–72%.
- Anthropic multi-agent shared-table experiment: concurrent writers overwrote facts (41/57 retained); one typed record per writer retained 57/57.
- Governed Shared Memory for Multi-Agent LLM Systems (arXiv 2606.24535): failure taxonomy (unauthorized leakage, stale propagation, contradiction persistence, provenance collapse); sub-tenant GET-by-id IDOR in a live multi-tenant service.
- Collaborative Memory (arXiv 2505.18279): dynamic permission graphs; retrospective provenance verification.
- Zylos Research multi-agent memory architectures (2026-03): 79% of production failures are coordination; authorization/least-privilege is the largest framework gap.
- Vendor documentation: Mem0 (entity-scoped memory; filters opt-in per read), Zep/Graphiti (temporal edges, provenance; Community Edition deprecated), Letta (Conversations API, parallel-session shared memory), MemOS (MemStore pub-sub, MemGovernance), Cognee (dataset scoping; no documented compare-and-swap), CrewAI (scope slices, read-only slices), AWS multi-agent reference architecture (state/task/knowledge planes; server-side MCP authorization).

---

*This plan's first shippable slice, MA-S (agent session persistence), is **delivered** —
see ADR-0002 and `lummenna/sessions.py`. The next phase is MA-1, for which
`tests/test_scope_matrix.py` is the failing-first release gate.*