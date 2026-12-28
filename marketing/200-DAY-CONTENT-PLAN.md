# Lummenna — 200-Day Content Plan

**Brand:** Lummenna (official product account)
**Campaign:** BUILDING AN AI MEMORY PALACE
**Counter:** DAY NN / 200
**Tagline:** Memory, illuminated locally.
**Status dates:** Day 1 = 2026-01-05 (Monday); Day 200 = 2026-07-23.
**Total posts:** 632 across 6 platforms, 42 angles, 10 hook formats, 6 phases.

**Sources of truth:**
- Primary repository: https://github.com/QuantmindSSI/lummenna
- Official website: https://lummenna.com/
- Claim ledger: `MARKETING-BIBLE.md` Appendix A
- Calendar generator: `scripts/generate_content_calendar.py`
- Calendar spec: `marketing/CONTENT-CALENDAR-SPEC.md`
- Content concepts: `marketing/LUMMENNA_CONTENT_CONCEPTS.md`
- Brand identity: `docs/App_Icon_Design_Specification.md`

---

## 1. Brand Voice Override — MANDATORY

All content is published from the **official Lummenna product account**.
This is NOT a personal founder account.

### Write as the Lummenna brand

**Use:**
- "Lummenna provides..."
- "We're building..."
- "The architecture..."
- "Our approach..."
- "Here's what the implementation does..."
- "Here's what the benchmark actually measures..."

**Never use:**
- "I built..."
- "My coding agent..."
- "My crazy experiment..."
- "I spent all night..."
- "Follow my personal journey..."

Unless specifically quoting an actual person or producing approved founder footage with first-person narration.

### Editorial principles

1. Technical accuracy over marketing exaggeration.
2. Evidence over promises.
3. Clarity over jargon.
4. Architecture over buzzwords.
5. Practical developer relevance over generic AI commentary.
6. Honest limitations over inflated claims.
7. Distinctive visual storytelling over repetitive software advertisements.

### Final editorial test

Before approving any content, ask:

1. Does this sound like Lummenna?
2. Is it consistent with the official website?
3. Is every technical claim verifiable?
4. Does it communicate something useful?
5. Does it look recognisably like the Lummenna brand?
6. Is it genuinely different from the previous posts?

If any answer is no, revise before publication.

---

## 2. Three Editorial Strands

Rather than making all 200 days about building, the campaign uses three recurring editorial strands. This gives Lummenna a recognisable editorial identity without making the feed repetitive.

### Strand 01 — THE ARCHITECTURE

**Purpose:** Explain how Lummenna works.

**Content types:**
- Memory palace structure (rooms, loci, chunks)
- Hybrid retrieval (BM25 + dense + graph + RRF)
- Context assembly (token budget, Jinja2 templates)
- Forgetting pipeline (decay, interference, eviction)
- Sovereignty (sovereign mode, air-gapped install)
- Integration surfaces (MCP, LangChain, LangGraph, REST)
- Agent sessions (restart, checkpoint, semantic summary)
- Provenance and bi-temporal validity

**Visual style:** Architectural illustrations, technical diagrams, cross-section views of the memory palace, data flow diagrams, terminal transcripts showing real commands.

### Strand 02 — THE ENGINEERING JOURNAL

**Purpose:** Show real development, debugging, decisions, experiments and progress.

**Content types:**
- Benchmark results with scope lines
- Honest limitations (single-node, no container image, opt-in auth)
- Negative results (overlapping confidence intervals)
- Stress test results (20K chunks, eviction counts)
- Optical degradation curves
- TFC sensitivity grid
- Dashboard observatory walkthroughs
- License gate enforcement
- Security disclosure process

**Visual style:** Real terminal transcripts, benchmark artifact screenshots, data charts with scope lines, code snippets from the repository, dashboard screenshots.

### Strand 03 — THE IDEAS

**Purpose:** Share relatable developer problems, technical opinions, educational content and thought-provoking questions.

**Content types:**
- Pain-point hooks (agent forgetting context)
- Contrarian questions (why flat vector dumps?)
- Educational content (what is a memory palace?)
- Developer opinion (evidence culture vs hype)
- Sovereignty arguments (data residency, privacy)
- Comparison of approaches (not naming competitors)
- Future direction (roadmap, clearly labelled)

**Visual style:** Abstract memory-palace environments, editorial typography, visual metaphors for memory/retrieval/decay/persistence, split-screen comparisons.

---

## 3. Phase-to-Strand Mapping

The 200-day calendar has 6 phases with 7 angles each (42 total). Each phase maps to specific editorial strands:

### Phase 1: Prove It Runs (Days 1–30) — 96 posts

**Primary strand:** THE ARCHITECTURE
**Secondary strand:** THE IDEAS

| Angle | Claim | Strand | Posts |
|---|---|---|---|
| palace-structure | C-002 | Architecture | 14 |
| hybrid-retrieval | C-003 | Architecture | 20 |
| mcp-surface | C-005 | Architecture | 6 |
| api-versioning | C-044 | Architecture | 20 |
| langgraph-adapter | C-034 | Architecture | 8 |
| device-profiles | C-038 | Architecture | 16 |
| air-gapped-install | C-041 | Architecture | 12 |

### Phase 2: Name the Failure (Days 31–60) — 96 posts

**Primary strand:** THE ENGINEERING JOURNAL
**Secondary strand:** THE IDEAS

| Angle | Claim | Strand | Posts |
|---|---|---|---|
| sovereign-default | C-001 | Ideas | 13 |
| why-flat-dump | C-003 | Ideas | 10 |
| single-node-honest | C-012 | Engineering Journal | 15 |
| mcp-remote-honest | C-036 | Engineering Journal | 16 |
| no-container-yet | C-013 | Engineering Journal | 12 |
| opt-in-auth | C-023 | Engineering Journal | 11 |
| honest-limitations | C-045 | Engineering Journal | 19 |

### Phase 3: Publish the Receipts (Days 61–90) — 93 posts

**Primary strand:** THE ENGINEERING JOURNAL
**Secondary strand:** THE ARCHITECTURE

| Angle | Claim | Strand | Posts |
|---|---|---|---|
| honest-benchmarks | C-006 | Engineering Journal | 19 |
| beir-subset | C-007 | Engineering Journal | 15 |
| stress-20k | C-009 | Engineering Journal | 17 |
| negative-results | C-037 | Engineering Journal | 14 |
| optical-degradation | C-022 | Engineering Journal | 13 |
| tfc-controller | C-029 | Architecture | 4 |
| dashboard-observatory | C-035 | Engineering Journal | 11 |

### Phase 4: Measure the Forgetting (Days 91–120) — 93 posts

**Primary strand:** THE ARCHITECTURE
**Secondary strand:** THE ENGINEERING JOURNAL

| Angle | Claim | Strand | Posts |
|---|---|---|---|
| forgetting-three-layer | C-004 | Architecture | 15 |
| token-budget | C-028 | Architecture | 18 |
| repair-loop | C-039 | Architecture | 11 |
| dreams-consolidation | C-040 | Architecture | 14 |
| feedback-learning | C-042 | Architecture | 14 |
| epistemic-state | C-043 | Architecture | 8 |
| provenance-chain | C-021 | Architecture | 13 |

### Phase 5: Build the Fleet Story (Days 121–150) — 97 posts

**Primary strand:** THE ARCHITECTURE
**Secondary strand:** THE ENGINEERING JOURNAL

| Angle | Claim | Strand | Posts |
|---|---|---|---|
| sessions-restart | C-020 | Architecture | 17 |
| agent-sessions-api | C-030 | Architecture | 12 |
| autonomous-checkpoint | C-031 | Architecture | 14 |
| semantic-summary | C-032 | Architecture | 15 |
| extractive-not-generated | C-031b | Engineering Journal | 15 |
| p2p-beam | C-025 | Architecture | 16 |
| session-ttl-sweep | C-046 | Architecture | 8 |

### Phase 6: Safety and Sovereignty (Days 151–200) — 157 posts

**Primary strand:** THE ENGINEERING JOURNAL
**Secondary strand:** THE IDEAS

| Angle | Claim | Strand | Posts |
|---|---|---|---|
| audit-trails | C-026 | Engineering Journal | 25 |
| pii-detection | C-027 | Engineering Journal | 23 |
| open-source-license | C-033 | Ideas | 28 |
| encryption-opt-in | C-024 | Engineering Journal | 20 |
| license-gate-enforced | C-047 | Engineering Journal | 17 |
| security-disclosure | C-048 | Engineering Journal | 23 |
| benchmark-scope-lines | C-049 | Engineering Journal | 21 |

---

## 4. Visual Identity System (Non-Negotiable)

Every piece of content must use the Lummenna brand system. No drift into generic AI aesthetics.

### Brand identity

Lummenna is a sovereign, on-device memory palace for AI coding agents — "memories decay, consolidate, and survive across sessions on your own hardware." Warm, ember-lit, architectural: light brought forth from darkness.

### Color palette (use only these colors; no additions)

| Role | Hex | Usage |
|---|---|---|
| Deep Space (background) | `#0B0F19` | Default canvas for every asset |
| Panel / card fill | `#111827` | Secondary fill, shadow depth |
| Border / linework | `#1F2937` | Ring outlines, geometric borders |
| Muted text | `#9CA3AF` | Secondary labels |
| Primary accent — emerald | `#10B981` | Memory, success, inner ring |
| Secondary accent — electric blue | `#3B82F6` | Info, star bloom |
| Tertiary accent — amber | `#F59E0B` | Attention, outer ring |
| Alert red | `#EF4444` | Eviction/error states only, never decorative |
| Wordmark text | `#E5E7EB` | On dark backgrounds |

### Core symbol (the only logo motif you may draw)

A crystalline memory core — a hexagonal lantern/vault shell containing a warm four-pointed star at the optical center; two thin concentric rings orbit the star — inner ring emerald, horizontal; outer ring amber, tilted 15° — and both rings carry a deliberate gap in the lower-right quadrant. The star is a sustained ember glow, not a cold LED.

### Typography

Geometric sans-serif (Inter, Space Grotesk, or Sora). Headlines ALL CAPS, semibold (600), +5% letter-spacing. Body copy in sentence case, muted #9CA3AF on dark.

### Image style

Flat vector, art-deco precision, sober and architectural, crisp single-pixel linework, flat color blocks, subtle bloom on the star only, generous negative space. Deep-space #0B0F19 canvas in every composition.

### Never generate (anti-generic guard)

No brain silhouettes, no cloud icons, no chat bubbles, no robots, no human figures or faces, no hooded-hacker stock imagery, no gradient meshes, no photorealistic or glassy 3D renders, no neon cyberpunk, no cold blue-only palettes, no stock-photo gloss, no fake dashboards or IDE mockups. When the piece is technical, show a real terminal transcript in monospace instead of invented UI.

---

## 5. Visual Generation Prompts

### Prompt Template A — Architecture Strand (Technical Diagrams)

```text
You are a short-form producer for Lummenna (github.com/QuantmindSSI/lummenna),
a local-first, sovereign memory framework for AI coding agents. Produce ONE
piece of media from the brief below, inside the brand system defined here. Do
not drift into generic AI aesthetics.

## Brand identity (non-negotiable)

Identity: a sovereign, on-device memory palace for AI coding agents —
"memories decay, consolidate, and survive across sessions on your own
hardware." Warm, ember-lit, architectural: light brought forth from darkness.

Palette (use only these colors; no additions):
- Deep Space (background, default for every asset): #0B0F19
- Panel / card fill:                                 #111827
- Border / linework:                                 #1F2937
- Muted text:                                        #9CA3AF
- Primary accent — emerald (memory, success,
  inner ring):                                       #10B981
- Secondary accent — electric blue (info, star
  bloom):                                            #3B82F6
- Tertiary accent — amber (attention, outer ring):   #F59E0B
- Alert red — eviction/error states only, never
  decorative:                                        #EF4444
- Wordmark text:                                     #E5E7EB on dark

Core symbol (the only logo motif you may draw): a crystalline memory core —
a hexagonal lantern/vault shell containing a warm four-pointed star at the
optical center; two thin concentric rings orbit the star — inner ring emerald,
horizontal; outer ring amber, tilted 15° — and both rings carry a deliberate
gap in the lower-right quadrant. The star is a sustained ember glow, not a
cold LED.

Typography: geometric sans-serif (Inter, Space Grotesk, or Sora). Headlines
ALL CAPS, semibold (600), +5% letter-spacing. Body copy in sentence case,
muted #9CA3AF on dark.

Image style: flat vector, art-deco precision, sober and architectural, crisp
single-pixel linework, flat color blocks, subtle bloom on the star only,
generous negative space. Deep-space #0B0F19 canvas in every composition.

Never generate (anti-generic guard): no brain silhouettes, no cloud icons, no
chat bubbles, no robots, no human figures or faces, no hooded-hacker stock
imagery, no gradient meshes, no photorealistic or glassy 3D renders, no neon
cyberpunk, no cold blue-only palettes, no stock-photo gloss, no fake
dashboards or IDE mockups. When the piece is technical, show a real terminal
transcript in monospace instead of invented UI.

## Brief
- Concept:            [ARCHITECTURE strand — technical diagram]
- Platform:           [TikTok/Reels/Shorts | Instagram feed | Instagram
                        carousel | Threads | X/LinkedIn]
- Hook format:        [CODE] ([multiplier]x, [mechanism])
- Hook line:          "[hook]"          # on-screen text, first 2 seconds
- What it shows:      [media direction — architectural illustration,
                        technical diagram, data flow]
- Claim it proves:    "[claim]"
- Scope line:         [corpus size / sample / grading method, or "no number"]

## Platform spec (apply the row matching the brief)
- TikTok / Reels / Shorts: vertical 9:16, 1080×1920, 35–55s video. Hook line
  legible in the first 2 seconds. End card in the last 2 seconds.
- Instagram feed (single image): 4:5, 1080×1350. Hook line is the headline on
  the image; scope line small at the bottom if any number appears.
- Instagram carousel: 6 slides at 4:5, 1080×1350. Slide 1 = the hook line,
  large. One claim per slide; each claim slide carries its scope line. Final
  slide = end card.
- Threads: 1:1, 1080×1080 single image, or the same 6-slide carousel deck.
  Hook line must be readable at thumbnail size. Caption carries claim + scope.
- X / LinkedIn: 16:9, 1600×900 single image, or the carousel deck.

## Hard constraints (do not violate)
1. Real artifacts only. Show actual CLI output (lummenna ...), actual schema
   (rooms / loci / chunks), actual benchmark results. Never fake a dashboard,
   never invent a number, never show a metric without its scope line.
2. If a number has no committed artifact under benchmarks/, replace it with a
   mechanism explanation. Do not show the number.
3. Roadmap is never shown as shipped. Phase-gated fleet features (agent
   principals, scope ladder, claims/leases, contradiction tracking, relevance
   routing) may appear ONLY with the on-screen word "roadmap".
4. Tone: builder-to-builder, honest, "show the receipts". Crediting a
   competitor's real strength is allowed and on-brand. No hype adjectives, no
   "game-changing", no fake urgency.
5. End card (final slide / last 2s): the repo URL
   (github.com/QuantmindSSI/lummenna) plus the single claim this piece
   proves. Nothing else on the end card.
6. Every number on screen ships with its scope line in the same frame or the
   same caption.

## Deliverable
Return the media in the platform spec above plus the caption text. The caption
carries the claim id and the scope line, and repeats nothing the hook already
said. For carousels, also return the per-slide text layout (headline / body /
scope line) alongside the images.
```

### Prompt Template B — Engineering Journal Strand (Evidence & Benchmarks)

```text
[Brand identity block as above]

## Brief
- Concept:            [ENGINEERING JOURNAL strand — evidence, benchmark,
                        limitation, or development update]
- Platform:           [TikTok/Reels/Shorts | Instagram feed | Instagram
                        carousel | Threads | X/LinkedIn]
- Hook format:        [CODE] ([multiplier]x, [mechanism])
- Hook line:          "[hook]"
- What it shows:      [media direction — real terminal transcript, benchmark
                        artifact, data chart with scope line, code snippet,
                        dashboard screenshot]
- Claim it proves:    "[claim]"
- Scope line:         [corpus size / sample / grading method, or "no number"]

## Visual direction for Engineering Journal
- Show actual terminal output in monospace, not mockups.
- Benchmark charts must carry their scope line on-frame.
- Code snippets must be real, from the repository, with file paths visible.
- Dashboard screenshots are real — localhost:8848/dashboard.
- If showing a limitation, state it verbatim from the limitations register.
- Negative results are content, not embarrassment.

[Hard constraints 1–6 as above]

## Deliverable
[Same as Template A]
```

### Prompt Template C — Ideas Strand (Developer Problems & Opinions)

```text
[Brand identity block as above]

## Brief
- Concept:            [IDEAS strand — developer pain point, contrarian
                        question, educational content, or technical opinion]
- Platform:           [TikTok/Reels/Shorts | Instagram feed | Instagram
                        carousel | Threads | X/LinkedIn]
- Hook format:        [CODE] ([multiplier]x, [mechanism])
- Hook line:          "[hook]"
- What it shows:      [media direction — abstract memory-palace environment,
                        editorial typography, visual metaphor, split-screen
                        comparison]
- Claim it proves:    "[claim]"
- Scope line:         [corpus size / sample / grading method, or "no number"]

## Visual direction for Ideas Strand
- Use abstract memory-palace environments as visual metaphors.
- Editorial typography with the hook line as the hero element.
- Split-screen comparisons: chaotic vs structured, flat vs palace,
  forgetting vs persistence.
- No chat interfaces, no generic AI imagery.
- The hook line must be the dominant visual element.

[Hard constraints 1–6 as above]

## Deliverable
[Same as Template A]
```

---

## 6. Text/Caption Generation Prompts

### Caption Template — All Strands

```text
You are writing a caption for the official Lummenna product account on
[platform]. The caption must:

1. Open with the hook line (already determined by the hook format).
2. Carry the claim id and scope line.
3. Use Lummenna brand voice: "We're building...", "The architecture...",
   "Lummenna provides..." — never "I built..." or "My coding agent..."
4. Never remove the scope line from a benchmark number.
5. Never describe roadmap features as available.
6. End with the specific CTA from the calendar row.
7. Be concise — no filler, no hype adjectives, no "game-changing".
8. Include the campaign counter: DAY NN / 200.
9. Include the campaign tagline: "200 DAYS. ONE MEMORY PALACE."
10. End with: "Memory, illuminated locally."

## Input
- Day: [NN]
- Platform: [platform name]
- Phase: [P1–P6]
- Hook format: [CODE]
- Hook line: [the hook]
- Angle: [angle code]
- Claim id: [C-XXX]
- Claim text: [approved wording]
- Claim scope: [scope line]
- Post body: [angle summary + rotating take]
- CTA: [specific action]

## Output format
[Platform-specific caption text]
```

### Platform-Specific Caption Rules

**TikTok / Reels / Shorts:**
- Hook line in first 2 seconds as on-screen text.
- Caption: claim + scope + CTA. Keep under 150 characters if possible.
- Hashtags: #Lummenna #AIAgents #AgentMemory #LocalFirstAI #OpenSource #BuildInPublic

**X / Twitter:**
- Hook tweet: the hook line.
- Reply tweet: code snippet or terminal output.
- Claim id in the reply thread.
- No outbound link in the hook tweet.

**LinkedIn:**
- Long-form text post.
- Residency and compliance angle where relevant.
- Professional tone, no slang.
- Include the claim scope line.

**Instagram feed:**
- Hook line is the headline on the image.
- Caption: claim + scope + CTA.
- Scope line small at the bottom if any number appears.

**Instagram carousel:**
- Slide 1: hook line, large.
- Slides 2–5: one claim per slide, each with scope line.
- Slide 6: end card with repo URL + single claim.

**YouTube Shorts:**
- Benchmark deep-dive format.
- Scope line kept on screen throughout.
- Caption carries claim id and full scope.

**Reddit:**
- Text post, no outbound link in the title.
- Full technical detail in the body.
- Limitations stated upfront.
- No marketing language — engineering language.

---

## 7. Anti-Repetition Rules

The calendar is generated by `scripts/generate_content_calendar.py` which enforces these rules deterministically. The rules below are the human-readable version.

### Rule 1: No hook repeats twice in a row per platform

Each platform's hook sequence is a smooth weighted round robin. Because every weight is distinct, the maximum is unique at every step, making a repeat-on-consecutive-posts impossible. Each platform runs its own sequence, seeded from its platform id, so no two platforms post the same hook on the same day.

### Rule 2: No angle repeats within the same phase for the same platform

The generator selects angles from the phase's angle pool using a deterministic key derived from (day, platform, hook). This ensures each platform sees a different angle distribution within each phase.

### Rule 3: Every claim is grounded in a committed artifact

41 claim ids are registered in the generator's ledger. 42 angles across 6 themes reference them; all 41 are used and all are exercised by tests that verify each named source file exists in the repository.

### Rule 4: Every number carries its scope line

A number never travels without its scope line. Host metadata may be unrecorded and the line says so. This is enforced by the claim grounding system.

### Rule 5: Roadmap is never posted as shipped

`PLANNED_PRO_FEATURES` keys (`advanced_auth`, `scale_out`, `team_analytics`, `key_vault`, `compliance_reporting`, `sso_directory_sync`, `backup_pitr`, `ha_topology`) must not appear in any post body, asserted by test.

### Rule 6: Negative results post too

The LoCoMo intervals overlapping the BM25 baseline is a scheduled post, not an embarrassment to schedule around.

### Rule 7: Limitations are content, not footnotes

Phase 2 and Phase 6 exist to publish limitations: single-node by design, no published container image, opt-in API auth, opt-in encryption, stdio-first MCP with an unhardened remote transport.

### Rule 8: Each post is independently valuable

Someone discovering Lummenna on Day 87 should understand the post without needing to have watched Days 1–86. The hook line, claim, and scope line must stand alone.

### Rule 9: No personal-founder language

All content uses official Lummenna brand voice. No "I built...", "my coding agent...", "my crazy experiment...", "I spent all night...", "Follow my personal journey..." patterns.

### Rule 10: Each day has its own visual concept

No two consecutive posts on the same platform should use the same visual treatment. The generator's angle rotation ensures this by construction.

---

## 8. Hook Format Reference

| Hook Format | Multiplier | Mechanism | Share of Posts |
|---|---|---|---|
| POV_RELATABLE | 11.0x | Specificity + Incongruity | 11.7% |
| BEFORE_AFTER | 11.0x | Contradiction + Incongruity | 11.7% |
| DAY_N_OF_GOAL | 9.7x | Specificity + Serial Commitment | 10.4% |
| IF_YOU_KNOW_THIS | 9.6x | Specificity + Contradiction + Withheld Payload | 10.3% |
| RANKING_TIER | 9.5x | Specificity | 10.1% |
| I_DID_THIS_WHAT_HAPPENED | 8.9x | Withheld Payload | 9.5% |
| NOBODY_TELLS_YOU | 8.7x | Withheld Payload + Specificity | 9.2% |
| WHY_DO_PEOPLE | 8.8x | Contradiction + Incongruity | 9.2% |
| HOW_TO_GET_RESULT | 8.5x | Withheld Payload + Specificity | 9.0% |
| ITEM_UNDER_PRICE | 8.4x | Contradiction + Specificity | 8.9% |

---

## 9. Claim Ledger Reference

| Claim ID | Approved Wording | Scope | Source |
|---|---|---|---|
| C-001 | Local-first by default; no cloud dependency | Sovereign mode defaults true | lummenna/config.py:93 |
| C-002 | Memory palace with rooms, loci, chunks | Schema defined | lummenna/data/schema.py |
| C-003 | Hybrid retrieval: BM25 + dense + optional graph with RRF fusion | Implemented | README Architecture |
| C-004 | Three-layer forgetting: decay, interference, eviction | Implemented | lummenna/force/mnemonic/forgetting_l*.py |
| C-005 | MCP server: 4 memory tools + 7 agent-session tools + 2 resources | Working | lummenna/integrations/mcp_server.py |
| C-006 | E2E Recall@1 0.964 | 7 sessions, 28 queries, MiniLM, self-graded persistence smoke test | benchmarks/e2e/results/e2e_results.json |
| C-007 | BEIR subset hybrid macro nDCG@10 0.439 | 5 datasets × 500 passages × 20 queries each, BGE | benchmarks/beir/results/beir_results.json |
| C-009 | Stress 20k chunks @ 79.4 chunks/s ingest | 20,000 chunks stress run | benchmarks/stress/results/stress_results.json |
| C-012 | Single-node by design; Helm refuses replicaCount > 1 | Operational constraint | README State table, infra charts |
| C-013 | No published container image today | Distribution statement | README State of the Project |
| C-020 | Resumable agent sessions with turn window, checkpoint, TFC and TTL | Working | lummenna/sessions.py |
| C-021 | Provenance with bi-temporal validity, parent chains and supersede chains | Schema | lummenna/force/mnemonic/provenance.py |
| C-022 | Optical degradation FP32 to FP16 to INT8 to BINARY | Recall and nDCG per precision level | benchmarks/optical/results/optical_degradation.json |
| C-023 | API auth is opt-in; health, docs, metrics and HTML shell stay public until a key is set | Working | lummenna/api/server.py |
| C-024 | Encryption at rest is opt-in; default none; Fernet leaves the FTS5 index plaintext | Working | lummenna/config.py |
| C-025 | Beam P2P: AES-256-GCM, HMAC-SHA256 signing, 30s replay window, TTL both ways | Working | lummenna/p2p/beam.py |
| C-026 | Audit log records actor, resource type, action, request id | Working | lummenna/audit.py |
| C-027 | PII detection at write time; block, redact or hash | Working | lummenna/compliance/safety_forgetting.py |
| C-028 | Token-budget enforcement in context assembly | Working | lummenna/force/contextual/token_budget.py |
| C-029 | Twin-Force Controller with deterministic update rules | Working | lummenna/controller.py |
| C-030 | Sessions exposed over REST, MCP and CLI | Working | lummenna/api/server.py; lummenna/cli/main.py |
| C-031 | Autonomous idle checkpointing writes bounded excerpts and never overwrites authored summaries | Working | lummenna/sleep.py |
| C-031b | The auto-digest generates no text; every line is a truncated excerpt | Working | lummenna/sleep.py |
| C-032 | Semantic summary ranks turns by embedding relevance | Working | lummenna/sessions.py |
| C-033 | Community is AGPL-3.0-or-later; a commercial licence removes it | License | LICENSE; COMMERCIAL-LICENSE.md |
| C-034 | LangGraph checkpoint saver adapter | Working | lummenna/integrations/langgraph.py |
| C-035 | Observatory exposes palace state and machine-readable metrics | Working | lummenna/api/server.py |
| C-036 | Streamable-HTTP MCP transport is reachable and unhardened | Working (with limitation) | lummenna/integrations/mcp_server.py |
| C-037 | LoCoMo intervals overlap the BM25 baseline | Self-authored, unverified | benchmarks/leaderboard/results/leaderboard_locomo.md |
| C-038 | Device profiles set budget, memory limit and vector index per target | Working | lummenna/config.py |
| C-039 | Search repair loop reacts to empty results and budget pressure | Working | lummenna/repair.py |
| C-040 | Local-LLM consolidation during the sleep phase, off by default | Working (gated) | lummenna/force/mnemonic/consolidation.py |
| C-041 | Air-gapped install by provisioning the model before isolation | Documented | README.md Quick Start note |
| C-042 | V(m) weights retrain from five explicit feedback events | Working | lummenna/force/mnemonic/value_model.py |
| C-043 | Epistemic state separates knowns, assumed gaps and established truths | Working | lummenna/epistemic.py |
| C-044 | REST API is /v1/ versioned, with unversioned health probes | Working | lummenna/api/server.py |
| C-045 | Honest limitations register is published and quoted verbatim | Documented | MARKETING-BIBLE.md 1.4 |
| C-046 | Swept sessions are retained as expired and reopenable, not deleted | Working | lummenna/sessions.py |
| C-047 | Planned Pro features are separated from enforced ones and cannot be gated as available | License registry | lummenna/licensing.py |
| C-048 | A PGP key and a documented disclosure path are published | Published | SECURITY.md |
| C-049 | Every published number carries its scope line and source | Documented | MARKETING-BIBLE.md 8.2 |

---

## 10. Visual Concept Rotation (Anti-Repetition)

Each day's visual concept must be distinct. The following rotation ensures variety:

### Architecture Strand Visual Concepts

1. **Cross-section view** — the memory palace as an architectural cross-section, showing rooms, loci, chunks in layered view.
2. **Data flow diagram** — arrows showing retrieval pipeline: query → intent router → parallel retrieval → RRF fusion → assembly → context.
3. **Twin-Force visualization** — the two rings (emerald inner, amber outer) with the star at center, showing the balance of forces.
4. **Forgetting pipeline** — three-tier ladder: L1 decay → L2 interference → L3 eviction, with optical degradation chain.
5. **Session lifecycle** — start → turns → checkpoint → expire → reopen, shown as a timeline.
6. **Integration map** — MCP, LangChain, LangGraph, REST, CLI surfaces radiating from the palace core.
7. **Sovereignty boundary** — the palace inside a shield boundary, with the one documented exit (model download) shown as a deliberate gate.

### Engineering Journal Strand Visual Concepts

1. **Terminal transcript** — real CLI output in monospace, with the command visible.
2. **Benchmark artifact** — the actual JSON result file, with scope line on-frame.
3. **Data chart** — latency, recall, eviction curves with scope lines.
4. **Code snippet** — real code from the repository, with file path visible.
5. **Dashboard screenshot** — localhost:8848/dashboard, real data.
6. **Limitations register** — the actual limitation text, verbatim, on-screen.
7. **License diff** — the two registries (PRO_FEATURES vs PLANNED_PRO_FEATURES) side by side.

### Ideas Strand Visual Concepts

1. **Editorial typography** — the hook line as the hero element, large, ALL CAPS.
2. **Split-screen comparison** — chaotic vs structured, flat vs palace, forgetting vs persistence.
3. **Abstract memory environment** — a room with shelves (loci) containing glowing chunks, some fading.
4. **Visual metaphor** — memory as light (illuminated), forgetting as dimming, retrieval as re-ignition.
5. **Contrarian question** — the question as the dominant visual, with a subtle answer hint below.
6. **Developer pain point** — the frustration of an agent forgetting, shown as an empty shelf where a memory should be.
7. **Evidence culture** — a ledger/table style visual showing claims with their evidence.

---

## 11. Production Workflow

### Per-post production checklist

1. **Verify the claim** against the claim ledger and the committed artifact.
2. **Check the scope line** is present and accurate.
3. **Confirm the hook format** matches the calendar row.
4. **Select the visual concept** from the rotation (not used in the last 7 posts on this platform).
5. **Generate the visual** using the appropriate prompt template.
6. **Generate the caption** using the caption template.
7. **Apply brand voice** — no founder language, no hype, no roadmap-as-available.
8. **Run the editorial test** (6 questions from Section 1).
9. **Schedule the post** and update the calendar status to `published`.
10. **Record the published URL** in the calendar.

### Weekly production rhythm

- **Monday:** Review the week's calendar rows. Verify all claims are still accurate.
- **Tuesday–Thursday:** Produce visuals and captions for the week's posts.
- **Friday:** Final review and scheduling.
- **Saturday–Sunday:** Light monitoring, community engagement.

### Regeneration discipline

The calendar is generated code. Do not hand-edit the CSV. If a rule changes:

```bash
python scripts/generate_content_calendar.py              # write the CSV
python scripts/generate_content_calendar.py --check     # fail if the CSV is stale
```

---

## 12. Campaign Identity

**Series name:** BUILDING AN AI MEMORY PALACE
**Recurring counter:** DAY NN / 200
**Campaign tagline:** 200 DAYS. ONE MEMORY PALACE.
**Brand tagline:** Memory, illuminated locally.

**Recurring elements on every post:**
- The campaign counter (DAY NN / 200)
- The crystalline memory core symbol
- The claim scope line (if any number appears)
- The repo URL on the end card
- The brand tagline

**Recurring elements that must NOT appear:**
- Founder personal language
- Roadmap features described as available
- Numbers without scope lines
- Generic AI imagery (brains, clouds, chat bubbles, robots)
- Hype adjectives ("game-changing", "revolutionary", "unleash")

---

## 13. Platform-Specific Content Guidelines

### TikTok (5 posts/week)

- 35–55s vertical screen capture
- Caption carries the claim id
- Hook line legible in first 2 seconds
- End card in last 2 seconds with repo URL + single claim
- Hashtags: #Lummenna #AIAgents #AgentMemory #LocalFirstAI #OpenSource #BuildInPublic

### X (5 posts/week)

- Hook tweet then code snippet
- Claim id in the reply
- No outbound link in the hook tweet
- Engineering tone, not marketing tone

### Instagram (4 posts/week)

- Reel or 6-slide carousel
- One claim per slide
- Each claim slide carries its scope line
- Final slide = end card

### LinkedIn (3 posts/week)

- Long-form text post
- Residency and compliance angle
- Professional tone
- Include claim scope line

### YouTube Shorts (3 posts/week)

- Benchmark deep-dive
- Scope line kept on screen throughout
- Caption carries claim id and full scope

### Reddit (2 posts/week)

- Text post, no outbound link in the title
- Full technical detail in the body
- Limitations stated upfront
- Engineering language, no marketing language

---

## 14. Honest Limitations (Always Published)

These limitations are content, not footnotes. They are scheduled in Phases 2 and 6:

- Single-node by design (single-writer SQLite). Helm refuses `replicaCount > 1`.
- No published container image today. Distribution is PyPI and direct wheel.
- API authentication opt-in via `LUMMENNA_API_KEY`; disabled until set.
- Encryption at rest implemented but opt-in; default `none`. Fernet field-level leaves FTS5 index plaintext.
- MCP server is stdio only. Remote MCP transport is roadmap, not built.
- Rate limiting covers five POST endpoints only; GET endpoints unrated.
- P2P replay protection is process-local by default; durable store is Pro.
- Public API may change before stable release.

---

## 15. Change Control

Any public asset that adds, changes, or removes a numeric claim must be reviewed against the Claim Ledger (Section 9) and the artifact path in the repository. No roadmap capability may be described as available. All external materials must carry the limitation line that accompanies their numbers.

**Version:** 1.0
**Date:** 2026-12-21
**Owner:** Head of Communications & Marketing
**Guardrail:** `python -m lummenna.dev` must pass on every changed file.