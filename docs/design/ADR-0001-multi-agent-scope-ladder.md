# ADR-0001: Multi-Agent Scope Ladder & Agent Principals

- **Status:** Proposed
- **Date:** 2026-12-09
- **Implements:** `docs/MULTI-AGENT-PLAN.md`, phase MA-1 (Community, ungated)
- **Supersedes:** none (first ADR)
- **Related:** EP-P3 `advanced_auth` (Pro — extends this ADR's identity model with authenticated per-agent credentials); MA-3 (typed records); MA-7 (grants); ROADMAP Phase 4 / MA-5 (MCP transport must resolve the same principal); ADR-0002 (agent session persistence)

> **Migration numbering (updated 2026-12-09).** This ADR originally reserved
> migration **0007** for MA-1. ADR-0002 (agent session persistence, `agent_session`
> + `agent_session_turn`) shipped first and took 0007, because the migration
> runner requires contiguous versions and a shipped capability cannot wait
> behind unbuilt phases. **MA-1 therefore lands as migration 0008**, followed
> by MA-3/MA-4 at 0009 and MA-7 at 0010. The sketch below is otherwise
> unchanged; `tests/test_scope_matrix.py` asserts the same contract and remains
> failing-first until MA-1 ships.

---

## Context

Lummenna's palace (rooms → loci → chunks) is a **single-principal** memory store today. Every reader with a valid `X-API-Key` sees every chunk; tenant scoping exists at the storage layer (`tenant_id`, migration 0002/0004, Pro `multi_tenant`) but there is no notion of *which agent* wrote or may read a chunk within a tenant.

The market evidence for multi-agent systems is unambiguous about what breaks first:
concurrent writers overwrite each other's verified facts, and one tenant's (or one
agent's) memory leaks to another. The dominant documented root cause of the
leakage class is **read-time filtering**: scope enforced by an optional
per-endpoint filter, which fails the first time someone forgets one endpoint —
this exact class produced a live sub-tenant IDOR (direct GET-by-id with
agent-scoped credentials) in a governed-memory research deployment.

Requirements for MA-1:

1. Agents are **first-class principals** — identity, attribution, and audit, not usernames bolted on.
2. Scope is bound **at write time** and enforced **at the storage layer**, so no read path (REST, MCP, CLI, consolidation, backup restore) can bypass it.
3. The single-operator experience must be **bit-identical** to today: no `agent_id` in a request ⇒ identical behavior to 1.0.1rc1 for the existing corpus and fixtures.
4. Community ships the semantics. Enterprise authentication (RBAC/OIDC/SSO) stays in EP-P3, which layers *on top of* this ADR rather than replacing it.

## Decision

### D1 — Agent principals

New table `agent` (migration 0007). An agent is the in-palace identity that
authors and reads memory.

- `agent_id TEXT PRIMARY KEY` — opaque, form `agent_<uuid4hex>`; never user-chosen (no enumeration surface).
- `tenant_id TEXT` — agents are tenant-scoped like every other entity; an agent id is unique per palace store.
- `status TEXT CHECK(status IN ('active','disabled'))` — disabled agents fail closed on every path.
- `credential_ref TEXT NULL` — **NULL in Community.** Community identifies an agent (via header) but authenticates the *caller* with the existing shared `X-API-Key`; identification ≠ authentication until EP-P3 issues per-agent credentials. This is an explicit, documented limitation (§ Consequences).
- The migration inserts a legacy sentinel `default_agent` and backfills every existing chunk to it, preserving single-operator behavior exactly.

Principal resolution is one function, `lummenna/scope.py:resolve_principal(...)`,
used identically by the REST middleware (mirroring how `request.state.tenant_id`
is set today), the MCP server (stdio and, later, Streamable HTTP), and internal
cycles (consolidation runs as the principal that owns the corpus). Header:
`X-Agent-ID`. Absent or unknown-but-well-formed ⇒ `default_agent`.

### D2 — Write-time scope binding on chunks

Every chunk carries, at INSERT (constructed by the storage layer from the resolved
principal — never trusted from the client body):

| Column | Meaning |
|---|---|
| `agent_id` | author principal (NOT NULL after backfill/rebuild) |
| `run_id` | the run/operation context (nullable; **attribution and MA-6 routing signal only in MA-1** — see D3) |
| `on_behalf_of` | ultimate principal the agent acted for (nullable; a human user id or org id; never inherited implicitly) |
| `visibility` | tier of this record: `agent_private` \| `room_shared` \| `tenant_shared` |

Default `visibility = 'agent_private'`. Sharing is an explicit, authorized act,
not an accident of placement.

### D3 — The scope ladder (three tiers; runs recorded, not yet gating)

```
tenant  ───────────────────────────── ceiling; never crossed (existing multi_tenant gate)
  └── room_shared        readable by every agent holding read membership on the room
        └── agent_private    readable only by the authoring agent
```

Composition rule (**upward only**): an agent's read context = its own
`agent_private` chunks + `room_shared` chunks of rooms where it holds membership +
`tenant_shared` chunks within its tenant. A read can never see a **narrower**
scope (another agent's private note) nor a **sibling** scope (a room it has no
membership in).

Write authorization (`authorize_write`):

- `agent_private` write: always allowed (any active agent, its own note).
- `room_shared` write: requires **write** membership (or ownership) on the target room.
- `tenant_shared` write: requires write membership on the room **and** an explicit
  tenant-wide write role — reserved; in MA-1 the only permitted writer of
  `tenant_shared` is the room owner acting with `X-Agent-ID` of an owner-principal
  (i.e. effectively the legacy operator). No cross-tenant path exists.

**Deliberate simplification, recorded as such:** locus/run-scoped visibility is
*not* implemented. Loci remain topic/task containers; `run_id` is captured for
attribution and future relevance routing (MA-6). Inventing run-membership
machinery before the routing evidence exists would be speculative complexity.
Revisit at MA-6 with data. (This trims the planned "five-tier" ladder to three;
the ADR is the authority, the plan follows.)

### D4 — Room membership (coarse grants, forward-compatible)

New table `room_membership(agent_id, room_id, permission ∈ {read, write})`,
PK `(agent_id, room_id)`. `room.owner_agent_id` set at room creation; owner is
auto-inserted with `write`. **Default-deny**: a room exists for its owner unless
membership is granted. Legacy rooms are assigned `owner_agent_id = default_agent`
with a `write` membership row during backfill — behavior for the single operator
is unchanged.

This membership table is deliberately the *coarse* mechanism. MA-7 generalizes it
into `grant(grantor, grantee, scope, 'read', expires_at, reason)` — directed,
time-boxed, revocable. The grep-and-replace is contained because **all**
authorization callers go through `lummenna/scope.py`; no caller knows where the
permission came from.

### D5 — Single authorization entry point, SQL-level enforcement

New module `lummenna/scope.py` (pure functions over `sqlite3`; no new deps):

```python
class AgentPrincipal(NamedTuple): ...        # agent_id, tenant_id, status

def resolve_principal(conn, agent_id: str | None, tenant_id: str) -> AgentPrincipal
def authorize_write(conn, principal, room_id: int, visibility: str) -> None   # raises ScopeDeniedError
def readable_chunk_ids_sql(principal) -> str  # a WHERE-fragment applied to every chunk SELECT
```

**Predicate contract (verified against a reference implementation before this
suite was written; see tests/test_scope_matrix.py):**

1. The fragment uses **unqualified `chunk` column names** (`agent_id`,
   `visibility`, `room_id`) so it composes into plain `chunk` SELECTs *and*
   into joins where no other joined table carries those names — the shipped
   multi-table case is the FTS5 bridge (`chunk_fts`). Call sites that join
   tables which share column names with `chunk` (e.g. `provenance`, which gains
   `agent_id` in the same migration) must resolve explicitly; the
   enumerated-path audit checklist verifies each call site.
2. A **disabled** principal yields an always-false fragment (`0 = 1`) — fail
   closed on every path, including reads, per D1.

Every chunk-reading path — REST endpoints, MCP tools, consolidation, palace-map,
feedback joins — must apply `readable_chunk_ids_sql()` **as a predicate inside
the SQL**, not as a Python post-filter. This is what makes direct GET-by-id safe:
the query returns nothing outside the permitted set, so an unauthorized id is
indistinguishable from a nonexistent one.

Consequence for FTS5: BM25 search runs over the FTS5 index, and the scope
predicate is applied by restricting candidates —
`chunk_id IN (SELECT chunk_id FROM chunk WHERE <scope predicate>)` — **before**
RRF fusion, so ordering and budget assembly are unchanged. (An FTS5-only query
that forgets the predicate is the exact bug class this ADR exists to prevent;
the scope-matrix test suite covers FTS paths explicitly.)

Denials raise `ScopeDeniedError` (new class in `lummenna/brand/errors.py`,
`PalaceError` subclass, in the house style of `RoomNotFoundError`) and append an
`audit_log` row (`event_type='scope_denied'`, actor, resource_type='chunk',
resource_id, action='read'|'write', request_id).

### D6 — Error and audit contract

- `ScopeDeniedError` — raised on any unauthorized read/write; message states the scope boundary without disclosing whether the resource exists.
- Audit: one row per denial; one row per grant/membership change (created by the room-owner ops in D4); joinable with provenance for the MA-4 retrospective-verification query.

## Migration sketch (0008 — renumbered from 0007 by ADR-0002)

Follows `schema.sql` conventions and the idempotent-by-construction table-rebuild
precedent of migration 0004 (https://sqlite.org/lang_altertable.html procedure).

```sql
-- 1. Agent principals
CREATE TABLE IF NOT EXISTS agent (
    agent_id        TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL DEFAULT 'default',
    name            TEXT,
    credential_ref  TEXT,                       -- NULL in Community; per-agent creds arrive with EP-P3
    status          TEXT NOT NULL DEFAULT 'active'
                     CHECK (status IN ('active','disabled')),
    created_at      INTEGER DEFAULT (unixepoch())
);
CREATE INDEX IF NOT EXISTS idx_agent_tenant ON agent(tenant_id);
-- Legacy single-operator sentinel (idempotent insert).
INSERT OR IGNORE INTO agent (agent_id, name) VALUES ('default_agent', 'Legacy single-agent writer');

-- 2. Room ownership
ALTER TABLE room ADD COLUMN owner_agent_id TEXT REFERENCES agent(agent_id);
-- Backfill: every pre-MA-1 room belongs to the legacy principal.
UPDATE room SET owner_agent_id = 'default_agent' WHERE owner_agent_id IS NULL;

-- 3. Membership (coarse grants; MA-7 generalizes)
CREATE TABLE IF NOT EXISTS room_membership (
    agent_id   TEXT NOT NULL REFERENCES agent(agent_id) ON DELETE CASCADE,
    room_id    INTEGER NOT NULL REFERENCES room(room_id) ON DELETE CASCADE,
    permission TEXT NOT NULL CHECK (permission IN ('read','write')),
    created_at INTEGER DEFAULT (unixepoch()),
    PRIMARY KEY (agent_id, room_id)
);
CREATE INDEX IF NOT EXISTS idx_membership_room ON room_membership(room_id, agent_id);
-- Backfill: legacy rooms grant the legacy principal write access.
INSERT OR IGNORE INTO room_membership (agent_id, room_id, permission)
SELECT 'default_agent', room_id, 'write' FROM room;

-- 4. Write-time scope binding on chunks
ALTER TABLE chunk ADD COLUMN agent_id      TEXT;
ALTER TABLE chunk ADD COLUMN run_id        TEXT;
ALTER TABLE chunk ADD COLUMN on_behalf_of  TEXT;
ALTER TABLE chunk ADD COLUMN visibility    TEXT NOT NULL DEFAULT 'agent_private'
    CHECK (visibility IN ('agent_private','room_shared','tenant_shared'));
UPDATE chunk SET
    agent_id   = COALESCE(agent_id, 'default_agent'),
    visibility = COALESCE(visibility, 'agent_private'),
    run_id     = NULL,
    on_behalf_of = NULL;
-- Then REBUILD chunk per the 0004 12-step procedure to enforce
--   agent_id TEXT NOT NULL,
-- preserving chunk_id primary keys and the inbound FKs from
-- provenance (provenance.chunk_id / chunk.provenance_root) and feedback_log.
-- Recreate indexes (incl. FTS5 bridge rows) exactly as 0004 does.

-- 5. Provenance attribution (nullable; provenance rows gain agent context)
ALTER TABLE provenance ADD COLUMN agent_id     TEXT;
ALTER TABLE provenance ADD COLUMN run_id       TEXT;
ALTER TABLE provenance ADD COLUMN on_behalf_of TEXT;
UPDATE provenance SET agent_id = 'default_agent' WHERE agent_id IS NULL;

-- 6. Indexes for ladder reads
CREATE INDEX IF NOT EXISTS idx_chunk_agent      ON chunk(agent_id);
CREATE INDEX IF NOT EXISTS idx_chunk_visibility ON chunk(room_id, visibility);
CREATE INDEX IF NOT EXISTS idx_provenance_agent ON provenance(agent_id);
```

### Proven implementation notes (verified 2026-12-09 against this exact sketch)

- **The chunk rebuild is compatible with the FTS5 external-content bridge.**
  `DROP TABLE chunk` + rename leaves `chunk_fts` (declared `content='chunk'`)
  pointing at the new table by *name*, but its index is stale: re-sync with
  `INSERT INTO chunk_fts(chunk_fts) VALUES('rebuild')` after the rename.
- **`chunk_fts` is maintained explicitly** in this codebase (see
  `force/mnemonic/retrieval_lexical.py` insert, `compliance/safety_forgetting.py`
  delete) — external-content FTS5 tables do not auto-sync on chunk writes here.
  Migration 0007 must therefore re-sync rather than assume propagation.
- **Introspection pitfall:** `PRAGMA table_info` reports expression defaults
  *without* their outer parens (`unixepoch()`); transcribe the chunk schema
  explicitly in the rebuild DDL (0004's approach) rather than generating it.
- **A v1 store starts its migration walk at `user_version = 1`**
  (`schema.sql` *is* v1; no `0001` migration exists — starting at 0 makes the
  runner break before 0002).

Notes:

- Entity names avoid SQL keywords in the stores (`visibility` is not reserved in SQLite; verified on SQLite 3.43.2 — `ALTER TABLE chunk ADD COLUMN visibility TEXT NOT NULL DEFAULT 'agent_private' CHECK(...)` executes cleanly, and the pattern is the same one already used for `resolution`).
- The `chunk` rebuild must preserve `chunk_id` values (0004 precedent) because `provenance.provenance_root` and `feedback_log.chunk_id` reference them.
- `agent`/`room_membership` rows are tenant-scoped; the `multi_tenant` Pro gate stays where it is (non-default tenants). Agent scoping is **not** gated: it functions inside the default tenant.

## Scope-matrix test suite (release gate for MA-1)

`tests/test_scope_matrix.py` — parametrized over every (writer principal, reader
principal, visibility, operation) triple, against a real populated SQLite store,
asserting the documented outcome. Minimum cases:

| Writer | Reader | Visibility | Op | Expected |
|---|---|---|---|---|
| A | A | agent_private | read | allow |
| A | B | agent_private | read (incl. direct GET-by-id, REST + MCP + FTS path) | **deny** |
| A (member) | B (read member, same room) | room_shared | read | allow |
| A | B (no membership) | room_shared | read | **deny** |
| A (write member) | B (read member) | room_shared | write | allow |
| B (read member) | — | room_shared | write | **deny** (`ScopeDeniedError`) |
| B (disabled agent) | B | any | read/write | **deny** |
| default_agent (legacy corpus) | default_agent | agent_private | read | allow — legacy fixtures unchanged |
| A (tenant T1) | A (tenant T2) | any | read | **deny** (existing `multi_tenant` path, re-tested) |
| A | B | room_shared | read via FTS/BM25 search | deny applies pre-RRF (B gets no hit) |

A red scope-matrix test blocks release. This suite is the artifact shown to
prospect security reviews (feeds MARKETING plan M2 claim gate).

## Consequences

**Positive**

- Direct GET-by-id cannot leak: denial is structural (SQL predicate), not policy (Python filter).
- Backward compatible by construction: the legacy sentinel principal reproduces 1.0.1rc1 behavior for the whole existing suite and corpus.
- The authorize module is the single seam where MA-7 grants, EP-P3 RBAC/OIDC principals, and P2P-delivered frames get enforced later — no caller churn.

**Negative / accepted risks**

- **Community agent identity is unauthenticated identification.** Any holder of the shared `X-API-Key` may claim any `X-Agent-ID`. Mitigation: documented limitation (goes to MARKETING limitations register at merge); closed when EP-P3 issues per-agent credentials. Until then, MA-1 in Community is safe for single-operator and low-peer-count deployments, and is *not* a substitute for authenticated multi-tenant control.
- Read queries gain a join/predicate; FTS5 path needs the pre-RRF restriction. Mitigation: `benchmarks/perf/`-style latency regression check on the same corpus shapes before merge.
- Consolidation, palace-map, and backup/restore paths must re-resolve the principal (backup restore re-runs 0007 backfill semantics on import).
- MA-3 will constrain which typed records may carry which visibility (e.g. `claim` records cannot be `agent_private`); this ADR's `visibility` CHECK is permissive at the schema level and tightened at the record-type layer, deliberately.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Read-time filters only (competitor-default) | The forget-one-endpoint IDOR class; documented live incident. Our thesis is structural enforcement. |
| Encode scope purely in room/locus hierarchy (room-per-agent) | Pollutes palace topology and palace-map rendering; agent-private notes then live in fake rooms that skew topological_order and room counts. |
| Full RBAC/attribute-based authz now | Wait for EP-P3; RBAC governs *enterprise principals* (humans, SSO), orthogonal to in-palace agent scopes. Shipping the semantics Community-first is the product thesis. |
| Run/locus-scoped visibility in MA-1 | No evidence yet for its shape; `run_id` captured for attribution; revisit at MA-6. |
| Centralize authorization in API middleware only | MCP tools, consolidation, and future P2P frames bypass the API; storage-layer predicate is the only universal boundary. |

## Acceptance criteria (implementation gate)

- [ ] `agent` table, `room.owner_agent_id`, `room_membership`, chunk/provenance columns land via migration 0007 with populated-DB upgrade test (rc1 → current) and idempotent re-run test.
- [ ] `lummenna/scope.py` resolve/authorize/predicate functions; every chunk SELECT in the codebase routes through the predicate (verified by enumerated-path audit checklist in the PR).
- [ ] FTS5, palace-map, consolidation, feedback, and MCP paths covered by the scope-matrix suite; a test fails if a new chunk SELECT appears without the predicate (audit checklist + suite completeness).
- [ ] `ScopeDeniedError` in `brand/errors.py`; audit rows on deny and on membership change.
- [ ] Legacy behavior: full existing suite green with zero changes to existing fixtures; no-`X-Agent-ID` requests behave identically.
- [ ] Limitations register updated: "Community agent identity is identification, not authentication (until EP-P3)."
- [ ] `python -m lummenna.dev` clean on changed files; ruff + mypy clean; docs (README agents/scopes section, DEPLOYMENT, INTEGRATIONS) updated in the same change; ROADMAP/MARKETING claim ledger rows added only for shipped behavior.