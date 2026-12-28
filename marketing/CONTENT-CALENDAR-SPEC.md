# Lummenna Content Calendar — Specification

**Scope:** 200 consecutive calendar days, six platforms, 632 planned posts.
**Generated CSV:** `marketing/content-calendar.csv`
**Generator:** `scripts/generate_content_calendar.py`
**Tests:** `tests/test_content_calendar.py` (96 tests)
**Status dates:** Day 1 = 2026-01-05 (a Monday); day 200 = 2026-07-23.

This document is the rule set. The CSV is derived from it and nothing else.
A calendar edit made by hand is a regression: change the rule, regenerate.

```bash
python scripts/generate_content_calendar.py              # write the CSV
python scripts/generate_content_calendar.py --check     # fail if the CSV is stale
```

---

## 1. Why the calendar is generated code

A 200-day, six-platform calendar is 632 rows. Hand-edited, it drifts from its
own rules within a week: a platform gains a post, a hook repeats, a claim loses
its scope line. The generator keeps every row derived from the four rules
below, so the committed CSV is a build artifact with the same status as a
benchmark result file — reproducible, diffable, and testable.

No-Vaporware applies to the content itself as well as the code: every post in
the CSV is scheduled against a claim that already has a repo artifact behind
it. There are no aspirational rows in the file.

---

## 2. Cadence

Cadence comes from one table, `WEEKLY_TEMPLATE` (Monday index 0). Each row is
the list of platform ids posting that weekday:

| Day | Platforms |
|---|---|
| Mon | TikTok, X, Instagram, YouTube Shorts |
| Tue | TikTok, X, LinkedIn, YouTube Shorts |
| Wed | TikTok, X, Instagram, Reddit, LinkedIn |
| Thu | X, LinkedIn, Instagram |
| Fri | TikTok, Instagram, Reddit |
| Sat | YouTube Shorts, TikTok |
| Sun | X |

A platform's weekly budget is *derived* — the number of template rows it
appears in — never declared a second time. That keeps the budget and the
schedule from disagreeing:

| Platform | Weekly budget | Audience |
|---|---|---|
| TikTok | 5 | builders who ship with coding agents |
| X | 5 | agent-framework and MCP ecosystem |
| Instagram | 4 | AI-curious developers |
| LinkedIn | 3 | platform and ML engineering leaders |
| YouTube Shorts | 3 | agent tinkerers and self-hosters |
| Reddit | 2 | r/LocalLLaMA, r/selfhosted, r/MachineLearning |

**22 posts per week × 28 full weeks + boundary = 632 posts.**

Rationale for the shape of the template:

- Short-form video gets five slots because production cost is lowest per post
  and the demo surface (a CLI command, a ranked table) is inherently visual.
- LinkedIn gets three mid-week slots and no Sunday slot: it is a reading
  surface, and its audience reads midweek.
- Reddit gets two, both on low-traffic days (Wednesday and Friday), because
  self-promotional posts displace better content on a busy day.
- Sunday carries only X. A weekend engineering audience is small, and forcing
  the full Sunday roster would manufacture filler.
- No platform appears twice in one day. A platform's audience sees one post
  per day; posting twice in a day halves reach on each.

---

## 3. Hook formats and weighting

Ten hook formats, each with an observed reach multiplier. The multiplier is
the *selection weight*: a format's share of the calendar equals its share of
total multiplier.

| Hook format | Reach | Mechanism | Share of posts |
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

Mechanism tags are what the hook *does*; they guide the creative without
constraining it. Two notes on the mechanism vocabulary:

- **Specificity** — a number, a file path, a version pin. "Day 137 of 200"
  converts a manifesto into a datapoint.
- **Withheld payload** — the hook names a result and defers the mechanism to
  the post. This is the strongest fit for benchmark content, because the scope
  line is the payload and it must stay attached to the number.
- **Incongruity** — pairing two things that do not belong together. "A memory
  layer that keeps every byte on your disk, free" works because managed
  vendors made those attributes mutually exclusive.

**Fairness is enforced, not hoped for.** Selection is a smooth weighted round
robin over integer weights (`multiplier × 10`), so proportions are exact rather
than approximately fair. Because every weight is distinct, the maximum is
unique at every step, which makes a repeat-on-consecutive-posts impossible.
Each platform runs its own sequence, seeded from its platform id, so no two
platforms post the same hook on the same day.

---

## 4. Phases

Six 30-day phases, each with one theme and its own angle pool. The phase decides
*what the post is about*; the hook decides *how it opens*. Separation matters:
a `RANKING_TIER` hook on day 95 is a royalty-shaped opening on a receipts topic.

| Phase | Days | Name | Theme | Post count |
|---|---|---|---|---|
| P1 | 1–30 | Prove it runs | runtime | 96 |
| P2 | 31–60 | Name the failure | failure | 96 |
| P3 | 61–90 | Publish the receipts | evidence | 93 |
| P4 | 91–120 | Measure the forgetting | lifecycle | 93 |
| P5 | 121–150 | Build the fleet story | fleet | 97 |
| P6 | 151–200 | Safety and sovereignty | trust | 157 |

P6 is longer than the others because trust content — auth posture, encryption
defaults, license gating, disclosure process, benchmark citation discipline —
is the largest body of half-true claims in this product's competitive field,
and the honest counterstatement is the brand. 50 extra days there is a
deliberate allocation, not an artifact.

Every angle in a phase's pool is used at least once across that phase (7 angles
per phase, 42 total, all verified by test).

---

## 5. Claim grounding

Every row carries `claim_id`, `claim_text` and `claim_scope`. The scope line
names the repo artifact that proves the claim — a file path or a benchmark
result with its corpus size, query count and grading method.

41 claim ids are registered in the generator's ledger. 42 angles across 6
themes reference them; all 41 are used and all are exercised by tests that
verify each named source file exists in the repository.

Rules the spec enforces on content:

- A number never travels without its scope line. Host metadata may be
  unrecorded and the line says so.
- Roadmap is never posted as shipped. `PLANNED_PRO_FEATURES` keys
  (`advanced_auth`, `scale_out`, `team_analytics`, `key_vault`,
  `compliance_reporting`, `sso_directory_sync`, `backup_pitr`, `ha_topology`)
  must not appear in any post body, asserted by test.
- Limitations are content, not footnotes. Phase 2 and Phase 6 exist to publish
  them: single-node by design, no published container image, opt-in API auth,
  opt-in encryption, stdio-first MCP with an unhardened remote transport.
- Negative results post too. The LoCoMo intervals overlapping the BM25
  baseline is a scheduled post, not an embarrassment to schedule around.

---

## 6. Column contract

| Column | Meaning |
|---|---|
| `day` | 1-indexed calendar day |
| `date` | ISO date |
| `iso_week` | ISO year-week, used for cadence assertions |
| `weekday` | `Mon`…`Sun` |
| `phase` | `P1`…`P6` |
| `phase_name` | phase label |
| `platform` | surface name |
| `audience` | who the platform reaches |
| `asset` | the format to produce |
| `hook_format` | one of the ten codes |
| `reach_multiplier` | observed multiplier for that hook |
| `hook_mechanism` | what the hook does |
| `angle_code` | stable id of the content angle |
| `headline` | the rendered hook line |
| `post_body` | angle summary + rotating take |
| `cta` | the specific action to close on |
| `claim_id` | ledger key |
| `claim_text` | approved wording |
| `claim_scope` | scope line and source artifact |
| `status` | `planned` until published, then `published` |
| `published_url` | filled in at publish time |

`status` and `published_url` are the only two columns the generator does not
fill semantically. They exist so the CSV can serve as the working tracker
without a second sheet being invented.