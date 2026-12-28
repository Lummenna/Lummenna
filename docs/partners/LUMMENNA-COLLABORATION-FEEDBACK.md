---
doc_id: lummenna-collaboration-feedback
title: Feedback on the Lummenna × IdentArk collaboration proposal
status: review response — ready to send
date: 2026-12-21
from: IdentArk engineering
to: QuantumindSSI / Lummenna engineering
in_reply_to:
  - docs/partners/IDENTARK-CTO-BRIEF.md (2026-12-15)
  - docs/partners/IDENTARK-ENGINEERING-PROPOSAL.md (2026-12-15)
  - docs/design/PILOT-IDENTARK-CREDENTIAL-BROKER.md (2026-12-15)
verification: every claim below was checked against both repositories on 2026-12-21
  (lummenna-enterprise branches fix-mcp-ci-wide / fix-mcp-ma1 / fix-mcp-ci-green /
  fix-mcp-ep3; identark main @ SDK v1.4.0, OpenAPI v0.1.0)
companion: docs/specs/ARK-GOVERNED-MEMORY.md (the combined-feature spec)
---

# Feedback on the Lummenna × IdentArk collaboration proposal

**Short version:** the proposal is the most honestly-written integration doc we have
received — its "nothing is built" and "these are modelled, not measured" statements
survive verification against both codebases, and its two hard technical concerns
(self-asserted MCP `agent_id`, `cost_cap_usd` vs long sessions) are real and
correctly identified. Three factual corrections are needed before P0 scoping, and
one of them inverts a load-bearing claim. We also answer five of the six questions
in your §10/§7 lists today, and propose a combined feature — **ARK** — that we think
is a better home for the integration than the broker alone.

---

## 1. What each repository has right now (verified 2026-12-21)

### 1.1 Lummenna (`lummenna-enterprise`)

**Current state.** The work is spread across sibling branches; no single branch
carries both the partner docs and the MA-1 code they describe:

| Branch | Schema version | Notable contents |
|---|---|---|
| `fix-mcp-ma1` | **8** | `lummenna/scope.py` (MA-1 principals + scope ladder), migration 0008 (`agent.credential_ref`, `resolve_principal` at `scope.py:148`) |
| `fix-mcp-ci-green`, `fix-mcp-ep3` | **9** | migration 0009 "enterprise identity: principals, keys, roles (EP-P3)"; `advanced_auth` (per-user hash-only keys, RBAC, OIDC/JWT) **built and gated** in `PRO_FEATURES` |
| `fix-mcp-ci-wide` / `fix-mcp-main` / `fix/ruff-format-committed` | 7 | the three partner docs (commit `4c7af483`); **no `scope.py`, no MA-1** |
| `fix/pro-gate-test-licensing` (enterprise HEAD) | 7 | Pro feature gates; `advanced_auth` still in `PLANNED_PRO_FEATURES` |

**Verified present (the proposal's building blocks are real):**

- Sovereign posture: `sovereign: bool = True` (`config.py:123` on ci-wide, `:136`
  on enterprise HEAD), `assert_sovereign()` (`config.py:233` / `:264`),
  `SovereignViolationError` (`brand/errors.py:166`), `LicenseRequiredError`
  (`brand/errors.py:217`).
- Hash-chained audit: `compute_entry_hash` (`audit.py:28`), `_last_entry_hash`
  (`audit.py:67`), `log_audit_event` (`audit.py:86` — exact match to your cite),
  `verify_audit_chain` (`audit.py:187`). Reusing these for `gateway_event` is sound.
- Sessions: `agent_session` DDL (`sessions.py:309`) carries `agent_id`, `user_id`,
  `tenant_id`, `status`, `summary`, `state_json`, `room`, `expires_at`; resumable
  via `restore` (`sessions.py:942`). Your §7 "check, not migration" claim for the
  session-owner match is confirmed.
- Retrieval chokepoint: `fuse_and_rerank` in `fusion.py` with the tenant predicate
  pushed into candidate SQL — a real precedent for capability-policy enforcement.
- Bi-temporal provenance: `force/mnemonic/provenance.py`,
  `force/mnemonic/retrieval_temporal.py`.
- Licensing hygiene: `licensing.py` enforces "declared-but-ungated feature is
  either a revenue leak or false advertising"; `PRO_FEATURES` contains only
  built+gated keys (`compliance`, `encryption_at_rest`, `multi_tenant`,
  `advanced_p2p`, `api_server`, `p2p_beam`, `langgraph_checkpointer`,
  `background_scheduler`, plus commercial `priority_support`/`lts`).
- **Nothing built for this integration, exactly as stated:** no `lummenna/gateway/`
  module, zero `identark` references in any `lummenna/*.py`, no
  `gateway`/`broker`/`lease`/`plane_` field in `config.py`.

**What Lummenna needs to build for the collaboration** (see §3 for sequencing):

1. Migration **0010** (not 0011 — correction C1) creating `gateway_binding`,
   `gateway_lease`, `gateway_event`, DDL imported from `lummenna/gateway/schema.py`.
2. `lummenna/gateway/` package: `protocol.py` (`AgentGatewayBridge` Protocol),
   `local.py` (`LocalGatewayBridge`, allowlist policy, zero network),
   `identsark.py` (`IdentArkBridge`, Pro-gated, lazy `identark` import).
3. `agent_gateway` registered in `PLANNED_PRO_FEATURES` at P0, moved into
   `PRO_FEATURES` with an `assert_licensed` gate when built (correction C3).
4. The MCP identity decision implemented **before** any real lease binds (your P2
   gate — we agree; see §2 C2 for the seam correction).
5. Base the pilot on the **MA-1 lineage** (`fix-mcp-ci-green`/`fix-mcp-ep3`), not
   on `fix-mcp-ci-wide`: the schema you cite (0008/`resolve_principal`) does not
   exist on the branch carrying the docs.
6. The no-secrets static test, chain-verify test, and Community-isolation test from
   your pilot doc §9 — all are buildable against the current seams.

### 1.2 IdentArk (`identark`, SDK v1.4.0, OpenAPI v0.1.0, 95 paths)

**Verified present:**

- ACS Guardian: `POST /v1/acs`, JSON-RPC 2.0, decisions `allow|deny|modify`,
  always HTTP 200 with errors in the JSON-RPC error channel (guides/acs.mdx).
- Scope model: `invoke` preset = `llm:invoke` + `acs:evaluate` + all read scopes;
  `credentials:resolve` is a **separate** scope, not implied by any preset
  (quickstart.mdx:39, authentication.mdx:47, control_plane.py:588).
- Credential deprecation: `resolve_credential` deprecated since SDK 1.4.0, 403s
  unless the key holds `credentials:resolve` **and** an org owner marked the
  credential exportable (control_plane.py:356–395).
- Governed actions: `request_capability()` → `POST /gateway/requests` with
  `{capability_id, provider, payload, idempotency_key}`; the plane checks the
  grant, reserves budget, waits for HITL approval where required, executes with a
  credential the agent never sees, and idempotency keys return the recorded
  outcome (control_plane.py:421–447). `CapabilityProvider` today:
  `Literal["stripe", "paystack", "github", "aws"]` (control_plane.py:54).
- Sessions: `CreateSessionRequest{agent_id, model, provider, credential_ref,
  cost_cap_usd=5.0}`; `GET /v1/sessions/cost` → `get_session_cost()`;
  `402 cost_cap_exceeded` carries `cap_usd`, `consumed_usd`, `session_id`
  (exceptions.py:83–100, guides/limits-and-errors.mdx).
- HITL + kill-switch: approval lifecycle execute → pause → decide → audit with
  **deny-on-timeout**; `POST /v1/mcp/kill-switch`; audit-chain proof per approval
  (guides/mcp-hitl.mdx).
- Inventory + verification: `GET /v1/agbom/agents/{agent_id}`, `/v1/agbom/org`,
  `GET /v1/mcp/audit/chain/verify`.
- SDK shape: `AgentGateway` is a `@runtime_checkable Protocol` (gateway.py:29) —
  your "same idiom, no cross-import" claim holds. `MockGateway` exists in
  `identark/testing/` for P0-style work.

**Known gaps on our side (we own these):**

- `POST /v1/acs` has **no requestBody schema** and an empty `{}` response schema
  in the published OpenAPI — your complaint is accurate. Fix: publish the
  JSON-RPC envelope from guides/acs.mdx as a real schema (G1, §3.2).
- `POST /gateway/requests` and `GET /gateway/executions/{id}` are called by the
  SDK but **absent from the published OpenAPI spec** — the same class of gap, and
  it matters more for ARK than for the broker (G2, §3.2).
- No staging/mock control plane is exposed for partners yet (G3).

---

## 2. The three corrections

### C1 — Migration numbering is inverted (severity: high)

**Your claim** (PILOT doc §2): *"migration 0010 is taken: `lummenna/data/migrations/0010.py`
is 'SRE pipeline run records' (`sre_pipeline_run`), and `CURRENT_SCHEMA_VERSION = 10`.
Writing the gateway tables as 0010 would have collided with an existing table."*

**Verified reality:**

- `sre_pipeline_run` appears in **zero branches** (full-tree `git grep` across all
  local refs, 2026-12-21).
- Highest `CURRENT_SCHEMA_VERSION` anywhere is **9** (`fix-mcp-ci-green`,
  `fix-mcp-ep3`), where migration 0009 is "enterprise identity: principals, keys,
  roles (EP-P3)". On `fix-mcp-ma1` it is 8; on the doc-carrying branches it is 7.
- There is no 0010.py on any branch.

**Consequence:** the gateway tables should land as **migration 0010** (relative to
the MA-1/EP-P3 lineage), and `CURRENT_SCHEMA_VERSION` becomes 10 — not 11. The
"corrected numbering" section is itself the error, and because P0's exit criteria
are written around "0011 lands", the whole §6 stage table needs the renumber. We
flag this as high severity only because it is the one place the documents
confidently assert a repository fact that inverts reality; the fix is trivial.

### C2 — The cited MCP identity seam does not exist (severity: medium)

**Your claim** (ENG proposal §5): the principal-resolution seam is
`mcp_server.py:465` `_principal_for` → `scope.resolve_principal`.

**Verified reality:** `_principal_for` exists in **no branch**. At `mcp_server.py:465`
(current enterprise HEAD) the code is the `lummenna_assemble` / `lummenna_turn`
tool handlers. The underlying concern is nonetheless **real and we agree with
it**: MCP tools receive `agent_id` as a plain string argument
(`mcp_server.py:516` — `agent_id: str`), so over stdio it is a self-asserted,
unauthenticated value. `scope.resolve_principal` (`scope.py:148`, MA-1 branch)
does exist and is the right anchor.

**Ask:** re-cite the seam as `mcp_server.py` tool-argument ingestion →
`scope.resolve_principal`, and keep the P2 gate exactly as written. We support
your recommended option 3 (lease's `session_id` must match its owning agent;
`agent_session` already carries `agent_id` + `tenant_id` — verified). Note that
ARK (§4) adds a second reason to settle this before real leases bind: memory
recalls are reads of *other turns' content*, so a forged agent id is not just a
spend problem, it is a cross-agent read problem.

### C3 — `agent_gateway` entitlement is registered nowhere (severity: medium)

**Your claim** (failure model, both docs): "Pro entitlement absent (`agent_gateway`
not licensed) → `LicenseRequiredError`."

**Verified reality:** `agent_gateway` appears in **neither** `PRO_FEATURES` nor
`PLANNED_PRO_FEATURES` (`licensing.py`) on any branch. Your own registry comment
is explicit: *"Do NOT add a key here until its capability actually exists and is
gated… unbuilt work belongs in `PLANNED_PRO_FEATURES` and `ROADMAP.md` instead."*

**Ask:** add `agent_gateway` to `PLANNED_PRO_FEATURES` in the P0 change (alongside
`scale_out`, `key_vault`, etc.), and move it into `PRO_FEATURES` with an
`assert_licensed("agent_gateway")` gate in the same change that ships the broker
adapter. This keeps the failure-model row true and keeps the registry honest. The
`LicenseRequiredError` class already exists (`brand/errors.py:217`) — no new error
type needed.

### Minor items (low severity, batch with C1–C3)

| # | Item | Detail |
|---|---|---|
| M1 | Line-reference drift | `config.py:128` → actually `:123` (ci-wide) / `:136` (HEAD); `config.py:245` → `:233` / `:264`; `errors.py:198` → `:166`; `server.py:372` → `:223`. Suggest citing symbols, not lines. |
| M2 | "Fifteen-plus integrations" | Your own enumeration totals 14 (MCP, REST, LangChain, LangGraph + 10 host configs in `integrations/`: aider, claude-desktop, cline, codex-cli, continue, copilot, devin, goose, opencode, zed). Suggest "fourteen". |
| M3 | Branch base | The docs' schema citations (0008, `resolve_principal`) exist only on the MA-1/EP-P3 lineage, not on the branch carrying the docs. State the intended base branch in P0. |

---

## 3. What needs to be built, by side

### 3.1 Lummenna side (your build list)

| # | Item | Stage | Notes |
|---|---|---|---|
| L1 | Migration **0010** + `lummenna/gateway/schema.py` (three tables, idempotent, DDL imported) | P0 | Renumber per C1; 0008 precedent for DDL import |
| L2 | `gateway/protocol.py` (`AgentGatewayBridge` Protocol), `gateway/local.py` | P0 | Zero network; allowlist policy; `LocalGatewayBridge` |
| L3 | `agent_gateway` in `PLANNED_PRO_FEATURES` | P0 | Per C3 |
| L4 | No-secrets test, chain-verify test, Community-isolation test, `resolve_credential` static test, idempotency test | P0 | Your pilot doc §9 — all confirmed buildable |
| L5 | `gateway/identsark.py` (`IdentArkBridge`, lazy `identark` import, Pro-gated) | P1 | Needs our G1+G2 contracts first |
| L6 | MCP identity decision implemented (option 3: session-owner match) | P2 gate | Per C2; blocks real leases |
| L7 | Lease revocation sweep + kill-switch propagation | P3 | Wire into sleep cycle as designed |

### 3.2 IdentArk side (our build list — committed)

| # | Item | Stage | Notes |
|---|---|---|---|
| G1 | Publish real JSON-RPC schemas for `POST /v1/acs` (request + response) in OpenAPI | before P1 | Unblocks L5; your §10.1 |
| G2 | Publish `/gateway/requests` + `/gateway/executions/{id}` schemas in OpenAPI (they exist in the SDK, not in the spec) | before P1 | Same gap class; blocks ARK capability work |
| G3 | Staging control plane + test credential for partners (CI cannot reach `api.identark.io`) | P0 | Your §10.2 |
| G4 | `CapabilityProvider` extended with `"memory"` + ARK capability schemas | ARK A0 | See companion spec |
| G5 | Metered-billing unit documentation (per session / per agent / per 1M tokens recalled) | P1 | Your §10.4 |
| G6 | AGBOM memory-section schema (additive) | ARK A1 | See companion spec §6 |

### 3.3 Your §10 questions — answers we can give today

| Your question | Answer (verified) |
|---|---|
| §10.1 / §7.1 ACS envelope | Envelope is `{"jsonrpc":"2.0","id":<int>,"method":"evaluate","params":{"action":{...},"context":{"agent":{"id":...},"user":{"id":...}}}}` → `result:{decision, reason, risk_score}`. Endpoint always returns HTTP 200; transport errors travel in the JSON-RPC `error` channel. Authoritative schema ships with G1. |
| §10.3 / §7.3 Key scopes | Minimal set is the **`invoke` preset**: `llm:invoke` + `acs:evaluate` + all read scopes. It does **not** imply `credentials:resolve`; that scope is separate and agent keys cannot hold it (control_plane.py:614). Your broker key shape is already satisfiable. |
| §10.6 / §7.5 `modify` semantics | `modify` = "proceed only with the adjustments the response describes" (guides/acs.mdx). Recording it verbatim in `gateway_lease.decision` is correct; do not flatten. |
| §10.5 / §7.4 Billing granularity | Partially answerable today: `GET /v1/sessions/cost` returns authoritative `cost_usd` per session; `402` bodies carry `cap_usd`/`consumed_usd`. Full metered-unit doc ships with G5. |
| §10.4 / §7.6 `cost_cap_usd` for long sessions | Position: caps are **per plane session**, and a resumed Lummenna session that reuses `plane_session` inherits the original cap — so the semantics you must agree are "resume within cap" vs "resume opens a new capped session". We prefer the former (no cap laundering); the pilot should decide explicitly. |
| §10.2 / §7.2 Mock plane | Committed: G3. |

---

## 4. The combined feature: ARK

The broker proposal connects Lummenna **to** IdentArk. We propose, in parallel, an
IdentArk-native feature that makes the combination a product neither side ships
alone: **ARK — Agent Runtime Knowledge** — governed memory as a first-class plane
capability. One-paragraph shape: memory reads and writes become governed
capabilities (`ark.remember` / `ark.recall`) flowing through the existing
`request_capability` → `/gateway/requests` path, so they inherit grants, budget
reservation, HITL approval, idempotency, ACS risk decisions, cost caps, the
tamper-evident audit chain, and AGBOM inventory — while memory **content** stays
local-first in the palace and the plane holds only decisions, metering, and audit
cross-links. `CapabilityProvider` is a four-value `Literal` today
(stripe/paystack/github/aws); adding `"memory"` is the smallest-diff,
highest-leverage extension point in the codebase.

Full spec: **`docs/specs/ARK-GOVERNED-MEMORY.md`** (this repo). It is written to
be reviewable independently of the broker work, and its A0 stage can start without
any Lummenna code.

---

## 5. Suggested next step

A 90-minute call against your §11 agenda, with two changes: (a) open with C1–C3
so the pilot docs get renumbered before P0 scoping, and (b) replace the last 15
minutes with ARK §11 (staging/owner decisions) — the broker and ARK share the P0
mock-plane work (G3), so sequencing them together saves a cycle.