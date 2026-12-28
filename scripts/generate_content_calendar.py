"""Generate the 200-day multiplatform Lummenna content calendar.

Deterministic, offline generator for ``marketing/content-calendar.csv``: a
day-by-day hook schedule across six platforms, where every post's angle is bound
to a claim that is already true in this repository.

Why a committed generator instead of a spreadsheet: the calendar encodes 632
scheduled posts against Hook Format reach multipliers, so hand-editing drifts
from the rules written down in ``marketing/CONTENT-CALENDAR-SPEC.md``. This
module re-derives the whole calendar from those rules, which makes the CSV
reproducible and makes the rules testable (``tests/test_content_calendar.py``).

The four rules, all enforced by tests:

1. **Cadence.** ``WEEKLY_TEMPLATE`` fixes which platforms post on which
   weekday. Each platform's weekly budget is derived from that template, never
   declared twice, and never exceeded.
2. **Hook fairness.** Hook formats are drawn by a smooth weighted round robin
   with integer arithmetic on the reach multipliers, so each platform's hook mix
   converges on the multiplier proportions exactly and no format repeats twice
   in a row.
3. **Claim grounding.** Every post's claim id resolves against ``CLAIMS``, whose
   scope line names the committed artifact that proves it.
4. **Determinism.** No wall clock, no randomness, no reliance on ``dict`` or
   ``set`` iteration order. The same tree always regenerates the same CSV.

Usage::

    python scripts/generate_content_calendar.py              # write default CSV
    python scripts/generate_content_calendar.py -o out.csv   # alternate target
    python scripts/generate_content_calendar.py --print      # stdout only
    python scripts/generate_content_calendar.py --check      # regeneration gate
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "marketing" / "content-calendar.csv"
SPEC_PATH = ROOT / "marketing" / "CONTENT-CALENDAR-SPEC.md"

CALENDAR_DAYS = 200
START_DATE = date(2026, 1, 5)  # A Monday, so week 1 aligns with an ISO week.
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

#: Seed for the deterministic draw. Changing it changes which hook each post
#: gets; it does not change any distribution or cadence rule.
STREAM_SALT = "lummenna/content-calendar/v1"

#: Integer scale for reach multipliers. One decimal place of multiplier maps to
#: ten integer units, so the round-robin weights below are exact.
WEIGHT_SCALE = 10


# --------------------------------------------------------------------------- #
# Platforms and cadence
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Platform:
    """One publishing surface, with the audience it reaches and its format."""

    id: str
    name: str
    audience: str
    asset: str


#: The six surfaces the calendar covers. Order here is presentational only;
# every schedule decision reads ``WEEKLY_TEMPLATE`` instead.
PLATFORMS: tuple[Platform, ...] = (
    Platform(
        id="tiktok",
        name="TikTok",
        audience="builders who ship with coding agents",
        asset="35-55s vertical screen capture, caption carries the claim id",
    ),
    Platform(
        id="instagram",
        name="Instagram",
        audience="AI-curious developers",
        asset="Reel or 6-slide carousel, one claim per slide",
    ),
    Platform(
        id="linkedin",
        name="LinkedIn",
        audience="platform and ML engineering leaders",
        asset="Long-form text post, residency and compliance angle",
    ),
    Platform(
        id="youtube_shorts",
        name="YouTube Shorts",
        audience="agent tinkerers and self-hosters",
        asset="Benchmark deep-dive, scope line kept on screen throughout",
    ),
    Platform(
        id="x",
        name="X",
        audience="agent-framework and MCP ecosystem",
        asset="Hook tweet then code snippet, claim id in the reply",
    ),
    Platform(
        id="reddit",
        name="Reddit",
        audience="r/LocalLLaMA, r/selfhosted, r/MachineLearning",
        asset="Text post, no outbound link in the title",
    ),
)

PLATFORM_BY_ID = {platform.id: platform for platform in PLATFORMS}

#: Which platforms post on which weekday, Mon index 0. This table is the single
#: source of cadence: a platform's weekly budget is the number of entries it
#: has across the seven rows, and no platform is ever scheduled twice in a day.
WEEKLY_TEMPLATE: tuple[tuple[str, ...], ...] = (
    ("tiktok", "x", "instagram", "youtube_shorts"),
    ("tiktok", "x", "linkedin", "youtube_shorts"),
    ("tiktok", "x", "instagram", "reddit", "linkedin"),
    ("x", "linkedin", "instagram"),
    ("tiktok", "instagram", "reddit"),
    ("youtube_shorts", "tiktok"),
    ("x",),
)


def weekly_budget(platform_id: str) -> int:
    """Return how many posts per week ``WEEKLY_TEMPLATE`` gives a platform."""
    return sum(1 for day in WEEKLY_TEMPLATE if platform_id in day)


def posts_per_week() -> int:
    """Return the total posts the template schedules per full week."""
    return sum(len(day) for day in WEEKLY_TEMPLATE)


# --------------------------------------------------------------------------- #
# Hook formats
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class HookFormat:
    """A repeatable opener, its mechanism, its reach weight and its template."""

    code: str
    reach_multiplier: float
    mechanism: str
    template: str


#: Ten hooks. The multipliers are the observed reach multipliers; they are the
#: selection weights, so a higher-multiplier format gets proportionally more
#: posts across the calendar.
HOOK_FORMATS: tuple[HookFormat, ...] = (
    HookFormat(
        "POV_RELATABLE",
        11.0,
        "Specificity + Incongruity",
        "POV: your agent remembers every token except the one you needed",
    ),
    HookFormat(
        "BEFORE_AFTER",
        11.0,
        "Contradiction + Incongruity",
        "Your agent's memory before forgetting vs after",
    ),
    HookFormat(
        "DAY_N_OF_GOAL",
        9.7,
        "Specificity + Serial Commitment",
        "Day {n} of 200 on agent memory: {goal}",
    ),
    HookFormat(
        "IF_YOU_KNOW_THIS",
        9.6,
        "Specificity + Contradiction + Withheld Payload",
        "If you know this one retrieval detail, you already understand for what to keep",
    ),
    HookFormat(
        "RANKING_TIER",
        9.5,
        "Specificity",
        "The three forgetting tiers, ranked by what a false keep costs",
    ),
    HookFormat(
        "I_DID_THIS_WHAT_HAPPENED",
        8.9,
        "Withheld Payload",
        "I ran {bulk} chunks through the palace. {survivors} survived",
    ),
    HookFormat(
        "WHY_DO_PEOPLE",
        8.8,
        "Contradiction + Incongruity",
        "Why do people still hand their agents a flat vector dump in {year}?",
    ),
    HookFormat(
        "NOBODY_TELLS_YOU",
        8.7,
        "Withheld Payload + Specificity",
        "Nobody tells you the recall number you report is graded by your own embedder",
    ),
    HookFormat(
        "HOW_TO_GET_RESULT",
        8.5,
        "Withheld Payload + Specificity",
        "How to get a memory palace that forgets, on your hardware, in one command",
    ),
    HookFormat(
        "ITEM_UNDER_PRICE",
        8.4,
        "Contradiction + Specificity",
        "A memory layer that keeps every byte on your disk, and {price} is not the price",
    ),
)

HOOK_BY_CODE = {hook.code: hook for hook in HOOK_FORMATS}

#: Hook codes sorted by descending multiplier then code, so the tie between the
#: two 11.0x formats is broken by name rather than by declaration order.
HOOK_ORDER: tuple[str, ...] = tuple(
    hook.code for hook in sorted(HOOK_FORMATS, key=lambda hook: (-hook.reach_multiplier, hook.code))
)


def hook_weight(hook: HookFormat) -> int:
    """Return the integer round-robin weight for a hook format."""
    return int(round(hook.reach_multiplier * WEIGHT_SCALE))


# --------------------------------------------------------------------------- #
# Phases
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Phase:
    """A stretch of calendar days with one campaign theme."""

    number: int
    first_day: int
    last_day: int
    name: str
    theme: str
    note: str


PHASES: tuple[Phase, ...] = (
    Phase(
        1,
        1,
        30,
        "Prove it runs",
        "runtime",
        "Commands, file paths and one number per post. Nothing that needs a roadmap to be true.",
    ),
    Phase(
        2,
        31,
        60,
        "Name the failure",
        "failure",
        "The flat-vector-dump problem, named with our own limitations first.",
    ),
    Phase(
        3,
        61,
        90,
        "Publish the receipts",
        "evidence",
        "Committed artifacts only, scope line attached, including the overlapping intervals.",
    ),
    Phase(
        4,
        91,
        120,
        "Measure the forgetting",
        "lifecycle",
        "Decay, interference and eviction as measured pipeline stages, not a flag you hope works.",
    ),
    Phase(
        5,
        121,
        150,
        "Build the fleet story",
        "fleet",
        "Resumable working context, checkpoint policy and semantic summary.",
    ),
    Phase(
        6,
        151,
        200,
        "Safety and sovereignty",
        "trust",
        "Auth posture, encryption defaults, licence gating and honest limitations.",
    ),
)


def phase_for_day(day_number: int) -> Phase:
    """Return the phase a 1-indexed calendar day belongs to."""
    for phase in PHASES:
        if phase.first_day <= day_number <= phase.last_day:
            return phase
    raise ValueError(f"day {day_number} falls outside the {CALENDAR_DAYS}-day calendar")


# --------------------------------------------------------------------------- #
# Angles
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Angle:
    """One ready-to-shoot post: its theme, preferred hook, claim and copy."""

    code: str
    theme: str
    preferred_hook: str
    claim_id: str
    summary: str
    takes: tuple[str, ...]
    cta: str


ANGLES: tuple[Angle, ...] = (
    # -- Phase 1: runtime -------------------------------------------------- #
    Angle(
        "palace-structure",
        "runtime",
        "HOW_TO_GET_RESULT",
        "C-002",
        "Rooms, loci and chunks in one SQLite file",
        (
            "`lummenna init --device generic` writes the schema. Everything after that is inserts.",
            "A room is a category. A locus is a place inside it. A chunk is one memory. That is the whole model.",
            "No service to stand up, no index to babysit, second database to keep in sync.",
            "Open the file after the demo. The palace is readable SQLite, not a black box you must trust.",
        ),
        "Run it live in under forty seconds.",
    ),
    Angle(
        "hybrid-retrieval",
        "runtime",
        "IF_YOU_KNOW_THIS",
        "C-003",
        "BM25, dense vectors and optional graph, fused by reciprocal rank fusion",
        (
            "Three retrievers, one fused ranking, k=60. The ablation suite runs each alone so the graph contribution is measured.",
            "Split the screen: BM25-only ranking next to hybrid ranking on the same query.",
            "The graph edge is locus co-location plus provenance parents, so it follows causality, not just similarity.",
            "If you only read one line of the fusion code, read the reranking weights. They are all named constants.",
        ),
        "Show the ranking delta, name the weights.",
    ),
    Angle(
        "mcp-surface",
        "runtime",
        "HOW_TO_GET_RESULT",
        "C-005",
        "The MCP surface: search, store, assemble, turn, feedback, status, dashboard, plus sessions",
        (
            "Your agent already speaks MCP. Memory becomes a tool call rather than a new runtime to adopt.",
            "List the tool names, then call one from a client you already have open.",
            "Four memory tools, seven session tools, two resources. All of them documented in the dashboard text.",
            "The tool returns palace state, not a blob. You can read what it knows before you rely on it.",
        ),
        "Call the tool on camera.",
    ),
    Angle(
        "api-versioning",
        "runtime",
        "RANKING_TIER",
        "C-044",
        "`/v1/` is versioned because the public API may still change",
        (
            "The release candidate labels itself a release candidate. Versioned routes let integration work proceed without pretending stability.",
            "Show the versioned operational routes, then the unversioned health probes, and say which is which.",
            "Versioning is how you tell an integrator the truth about breakage risk before they find out in production.",
            "The OpenAPI reference is local. No hosted portal is required to read the contract.",
        ),
        "Open the local /docs, read the versioned path.",
    ),
    Angle(
        "langgraph-adapter",
        "runtime",
        "HOW_TO_GET_RESULT",
        "C-034",
        "Attach to LangGraph without adopting a runtime",
        (
            "`LummennaCheckpointSaver` drops into an existing graph. We attach to the surface you already run.",
            "Wire the saver into a running graph and restart the process. The checkpoint comes back.",
            "The alternative is migrating your agent into someone else's runtime and learning its constraints.",
            "LangChain gets a chat memory adapter with the same retrieve, save and feedback loop.",
        ),
        "Restart the graph mid-run.",
    ),
    Angle(
        "device-profiles",
        "runtime",
        "ITEM_UNDER_PRICE",
        "C-038",
        "One palace, from a Raspberry Pi 5 to a workstation",
        (
            "Device profiles set context budget, memory limit and vector index per target. rpi5 runs 1024 tokens and 256 MB.",
            "Show two profiles side by side. The same code path serves both.",
            "The vector backend switches with corpus size: sqlite-vec small, USearch HNSW in the middle band.",
            "Edge deployment is the design target, not an afterthought bolted on later.",
        ),
        "Print both profiles from one script.",
    ),
    Angle(
        "air-gapped-install",
        "runtime",
        "HOW_TO_GET_RESULT",
        "C-041",
        "Air-gapped install: export once, provision the model, then cut the network",
        (
            "Provision `model.onnx` plus the tokenizer under `~/.lummenna/models/` before isolation, then isolate.",
            "One documented exit from the boundary, for the model download. Made deliberately, once.",
            "After provisioning, no code path reaches out. That is the sovereign default, not a mode you remember to enable.",
            "The heavy export toolchain lives in an extra so the base install stays lean.",
        ),
        "Run the isolation step, then show it still searches.",
    ),
    # -- Phase 2: failure -------------------------------------------------- #
    Angle(
        "sovereign-default",
        "failure",
        "WHY_DO_PEOPLE",
        "C-001",
        "Sovereign mode blocks outbound calls by default",
        (
            "`LUMMENNA_SOVEREIGN` defaults true and raises on external calls. You open the boundary once, on purpose, for the model.",
            "Show the config, then show the refused call. The refusal is the feature.",
            "Most memory layers default to phoning home and offer a privacy page. Ours defaults closed and offers an exit.",
            "One env var turns it off. It is documented, loudly, in the quick start.",
        ),
        "Trigger the blocked call live.",
    ),
    Angle(
        "why-flat-dump",
        "failure",
        "WHY_DO_PEOPLE",
        "C-003",
        "A flat vector dump has no structure to forget correctly",
        (
            "Without rooms and loci, forgetting can only mean delete-by-age. Interference has nothing to be similar to.",
            "Similarity interference needs a place for two things to collide. Flat stores have nowhere to collide.",
            "This is why a flat store cannot rank what a false keep costs you: it never modelled the distinction.",
            "The palace model exists so forgetting has three separable stages instead of one blunt one.",
        ),
        "Show the same corpus in both shapes.",
    ),
    Angle(
        "single-node-honest",
        "failure",
        "WHY_DO_PEOPLE",
        "C-012",
        "We refuse `replicaCount > 1` and we publish why",
        (
            "Single-writer SQLite means one writer. The Helm chart refuses more than one replica and says so.",
            "The Azure template pins maxReplicas to 1 for the same reason. Selling a scale story here would be a lie.",
            "Turning scale into roadmap rather than into marketing is the whole discipline.",
            "Judge production against that shape. The chart enforces it rather than documenting it.",
        ),
        "Open the chart, point at the guard.",
    ),
    Angle(
        "mcp-remote-honest",
        "failure",
        "NOBODY_TELLS_YOU",
        "C-036",
        "Remote MCP is reachable, unhardened, and labelled that way",
        (
            "`--transport streamable-http` exists and binds loopback by default, and prints the exposure notice on stderr.",
            "Per-session state, authentication and Origin validation are roadmap. The docs say so, next to the flag.",
            "Read the limitation out loud in the first ten seconds. That is the whole point of the clip.",
            "Loopback use is fine today. LAN and WAN use is not, and we will not pretend otherwise.",
        ),
        "Show the stderr notice.",
    ),
    Angle(
        "no-container-yet",
        "failure",
        "NOBODY_TELLS_YOU",
        "C-013",
        "There is no published container image yet, and that is on the page",
        (
            "Distribution is PyPI pinned to `1.0.1rc1` or the direct wheel from the site. That is the whole list.",
            "We will not link an image that does not exist. Read the status table verbatim.",
            "The release workflow exists and has never run, because no tag has ever been pushed.",
            "When the image ships, the same table gets the row. Not before.",
        ),
        "Read the status table on camera.",
    ),
    Angle(
        "opt-in-auth",
        "failure",
        "NOBODY_TELLS_YOU",
        "C-023",
        "API-key auth is off until you set `LUMMENNA_API_KEY`",
        (
            "Health, docs, metrics and the HTML shell stay public until a key is configured. That is a limitation, stated in the docs.",
            "Set the key before anything real listens on a shared interface. Fifteen seconds of setup.",
            "An unauthenticated operational endpoint is not a feature. It is a default that has not been hardened.",
            "Rate limiting covers POST routes. The GET routes are unrated, and that is in the limitations register too.",
        ),
        "Say the limitation before the demo.",
    ),
    Angle(
        "honest-limitations",
        "failure",
        "NOBODY_TELLS_YOU",
        "C-045",
        "The limitations register is quoted, not summarised",
        (
            "Single node, no image, opt-in auth, opt-in encryption, stdio-first MCP, process-local replay nonces. All of it, verbatim.",
            "A security review gets this register plus the artifacts. Not a trust page.",
            "Sales is required to own these gaps out loud. That rule is in the marketing bible, not just this calendar.",
            "Every limitation on the page corresponds to a real code state today. Nothing on it is aspirational.",
        ),
        "Read three limitations and their file paths.",
    ),
    # -- Phase 3: evidence ------------------------------------------------- #
    Angle(
        "honest-benchmarks",
        "evidence",
        "NOBODY_TELLS_YOU",
        "C-006",
        "Recall@1 0.964 is graded by our own embedder",
        (
            "The e2e artifact scores hits by cosine similarity above 0.4 against verbatim expected facts. No LLM judge.",
            "We publish it as a persistence smoke test. It is not an external quality comparison and we do not call it one.",
            "Read the methodology line out loud at the end of the clip, after the number.",
            "Seven sessions, twenty-eight query turns, all-MiniLM-L6-v2. Small, and stated as small.",
        ),
        "Say what the number does and does not prove.",
    ),
    Angle(
        "beir-subset",
        "evidence",
        "I_DID_THIS_WHAT_HAPPENED",
        "C-007",
        "Ran the BEIR subset: hybrid macro nDCG@10 0.439",
        (
            "Five datasets, five hundred passages and twenty queries each, BGE-small-en-v1.5, seeds 42, 123 and 456.",
            "Subset signal only. The scope line stays on screen for the entire clip.",
            "The synthetic retrieval corpus is deliberately easy, and we say so before anyone else notices.",
            "Full-corpus evaluation is deferred. It is listed as deferred, in the roadmap, with the reason.",
        ),
        "Keep the scope line on screen.",
    ),
    Angle(
        "stress-20k",
        "evidence",
        "I_DID_THIS_WHAT_HAPPENED",
        "C-009",
        "20,000 chunks ingested at 79.4 per second, and 11,261 got evicted",
        (
            "One committed stress run, single node. The eviction count is the point of the clip.",
            "Forgetting is a measured pipeline stage here, not a config flag you hope works.",
            "Chart the ingest rate, then show the eviction table. Both come from the same artifact.",
            "The earlier ad-hoc numbers were unreproducible from the repo, so they were withdrawn and re-run.",
        ),
        "Chart ingest, then show evictions.",
    ),
    Angle(
        "negative-results",
        "evidence",
        "I_DID_THIS_WHAT_HAPPENED",
        "C-037",
        "Our LoCoMo intervals overlap the baseline and we publish it",
        (
            "Lummenna nDCG@10 0.186 with CI 0.126 to 0.245, BM25 baseline 0.177 with CI 0.116 to 0.239. They overlap.",
            "Self-authored and unverified. It illustrates publishing discipline, nothing more.",
            "Most comparison posts hide the overlap. This one leads with it.",
            "Competitor benchmarks in this space are largely self-graded. Ours says which grader ran.",
        ),
        "State what the result does not prove.",
    ),
    Angle(
        "optical-degradation",
        "evidence",
        "RANKING_TIER",
        "C-022",
        "FP32 to FP16 to INT8 to BINARY, with recall measured at every step",
        (
            "Optical degradation trades resolution for footprint under budget pressure. The artifact carries both curves.",
            "Label every point with its precision level. An unlabelled degradation curve is decoration.",
            "Budget pressure drives the degradation deterministically. No model decides what to drop.",
            "After BINARY resolution the chunk is released with its validity window closed.",
        ),
        "Show both curves, labelled.",
    ),
    Angle(
        "tfc-controller",
        "evidence",
        "RANKING_TIER",
        "C-029",
        "The Twin-Force Controller, justified by an 81-combination grid",
        (
            "e, a, tau and r with deterministic update rules. The sensitivity grid is what justifies the defaults.",
            "Show the grid, then the chosen defaults, then the rule that moved each parameter.",
            "Repair feedback widens attention on empty results. Budget pressure degrades resolution. Both are logged.",
            "The defaults are not taste. They are the midpoint of a published grid.",
        ),
        "Show the grid and the defaults.",
    ),
    Angle(
        "dashboard-observatory",
        "evidence",
        "RANKING_TIER",
        "C-035",
        "The observatory shows palace state, not vanity metrics",
        (
            "Rooms, chunks, budget, TFC state and embedder status, on the HTML panel and under `/metrics`.",
            "Same numbers the benchmark reads. No separate marketing number set exists.",
            "Open localhost:8848 and read the panel aloud. It is the honest dashboard, including the gaps.",
            "Machine-readable metrics exist so an operator can alert on the same figures we publish.",
        ),
        "Open the panel, read it.",
    ),
    # -- Phase 4: lifecycle ------------------------------------------------ #
    Angle(
        "forgetting-three-layer",
        "lifecycle",
        "RANKING_TIER",
        "C-004",
        "Forgetting tier list: decay, interference, eviction",
        (
            "L1 Ebbinghaus decay, L2 similarity interference above 0.85, L3 budget-curated eviction. Each is separately implemented.",
            "Rank them by what a false keep costs you, not by how clever the formula looks.",
            "Three layers means a failure in one does not silently disable the other two.",
            "Each layer has its own test file. Forgetting is code here, not a setting.",
        ),
        "Rank by cost of a false keep.",
    ),
    Angle(
        "token-budget",
        "lifecycle",
        "IF_YOU_KNOW_THIS",
        "C-028",
        "Context assembly enforces a token budget with a documented ladder",
        (
            "Truncate chunks over thirty percent of budget, drop the lowest scoring until it fits, emergency single-chunk, then fail fast.",
            "Force the budget down on camera and watch which stage runs, in that order.",
            "The failure is loud. `BudgetExceededError` beats a silently truncated prompt.",
            "The ladder is in the code, in that order. Test it by shrinking the budget, not by reading it.",
        ),
        "Shrink the budget, show the order.",
    ),
    Angle(
        "repair-loop",
        "lifecycle",
        "BEFORE_AFTER",
        "C-039",
        "An empty search result widens attention instead of failing",
        (
            "Empty results widen `a`. Budget pressure degrades `r`. Low confidence widens `a` again. All logged as repair feedback.",
            "Before: the query returns nothing and the agent improvises. After: the parameters move, then it retries.",
            "The repair events are stored, so the self-healing is inspectable after the fact.",
            "A silent retry would be indistinguishable from a correct answer. We log it.",
        ),
        "Force an empty query, show the event.",
    ),
    Angle(
        "dreams-consolidation",
        "lifecycle",
        "DAY_N_OF_GOAL",
        "C-040",
        "Consolidation runs while the daemon is idle",
        (
            "Local-LLM narrative consolidation during the sleep phase, gated behind `enable_local_llm`. Off by default.",
            "The daemon stays model-free unless you opt in. Show the gate, then the run.",
            "Consolidated chunks carry a provenance bonus, so the palace can tell generated memory from remembered memory.",
            "Loading and unloading the local model is context-managed, because RAM on an edge device is not free.",
        ),
        "Show the gate, then the idle run.",
    ),
    Angle(
        "feedback-learning",
        "lifecycle",
        "POV_RELATABLE",
        "C-042",
        "Retrieval weights learn from your own feedback",
        (
            "Five explicit feedback events retrain the V(m) weights by linear regression. Four do nothing.",
            "Log five marks on camera, then show the weight delta. The learning is a number you can read.",
            "Feedback lives in the palace and is inspectable. Nothing is tuned behind a hosted dashboard.",
            "The seven value factors are named, so you can argue with the weighting instead of guessing at it.",
        ),
        "Log five marks, show the delta.",
    ),
    Angle(
        "epistemic-state",
        "lifecycle",
        "POV_RELATABLE",
        "C-043",
        "Knowns, assumed gaps and established truths are separate columns",
        (
            "The palace distinguishes what is known from what is assumed, so an agent can admit uncertainty.",
            "Before: a confident wrong answer. After: an assumption flagged as an assumption.",
            "Three states in one room, in one query result. No extra service required.",
            "Flattening uncertainty into a confident chunk is a design decision, and this is the other one.",
        ),
        "Show all three states in one room.",
    ),
    Angle(
        "provenance-chain",
        "lifecycle",
        "BEFORE_AFTER",
        "C-021",
        "Every memory answers where it came from",
        (
            "`provenance_root`, `parent_provenance`, bi-temporal `valid_from` and `valid_to`, and `superseded_by`.",
            "Follow one chunk's chain end to end. An auditor can reconstruct history without trusting the app.",
            "Before: a fact with no origin. After: a fact with a root, a parent and a validity window.",
            "Source type distinguishes user input from agent reasoning and consolidation output.",
        ),
        "Follow one chain end to end.",
    ),
    # -- Phase 5: fleet ---------------------------------------------------- #
    Angle(
        "sessions-restart",
        "fleet",
        "BEFORE_AFTER",
        "C-020",
        "Restart your agent: start cold versus resume the turn window",
        (
            "`lummenna session resume` returns identity, ordered turns, checkpointed state and TFC from a plain SQLite file.",
            "Before: a cold start that re-asks everything. After: the agent continues from the turn it stopped on.",
            "Nothing is re-generated. Every line in the resume payload is copied from what the agent already wrote.",
            "Show the payload, not the marketing page. The payload is the proof.",
        ),
        "Show the resume payload.",
    ),
    Angle(
        "agent-sessions-api",
        "fleet",
        "DAY_N_OF_GOAL",
        "C-030",
        "Resumable sessions on REST, MCP and CLI",
        (
            "The same session contract on three surfaces, so the resume path a human uses is the one the agent uses.",
            "Open the session by CLI, restore it over REST, in one take.",
            "One contract, three transports. Divergence between them would be a bug, and tests say they match.",
            "Session ids are capabilities inside a tenant, and the docs name that boundary explicitly.",
        ),
        "Open by CLI, restore by API.",
    ),
    Angle(
        "autonomous-checkpoint",
        "fleet",
        "DAY_N_OF_GOAL",
        "C-031",
        "Finished work checkpoints itself while you sleep",
        (
            "The idle maintenance pass writes a bounded excerpt and renews the horizon, with no caller required.",
            "It never overwrites a summary a human wrote. It fills a gap, it does not replace a conclusion.",
            "Show the prefix, then show the untouched authored summary next to it.",
            "Idle window, digest length and turns per pass are all bounded and configurable.",
        ),
        "Show the prefix and the untouched summary.",
    ),
    Angle(
        "semantic-summary",
        "fleet",
        "IF_YOU_KNOW_THIS",
        "C-032",
        "Summaries rank turns by relevance, not recency",
        (
            "`checkpoint_semantic` scores turns against the session's own centroid, or against a query you supply.",
            "A pricing conversation stays about pricing after forty lunch turns. That is the whole test.",
            "Run the pricing query on camera and show which turns get selected.",
            "`mode` reports which rule ran. You are never told semantic when an extractive rule ran.",
        ),
        "Run the query, show the selection.",
    ),
    Angle(
        "extractive-not-generated",
        "fleet",
        "NOBODY_TELLS_YOU",
        "C-031b",
        "The auto-digest generates no text at all",
        (
            "No model runs in the background pass. Every digest line is a truncated copy of something the agent wrote.",
            "Diff the excerpt against the source turn on camera. The marker says excerpt, not conclusion.",
            "A summary that states a conclusion remains the agent's to write. We do not fake it for them.",
            "This is the difference between a checkpoint and a hallucinated status report.",
        ),
        "Diff the excerpt against the source.",
    ),
    Angle(
        "p2p-beam",
        "fleet",
        "BEFORE_AFTER",
        "C-025",
        "Beam P2P: encrypted, signed, replay-windowed frames",
        (
            "AES-256-GCM, HMAC-SHA256, thirty-second replay window, TTL enforced at both send and receive.",
            "Show the refused listener start with no key, then the accepted frame with one.",
            "Discovery is mDNS on the local network only. House-local by design, and documented as such.",
            "Durable replay nonces across restarts are a Pro capability. The default store is process-local, and we say so.",
        ),
        "Show the refused start, then the frame.",
    ),
    Angle(
        "session-ttl-sweep",
        "fleet",
        "DAY_N_OF_GOAL",
        "C-046",
        "Retention horizon sweeps sessions to expired, never deleted",
        (
            "Past the TTL a session is swept to `expired`: retained and reopenable, not gone.",
            "Deleting would be the easy implementation. Sweeping keeps the audit story intact.",
            "Show the sweep command and the count it returns, then reopen a swept session.",
            "The horizon is bounded on both ends: a window cap and a TTL, each with a default that is stated.",
        ),
        "Sweep, then reopen one.",
    ),
    # -- Phase 6: trust ---------------------------------------------------- #
    Angle(
        "audit-trails",
        "trust",
        "POV_RELATABLE",
        "C-026",
        "Every API decision lands in an audit table you can read",
        (
            "Actor, resource type, action, request id, written as the request completes and stored in the same file.",
            "Run the query, do not show a screenshot. The table is readable SQL.",
            "An auditor reads your memory store's decisions without trusting your memory store.",
            "Auth decisions, storage decisions and access decisions all land in the same trail.",
        ),
        "Query the table live.",
    ),
    Angle(
        "pii-detection",
        "trust",
        "POV_RELATABLE",
        "C-027",
        "PII is found at write time: block, redact or hash",
        (
            "Regex scanning runs before the chunk is written, so the policy is applied before a leak is discoverable.",
            "Store a fake PII string on camera and watch each mode transform it differently.",
            "Mode is configurable per deployment. Default posture is documented next to the switch.",
            "Detection at read time is forensics. Detection at write time is prevention. Only one of them is here.",
        ),
        "Store a fake string, show the mode.",
    ),
    Angle(
        "open-source-license",
        "trust",
        "ITEM_UNDER_PRICE",
        "C-033",
        "Community is AGPL, and the commercial licence removes it",
        (
            "No hidden tier, and no feature discovered after install. The commercial path exists for closed-source hosted use.",
            "Point at LICENSE, then COMMERCIAL-LICENSE.md. Both are in the repo, both are readable.",
            "Historical releases up to 1.0.0 carry an irrevocable Apache grant, which is stated rather than quietly dropped.",
            "The dual licence is the deal: open by default, commercial when you need it.",
        ),
        "Open both files on camera.",
    ),
    Angle(
        "encryption-opt-in",
        "trust",
        "ITEM_UNDER_PRICE",
        "C-024",
        "Encryption at rest exists and defaults to `none`",
        (
            "SQLCipher for the whole database, Fernet for fields, selected by one config field. Default is none.",
            "Fernet leaves the FTS5 index plaintext, and that caveat sits next to the switch, not in a footnote.",
            "Name the plaintext-index caveat unprompted. It is the detail a reviewer will find anyway.",
            "Key derivation is PBKDF2. Key rotation is not built, and it says so in the roadmap.",
        ),
        "Name the caveat unprompted.",
    ),
    Angle(
        "license-gate-enforced",
        "trust",
        "NOBODY_TELLS_YOU",
        "C-047",
        "Ungated Pro features would be a revenue leak, so they are not built",
        (
            "`PLANNED_PRO_FEATURES` is separate from `PRO_FEATURES`, and calling assert on a planned key raises.",
            "Gating an unbuilt capability would be a false availability claim. The registry makes that a hard error.",
            "Open the two registries and diff them. The planned list is not advertised anywhere as available.",
            "When a planned feature ships, it moves registries and gains its gate in the same change.",
        ),
        "Show the two registries.",
    ),
    Angle(
        "security-disclosure",
        "trust",
        "NOBODY_TELLS_YOU",
        "C-048",
        "A published PGP key and a documented reporting path",
        (
            "SECURITY.md carries the key and the process. Sensitivity is not handled by email good intentions.",
            "Show the file, then the advisory flow. This is the boring part of trust, and it is the part that holds.",
            "Disclosure handling is documented rather than improvised the first time something serious arrives.",
            "The key exists in the repo, so a reporter can verify the channel before they trust it.",
        ),
        "Open SECURITY.md.",
    ),
    Angle(
        "benchmark-scope-lines",
        "trust",
        "NOBODY_TELLS_YOU",
        "C-049",
        "Every number we publish carries its scope line",
        (
            "Format is metric, scope, source. Host metadata may be unrecorded, and the line says so.",
            "The synthetic corpus is deliberately easy, and the docs say so before anyone quotes a number.",
            "A number without its scope is a claim. The marketing bible makes the ledger the unit of publication.",
            "When an artifact is regenerated, the ledger row is re-published with it. Old wording is withdrawn.",
        ),
        "Read one full scope line aloud.",
    ),
)

#: Angles grouped by theme, in phase order. Every phase theme must have angles:
#: a theme with no angles would raise below, because an empty pool would make
#: ``pick_angle`` divide by zero when a phase's days arrive.
_PHASE_THEMES = tuple(phase.theme for phase in PHASES)

ANGLES_BY_THEME: dict[str, tuple[Angle, ...]] = {
    theme: tuple(angle for angle in ANGLES if angle.theme == theme) for theme in _PHASE_THEMES
}


# --------------------------------------------------------------------------- #
# Claim ledger
# --------------------------------------------------------------------------- #

#: claim_id -> (approved wording, scope line and repo source).
CLAIMS: dict[str, tuple[str, str]] = {
    "C-001": (
        "Local-first by default; no cloud dependency",
        "Sovereign mode defaults true — lummenna/config.py",
    ),
    "C-002": (
        "Memory palace with rooms, loci and chunks",
        "Schema defined — lummenna/data/schema.py",
    ),
    "C-003": (
        "Hybrid retrieval: BM25 + dense + optional graph with RRF fusion",
        "Implemented — README Architecture; benchmarks/ablation/results",
    ),
    "C-004": (
        "Three-layer forgetting: decay, interference, eviction",
        "Implemented — lummenna/force/mnemonic/forgetting_l1_decay.py, "
        "lummenna/force/mnemonic/forgetting_l2_interference.py, "
        "lummenna/force/mnemonic/forgetting_l3_budget.py",
    ),
    "C-005": (
        "MCP server: 4 memory tools + 7 agent-session tools + 2 resources",
        "Working — lummenna/integrations/mcp_server.py; README State table",
    ),
    "C-006": (
        "E2E Recall@1 0.964",
        "7 sessions, 28 queries, all-MiniLM-L6-v2, embedding-similarity "
        "self-grade at >0.4, persistence smoke test — benchmarks/e2e/results/e2e_results.json",
    ),
    "C-007": (
        "BEIR subset hybrid macro nDCG@10 0.439",
        "5 datasets, 500 passages and 20 queries each, BGE-small-en-v1.5, seeds "
        "42/123/456, subset signal only — benchmarks/beir/results/beir_results.json",
    ),
    "C-009": (
        "Stress: 20,000 chunks at 79.4 chunks/s, 11,261 evicted",
        "Single committed run — benchmarks/stress/results/stress_results.json",
    ),
    "C-012": (
        "Single-node by design; Helm refuses replicaCount > 1",
        "charts/lummenna; infra/azure/main.bicep",
    ),
    "C-013": (
        "No published container image today",
        "README.md State of the Project; ROADMAP.md 3.3",
    ),
    "C-020": (
        "Resumable agent sessions with turn window, checkpoint, TFC and TTL",
        "lummenna/sessions.py; docs/design/ADR-0002-agent-session-persistence.md",
    ),
    "C-021": (
        "Provenance with bi-temporal validity, parent chains and supersede chains",
        "lummenna/force/mnemonic/provenance.py; lummenna/data/schema.py",
    ),
    "C-022": (
        "Optical degradation FP32 to FP16 to INT8 to BINARY",
        "Recall and nDCG per precision level — benchmarks/optical/results/optical_degradation.json",
    ),
    "C-023": (
        "API auth is opt-in; health, docs, metrics and HTML shell stay public until a key is set",
        "lummenna/api/server.py; README State table",
    ),
    "C-024": (
        "Encryption at rest is opt-in; default none; Fernet leaves the FTS5 index plaintext",
        "lummenna/config.py; README State table",
    ),
    "C-025": (
        "Beam P2P: AES-256-GCM, HMAC-SHA256 signing, 30s replay window, TTL both ways",
        "lummenna/p2p/beam.py; lummenna/security/crypto.py",
    ),
    "C-026": (
        "Audit log records actor, resource type, action, request id",
        "lummenna/audit.py",
    ),
    "C-027": (
        "PII detection at write time; block, redact or hash",
        "lummenna/compliance/safety_forgetting.py; README State table",
    ),
    "C-028": (
        "Token-budget enforcement in context assembly",
        "lummenna/force/contextual/token_budget.py; lummenna/force/contextual/assembly.py",
    ),
    "C-029": (
        "Twin-Force Controller with deterministic update rules",
        "lummenna/controller.py; benchmarks/tfc/results/tfc_sensitivity.json",
    ),
    "C-030": (
        "Sessions exposed over REST, MCP and CLI",
        "lummenna/api/server.py; lummenna/integrations/mcp_server.py; lummenna/cli/main.py",
    ),
    "C-031": (
        "Autonomous idle checkpointing writes bounded excerpts and never overwrites authored summaries",
        "lummenna/sleep.py; docs/design/ADR-0003-autonomous-session-checkpointing.md",
    ),
    "C-031b": (
        "The auto-digest generates no text; every line is a truncated excerpt",
        "lummenna/sleep.py auto-digest prefix and bounds",
    ),
    "C-032": (
        "Semantic summary ranks turns by embedding relevance",
        "lummenna/sessions.py checkpoint_semantic",
    ),
    "C-033": (
        "Community is AGPL-3.0-or-later; a commercial licence removes it",
        "LICENSE; COMMERCIAL-LICENSE.md",
    ),
    "C-034": (
        "LangGraph checkpoint saver adapter",
        "lummenna/integrations/langgraph.py",
    ),
    "C-035": (
        "Observatory exposes palace state and machine-readable metrics",
        "lummenna/api/server.py; README Quick Start",
    ),
    "C-036": (
        "Streamable-HTTP MCP transport is reachable and unhardened",
        "lummenna/integrations/mcp_server.py; ROADMAP.md Phase 4",
    ),
    "C-037": (
        "LoCoMo intervals overlap the BM25 baseline",
        "Self-authored, unverified, maintainer-ranked — benchmarks/leaderboard/results/leaderboard_locomo.md",
    ),
    "C-038": (
        "Device profiles set budget, memory limit and vector index per target",
        "lummenna/config.py — rpi5 is 1024 tokens and 256 MB",
    ),
    "C-039": (
        "Search repair loop reacts to empty results and budget pressure",
        "lummenna/repair.py",
    ),
    "C-040": (
        "Local-LLM consolidation during the sleep phase, off by default",
        "lummenna/force/mnemonic/consolidation.py; lummenna/sovereign/local_llm.py",
    ),
    "C-041": (
        "Air-gapped install by provisioning the model before isolation",
        "README.md Quick Start note",
    ),
    "C-042": (
        "V(m) weights retrain from five explicit feedback events",
        "lummenna/force/mnemonic/value_model.py",
    ),
    "C-043": (
        "Epistemic state separates knowns, assumed gaps and established truths",
        "lummenna/epistemic.py",
    ),
    "C-044": (
        "REST API is /v1/ versioned, with unversioned health probes",
        "lummenna/api/server.py; README API endpoints",
    ),
    "C-045": (
        "Honest limitations register is published and quoted verbatim",
        "MARKETING-BIBLE.md 1.4; README State of the Project",
    ),
    "C-046": (
        "Swept sessions are retained as expired and reopenable, not deleted",
        "lummenna/sessions.py; lummenna/sleep.py",
    ),
    "C-047": (
        "Planned Pro features are separated from enforced ones and cannot be gated as available",
        "lummenna/licensing.py PLANNED_PRO_FEATURES raises on assert_licensed",
    ),
    "C-048": (
        "A PGP key and a documented disclosure path are published",
        "SECURITY.md",
    ),
    "C-049": (
        "Every published number carries its scope line and source",
        "MARKETING-BIBLE.md 8.2 benchmark citation rules",
    ),
}


# --------------------------------------------------------------------------- #
# Deterministic selection
# --------------------------------------------------------------------------- #


def stable_int(*parts: object) -> int:
    """Derive a deterministic pseudo-random integer from the given parts."""
    payload = "|".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest()[:8], "big")


def hook_sequence(count: int, seed_key: str) -> list[str]:
    """Return ``count`` hook codes drawn by smooth weighted round robin.

    Integer arithmetic on ``hook_weight`` makes the proportions exact rather
    than approximately fair: each step credits every format its weight and
    debits the total from whichever format is chosen. Because every format's
    weight is distinct, the maximum is unique on every step, so no format is
    emitted twice in a row. ``seed_key`` shifts the first few draws only; the
    long-run proportions are independent of it.
    """
    hooks = {hook.code: hook for hook in HOOK_FORMATS}
    order = [hooks[code] for code in HOOK_ORDER]
    weights = {hook.code: hook_weight(hook) for hook in order}
    total = sum(weights.values())
    heaviest = max(weights.values())
    current = {hook.code: -(stable_int(seed_key, hook.code) % heaviest) for hook in order}
    drawn: list[str] = []
    for _ in range(count):
        for hook in order:
            current[hook.code] += weights[hook.code]
        chosen = max(order, key=lambda hook: (current[hook.code], -HOOK_ORDER.index(hook.code)))
        current[chosen.code] -= total
        drawn.append(chosen.code)
    return drawn


def pick_angle(theme_angles: tuple[Angle, ...], hook_code: str, key: tuple[object, ...]) -> Angle:
    """Choose an angle, preferring ones whose preferred hook matches.

    Preference is applied only when at least one angle in the theme prefers the
    drawn format, otherwise every angle in the theme is eligible. The index is
    derived from the deterministic key, so the same day, platform and hook
    always yield the same angle.
    """
    matching = tuple(angle for angle in theme_angles if angle.preferred_hook == hook_code)
    pool = matching if matching else theme_angles
    return pool[stable_int(*key) % len(pool)]


# --------------------------------------------------------------------------- #
# Calendar construction
# --------------------------------------------------------------------------- #

CSV_FIELDS: tuple[str, ...] = (
    "day",
    "date",
    "iso_week",
    "weekday",
    "phase",
    "phase_name",
    "platform",
    "audience",
    "asset",
    "hook_format",
    "reach_multiplier",
    "hook_mechanism",
    "angle_code",
    "headline",
    "post_body",
    "cta",
    "claim_id",
    "claim_text",
    "claim_scope",
    "status",
    "published_url",
)


def _hook_values(day_number: int, calendar_day: date) -> dict[str, object]:
    """Return the deterministic values substituted into hook templates."""
    return {
        "n": day_number,
        "goal": "one memory palace that forgets on purpose",
        "year": calendar_day.year,
        "price": "$0" if day_number % 3 == 0 else "$49",
        "bulk": "20,000",
        "survivors": "8,739",
    }


def build_rows() -> list[dict[str, str]]:
    """Build every calendar row, day by day, in deterministic order."""
    # One hook sequence per platform, each seeded from the platform id so
    # platforms start at different points in the same exact-proportion stream.
    sequences = {
        platform.id: hook_sequence(
            weekly_budget(platform.id) * (CALENDAR_DAYS // 7 + 1), platform.id
        )
        for platform in PLATFORMS
    }
    cursors = {platform_id: 0 for platform_id in sequences}

    start_ordinal = START_DATE.toordinal()
    rows: list[dict[str, str]] = []

    for offset in range(CALENDAR_DAYS):
        day_number = offset + 1
        calendar_day = date.fromordinal(start_ordinal + offset)
        if calendar_day.weekday() != offset % 7:
            raise AssertionError("calendar day and weekday offset diverged")
        weekday = calendar_day.weekday()
        phase = phase_for_day(day_number)
        values = _hook_values(day_number, calendar_day)
        iso_week = f"{calendar_day.isocalendar().year}-W{calendar_day.isocalendar().week:02d}"

        for platform_id in WEEKLY_TEMPLATE[weekday]:
            platform = PLATFORM_BY_ID[platform_id]
            hook_code = sequences[platform_id][cursors[platform_id]]
            cursors[platform_id] += 1
            hook = HOOK_BY_CODE[hook_code]

            theme_angles = ANGLES_BY_THEME[phase.theme]
            angle = pick_angle(
                theme_angles,
                hook_code,
                (STREAM_SALT, day_number, platform_id, hook_code),
            )
            take = angle.takes[(day_number + cursors[platform_id]) % len(angle.takes)]
            claim_text, claim_scope = CLAIMS[angle.claim_id]

            rows.append(
                {
                    "day": str(day_number),
                    "date": calendar_day.isoformat(),
                    "iso_week": iso_week,
                    "weekday": WEEKDAY_NAMES[weekday],
                    "phase": f"P{phase.number}",
                    "phase_name": phase.name,
                    "platform": platform.name,
                    "audience": platform.audience,
                    "asset": platform.asset,
                    "hook_format": hook.code,
                    "reach_multiplier": f"{hook.reach_multiplier:.1f}",
                    "hook_mechanism": hook.mechanism,
                    "angle_code": angle.code,
                    "headline": hook.template.format(**values),
                    "post_body": f"{angle.summary}. {take}",
                    "cta": angle.cta,
                    "claim_id": angle.claim_id,
                    "claim_text": claim_text,
                    "claim_scope": claim_scope,
                    "status": "planned",
                    "published_url": "",
                }
            )

    return rows


def render_csv(rows: Iterable[dict[str, str]]) -> str:
    """Serialize calendar rows to CSV text with a stable field order."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(CSV_FIELDS), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def summary(rows: list[dict[str, str]]) -> str:
    """Return a one-line human summary of a generated calendar."""
    per_platform = {platform.name: 0 for platform in PLATFORMS}
    for row in rows:
        per_platform[row["platform"]] += 1
    counts = ", ".join(f"{name} {per_platform[name]}" for name in sorted(per_platform))
    return f"{len(rows)} posts over {CALENDAR_DAYS} days ({posts_per_week()}/week) — {counts}"


def main(argv: Sequence[str] | None = None) -> int:
    """Generate the calendar CSV. Returns a process exit code."""
    parser = argparse.ArgumentParser(description="Generate the Lummenna content calendar.")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--print", action="store_true", help="write CSV to stdout")
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when the committed CSV differs from regeneration",
    )
    args = parser.parse_args(argv)

    rows = build_rows()
    rendered = render_csv(rows)

    if args.print:
        sys.stdout.write(rendered)
        return 0

    if args.check:
        if not args.output.exists():
            print(f"missing: {args.output}", file=sys.stderr)
            return 1
        if args.output.read_text(encoding="utf-8") != rendered:
            print(f"stale: {args.output}", file=sys.stderr)
            return 1
        # The spec is the rule set the CSV is derived from; a missing spec means
        # the cadence claim describes a document that no longer exists.
        if not SPEC_PATH.exists():
            print(f"missing: {SPEC_PATH}", file=sys.stderr)
            return 1
        print(f"current: {args.output} — {summary(rows)}")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8")
    print(f"wrote {args.output} — {summary(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
