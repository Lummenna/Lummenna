# ADR-0005: Targeted Online Learning During and After Agentic Sessions

- **Status:** Accepted — **implemented** (Community, shipped 2026-12-15)
- **Date:** 2026-12-15
- **Supersedes:** none
- **Related:** ADR-0002 (MA-S session persistence); ADR-0003 (MA-S2 autonomous checkpoint — this ADR runs inside its per-session loop); ADR-0004 (MA-S3 semantic summary)
- **Code:** `lummenna/force/mnemonic/online_learning.py` (`apply_online_step`, `learn_from_session_feedback`, `consolidation_stage`), `lummenna/force/mnemonic/user_profile.py` (`get_vm_weights`), `lummenna/force/mnemonic/store.py` (learned-weights read on the write path), `lummenna/conversation.py` (`learn_online`, `consolidate_session`, scoped `vm_weights` on `store_turn`, session attribution on feedback rows), `lummenna/sessions.py` (`autonomous_checkpoint` replays each due session's feedback)
- **Surfaces:** `POST /v1/sessions/{id}/consolidate`, `lummenna_session_consolidate` (MCP), `lummenna session consolidate` (CLI)
- **Tests:** `tests/test_online_learning.py`

---

## Context

Lummenna has a feedback loop and it did not close. `learn_weights_from_feedback`
re-fit the seven V(m) weights from `feedback_log`, and
`ConversationMemory._maybe_learn_weights` invoked it — but only from
`log_explicit_feedback`, which is reachable only from `POST /v1/feedback` and the
`lummenna_feedback` MCP tool. Three gaps made it inert in practice:

1. **The learned weights were never read back.** They were written to
   `user_profile.vm_weights_json` and nothing loaded them. `store_memory`
   always scored with `DEFAULT_WEIGHTS`, so learning changed no retrieval
   result. The column was a write sink.
2. **The only trigger was a manual external rating.** Implicit feedback — every
   chunk a turn actually used — triggered nothing, and no session-end or idle
   path ran learning at all.
3. **No signal was targetable.** `feedback_log` has `session_id`/`turn_id`
   columns and no writer populated them, so nothing could say which session
   produced which signal.

The consequence is that the memory palace behaved identically after an agent's
thousand-turn session as it did before: same weights, same scores, same
retrieval order.

## Decision

### D1 — Two learners, with strict, non-overlapping jobs

The existing batch optimiser stays as it is: a periodic deep re-fit that needs
SciPy, needs ≥10 rows, and re-derives the whole history. The new learner is one
bounded SGD step per signal, scoped to one chunk and one session. It replaces
nothing.

The step is the plain update for `sigmoid(dot(w, f))`: gradient
`sigmoid'(z) * f`, ascent `+lr * f` for a positive label, descent `-lr * f`
otherwise. Near any interior score `sigmoid'` is bounded away from zero on both
sides, so a fixed step is a valid constant-learning-rate descent. Each step is
projected into `[0.01, 0.99]`, which is the interval the V(m) contract already
demands and the batch optimiser already enforces.

The two learners are allowed to disagree. That is fine: they answer different
questions ("what does this session say is valuable" versus "what has all
history said"), and the batch path remains the authority at idle time.

### D2 — Attribution first, targeting second

`feedback_log.session_id` and `.turn_id` are now written by
`ConversationMemory._write_feedback`. `store_turn` records the assistant turn
number, then attributes the implicit feedback for that exchange to it. Without
attribution there is nothing to target; with it, `learn_from_session_feedback`
replays a session's own rows in write order.

Attribution is optional and NULL-safe: a rating outside any session stays NULL,
and a store whose schema predates the column makes the pass an honest no-op
rather than a crash.

### D3 — Read-back at the write boundary

`store_memory` resolves `vm_weights` as before, then falls back to
`get_vm_weights(conn, "default")`. Callers that know their user scope and need it
— `ConversationMemory.store_turn` — pass the scoped weights explicitly, because
`store_memory` is a module-level API with no `user_id` parameter of its own.

A missing profile, a NULL/absent `vm_weights_json`, or a corrupt blob all yield
`{}` and fall through to `DEFAULT_WEIGHTS` in `compute_vm`: the same result as
before this read path existed, never an invented weight.

### D4 — Three trigger points, one learning path

- **During a session.** `ConversationMemory.learn_online` applies one step on the
  request path. It is a handful of arithmetic operations plus one small
  committed row, so it has no reason to wait for idle time.
- **At session end.** `ConversationMemory.consolidate_session` (and the API /
  MCP / CLI surfaces that call it) replays the session's own feedback.
- **At idle time.** `autonomous_checkpoint` replays each due session's feedback
  before its digest, so a session that produced feedback but never triggered a
  consolidation is still learned from; `sleep.py` adds a
  `session_online_learning` stage for sessions that were never due at all,
  bounded by `agent_session_learning_max_sessions` so a backlog cannot turn one
  idle window into a write burst.

All three funnel into the same function, so the live step and the replay step
cannot drift apart in arithmetic.

### D5 — What is not claimed

No accuracy claim is made. The step does not converge to the batch optimum, and
no benchmark in `benchmarks/` measures a V(m) change from it. What it does is
bounded, attributable, and auditable: each step is visible in the weights and
each feedback row remains in `feedback_log`.

No license gate. This is core memory behaviour on the same footing as sessions,
decay, and the batch learner.

## Consequences

- The feedback loop now closes: a rating changes the weights, the weights change
  the next stored chunk's score, and the score is what retrieval ranks on.
- Implicit feedback is now load-bearing. Previously it was written and ignored.
- `user_profile.vm_weights_json` has a reader, so a corrupt value on a legacy
  store degrades to defaults instead of silently persisting.
- Two optimisers run over the same weights. The batch path re-writes the whole
  vector and will overwrite online steps; that is the intended authority order
  and is why the online path stays bounded rather than cumulative.