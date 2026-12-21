---
spec_id: ark-governed-memory
title: "ARK — Agent Runtime Knowledge: governed memory as an IdentArk plane capability"
codename: ARK
version: 0.1.0-draft
status: proposal — design only, nothing built
date: 2026-12-21
owner: IdentArk engineering
co_author_context: shaped from the Lummenna × IdentArk collaboration proposal (docs/partners/, 2026-12-15); corrections logged in docs/partners/LUMMENNA-COLLABORATION-FEEDBACK.md
audience: IdentArk engineering (primary), QuantumindSSI / Lummenna engineering (provider side)
verification: every existing-code cite below was verified against identark main @ SDK v1.4.0 / OpenAPI v0.1.0 and lummenna-enterprise branches fix-mcp-ci-green / fix-mcp-ma1 on 2026-12-21
---

# ARK — Agent Runtime Knowledge

**ARK** is an IdentArk control-plane feature that makes durable agent memory a
**governed capability**: agents remember and recall across sessions through the
plane, every memory operation is risk-scored, budget-reserved, approval-gated
where required, metered, and audit-chained — while the memory **content itself
never leaves the sovereign storage node** (in the reference deployment, a
Lummenna palace; the design is provider-agnostic).

> One sentence: **IdentArk governs the memory; the palace holds it.**

---

## 1. Why ARK exists

### 1.1 The gap, stated against verified code

- **IdentArk today** governs *spend and action*: sessions carry `cost_cap_usd`
  (`CreateSessionRequest`, default 5.0), governed actions run through
  `request_capability()` → `POST /gateway/requests` with grants, budget
  reservation, HITL approval, idempotency keys, and credential-free execution
  (`identark/gateways/control_plane.py:421–447`); decisions come from ACS
  (`POST /v1/acs`, allow/deny/modify, guides/acs.mdx); inventory comes from AGBOM
  (`/v1/agbom/agents/{id}`, `/v1/agbom/org`); enforcement includes deny-on-timeout
  approvals and an org kill-switch (guides/mcp-hitl.mdx). What it does **not**
  govern is an agent's *continuity*: a session that ends is cold on the next run,
  and `CapabilityProvider` today is `Literal["stripe", "paystack", "github", "aws"]`
  (`control_plane.py:54`) — memory is not a capability.
- **Lummenna today** holds the continuity: resumable sessions
  (`sessions.py:309` DDL with `agent_id`/`tenant_id`/`summary`/`state_json`;
  `restore` at `sessions.py:942`), hybrid retrieval at a single chokepoint
  (`fusion.py` `fuse_and_rerank`, tenant predicate in SQL), bi-temporal provenance
  (`force/mnemonic/provenance.py`), a hash-chained audit log
  (`audit.py:28/67/86/187`), tenant-scoped MA-1 principals (`scope.py:148`,
  migration 0008), and encryption-at-rest + multi-tenancy as gated Pro features
  (`licensing.py PRO_FEATURES`). What it does **not** have is credential/cost
  governance for the egress its own features create (consolidation LLM calls,
  digest summarisers) — the gap the companion broker proposal targets.

ARK is the union: memory operations become plane-governed capabilities, so they
inherit everything the plane already governs, and the memory node gets a governed
egress path for its own internal work.

### 1.2 What combination unlocks (measurable, not aspirational)

| Property | Where it comes from | How it is measured |
|---|---|---|
| Sessions resume warm instead of cold | palace `restore` + plane session continuity | resume rate: first turn restores vs begins (palace session table) |
| Memory egress is governed, not ambient | `ark.remember`/`ark.recall` as capabilities | every op has a grant, a decision, a meter row |
| Spend stops before it hurts | `cost_cap_usd` + `402 cost_cap_exceeded` (exceptions.py:83–100) | cap hits logged, never invoices |
| Procurement-accepted governance story | AGBOM memory inventory + two hash chains cross-linked | inventory artifact per agent |
| Sovereignty preserved | content stays in palace; plane holds decisions only | no chunk/room/payload field exists in any plane table (§6) |

---

## 2. Goals and non-goals

**Goals**

1. Add `memory` to the governed-capability surface with two core capabilities:
   `ark.remember` (write) and `ark.recall` (read), plus `ark.forget` and
   `ark.session_checkpoint` as extensions.
2. Every ARK operation passes ACS evaluation (`allow | deny | modify`) and is
   recorded in the plane audit chain; recalls of sensitive content can require
   HITL approval.
3. Extend AGBOM with a memory section so an agent's memory footprint is an
   inventoried artifact.
4. Extend sessions with a `memory_policy` so per-session recall scope and
   write-through are declarative.
5. Meter memory operations in the plane's existing billing vocabulary so ARK
   usage is revenue-shaped like every other capability.
6. Keep the trust boundary absolute: **the plane stores no memory content; the
   provider node stores no plane secrets.**

**Non-goals**

- Payment rails (`stripe`/`paystack` capabilities) — explicitly out of scope,
  matching the companion pilot doc's non-goals.
- A plane-side vector store. ARK governs memory; it does not host it.
- Unifying identity systems: palace `principal_key` (PBKDF2, who may call the
  memory API) and plane `csk_` keys (what an agent may spend) stay separate trust
  domains bound by opaque ids — same decision as the companion broker doc §4.4.
- Merging audit chains: palace `audit_log`/`gateway_event` chain and plane
  `mcp/audit/chain` stay independent, cross-linked by id.
- Replacing the companion credential-broker proposal. ARK and the broker share
  the P0 mock-plane work and the identity decision, but solve different halves
  (broker = agent's *outbound* egress; ARK = agent's *continuity*).

---

## 3. Architecture

```
┌─────────────────────────── Agent host ───────────────────────────┐
│  Copilot / Codex / Claude / Goose / Zed / Cline / OpenCode / …   │
│            │ SDK: gateway.request_capability("ark.recall", …)    │
└────────────┼─────────────────────────────────────────────────────┘
             ▼
┌─────────────────────────── IdentArk plane ───────────────────────┐
│  /v1/gateway/requests ──► grant check ──► budget reservation     │
│        │                                                         │
│        ▼                                                         │
│  ACS evaluate(action={tool:"ark.recall",…}) → allow|deny|modify  │
│        │            (HITL queue if policy threshold; deny on     │
│        ▼              timeout)                                   │
│  audit chain row ──► provider dispatch ──► meter row             │
│        │                                                         │
│  AGBOM memory section ◄── (periodic sync + on-write events)      │
└────────┼─────────────────────────────────────────────────────────┘
         ▼  narrow provider API (mTLS + provider-scoped key)
┌─────────────────────────── Memory node ──────────────────────────┐
│  ARK provider adapter (reference: Lummenna)                      │
│    recall   → hybrid retrieval (fusion.py chokepoint, MA-1       │
│               scope ladder ANDed into candidate SQL)             │
│    remember → store + provenance row (bi-temporal)               │
│    forget   → managed lifecycle (decay/interference/eviction),   │
│               supersession rows — never deletes                  │
│    checkpoint → session restore/checkpoint (sessions.py)         │
│  content at rest: SQLCipher / Fernet (gated Pro features)        │
│  local hash chain: gateway_event-style rows, cross-linked by     │
│  plane execution_id                                              │
└───────────────────────────────────────────────────────────────────┘
```

**Why this shape.** The plane already knows how to run a governed action:
`request_capability()` posts `{capability_id, provider, payload, idempotency_key}`
to `/gateway/requests`, the plane "checks the grant, reserves any budget, waits
for human approval when the grant requires it, and executes with a credential the
agent never sees. Reusing an idempotency key returns the recorded outcome instead
of acting twice" (control_plane.py:421–433 docstring — verified). ARK adds a
*provider*, not a protocol. Everything else (ACS, HITL, audit, metering, AGBOM)
attaches to the existing path.

---

## 4. Core concepts

| Concept | Definition | Lifetime |
|---|---|---|
| **Memory binding** | plane agent ↔ provider node + tenant + palace principal mapping; mirrors the broker's `gateway_binding` but owned plane-side as part of the agent record | long-lived, operator-configured |
| **Memory grant** | which `ark.*` capabilities an agent may invoke, with per-capability rate and risk thresholds; a grant is *not* a decision | long-lived, admin-set |
| **Recall decision** | one ACS outcome for one `ark.recall`/`ark.remember`: `decision`, `reason`, `risk_score` | per operation |
| **Memory policy** | per-session declarative scope: which rooms/loci are recallable, write-through on/off, checkpoint frequency | per session |
| **Memory inventory** | AGBOM section: per-agent room/chunk counts, last write, grant set, decision histogram | synced artifact |
| **Memory freeze** | kill-switch consequence: writes halted, reads read-only or denied per policy, in-flight recalls completed then stopped | until kill-switch reset |

---

## 5. API surface

All new surfaces are additive to OpenAPI v0.1.0. Existing endpoints keep their
contracts. (G1/G2 in the feedback doc must land first: publish schemas for
`/v1/acs` and `/gateway/*` — ARK schemas are written to drop into those.)

### 5.1 Capability provider extension

```python
# identark/gateways/control_plane.py:54 — before
CapabilityProvider = Literal["stripe", "paystack", "github", "aws"]

# after
CapabilityProvider = Literal["stripe", "paystack", "github", "aws", "memory"]
```

Capabilities: `ark.remember`, `ark.recall`, `ark.forget`, `ark.session_checkpoint`.
They flow through the unchanged `POST /v1/gateway/requests`:

```json
{
  "capability_id": "ark.recall",
  "provider": "memory",
  "payload": {
    "query": "…",
    "top_k": 8,
    "rooms": ["conversations"],
    "session_id": "sess_…",
    "as_of": null
  },
  "idempotency_key": "<sha256(agent_id ‖ session_id ‖ capability ‖ payload)>"
}
```

`ark.remember` payload:

```json
{
  "capability_id": "ark.remember",
  "provider": "memory",
  "payload": {
    "content_type": "conversation_turn | summary | fact | artifact",
    "content_ref": "<provider-side pointer OR inline content ≤ 32 KiB>",
    "rooms": ["conversations"],
    "session_id": "sess_…",
    "provenance": { "source": "agent", "turn_id": "…" }
  },
  "idempotency_key": "…"
}
```

**Inline vs pointer:** inline content ≤ 32 KiB travels in the request body and is
forwarded to the provider over the provider channel — it never lands in a plane
table (§6). Larger payloads use `content_ref`, a provider-side pointer (the same
pattern as `credential_ref`: a pointer that is never dereferenced by the plane).

### 5.2 ACS action vocabulary for memory

`POST /v1/acs` accepts arbitrary `action` objects today (guides/acs.mdx). ARK
formalises four action tools; the envelope is unchanged:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "evaluate",
  "params": {
    "action": { "tool": "ark.recall", "args": { "rooms": ["…"], "top_k": 8,
                "sensitivity_hint": "unknown" } },
    "context": { "agent": { "id": "agent_…" }, "user": { "id": "user_…" },
                 "session": { "id": "sess_…", "cost_cap_usd": 5.0,
                              "consumed_usd": 1.20 } }
  }
}
```

Result vocabulary (unchanged): `{decision: allow|deny|modify, reason, risk_score}`.
`modify` for ARK means *narrowed recall*: the response may add `args.rooms`,
`args.top_k`, or `args.max_chunk_age_days` restrictions the provider must apply.
Flattening `modify` to allow/deny loses the narrowing — providers must record it
verbatim (same rule as the broker's `gateway_lease.decision`).

Risk dimensions ACS should score for memory actions (initial set):

| Dimension | Signal | Effect |
|---|---|---|
| Tenant/room scope violation | room not in session `memory_policy` | deny |
| Sensitivity | provider-reported sensitivity hint on chunks (PII class) | deny or HITL |
| Recall volume | `top_k` × room size; unbounded recalls | modify (cap `top_k`) |
| Freshness | `as_of` beyond provenance horizon | deny |
| Spend interaction | `consumed_usd` near `cost_cap_usd` | modify (smaller recall) |
| Write amplification | `ark.remember` rate vs grant threshold | deny / HITL |

### 5.3 Session extension — `memory_policy`

Additive field on `CreateSessionRequest` (existing fields untouched):

```json
{
  "agent_id": "agent_…",
  "credential_ref": "secret/orgs/{org}/providers/openai",
  "cost_cap_usd": 5.0,
  "memory_policy": {
    "recall_rooms": ["conversations"],
    "write_through": true,
    "checkpoint": "on_session_end | every_n_turns",
    "checkpoint_every_n_turns": 10,
    "max_recall_age_days": null,
    "sensitivity_floor": "none | pii_masked | pii_denied"
  }
}
```

`GET /v1/sessions/{session_id}` returns the effective policy. `GET /v1/sessions/cost`
is unchanged and remains the authoritative per-session cost signal (the companion
broker doc's `get_session_cost()` integration point).

### 5.4 AGBOM extension — memory section

Additive to `GET /v1/agbom/agents/{agent_id}` and `/v1/agbom/org`:

```json
{
  "memory": {
    "binding": { "provider": "memory", "node_id": "lum_…", "tenant": "…" },
    "grants": ["ark.remember", "ark.recall"],
    "rooms": 3,
    "active_chunks": 1240,
    "last_write_at": "2026-12-21T09:00:00Z",
    "decisions_30d": { "allow": 412, "deny": 7, "modify": 31, "pending": 0 },
    "audit_link": { "kind": "provider_chain", "head_hash": "…" }
  }
}
```

Counts and hashes sync from the provider node via a signed status report (§7.3);
the plane never receives chunk content to compute them.

### 5.5 Kill-switch behaviour — memory freeze

`POST /v1/mcp/kill-switch` (existing) gains ARK semantics:

1. New `ark.*` requests: denied at grant check, `memory_freeze` audit row.
2. In-flight recalls: completed, then no further pages.
3. `ark.remember`: halted (writes freeze with the kill-switch; reads may continue
   read-only per org setting `memory_freeze_mode: full | reads_only`).
4. `POST /v1/mcp/kill-switch/reset` lifts the freeze; the provider resumes grants
   only after its own revocation sweep clears expired leases (mirrors the broker
   doc's P3 sweep).

### 5.6 Metering and billing units (answers companion §10.4 for memory)

| Unit | Metered on | Notes |
|---|---|---|
| `memory_ops` | every `ark.*` execution that reaches the provider | deny/timeout produce a decision row, not an op charge |
| `memory_tokens_recalled` | 1/1k tokens of recalled content attributed to a session | rolls into the same usage view as `llm:invoke` |
| `memory_stored_ops` | `ark.remember` writes above the free tier | optional per-org |

`GET /v1/usage` gains the two memory series; `402` handling is unchanged — a
recall that would push `consumed_usd` past `cost_cap_usd` is denied *before*
egress (fail-closed, §8).

---

## 6. Data model — what the plane stores vs what the provider holds

**Hard invariant (test-enforced, mirroring the broker doc's rule):** no plane
table may contain memory content — no chunk text, no room names beyond policy
scope, no summary bodies, no `content_ref` targets' contents. Plane-side storage
is limited to:

| Plane-side object | Contents | Source of truth |
|---|---|---|
| Agent memory binding | provider id, node id, tenant id, palace principal id (opaque), grant set | operator config |
| Memory grant rows | capability, rate threshold, risk threshold | admin API |
| Decision/audit rows | action tool, decision, reason, risk_score, execution_id, meter deltas | per request (existing audit chain) |
| AGBOM memory section | counts, hashes, histograms (no content) | signed provider status reports |
| Session memory_policy | policy JSON (no content) | session create |

**Provider-side (reference: Lummenna) holds everything else**, reusing existing
structures — no new palace tables beyond the companion broker's migration:

| ARK operation | Palace implementation (verified) |
|---|---|
| `ark.recall` | `fusion.py` `fuse_and_rerank` retrieval with MA-1 scope predicate ANDed into candidate SQL (`scope.py` ladder) — a chunk outside the caller's ladder is indistinguishable from a nonexistent one |
| `ark.remember` | store + bi-temporal provenance row (`force/mnemonic/provenance.py`) — supersession is a row, never a delete |
| `ark.forget` | managed lifecycle: time-decay, interference, budget eviction; auditable supersession |
| `ark.session_checkpoint` | `sessions.py` checkpoint/`restore` (`agent_session.state_json`, `summary`, `tfc_json`) |
| local audit | hash chain via `audit.py` (`compute_entry_hash`/`_last_entry_hash`), rows cross-linked by plane `execution_id` |
| at rest | SQLCipher whole-DB or Fernet field-level (gated `encryption_at_rest` Pro feature) |

**Cross-chain join:** plane audit row carries `execution_id`; provider audit row
carries the same `execution_id` plus its own `entry_hash`/`prev_hash`. Either
chain verifies independently; the join is traceable in both directions (same
decision as the broker doc §4.4 — two chains, cross-linked, never merged).

---

## 7. Provider contract (what a memory node must implement)

ARK is provider-agnostic; the reference provider is Lummenna. A provider must
expose, over an authenticated channel (mTLS + provider-scoped plane key):

### 7.1 Required endpoints

| Endpoint | Maps to (Lummenna reference) | Contract |
|---|---|---|
| `POST /ark/recall` | `fusion.fuse_and_rerank` + MA-1 filter | body: query, top_k, rooms, session principal id, as_of; returns chunks + provenance ids + sensitivity hints; **honours `modify` narrowing verbatim** |
| `POST /ark/remember` | store + provenance write | body: content or content_ref, rooms, provenance; returns chunk ids + provenance ids |
| `POST /ark/forget` | lifecycle/eviction trigger | body: scope (room/chunk id range), mode; returns superseded ids |
| `POST /ark/checkpoint` / `GET /ark/checkpoint/{id}` | `sessions.py` checkpoint/restore | body: session state snapshot ref; returns restore handle |
| `GET /ark/status` | counts + chain head | signed status report for AGBOM sync (§7.3) |

### 7.2 Required behaviours

1. **Scope enforcement at the chokepoint.** Recall results are filtered by the
   MA-1 ladder before egress; the provider never trusts the plane to filter.
2. **Fail closed.** Provider unreachable / malformed lease / scope violation →
   the plane records the failure and the operation does not run. No plaintext
   fallback exists on either side.
3. **Identity binding.** The provider resolves the caller to a palace principal
   and requires the recall's `session_id` to match its owning agent — the
   companion broker's P2 identity decision (option 3), applied to ARK. **No
   real binding before this is decided.** (Verified basis: `agent_session` DDL
   carries `agent_id` + `tenant_id`, `sessions.py:309`.)
4. **No secrets out.** The provider channel carries content and ids only; the
   plane's `csk_` keys never reach the node, and the node's palace
   `principal_key` hashes never reach the plane.

### 7.3 Status reports (AGBOM sync)

Provider emits a signed report (room count, active chunk count, last write,
decision histogram, local chain head hash). Plane verifies the signature with the
provider's registered public key and merges into AGBOM. No content, no chunk
ids — counts and hashes only.

---

## 8. Failure model (fail closed everywhere)

| # | Condition | Behaviour | Plane record |
|---|---|---|---|
| 1 | No memory grant for agent | deny at grant check | decision row, no op charge |
| 2 | Memory freeze active (kill-switch) | deny per §5.5 | `memory_freeze` row |
| 3 | ACS `deny` | operation does not run | audit row with `reason` |
| 4 | ACS `modify` | provider applies narrowing verbatim; refusal to narrow = deny | decision + applied-narrowing row |
| 5 | Approval timeout | **deny** (existing HITL fail-safe, guides/mcp-hitl.mdx:60) | timeout row |
| 6 | Recall would breach `cost_cap_usd` | deny before egress; `402` semantics | cap row with `cap_usd`/`consumed_usd` |
| 7 | Provider unreachable | bounded retries (3, exponential — same as SDK `_request`), then error; **no fallback** | network row |
| 8 | Provider scope violation / forged session id | deny; provider records denial locally too | two independent rows, cross-linked |
| 9 | Idempotency-key replay | return recorded outcome, never re-execute (existing behaviour) | recorded outcome |

---

## 9. SDK surface (identark package)

```python
from identark import ControlPlaneGateway

async def main():
    gw = ControlPlaneGateway(...)  # unchanged; zero credentials in agent
    # write a turn to governed memory
    await gw.request_capability(
        "ark.remember", "memory",
        {"content_type": "conversation_turn", "content_ref": None,
         "rooms": ["conversations"], "session_id": gw.session_id,
         "provenance": {"source": "agent"}},
        idempotency_key=akey(agent_id, gw.session_id, "ark.remember", turn),
    )
    # recall with governance
    res = await gw.request_capability(
        "ark.recall", "memory",
        {"query": "what did we decide about the cap?", "top_k": 8,
         "rooms": ["conversations"], "session_id": gw.session_id},
        idempotency_key=rkey(agent_id, gw.session_id, "recall", q),
    )
```

Deliverables:

1. `CapabilityProvider` literal extended (`"memory"`).
2. Typed helpers: `identark.ark.remember_payload(...)`, `recall_payload(...)`,
   `checkpoint_payload(...)` (pydantic-style validation like `validation.py`).
3. `MemoryPolicy` model + `memory_policy` on session-create helpers.
4. `MockGateway` (`identark/testing/mock_gateway.py`) gains an in-memory ARK
   fake so A0 needs no provider — mirrors how the broker's P0 uses `LocalGatewayBridge`.
5. Example: `examples/ark_memory_agent.py` — resume-warm session demo.

---

## 10. Security and privacy posture

- **Content sovereignty.** Plane stores zero content (§6 invariant, test-enforced
  both sides). A compromised plane learns *that* an agent recalled and *how much*
  it cost — not *what* it recalled.
- **Two identity systems, bound by opaque id.** Palace `principal_key` vs plane
  `csk_`; merging them would give one compromise both (broker doc §4.4 decision,
  inherited unchanged).
- **Two audit chains, cross-linked by `execution_id`.** Either side independently
  verifiable (`/v1/mcp/audit/chain/verify` plane-side; `verify_audit_chain`
  provider-side).
- **Self-asserted MCP identity.** ARK inherits the broker's P2 gate: session-owner
  match required before real bindings (§7.2.3). For ARK this is sharper than for
  the broker: a forged `agent_id` on a recall is a **cross-agent read**, not just
  an unauthorised spend.
- **Sensitivity hints are metadata, not content.** Providers may attach PII-class
  hints for ACS scoring; hints are coarse classes, never the sensitive value.
- **`ark.forget` is auditable.** Supersession rows, never deletes — bi-temporal
  provenance already in the reference provider.

---

## 11. Staging

Aligned with the companion broker's P0–P3 so the shared work (mock plane,
identity decision, schema discipline) happens once.

| Stage | Duration | IdentArk scope | Provider (Lummenna) scope | Exit criteria |
|---|---|---|---|---|
| **A0 — capability skeleton** | 2 wks | `CapabilityProvider += "memory"`; ARK payload models; ACS action vocabulary; SDK helpers + MockGateway fake; OpenAPI schemas (lands with G1/G2) | none | mock-plane recall/remember round-trip in CI; no-secrets invariant test green |
| **A1 — provider adapter (reference: Lummenna)** | 4 wks | provider channel (mTLS), grant rows, AGBOM memory section, status-report verification | `ark/*` endpoints on palace REST; MA-1 filter on recall; session-owner check | one governed recall+remember against a real palace; both chains verify; `modify` narrowing exercised |
| **A2 — policy, metering, HITL** | 6 wks | `memory_policy` on sessions; memory metering series in `/v1/usage`; sensitivity-dimension ACS scoring; HITL for sensitive recalls | provenance-hint emission; freeze handling | cost-cap interaction tested (402-before-egress); freeze/unfreeze cycle; metered billing reconciles |
| **A3 — GA hardening** | 4 wks | kill-switch memory semantics; inventory sync hardening; public docs | revocation sweep; freeze propagation | joint security review; public ARK docs; ≥1 design partner live |

Dependencies: A1 needs the companion broker's identity decision (shared gate) and
the Lummenna-side migration (0010 per correction C1 in the feedback doc). A2 needs
G5 (metered-unit docs). A0 is fully independent and can start now.

---

## 12. Acceptance criteria

1. **No-content invariant:** automated test inserts content-shaped values into
   every plane-side ARK table → raises; provider-side test asserts recall
   egress contains only chunks the caller's MA-1 ladder authorises.
2. **Fail-closed matrix:** all nine §8 rows have a CI test producing the stated
   record and no egress.
3. **Chain cross-link:** a tampered plane audit row is detected by
   `/v1/mcp/audit/chain/verify`; a tampered provider row by
   `verify_audit_chain`; `execution_id` joins resolve in both directions.
4. **Idempotency:** duplicate idempotency key returns the recorded outcome;
   never a second provider call (existing plane behaviour, extended test).
5. **Freeze:** kill-switch during an active recall stream stops further pages;
   reset resumes only after provider sweep.
6. **Metering accuracy:** `memory_tokens_recalled` reconciles against provider-
   reported token counts within 1% on the A1 corpus.
7. **Identity gate:** a recall with a `session_id` owned by a different agent is
   denied on both sides, with cross-linked denial rows.
8. **SDK parity:** `DirectGateway`-style local dev path for ARK via MockGateway;
   agent code identical between mock and plane (the AgentGateway Protocol promise,
   gateway.py:29).

---

## 13. Open questions

| # | Question | Owner | Blocks |
|---|---|---|---|
| Q1 | `modify` narrowing: should the plane re-validate a narrowed recall (e.g. re-run ACS on the narrowed args) or trust the provider to apply verbatim? Recommend: plane trusts verbatim + provider audit row; re-validation doubles latency. | joint | A1 |
| Q2 | Cross-provider recall (agent recalls from two palace nodes): per-session `recall_rooms` namespace collision? Recommend: room names are provider-scoped (`lum:conversations`), v1 supports one binding per session. | IdentArk | A2 |
| Q3 | `content_ref` pointers: reuse the broker's `credential_ref` pointer pattern (never dereferenced by plane) — confirm the palace's ref namespace cannot be confused with credential refs. | joint | A1 |
| Q4 | Freeze mode default: `reads_only` vs `full`. Recommend `full` default (conservative), org-configurable. | IdentArk | A3 |
| Q5 | Does `ark.remember` write-through bypass need its own grant distinct from `ark.remember`? (Palace-internal writes vs agent-initiated writes.) Recommend: one grant, `provenance.source` distinguishes. | joint | A2 |

---

## 14. Appendix — verified code references (2026-12-21)

**IdentArk (`identark` @ SDK 1.4.0, OpenAPI v0.1.0):**

| Cite | Fact |
|---|---|
| `pyproject.toml:7` | version 1.4.0 |
| `docs-site/api-reference/openapi.json` | v0.1.0, 95 paths; `/v1/acs` has no requestBody schema, `{}` response schema; no `/gateway/*` paths |
| `identark/gateway.py:29` | `@runtime_checkable class AgentGateway(Protocol)`; `get_session_cost` at :119 |
| `identark/gateways/control_plane.py:54` | `CapabilityProvider = Literal["stripe","paystack","github","aws"]` |
| `identark/gateways/control_plane.py:356–395, 588` | `resolve_credential` deprecated since 1.4.0; 403 unless `credentials:resolve` + exportable |
| `identark/gateways/control_plane.py:421–447` | `request_capability` → `/gateway/requests`; `get_capability_execution` → `/gateway/executions/{id}` |
| `identark/gateways/control_plane.py:614` | `credentials:resolve` not in presets; agent keys cannot hold it |
| `identark/exceptions.py:83–100` | `CostCapExceededError` → 402 `cost_cap_exceeded` |
| `docs-site/guides/acs.mdx` | JSON-RPC envelope; allow/deny/modify; `acs:evaluate` in `invoke` preset; always HTTP 200 |
| `docs-site/quickstart.mdx:39` | `invoke` = `llm:invoke` + `acs:evaluate` + all read scopes |
| `docs-site/guides/mcp-hitl.mdx:60` | approval timeout → deny; kill-switch `POST /v1/mcp/kill-switch` |
| `docs-site/guides/limits-and-errors.mdx` | 402 body carries `cap_usd`, `consumed_usd`, `session_id`; 403 `insufficient_scope` |
| OpenAPI paths | `/v1/agbom/agents/{agent_id}`, `/v1/agbom/org`, `/v1/mcp/audit/chain/verify`, `/v1/mcp/kill-switch`, `/v1/sessions/cost`, `/v1/usage` |
| `CreateSessionRequest` schema | `agent_id`, `model`, `provider`, `credential_ref`, `cost_cap_usd` (default 5.0) |
| `ApiKeyInfo` schema | `id`, `name`, `scopes`, `key_prefix`, `created_at`, `expires_at`, `is_active` |
| `AgentResponse` schema | `id`, `name`, `agent_key`, `model`, `provider`, `credential_ref`, … |

**Lummenna (`lummenna-enterprise`, branches verified 2026-12-21):**

| Cite | Fact |
|---|---|
| `fix-mcp-ci-green` / `fix-mcp-ep3` | `CURRENT_SCHEMA_VERSION = 9`; migration 0009 "enterprise identity: principals, keys, roles (EP-P3)"; `advanced_auth` built+gated in `PRO_FEATURES` |
| `fix-mcp-ma1` | `CURRENT_SCHEMA_VERSION = 8`; `scope.py` with `credential_ref` (migration 0008), `resolve_principal` at :148 |
| `sre_pipeline_run` | **absent from every branch** (see feedback doc C1) |
| `lummenna/config.py:123/:233` (ci-wide), `:136/:264` (HEAD) | `sovereign: bool = True`; `assert_sovereign` |
| `lummenna/brand/errors.py:166, :217` | `SovereignViolationError`; `LicenseRequiredError` |
| `lummenna/audit.py:28/67/86/187` | `compute_entry_hash` / `_last_entry_hash` / `log_audit_event` / `verify_audit_chain` |
| `lummenna/sessions.py:309, :942` | `agent_session` DDL (`agent_id`, `user_id`, `tenant_id`, `summary`, `state_json`, `tfc_json`, `room`, `expires_at`); `restore` |
| `lummenna/fusion.py` | `fuse_and_rerank`; tenant predicate in candidate SQL |
| `lummenna/force/mnemonic/provenance.py`, `retrieval_temporal.py` | bi-temporal provenance |
| `lummenna/licensing.py` | `PRO_FEATURES` built+gated only; `PLANNED_PRO_FEATURES` for unbuilt; `agent_gateway` in neither (feedback doc C3) |
| `lummenna/integrations/mcp_server.py:516` | `agent_id: str` trusted tool argument (no `_principal_for` anywhere — feedback doc C2) |
| repo-wide | no `lummenna/gateway/` module; zero `identark` refs in `lummenna/*.py` |

---

*ARK is a proposal. Nothing in this document is built on either side. It is
reviewable, and every "exists today" statement in it carries a file-and-line cite
verified on 2026-12-21.*