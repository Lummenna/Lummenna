# ADR-0003: Autonomous Session Checkpointing (MA-S2)

- **Status:** Accepted — **implemented** (Community, shipped 2026-12-10)
- **Date:** 2026-12-10
- **Implements:** `docs/MULTI-AGENT-PLAN.md`, phase MA-S2
- **Supersedes:** none
- **Related:** ADR-0002 (MA-S session persistence — this ADR's write primitive); ADR-0001 (MA-1 principals); EP-P3 (`advanced_auth` — will authenticate what MA-S identifies); ROADMAP Phase 4 / MA-5 (remote transport, where per-session state begins to matter)
- **Code:** `lummenna/sessions.py` (`sessions_due_for_checkpoint`, `build_digest`, `autonomous_checkpoint`), `lummenna/sleep.py` (the pass that runs it), `lummenna/cli/main.py` (`lummenna session auto-checkpoint`), config bounds in `lummenna/config.py`
- **Tests:** `tests/test_agent_sessions.py` (`TestAutonomousCheckpoint`), `tests/test_sleep.py`

---

## Context

MA-S made an agent's working context durable and resumable, but every write to
it was **caller-driven**: an MCP tool call, an HTTP request, or a CLI command.
The gap that left was operational, not semantic — two of them:

1. **Retention fought the work.** A session's TTL is 30 days from its last
   renewal. An agent that stores turns and never calls `checkpoint` loses the
   session at the horizon even though the transcript is right there in the
   palace; a restarted agent then has to rediscover which session it was in.
2. **The summary stayed empty.** `summary` is the field a restarted agent reads
   to know *what was concluded*, and nothing filled it unless the agent
   remembered to. In practice it stayed `NULL` for most sessions, so resume
   handed back a header and a window with no conclusion.

ADR-0002 explicitly listed autonomous checkpointing as not delivered and
proposed it as its own phase. This ADR is that phase, and it is scoped to close
exactly those two gaps — no more.

## Decision

### D1 — Trigger: idleness, evaluated by a maintenance pass

A session is **due** when all four hold:

1. `status = 'active'` — closed and expired sessions are never written.
2. `last_turn_at >= updated_at` — turns exist that no checkpoint has captured.
   A turn sets both columns to the same second, so *equality is the normal
   pending state*; a checkpoint moves `updated_at` strictly past
   `last_turn_at` and clears it. This is an exact signal read off the write
   path, not a heuristic over ages.
3. The session has been quiet for at least `LUMMENNA_AGENT_SESSION_CHECKPOINT_IDLE_MINUTES`
   (default 15, ≤1440) — an agent mid-task is never digested under it.
4. The stored summary is absent **or is itself an autonomous digest**. The
   policy fills a gap; it never overwrites a summary a human or an agent
   authored.

Condition 4 is what makes condition 2 safe. A turn and the checkpoint that
follows it can land in the same second and read as pending, but that
checkpoint's summary is authored, so the policy leaves it alone rather than
replacing a conclusion with an excerpt. The consequence is deliberate and
tested: **a session with an authored summary is never auto-digested** — that
summary already captures the work, and digesting it would add nothing while
risking a downgrade. A stale *digest*, being mechanical, is refreshed.

Work is spent oldest-activity-first and bounded by
`LUMMENNA_AGENT_SESSION_CHECKPOINT_MAX_PER_PASS` (default 3, ≤50), so a backlog
drains across passes instead of becoming one long write burst inside an idle
window.

The pass runs in `SleepScheduler._maybe_consolidate` — the 03:00 cron and the
opportunistic idle check (CPU below `consolidation_cpu_percent`, on AC or
battery above `consolidation_battery_threshold`). A digest is a bounded write of
excerpts the agent already authored, so it belongs with idle-time maintenance,
never on a request path. `lummenna session auto-checkpoint [--dry-run]` runs the
identical policy deterministically for operators and tests.

### D2 — Content: an excerpt, never a conclusion

`build_digest()` **generates no text**. Every line is a truncated copy of a
message the agent (or its caller) already wrote into the palace. The summary is
prefixed with `[auto-digest]` and the words "excerpts, not a conclusion", so no
reader — agent or human — can mistake it for the agent's own conclusion:

```
[auto-digest] 2026-12-10T11:49:31+00:00 window=4 of 4 turns; excerpts, not a conclusion.
1. [user] what are the checkpoint policy options?
2. [assistant] trigger axes: volume, idleness, pressure, lifecycle, reminder
...
```

Bounds are applied three ways — the window
(`LUMMENNA_AGENT_SESSION_DIGEST_TURNS`, default 8, ≤100), the per-line length
(`DIGEST_LINE_CHARS = 500`, so one runaway message cannot starve the window),
and the total (`LUMMENNA_AGENT_SESSION_DIGEST_CHARS`, default 6000, always
clamped to `MAX_SUMMARY_CHARS` so no configuration can produce a summary the
store would reject). When the total would be exceeded the **oldest** lines are
dropped and the count of omitted turns is stated in the marker — the digest
never truncates silently.

A turn whose chunk is gone renders as `[content no longer stored]` and is
counted in the missing total. **Nothing is invented in its place**: an erased
body is a hole in the transcript, and a digest that papered over it would be a
fabrication.

### D3 — What the pass writes, and what it refuses to write

Each due session gets one `checkpoint(summary=<digest>, renew_ttl_days=<ttl>)`:
the digest as the summary, and the retention horizon renewed. That single call
is both the T1 heartbeat (renew + `updated_at`) and the T2 digest.

Refused, deliberately:

- **`state` and `tfc` are never written.** Those are the agent's own
  declarations; a background job forging them would be a false claim about what
  the agent knew. (This is the same rule that makes an autonomous checkpoint
  safe to trust: it only ever re-states what the agent already wrote.)
- **`state_json = 0` disables the digest** (`LUMMENNA_AGENT_SESSION_DIGEST_TURNS=0`),
  leaving the heartbeat only: renew + `updated_at`, summary untouched — not
  blanked.
- **A session with no digestable body** (every window turn erased) gets the
  heartbeat only. Renewing is honest; digesting nothing would be a fabrication.

### D4 — Ordering: expiry is decided before any checkpoint write

The sweep runs *before* the checkpoint stage, so a session that is both past
its TTL and idle with pending turns is expired and then invisible to the
checkpoint. Reversing the two would resurrect a session the retention policy
had already retired — and would make the TTL meaningless. Locked by
`test_sweep_runs_before_checkpoint_so_lapsed_work_is_not_resurrected`.

### D5 — Observability and failure semantics

Every autonomous checkpoint logs a structured event and writes an audit row
(`event_type='session_auto_checkpointed'`, actor = the agent id, action =
`auto_checkpoint`, metadata = digest/turns/missing/omitted). Autonomous and
caller-initiated checkpoints are therefore distinguishable in the log and in the
audit chain, which is what lets documentation state the behaviour truthfully.

Each stage is individually exception-guarded: a failing checkpoint stage logs
`stage="session_auto_checkpoint"` and the rest of the pass completes. A failing
audit write is suppressed — the checkpoint has already committed, and aborting a
maintenance pass over bookkeeping would be worse than a missing row.

### D6 — No LLM, no new dependency

The digest is extractive, so this ADR adds **no model dependency and no
inference cost**. `LocalLLM.summarize()` exists (`lummenna/sovereign/local_llm.py`)
and remains available for a later, explicitly opt-in abstractive tier behind
`enable_local_llm`; that tier is **not** in this ADR because its cost on a
constrained device needs a committed benchmark artifact before it can be claimed
(the MA-6 evidence bar), and because an abstractive summary is a *claim about
what the agent concluded*, which only the agent may make.

## Consequences

**Positive**

- Sessions stop dying at the TTL while work is in progress; a restarted agent
  finds a summary that says what was happening.
- Zero inference cost, zero new dependencies, bounded per pass.
- The "never overwrite an authored summary" rule means the autonomous path can
  never downgrade a human/agent conclusion — the failure mode people fear from
  background summarizers is excluded by construction.

**Negative / accepted risks**

- **An authored summary suppresses digesting entirely.** If an agent writes a
  summary once and then never again, the session's summary goes stale. That is
  the correct trade (the authored summary is the best available signal, and a
  mechanical excerpt must not silently replace it) but it means the digest is
  only a *fallback*, not a live view. Callers who want freshness should
  checkpoint explicitly.
- **One-second granularity.** `last_turn_at`/`updated_at` are `unixepoch()`
  seconds, so the pending signal is second-granular. The idle window (minutes)
  makes the pathological same-second case non-repeating, and condition 4 makes
  it harmless; an exact high-water mark would need a column, which is deferred
  to MA-4's provenance work rather than spent here.
- **The pass needs a scheduler.** `SleepScheduler` requires `apscheduler`. Where
  it is absent (API running without it, or a bare CLI), autonomous
  checkpointing does not run — the sleep-cycle stage logs the failure exactly
  as the other stages do, and `lummenna session auto-checkpoint` remains
  available.
- **Store-wide by design.** Maintenance crosses tenants on the machine's own
  store, as the sweep and consolidation already do; a tenant is a caller-facing
  scope for interactive operations, not a boundary a local maintenance pass may
  not cross.

## Alternatives considered

| Alternative | Why rejected |
|---|---|
| Checkpoint on every Nth turn (volume trigger) | Fires mid-task, digesting a window with no conclusion in it; adds writes to the request path. |
| TFC context-pressure trigger | No session-level pressure signal is fed to TFC today; coupling two subsystems before the evidence exists is speculative. |
| Shutdown hook (`atexit` / lifespan) | Covers orderly stops only, not the crash-and-restart case this exists for; the MCP stdio path has no reliable shutdown. |
| Abstractive summary via `LocalLLM` now | Adds real CPU/RAM cost behind a flag that defaults off, and makes a claim about conclusions only the agent may make. Deferred with an explicit evidence bar (MA-6). |
| New `summary_origin` column | Would settle provenance exactly — and needs migration 0008, which ADR-0001 holds for MA-1. The `[auto-digest]` marker carries the same information in the text a reader sees, and the column belongs with MA-4's provenance completion. |
| Checkpoint inside the API/MCP request path | Latency on the hot path; the codebase deliberately moved per-request setup off it. |

## Acceptance criteria — implementation gate

All criteria are met and covered by tests:

- [x] Due predicate implements all four conditions (status, pending turns,
      idle window, absent-or-digest summary) with a test per condition.
- [x] Digest is bounded (window, per-line, total), labelled, chronological, and
      omits oldest-first with a stated count; missing bodies are reported, never
      fabricated.
- [x] `state`/`tfc` are never written by the policy; `digest_turns=0` performs
      the heartbeat with the summary untouched.
- [x] An authored summary is never overwritten; a stale digest is refreshed.
- [x] Idempotent: a second pass immediately after the first does nothing.
- [x] The sleep cycle performs the policy with no caller; a failing stage logs
      and the pass completes; the sweep-before-checkpoint ordering is enforced.
- [x] Bounded work per pass, oldest-first; a backlog drains across passes.
- [x] CLI runs the identical policy deterministically, with `--dry-run`.
- [x] `python -m lummenna.dev`, `ruff check`, `mypy`, and the suite are clean on
      the changed files; docs (this ADR, the plan, README, CHANGELOG) updated in
      the same change.