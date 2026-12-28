# Lummenna Marketing & Sales Bible — Refactor v2.0 (Multi-Agent Positioning)

**Version:** 2.0-plan — 2026-12-09
**Status:** PLAN. Not yet published. Sections marked **[GATE: MA-x]** may not be used externally until development phase MA-x ships (see `docs/MULTI-AGENT-PLAN.md`).
**Owner:** Head of Communications & Marketing
**Supersedes:** `MARKETING-BIBLE.md` 1.0-draft (2026-10-22), on merge. Where this document and the 1.0 bible conflict, this document wins **only** for sections listed in §1.

> Golden rule unchanged — **No false claims.** A claim is publishable only if code,
> committed benchmark artifact, or license registry proves it today. Roadmap items
> are never advertised as available. This refactor strengthens the wedge; it does
> not weaken the discipline. The honest-claim posture is the brand.

---

## 0. How to use this refactor

- This is a **diff-and-replace** document for the marketing bible, not a rewrite of the whole corpus. Unchanged 1.0 sections (brand voice, demo script, pilot design mechanics, funnel structure) stay valid.
- Every new claim needs a row in Appendix A **before** use, with a source path in the repo.
- Multi-agent capability claims are **phase-gated**. §11 sequences announcements to delivery, not to news cycles.
- Terms introduced in the refactor (agent principal, scope ladder, claim/lease, supersede chain, grant) are **engineering vocabulary**. External use of each term follows its phase gate; until then use the directional phrasing in Appendix B.

---

## 1. What changed and why (the reframe)

| Axis | v1.0 (single-agent sovereign memory) | v2.0 (multi-agent collaboration memory + context) |
|---|---|---|
| Category | Sovereign Agent Memory Infrastructure | Sovereign Agent Memory Infrastructure → **extended to fleets** (category name stays; capability story widens) |
| Core problem | "My agent forgets" | "My agents forget, contradict each other, and overwrite each other's work" |
| Buyer | Team with one agent/copilot | Platform/ML engineering leader running **2+ agents in production** (and the teams they serve) |
| Product proof | Palace, hybrid retrieval, forgetting lifecycle, P2P | Same, **plus the architectural base for fleets**: scopes, provenance, single-writer store (evidenced by schema + roadmap, gated per phase) |
| Differentiator | Local-first defaults, honest evidence | Local-first defaults **+** the only self-hostable memory layer whose multi-agent design is written down and phase-gated, while competitors' self-host tiers close (Zep Community Edition deprecated) |

**Why now (evidence, not hype):** multi-agent inquiries surged ~1,445% (Gartner, via Zylos Research); ~79% of multi-agent production failures are coordination problems, not model bugs; funded competitors (Mem0's exclusive AWS Agent SDK placement, Letta's shared-session Conversations API, MemOS governance layer) made agent memory a funded category in 2025–2026 — and every one of them is cloud-managed first. The open flank is **sovereign, self-hostable multi-agent memory**. We occupy it architecturally (single-writer store, scope-ready schema, encrypted P2P federation) before it becomes a feature-checklist commodity.

**What did NOT change:** local-first default, honest evidence ledger, forgetting as a first-class primitive, AGPL/Commercial dual license, claim discipline. The refactor adds a dimension; it does not pivot.

---

## 2. Product ground truth (updates to §1 of the 1.0 bible)

**2.1 Claim-safe one-paragraph (v2)** — replace the v1 paragraph with:

> Lummenna is a local-first memory and context framework for AI agents — and, on its published roadmap, for fleets of agents — that stores memories in a structured memory palace (rooms, loci, chunks) with hybrid lexical+vector retrieval, token-budgeted context assembly, and a managed memory lifecycle of decay, interference and eviction. The Community runtime runs on your hardware with no cloud dependency and is single-node by design because the store is single-writer SQLite. The schema already carries the primitives multi-agent memory requires — tenant scoping, bi-temporal validity, supersede chains, provenance, and an audit log — and `docs/MULTI-AGENT-PLAN.md` publishes the phased plan, with acceptance criteria, for turning that base into shared, attributed, contradiction-safe memory across agents. Unshipped phases are named as roadmap, never as available.

**2.2 Shipped capability inventory** — add these rows (all verified today):
- Tenant scoping at the storage layer (`multi_tenant`, Pro): room/locus/chunk/provenance/feedback_log carry `tenant_id`; uniqueness is tenant-scoped.
- Bi-temporal chunks (`valid_from`/`valid_to`), `superseded_by` chain, `provenance_root` — record history structure exists today.
- `provenance` table with `source_type` including `agent_reasoning` and `p2p_share`; parent-provenance chaining.
- `audit_log` (actor, resource_type, action, request_id) — authz-decision audit substrate exists.
- Advisory locks + single-writer SQLite (`lummenna/data/locks.py`) — the serialization boundary shared-memory safety is built on.

**2.3 New honest-limitation rows** (add to the limitations register):
- No agent-principal identity yet: today's API trust boundary is one shared `X-API-Key`; multi-agent authorization is roadmap (MA-1/MA-2).
- The MCP Streamable HTTP transport is reachable but unhardened: unauthenticated,
  no per-session state, no `Origin` validation — so no supported remote-agent
  transport yet (MA-5 / Phase 4). Loopback use is fine; LAN/WAN use is not.
- Scope is implicit (which room you write to); no write-time scope binding, grants, or claim/lease semantics yet (MA-1/MA-3/MA-7).
- Scope-ladder enforcement, typed single-writer records, contradiction policy: **roadmap**, not behavior.

**2.4 Evidence posture** — unchanged. All benchmark scope lines stand verbatim. **No new quantitative multi-agent claim may be made until a `benchmarks/multiagent/` artifact is committed** (MA-6). The category's benchmarks are largely self-graded (LoCoMo's headline figure had a documented 25.5-point arithmetic error) — this is a competitive *trust* asset, not merely a caution.

---

## 3. Strategy (v2)

**3.1 Wedge (unchanged category, sharpened problem):**
> The only agent memory layer that is sovereign by default, self-hostable today, and built multi-agent on a published, phase-gated plan — with forgetting as a first-class primitive and an honest evidence ledger.

**3.2 Positioning statement (v2):**
> For AI teams running fleets of agents who need them to share memory without contradicting each other or leaking across tenants, Lummenna is the local-first memory and context framework whose architecture — scoped rooms, bi-temporal chunks, supersede chains, provenance, single-writer storage — is built for the multi-agent problem, delivered incrementally on a published plan with committed evidence, while managed competitors move memory into their clouds and close their self-host tiers.

**3.3 ICP (extended):**
- **Primary (new):** platform/ML engineering leaders operating ≥2 coordinated agents (planning + coding + review patterns; agent fleets on LangGraph/CrewAI/custom) who have hit a version-of-the-truth failure ("two agents, two answers").
- **Primary (existing):** data-residency-constrained orgs (healthcare, legal, finance, defense/gov, EU SaaS) — now extended: their *agent fleets* inherit the same residency constraint, and cloud memory vendors fail that review.
- **Secondary:** agent-framework maintainers needing a sovereign memory backend; shadow-AI-constrained enterprises standardizing agent memory before it fragments.
- **Disqualifiers (unchanged):** teams needing a managed API with zero ops; workloads that need `replicaCount > 1` today (see HA roadmap); buyers who want leaderboard scores rather than architecture reviews.

**3.4 Buying triggers (add):**
- An agent overwrote another agent's verified fact (the shared-scratchpad failure).
- A security review asked "which tenants can see this memory?" and the cloud vendor's answer was unsatisfying.
- A competitor's memory vendor deprecated/changed its self-host tier mid-contract (Zep Community Edition precedent — buyers are now shopping for durability of deployment model).
- Observability bill shock: two agents duplicating the same expensive retrieval.

---

## 4. Competitive posture (honest table — sales must own the "their strength" column)

| Competitor | Their strength (say it out loud) | Our counter (claim-safe) |
|---|---|---|
| **Mem0** | Fastest search, broadest integrations, AWS Agent SDK default, Apache-2.0 core | Sovereign by default; scope bound at write, not opt-in read filters; self-host with real governance design; offline license — no phone-home |
| **Zep / Graphiti** | Temporal knowledge graph, provenance, time-aware entities | Their free self-hosted edition is **deprecated** — self-host durability is now our lane; our bi-temporal + supersede columns are already in schema |
| **Letta** | Agent-owned memory editing; shared memory across parallel sessions | You adopt their runtime wholesale; Lummenna attaches to LangChain/LangGraph/MCP surfaces you already run, local-first |
| **Cognee** | Graph retrieval + dataset scoping; deploy-anywhere story | No documented compare-and-swap/serializable writes; our single-writer store + claim/lease plan attacks exactly that gap; local-first with no token-metered workspace pricing |
| **Mem0/cloud managed memory generally** | Zero ops | Sovereignty: air-gapped capable, offline license, no telemetry residency argument |
| **DIY (pgvector / grep + files)** | Free, no vendor | Published plan + committed artifacts for the coordination problem (scope, contradiction, provenance) that DIY re-discovers the hard way |

**Rule:** the "their strength" column must never be edited down. Crediting competitors is the brand (this is the differentiator that funded competitors cannot copy without admitting their own posture).

---

## 5. Messaging (v2)

**5.1 Master narrative (v2):**
> Single agents forget. Fleets do something worse: they disagree with themselves, overwrite each other's verified facts, and quietly show one tenant another tenant's memory. The industry's answer has been a managed cloud API for memory. Ours is a sovereign one: a memory palace that was built with the multi-agent primitives — scopes, provenance, single-writer records — in its schema from the start, on hardware you own, shipped in phases we publish instead of promises we sell.

**5.2 Message house — new "Fleet" pillar** (add to the existing B2B house; the local-first pillar stays primary):

- **Fleet consistency:** every memory attributed and scoped at write time; shared scopes need grants; contradictions recorded, not overwritten. *(Phase-gated: MA-1/3/4)*
- **Fleet transport:** remote agents over standard MCP, per-session state, serialized against a single-writer store. *(Phase-gated: MA-5)*
- **Fleet economics:** relevance routing over global history — retrieve what the run needs, not everything ever. *(Phase-gated: MA-6)*

**5.3 Pitch bank (additions):**
- 30-second: *"Your agents don't have a memory problem. They have a shared-truth problem. One agent deprecated a module; the other rebuilt it. We're the memory layer that scopes, attributes, and version-controls agent knowledge — local-first, on your hardware."*
- 60-second (technical): single-writer SQLite + scope ladder + supersede chains; the consistency story you can audit.

**5.4 Objection handbook (additions):**
- *"Just use Mem0/Zep's cloud."* → Data residency; self-host tier durability (Zep CE deprecated); offline license; your security review gets an architecture document, not a trust page.
- *"AGPL?"* → unchanged playbook: commercial license removes copyleft; Pro gates enterprise principals (RBAC/OIDC/SSO), scale, analytics — the semantics ship Community deliberately, because a security primitive that's paywalled isn't a security primitive.
- *"Multi-agent isn't shipped yet."* → Correct, and we publish the plan with acceptance criteria, the schema primitives already in place, and the evidence bar each phase must meet. Buying the trajectory with evidence beats buying a demo.

---

## 6. Terminology (Appendix C additions)

Ship in external copy only at their phase gate: **agent principal** (MA-1), **scope ladder / scope level** (MA-1), **single-writer record, operation key, claim/lease** (MA-3), **supersede chain / contested record** (MA-4), **grant** (MA-7), **relevance routing** (MA-6). Before the gate: plain-language equivalents ("attributed", "scoped memory", "versioned memory") and the word "roadmap".

---

## 7. Editions & packaging (v2)

- **Community (AGPL):** the multi-agent *semantics* ship Community by design — agent identity, scope enforcement, typed records, claims/leases, supersede policy, grants, Streamable-HTTP MCP, relevance routing. Rationale is the objection-handbook line above: security/coordination primitives are not paywalled.
- **Pro (existing keys, unchanged):** `advanced_auth` (RBAC/OIDC/JWT/per-user keys — extended to agent principals), `scale_out`, `team_analytics`, `key_vault`, `compliance_reporting`, `sso_directory_sync`, `backup_pitr`, `ha_topology`.
- **No new Pro keys** are introduced by this refactor (D8 of the plan).
- Pricing narrative rules unchanged: quotes per order form; seats = non-default tenants; never quote a roadmap feature as delivered.

---

## 8. Sales playbook (extensions)

- **Discovery questions (add):** How many agents write to a shared store today? What happens today when two agents disagree? Which tenants must never see each other's memory, and who verifies that? What did your last "agent A and agent B disagreed" incident cost?
- **Demo script (post-MA-1, gated):** two MCP sessions, two agents, one shared room: unauthorized cross-scope read denied; contested write resolved via supersede; audit trail replayed. Until MA-1 ships, the existing demo script stands.
- **Security & compliance review kit (extend):** the scope-matrix test suite and the retrospective-verification query (MA-4) become the artifacts we hand to buyer security teams — evidence, not assertions.
- **Pilot design (extend):** 30-day pilot with the buyer's real two-agent workflow; success metrics = contradiction incidents and cross-scope access attempts (security matrix output), not vibes.

---

## 9. Community playbook (extensions)

- Publish `docs/MULTI-AGENT-PLAN.md` itself as the flagship community artifact: "here is our multi-agent plan with acceptance criteria — review it."
- Weekly engineering notes per phase (ship notes, security matrix results, benchmark methodology disclosures — including null results).
- Recruit design review from agent-framework maintainers (LangGraph/CrewAI/MCP communities) on D1–D3; their objections become acceptance criteria.

---

## 10. Content & evidence engine

- **Pillars:** sovereign memory; forgetting as engineering; multi-agent coordination failure anatomy; honest benchmarks (self-graded, disclosed).
- **SEO themes (new):** "multi-agent shared memory", "agent memory layer comparison 2026", "Zep alternative self-hosted", "Mem0 alternative local-first", "agent fleet coordination memory", "MCP memory server multi-tenant".
- **Benchmark citation rules (unchanged + one):** every number keeps its scope line; every new multi-agent number requires a committed `benchmarks/multiagent/` artifact with a methodology file; disclose grading method (embedding self-eval, LLM judge, or human) every time.
- **Signature content (phase-gated):** "Two agents, one fact: how shared memory fails" (MA-3 artifact); "The scope ladder" (MA-1); "Why we don't paywall security primitives" (launch of this refactor, claim-safe today).

---

## 11. Re-phased launch calendar (announce on delivery, never on schedule)

| Milestone | Announcement | Prerequisite |
|---|---|---|
| M1 | Publish the multi-agent plan + this positioning refactor (plan as artifact) | This document merged; ROADMAP cross-reference |
| M2 | MA-1 ship note: agent principals + scope ladder + security matrix results | MA-1 phase DoD (incl. guardrail/tests/docs) |
| M3 | MA-3 ship note: "no silent overwrites" + concurrency test results | MA-3 DoD; benchmark harness artifact |
| M4 | MA-4 ship note: contradiction handling + retrospective verification | MA-4 DoD |
| M5 | MA-5 ship note: remote agents over Streamable HTTP; remove stdio-only limitation copy everywhere | MA-5 DoD; docs limitation removal |
| M6 | MA-6 + benchmark artifact: routing/economics numbers with scope lines | Committed artifact only |
| M7 | MA-2/MA-8 enterprise motion: RBAC/OIDC sell-in (EP-P3 criteria) | EP-P3 DoD |
| M8 | Full fleet positioning ("the memory layer for agent fleets") | MA-1..MA-7 shipped |

**Calendar rule:** dates attach to milestones only after M1; a slipped phase slips its announcement, never the reverse.

---

## 12. Measurement

- Existing funnel/lead metrics (v1.0 §10) unchanged.
- Add: plan-doc engagement (GitHub stars/forks/reviews of `MULTI-AGENT-PLAN.md`); inbound tagged "multi-agent"/"fleet"; pilot win rate attributing to contradiction/scope-matrix results; NPS split by ICP (fleet buyers vs single-agent builders).

---

## 13. Legal & disclosure guardrails

- Phase-gated language enforced: the §11 table plus Appendix B are the only sanctioned multi-agent copy before each phase ships.
- The limitations register (§2.3) is quoted verbatim in any fleet-adjacent outbound — sales must own the gaps, per v1.0 §1.4.
- Claim ledger rows in Appendix A require a repo source path; no path, no claim.

---

## Appendix A. Approved Claim Ledger (additions)

| Claim | Source (repo path) | Gate |
|---|---|---|
| "Schema already carries tenant scoping, bi-temporal validity, supersede chains, provenance, audit log" | `lummenna/data/schema.sql`, `lummenna/data/migrations/0002.py`, `0004.py` | M1 (shipped) |
| "Single-writer SQLite with advisory locks is the serialization boundary for shared memory safety" | `lummenna/data/locks.py` | M1 (shipped) |
| "Self-host route remains supported while a major competitor deprecated its free self-hosted edition" | Zep Community Edition deprecation notice (external link, retained in sales kit) | M1 — attribute as market fact, keep source link in kit |
| "Agents are first-class principals; scope bound at write time" | MA-1 code + `tests/test_scope_matrix.py` | M2 |
| "No silent overwrites: single-writer records, claims, leases" | MA-3 code + concurrency suite | M3 |
| "Contradictions recorded and reconciled" | MA-4 code | M4 |
| "Remote agents over Streamable HTTP MCP" | MA-5 code; remove stdio-only limitation | M5 |
| Routing/latency/cost numbers | `benchmarks/multiagent/results/*` + methodology | M6 |

## Appendix B. Approved copy blocks

**Shipped (allowed at M1):**
> "Lummenna runs on your hardware by default, scopes tenants at the storage layer, and already records memory history with bi-temporal validity, supersede chains, and provenance — the substrate agent fleets need. The multi-agent plan is public: `docs/MULTI-AGENT-PLAN.md`, phase-gated, with acceptance criteria and tests."

**Directional (allowed at M1, always with the word roadmap):**
> "Agent-scoped shared memory — write-time scoping, single-writer records, contradiction tracking — is our next major track and it's on the public roadmap. It is not shipped yet; the pages that say it is will be updated when it is."

## Appendix C. Terminology for fleet-adjacent copy

Schemas, scopes, claims, leases, supersede chains, grants — engineering terms with phase gates (§6). Use plain language before the gate.

## Appendix D. Source-of-truth map (additions)

| Claim area | Source |
|---|---|
| Multi-agent capabilities & gates | `docs/MULTI-AGENT-PLAN.md` |
| Shipped capability claims | `MARKETING-BIBLE.md` §1.2 + this §2.2 |
| Pro availability | `lummenna/licensing.py` (`PRO_FEATURES` / `PLANNED_PRO_FEATURES`), `COMMERCIAL-LICENSE.md` §3 |
| Roadmap status | `ROADMAP.md` + `docs/MULTI-AGENT-PLAN.md` §5 |
| Competitive/market facts | market research sources (Gartner via Zylos; vendor docs: Mem0, Zep, Letta, Cognee, MemOS) |

---

*This refactor changes the story. It does not change what is true. Merge it with `MARKETING-BIBLE.md` at M1; ship announcements at M2–M8 only on delivery.*