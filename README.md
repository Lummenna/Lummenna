<div align="center">

<pre>
        ┌───┐
     ┌──┤   ├──┐
     │  │ ✦ │  │
     └──┤   ├──┘
        └───┘
</pre>

<h1>Lummenna</h1>

<p><strong>Local-first memory and context framework for sovereign AI agents.</strong></p>

<p>
  <a href="https://github.com/QuantmindSSI/lummenna/actions"><img src="https://img.shields.io/github/actions/workflow/status/QuantmindSSI/lummenna/ci.yml?branch=main&style=flat-square" alt="CI"></a>
  <a href="https://github.com/QuantmindSSI/lummenna/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0%20%7C%20Commercial-blue.svg?style=flat-square" alt="License"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue?style=flat-square" alt="Python">
  <a href="https://codecov.io/gh/QuantmindSSI/lummenna"><img src="https://img.shields.io/codecov/c/github/QuantmindSSI/lummenna?style=flat-square" alt="Coverage"></a>
</p>

<p><em>Community 1.0.1rc1 is available from PyPI and directly from lummenna.com. It remains single-node by design, and its public API may change before the stable release.</em></p>

</div>

---

## What is Lummenna?

Lummenna is a **local-first memory store for LLM agents** — it organizes agent memories in a structured memory palace (rooms, loci, chunks) with hybrid retrieval, managed decay, and native integrations. It runs entirely on your hardware with no cloud dependencies.

- **No cloud.** Embeddings run locally via ONNX Runtime. Storage is single-file SQLite.
- **Optional daemon.** Background scheduler auto-starts with `lummenna serve`; can also run standalone with `lummenna daemon start`.
- **Hybrid retrieval.** BM25 (SQLite FTS5), cosine-similarity vector search, and optional graph traversal with reciprocal rank fusion.
- **Managed memory lifecycle.** Three-layer forgetting: time-based decay, similarity interference, and budget eviction.
- **Resumable agent sessions.** Agents keep durable working context — identity, transcript window, checkpointed state and equilibrium — so a restarted agent continues instead of starting cold.
- **Integrations.** LangGraph checkpoint saver, LangChain memory adapter, MCP server, FastAPI REST API.

---

## Quick Start

```bash
# Install the runtime plus one-time model export tools
python -m pip install --pre 'lummenna[export]==1.0.1rc1'

# Initialize
lummenna init --device generic

# One-time networked model export; subsequent inference is local
LUMMENNA_SOVEREIGN=false lummenna model download bge-small-en-v1.5

# Start the server
lummenna serve
# Main observatory at http://localhost:8848/
# Stable dashboard alias at http://localhost:8848/dashboard
# Local API reference at http://localhost:8848/docs
```

> **First run needs an embedding model.** The command above performs a one-time
> network fetch and ONNX export using the heavy `[export]` toolchain. For an
> air-gapped install, provision `model.onnx` and the tokenizer files under
> `~/.lummenna/models/bge-small-en-v1.5/` before isolation.

### Install options (extras)

> **Prerelease package.** Use `--pre` or pin `1.0.1rc1`; pip does not select a
> prerelease when no version is specified unless prereleases are explicitly
> enabled. The same wheel is available directly from lummenna.com.

The base install is deliberately **lean** (no torch/CUDA). Add extras only when needed:

```bash
WHEEL_URL=https://lummenna.com/downloads/lummenna-1.0.1rc1-py3-none-any.whl
python -m pip install "lummenna[mcp] @ ${WHEEL_URL}"
```

Replace `mcp` with the required selector:

| Selector | Adds | When |
|---|---|---|
| `lummenna` | Core runtime + inference | Using a provisioned model |
| `lummenna[mcp]` | MCP server for coding agents | Using OpenCode, Copilot, or Claude |
| `lummenna[export]` | ONNX export toolchain | Building the model locally |
| `lummenna[wizard]` | spaCy onboarding wizard | Running `lummenna illuminate` |
| `lummenna[localllm]` | On-device LLM | Narrative consolidation |
| `lummenna[langchain]` / `lummenna[langgraph]` | Framework adapters | Using those frameworks |
| `lummenna[azure]` | Azure Blob backup backend | Off-device backup |
| `lummenna[full]` | All runtime integrations | Evaluation environments |

Development tooling and benchmark runners are available in the corresponding
source archive linked from `https://lummenna.com/community`.

### Store and retrieve

```python
from lummenna.config import LummennaConfig
from lummenna.data.schema import get_connection
from lummenna.force.mnemonic.store import store_memory

config = LummennaConfig()
conn = get_connection(config)

chunk_id = store_memory(
    conn,
    content="User prefers dark mode and large fonts",
    room_name="preferences",
    config=config,
)
conn.close()
```

```python
from lummenna.config import LummennaConfig
from lummenna.data.schema import get_connection
from lummenna.conversation import ConversationMemory

config = LummennaConfig()
conn = get_connection(config)
memory = ConversationMemory(config=config, conn=conn)

turn = memory.retrieve_and_assemble("What UI settings does the user like?")
print(turn.assembled_context)
```

```bash
$ lummenna status
Lummenna Status
Device: generic
Rooms: 5
Active chunks: 58
Context budget: 2048 tokens
TFC → e=0.50 a=0.50 tau=7.0 r=3
```

### API endpoints

```
GET  /health            Liveness probe (unversioned)
GET  /                  Main memory observatory (HTML)
GET  /dashboard         Stable observatory alias (HTML)
GET  /docs              Local OpenAPI reference (HTML)
GET  /metrics           Machine-readable metrics
GET  /v1/status        Palace overview
POST /v1/search       Semantic + lexical hybrid search
POST /v1/store        Store a memory chunk
POST /v1/feedback     Log explicit or implicit feedback
POST /v1/assemble     Retrieve + assemble context in one call
POST /v1/turn         Store full conversation turn
GET  /v1/dashboard-data Tenant-scoped dashboard data (authenticated when API key is set)

Agent sessions — durable working context for restart:
POST /v1/sessions                  Open a session for an agent
GET  /v1/sessions                  List sessions (agent_id / status filters)
GET  /v1/sessions/{id}             Session header
POST /v1/sessions/{id}/restore     Resume payload: window + summary + state
POST /v1/sessions/{id}/turns       Append a message-level turn
POST /v1/sessions/{id}/checkpoint  Persist state / summary / TFC (+renew TTL)
POST /v1/sessions/{id}/summarize   Semantic (embedding-ranked) session summary
POST /v1/sessions/{id}/close       Close (terminal until reopened)
POST /v1/sessions/{id}/reopen      Reopen with a fresh horizon
POST /v1/sessions/sweep            Expire lapsed sessions; returns the count
```

### Resumable agent sessions

An agent session is the working context of one agent on one task. The
transcript stays in the palace as chunks; the session records the identity, the
ordered window, and what the agent concluded — so a restart resumes instead of
starting cold.

```python
from lummenna.config import LummennaConfig
from lummenna.data.schema import get_connection
from lummenna.sessions import AgentSessionStore

config = LummennaConfig()
conn = get_connection(config)
store = AgentSessionStore(conn, config=config)

session = store.create(agent_id="planner-01", title="Q4 pricing memo")

# ...store conversational turns with session_id=... so they are resumable
store.checkpoint(session.session_id, summary="capped the discount at 20%", state={"cap": 0.2})

# After a restart: a new store over the same database resumes identically.
payload = store.restore(session.session_id)
for turn in payload.turns:
    print(turn.turn_number, turn.role, turn.content)
```

```bash
$ lummenna session start planner-01 --title "Q4 pricing memo"
Session started: ses_3f6c…   (resume with `lummenna session resume ses_3f6c…`)
```

Sessions are Community, ungated, and bounded: `LUMMENNA_AGENT_SESSION_WINDOW_TURNS`
(default 20, ≤500) caps one resume, and `LUMMENNA_AGENT_SESSION_TTL_DAYS` (default 30)
is the retention horizon past which a session is swept to `expired` (retained and
reopenable, not deleted) by the sleep cycle. A session id is a capability inside its
tenant — the same boundary as the shared `X-API-Key`; see
`docs/design/ADR-0002-agent-session-persistence.md` for the full contract and the
limitations it states.

#### Autonomous checkpointing (no agent call required)

Finished, idle agent work is checkpointed by the maintenance pass itself. A session
becomes due once it has turns no checkpoint has captured, it has been quiet for
`LUMMENNA_AGENT_SESSION_CHECKPOINT_IDLE_MINUTES` (default 15), and its summary is
either absent or an earlier automatic digest. The pass then writes a bounded excerpt
of recent turns as the summary and renews the retention horizon — `LUMMENNA_AGENT_SESSION_DIGEST_TURNS`
(default 8) and `LUMMENNA_AGENT_SESSION_DIGEST_CHARS` (default 6000) bound the digest,
`LUMMENNA_AGENT_SESSION_CHECKPOINT_MAX_PER_PASS` (default 3) bounds the work per pass.

Two rules keep it honest, and both are tested:

- **It generates no text.** Every digest line is a truncated copy of something the
  agent already wrote; the summary is prefixed `[auto-digest] … excerpts, not a
  conclusion`. No model is involved and no claim about conclusions is made.
- **It never overwrites an authored summary.** If a human or the agent wrote the
  summary, the policy leaves it alone — it fills a gap, it does not replace a
  conclusion. `state` and `tfc` are likewise never written automatically.

Run the same policy on demand (or preview it) without waiting for the idle window:

```bash
lummenna session auto-checkpoint --dry-run
lummenna session auto-checkpoint
```

#### A summary that knows what the session was about

An idle digest is *chronological* — the newest turns. When a session runs long
that answers the wrong question: forty turns on pricing followed by three about
lunch yield a summary about lunch. `summarize` ranks the session's turns by the
local embedder's similarity to a focus vector — the session's own semantic
centroid, or a question you supply — and quotes the most representative ones:

```bash
lummenna session summarize ses_… --query "what did we decide about pricing?"
```

```python
outcome = store.checkpoint_semantic(session.session_id, turns=4, focus_query="pricing cap")
print(outcome.mode)      # "semantic" | "extractive" | "empty"
```

Verified against the real `bge-small` model: a pricing session is summarised by
its pricing turns, and the weather and lunch turns are not selected. Three rules
keep it honest:

- **Excerpts, never conclusions.** Nothing is generated. Every quoted line is
  verbatim text the agent wrote, and the marker says
  `[auto-digest · semantic] … excerpts, not a conclusion`. A summary that states
  what the agent concluded remains the agent's to write.
- **The mechanism is reported.** `mode` says which rule ran, so a caller is
  never told "semantic" when a chronological rule ran instead (no embedder, or
  `semantic=False`), and never shown a summary when none was written.
- **No model in the background pass.** The embedder is injected, never loaded by
  the structural store; the API and MCP servers already hold one, `summarize`
  loads one on request, and `SleepScheduler` deliberately stays model-free.

---

## Architecture

```
User Input → Intent Router → Parallel Retrieval (BM25 + Dense + Graph)
                                  │
                                  ▼
                          RRF Fusion × V(m) × Recency
                                  │
                                  ▼
                          Context Assembly (Jinja2)
                                  │
                                  ▼
                    Consolidation → Decay / Interference / Eviction
```

---

## State of the Project

Lummenna Community `1.0.1rc1` is a **public release candidate that works
end-to-end**. It has API versioning, a substantial test suite, and documented
security limitations. It is suitable for evaluation, development, sidecars,
and trusted-LAN deployments.

It is distributed through PyPI and directly from lummenna.com as a wheel and
corresponding source archive, but it has no published container image. It is
single-node by design, because the store is single-writer SQLite; the Helm chart refuses
`replicaCount > 1` and the Azure template pins `maxReplicas` to 1. Judge
"production" against that shape.

| Dimension | Status | Detail |
|---|---|---|
| **Tests** | 1228 collected, 4 skipped, 1221 passing | CI gate at 50% coverage; see `pytest --cov` for the current figure. 3 pre-existing failures are unrelated to this work (missing dashboard favicon asset, byte-reproducible wheel build, website media asset). |
| **MA-1 scope gate** | Passing | `tests/test_scope_matrix.py` (29 tests, ADR-0001) is the release gate for agent principals and the three-tier read ladder: `lummenna/scope.py` + migration 0008 enforce scope in SQL, so a chunk outside the caller's ladder is indistinguishable from a nonexistent one. Run it with `pytest -m ma1_gate`. |
| **Agent identity (Pro)** | Working | Per-user API keys (hash-only), RBAC with deny-by-default route authorization, OIDC/JWT bearer validation, and an audit row per auth decision (`advanced_auth`, migration 0009). Community keeps single-key auth. |
| **Storage** | Working | SQLite with WAL, FTS5, bi-temporal tracking, provenance chains. |
| **Agent sessions** | Working | Durable, resumable per-agent working context (migration 0007): identity, ordered turn window referencing palace chunks, checkpointed state/summary/TFC, TTL retention swept by the sleep cycle, an idle-triggered autonomous checkpoint that writes bounded excerpts (never over an authored summary), and a semantic summary that ranks turns by embedding relevance. REST + MCP + CLI. |
| **Retrieval** | Working | BM25 + dense + graph with RRF fusion. |
| **Forgetting** | Working | L1 decay (Ebbinghaus), L2 interference, L3 budget eviction. |
| **PII detection** | Working | Regex-based scanning at storage time. Configurable block/redact/hash. |
| **Audit logging** | Working | SQLite audit_log table with request tracing. |
| **API server** | Working | FastAPI with `/v1/` versioning, opt-in API-key auth (off until `LUMMENNA_API_KEY` is set), rate limiting on POST endpoints, CORS, security headers. |
| **MCP server** | Working | 14 tools (search, store, assemble, turn, feedback, status, dashboard, plus 7 agent-session tools: start, list, resume, turn, checkpoint, close, reopen). |
| **LangChain** | Working | LummennaChatMemory adapter (requires `langchain` package). |
| **LangGraph** | Working | LummennaCheckpointSaver (requires `langgraph` package). |
| **Encryption-at-rest** | Implemented, opt-in | SQLCipher (full-DB) or Fernet (field-level) via `LUMMENNA_DATABASE_ENCRYPTION_MODE`. Default is `none` — enable it or use OS-level disk encryption. |
| **BEIR benchmarks** | Partially evaluated | 500-doc/20-query subset results available. Full-corpus evaluation deferred to HPC. |
| **P2P sharing** | Working | Beam protocol with AES-256-GCM encryption, HMAC-SHA256 signing, replay protection. Requires p2p key. Replay nonces are process-local by default; durable (restart-surviving) nonces are Pro via `LUMMENNA_P2P_REPLAY_STORE=persistent`. |

---

## Benchmark Suites

All run with a single command from the repo root:

| Suite | Command | Status |
|---|---|---|
| Retrieval (R@k, nDCG, MRR) | `python -m benchmarks.retrieval.run` | Run (synthetic corpus) |
| E2E memory quality | `python -m benchmarks.e2e.run` | Run (28 queries) |
| Navigation efficiency | `python -m benchmarks.navigation.run` | Run |
| Ablation (component isolation) | `python -m benchmarks.ablation.run` | Run |
| Forgetting (90-day survival) | `python -m benchmarks.forgetting.run` | Run (results available) |
| Performance (latency/footprint) | `python -m benchmarks.perf.run` | Run (results available; host not recorded in artifact) |
| BEIR subset evaluation | `python -m benchmarks.beir.run` | Run (500-doc/20-query subset results available) |
| Optical degradation | `python -m benchmarks.optical.run` | Run (results available) |
| TFC sensitivity | `python -m benchmarks.tfc.run` | Run (results available) |
| Stress (bulk ingest) | `python -m benchmarks.stress.run` | Run (20k-chunk results available; host not recorded in artifact) |
| Cross-system (vs Chroma/FAISS) | `python -m benchmarks.cross_system.run` | Harness ready; no results yet |
| All suites | `python -m benchmarks.run_all` | Wraps all 11 suites |

> **Note on results:** Retrieval benchmarks use a synthetic keyword-overlap corpus (1,000 passages, 50 queries) plus BEIR subset evaluation (500-passage, 20-query subsets across 5 standard datasets). The synthetic corpus is deliberately easy (BM25 near-saturates nDCG), so treat those numbers as harness sanity checks, not retrieval-quality claims — the BEIR subsets are the meaningful signal. The committed retrieval artifact was regenerated with real embedders (all-MiniLM-L6-v2 and BAAI/bge-small-en-v1.5); benchmarks refuse to run with mock embeddings.

---

## Integrations

| Integration | What it does | How to use |
|---|---|---|
| **MCP Server** | Exposes Lummenna tools to OpenCode, Claude Desktop | `lummenna mcp` |
| **LangChain** | `LummennaChatMemory` adapter | `pip install langchain` |
| **LangGraph** | `LummennaCheckpointSaver` for graph state | `pip install langgraph` |
| **FastAPI** | REST API with auth/rate-limiting | `lummenna serve` |
| **OpenCode** | Native skill for memory workflows | See `INTEGRATIONS.md` |

---

## Project Structure

```
lummenna/
├── config.py          Configuration (pydantic-settings)
├── search.py          Search pipeline orchestration
├── fusion.py          RRF fusion + reranking
├── controller.py      Twin-Force state controller
├── conversation.py    Context assembly + turn tracking
├── sessions.py        Agent session persistence (restart-safe working context)
├── repair.py          Self-healing retrieval
├── intent.py          Intent router (keyword + optional LR)
├── api/               FastAPI server + dashboard
├── cli/               Typer CLI
├── data/              Schema, migrations, backup
├── force/
│   ├── mnemonic/      Store, retrieval, decay, interference, eviction, provenance
│   └── contextual/    Embedding, token budget, assembly
├── integrations/      LangChain, LangGraph, MCP server
├── p2p/               Beam P2P sharing protocol
├── sovereign/         FRQAD, optical quantization, local LLM
├── brand/             Error hierarchy
└── compliance/        Safety forgetting, PII audit
tests/                43 test files, 327 tests
benchmarks/           11 benchmark suites
```

---

## Contributing

We welcome contributions. The best way to start:

1. **Read [`CONTRIBUTING.md`](CONTRIBUTING.md)** — setup, branch naming, code standards.
2. **Pick a `good first issue`** from the [issues tracker](https://github.com/QuantmindSSI/lummenna/issues).
3. **Run the tests:** `pytest tests/` (must pass with ≥50% coverage).
4. **Submit a PR** against `main`.

### High-impact areas to contribute

- **Run the full BEIR harness** — generate leaderboard-scale retrieval benchmark results.
- **Run the perf suite on real hardware** — RAM/latency footprint claims need measured artifacts (RPi5, Jetson, x86_64).
- **Write tests** — several modules lack dedicated test files. Pick one and add coverage.

### Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest tests/                        # Run full suite
pytest tests/ --cov=lummenna            # With coverage
ruff check lummenna/ tests/             # Lint
```

---

## Documentation

| Document | Purpose |
|---|---|
| [`DEPLOYMENT.md`](DEPLOYMENT.md) | Production deployment guide |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | How to contribute |
| [`SECURITY.md`](SECURITY.md) | Security policy and known limitations |
| [`INTEGRATIONS.md`](INTEGRATIONS.md) | Integration guides for each platform |
| [`ROADMAP.md`](ROADMAP.md) | Development milestones and open work |

---

## Community

- [GitHub Discussions](https://github.com/QuantmindSSI/lummenna/discussions)
- [Issue Tracker](https://github.com/QuantmindSSI/lummenna/issues)
- [Security Advisories](https://github.com/QuantmindSSI/lummenna/security/advisories)
- Matrix: `#lummenna:matrix.org`

---

## License

Lummenna is **dual-licensed**:

- **Community Edition** — [AGPL-3.0-or-later](LICENSE). Free and open source.
  If you run a modified Lummenna as a network service, AGPL requires you to make
  your source available to its users.
- **Pro / Commercial Edition** — a commercial license from QuantumindSSI that
  removes the AGPL obligations and unlocks Pro features. See
  [`COMMERCIAL-LICENSE.md`](COMMERCIAL-LICENSE.md).

Versions up to and including v1.0.0 were released under Apache 2.0
([`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt)); that grant on those
releases is irrevocable. Commercial inquiries: **license@lummenna.com**.

---

<div align="center">

<p><em>Local-first memory for your agents. On your hardware. Your way.</em></p>

</div>
