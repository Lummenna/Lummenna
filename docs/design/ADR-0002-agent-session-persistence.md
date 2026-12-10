# ADR-0002: Agent Session Persistence & Context Resume

- **Status:** Accepted — **implemented** (Community, shipped 2026-12-09)
- **Date:** 2026-12-09
- **Implements:** `docs/MULTI-AGENT-PLAN.md`, phase MA-S
- **Supersedes:** none
- **Related:** ADR-0001 (MA-1 principals — must extend this model next); EP-P3 `advanced_auth` (Pro — will authenticate what this ADR only identifies); ROADMAP Phase 4 / MA-5 (Streamable HTTP, where per-session state starts mattering)
- **Code:** `lummenna/sessions.py`, migration `0007.py`, REST `/v1/sessions/*` (`lummenna/api/server.py`), MCP tools (`lummenna/integrations/mcp_server.py`), CLI (`lummenna session ...` in `lummenna/cli/main.py`), sleep-cycle sweep (`lummenna/sleep.py`)
- **Tests:** `tests/test_agent_sessions.py`, `tests/test_sessions_api.py`, `tests/test_mcp_integration.py`

---

## Context

Lummenna remembers *facts* well: hybrid retrieval over a palace of rooms, loci,
and chunks, with decay and eviction. What it does not remember is *work in
progress*. When an agent process ends — a crash, a restart, a container swap, an
editor session closing — the scaffolding around a conversation dies with it:
which session this was, which messages belonged to it, what the agent had
concluded, what state it had checkpointed, and where in a plan it stood.

Today a restarted agent can still *retrieve* facts, but it starts every new
session cold: no identity, no transcript window, no summary. For a single agent
that is an inconvenience. For the multi-agent direction this plan tracks
(`docs/MULTI-AGENT-PLAN.md`) it is a blocking gap: coordination requires knowing
which agent is working what, from where it can continue, and being able to hand
that context to another process after a restart.

The problem is bounded and separable from MA-1. Scope enforcement, agent
principals, claims, and grants are their own phases with their own acceptance
gates. What is missing *first* is durable working context — and it can be
delivered additively, with no change to any existing table or code path.

## Decision

### D1 — Sessions are structural records over palace chunks, never copies

An agent session persists:

| Field | Purpose |
|---|---|
| `session_id` | opaque id (`ses_` + 32 hex), never derived from the agent name |
| `agent_id` | the acting agent (validated pattern; **identified, not authenticated** — see Consequences) |
| `user_id` / `tenant_id` | the principal the agent acts for, and the storage scope |
| `status` | `active` \| `closed` \| `expired` |
| `turn_count`, `last_turn_at` | resume telemetry |
| `summary` | rolling conclusion the agent writes at milestones |
| `state_json` | compact checkpoint blob (bounded JSON object) |
| `tfc_json` | equilibrium snapshot (`e`, `a`, `tau`, `r`) to restore on resume |
| `room` | the palace room the session's turns are stored in |
| `expires_at` | retention horizon |

A **turn** (`agent_session_turn`) records *one message*: `turn_number`, `role`
(`user`/`assistant`/`system`/`tool`), and a reference to the palace chunk holding
the body. The body is **never duplicated**. The palace is the single source of
truth, which makes the consequences fall out correctly rather than being handled
specially: forgetting degrades a body in one place; an erasure (RTBF) removes it
everywhere; the session table holds no text that an erasure would have to chase.

Consequence handled explicitly: because the FK is `ON DELETE SET NULL`, an
erased body unlinks the reference, and `restore` reports the turn as *missing*
with `content=None`. It never fabricates the text. A turn counted in `missing`
is an honest gap in the transcript, not an implied one.

### D2 — Resume is one bounded window, not a replay

`restore(session_id, turns)` returns the header, the most recent N turn records
(newest-first read, returned oldest-first), the summary, and the state blob —
four indexed queries. The window defaults to `LUMMENNA_AGENT_SESSION_WINDOW_TURNS`
(20) and is capped at 500. Deeper history is *not* replayed: it stays in the
palace and is reached by the hybrid retrieval an agent already uses, which is
strictly better than replaying raw turns into a prompt.

This is the efficiency claim, stated exactly: resume cost is O(window), not
O(history); and because turns reference chunks, the palace's own LRU/decay
behaviour applies to the bodies rather than being fought by a duplicate store.

### D3 — Lifecycle with writes gated on status

`active` → `closed` (explicit) or `expired` (TTL elapsed). Writes
(`append_turn`, `checkpoint`) are refused on a non-active session with
`SessionStateError` — never silently accepted, never silently dropped.
Closed/expired sessions remain **readable** and are **reopenable** with a fresh
horizon; reopening is an explicit transition, so an accidental resurrection
cannot happen as a side effect of a write.

`ConversationMemory.store_turn(session_id=...)` validates the session *before*
storing any chunk, so an invalid session id fails the turn without leaving
half-written palace rows.

### D4 — Retention is a status, not a deletion

`expires_at` is a horizon, and the sweep (`sweep_expired`) flips lapsed active
sessions to `expired`. Rows are retained: a swept session is still a readable
transcript and still reopenable. Deletion is not the retention mechanism — an
erase is (the chunk is gone; the structural record remains and honestly reports
the gap). The sweep runs in the sleep cycle (`lummenna/sleep.py`) so retention is
autonomous rather than operator-driven, and is exposed as
`POST /v1/sessions/sweep` and `lummenna session sweep` for determinism in tests.

### D5 — Additive migration, contiguous numbering

Migration **0007** creates the two tables and three indexes, every statement
`IF NOT EXISTS`, so it is idempotent by construction and an rc1 store upgrades
in place with its corpus untouched (covered by a populated-DB upgrade test).

Numbering note: ADR-0001 reserved 0007 for MA-1. This ADR shipped first and took
it — the migration runner requires contiguous versions, and a delivered
Community capability cannot queue behind an unbuilt phase. **MA-1 is therefore
0008**, MA-3/MA-4 0009, MA-7 0010. ADR-0001 and the plan are renumbered in the
same change; `tests/test_scope_matrix.py` asserts the same contract, now against
0008, and remains failing-first until MA-1 lands.

### D6 — Same trust boundary as today, stated as a limitation

Sessions are scoped by tenant like every other write, and non-default tenants
require the existing `multi_tenant` entitlement. Beyond that, a session id is an
opaque capability: whoever holds it can append within its tenant. That is the
same boundary as the shared `X-API-Key` — Community *identifies* an agent, it
does not *authenticate* it. ADR-0001 makes agents principals; EP-P3 issues
per-agent credentials. Neither has shipped, so no language here may imply that a
session is an authorization object.

### D7 — Surfaces follow the house patterns

- **REST** (`/v1/sessions/*`): pooled connection per request, tenant resolved by
  the existing middleware, `X-API-Key` enforced, audit row per state change,
  errors mapped honestly (404 absent / 409 wrong status / 422 bound violation).
- **MCP** (`lummenna_session_*`): strict input models, formatted validation
  errors, and a `state_json` argument that accepts both a JSON string and an
  already-decoded object (FastMCP pre-parses), rejecting anything that is not an
  object rather than treating it as "absent".
- **CLI** (`lummenna session start|list|resume|checkpoint|close|reopen|sweep`):
  no embedder required — sessions are structural, so the CLI never needs a model.
- **ConversationMemory**: opt-in `session_id` on `store_turn`, so existing
  callers are unaffected.

## Consequences

**Positive**

- A restarted agent resumes from a checkpoint and a bounded window instead of
  reconstructing context, on the same store a second process opens.
- Nothing existing changes: additive migration, opt-in session parameter,
  new endpoints/tools/commands only. The pre-existing suite is untouched.
- Erasure and forgetting stay correct by construction, because no body is copied.

**Negative / accepted risks**

- **Session ids are capabilities, not credentials.** Any holder of the shared
  API key may use any session id in the tenant. Documented limitation; closed by
  MA-1 (principals) + EP-P3 (credentials).
- **A turn without a chunk** (bare `system`/`tool` marker) is legal and is
  counted as `missing` on restore, because `chunk_id IS NULL` is the same signal
  an erased body produces. Callers that need to distinguish "never had a body"
  from "erased" must record markers as palace chunks; this is noted in the tool
  and API docs.
- **Window caps are a policy, not physics.** A caller who needs the full
  transcript should checkpoint a summary; `restore` is deliberately not a
  transcript dump.
- **`state_json` is not a data store.** It is bounded (64 KiB) and validated as
  a JSON object; storing payloads is what the palace's chunk store is for.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Store turn bodies in the session tables | Duplicates the palace; breaks RTBF erasure and forgetting; doubles write cost. |
| Serialise the whole conversation into one blob per session | Makes "insert one turn" O(conversation); forfeits palace retrieval for history; no incremental durability. |
| Keep sessions in memory with periodic flush | Loses the restart guarantee the feature exists to provide; flush policy becomes a new correctness surface. |
| Derive session continuity from chunk provenance chains (no new tables) | Provenance models *where a fact came from*, not *which work session it belongs to*; reconstructing windows would require scanning and heuristics, and would fold MA-S into MA-4's semantics. |
| Gate sessions behind a new Pro key | Sessions are core memory continuity, not an enterprise add-on; D8 of the plan puts capability semantics in Community. |

## Acceptance criteria — implementation gate

All criteria are met and covered by tests:

- [x] `agent_session` / `agent_session_turn` land via idempotent migration 0007;
      populated-DB (rc1-shaped) upgrade test proves the corpus is untouched.
- [x] Turn records reference palace chunks; restore resolves the bounded window
      in one join; erased/absent bodies are reported missing, never fabricated.
- [x] Restart equivalence: a new store over the same database returns an
      identical payload (asserted against a reopened on-disk store).
- [x] Writes refuse non-active sessions with a status error; `store_turn`
      validates the session before writing chunks.
- [x] Retention sweep is idempotent, TTL-configurable, and runs in the sleep cycle.
- [x] REST, MCP, and CLI surfaces exist with input validation, audit rows, and
      honest error mapping.
- [x] `python -m lummenna.dev`, `ruff check`, and the suite are clean on the
      changed files; docs (this ADR, the plan, README, INTEGRATIONS, ROADMAP,
      CHANGELOG) updated in the same change.