# Lummenna: A Sovereign Agentic Memory Framework
**Local-first memory and context architecture for autonomous AI agents**

**Version:** 1.0.1rc1  
**Organization:** QuantumindSSI Research  
**License:** AGPL-3.0-or-later (Community) / Commercial (Pro)  
**Date:** October 2026

## Abstract

Lummenna is an open-source, local-first memory framework that gives LLM agents persistent, structured, and lifecycle-aware memory without cloud dependencies. Unlike conventional vector databases that treat memory as a flat collection of vectors, Lummenna organizes information as a memory palace — a structured topology of rooms, loci, and chunks governed by a heuristic Twin-Force Controller that balances mnemonic conservation against contextual attention.

The system operates entirely on-device via ONNX Runtime and SQLite, eliminating external API costs and preserving data sovereignty. Lummenna provides native integrations for LangGraph, LangChain, MCP-compatible agents, and a FastAPI REST server. At 1.0.1rc1, the framework is a public release candidate, single-node by design, and suitable for evaluation, development, sidecars and trusted-LAN deployments. 

Topology-constrained search prunes ~80% of the corpus per query with recall retention ≈1.0 on the committed synthetic navigation workload, with no latency improvement; mean latency increases ~9–10% for routed room-constrained search versus flat global search on this workload. Lummenna ships with eleven benchmark suites spanning retrieval quality, forgetting behavior, navigation efficiency, and performance.

## 1. The Agentic Memory Problem

Modern LLM agents are capable of multi-turn reasoning, tool use, and long-horizon task completion — yet their effective working memory is bounded by context windows. Simple append-only conversation buffers quickly saturate this window with irrelevant history, degrading agent performance and increasing inference cost.

Retrieval-Augmented Generation partially addresses this by fetching external documents, but existing approaches treat memory as an unstructured flat collection. They lack lifecycle management, spatial organization, value ranking, and data sovereignty.

## 2. What Lummenna Is

Lummenna is an open-source agentic memory framework with the following defining properties:

| Property | What It Means |
|---|---|
| Sovereign | All computation — embedding, storage, retrieval, consolidation — runs on-device. `LUMMENNA_SOVEREIGN=true` by default blocks external calls. |
| Structured | Memories live in a spatial topology rooms → loci → chunks rather than a flat vector list. |
| Lifecycle-aware | Memories decay, interfere, degrade in precision, and are released. |
| Integrable | Native adapters for LangGraph, LangChain, MCP, and FastAPI REST. |
| Lightweight | Single-file SQLite database; embedding model ~33 MB INT8 ONNX export. Perf artifacts are committed with host-unrecorded caveat. |

## 3. Architecture Overview

### 3.1 The Memory Palace
Rooms, loci, chunks stored in single SQLite with WAL, FTS5, vector virtual tables. Loci schema reserves `vector_mean` column for cached centroid; it is not populated by code paths today.

Chunks contain raw text, 384-d embedding, learned value score V(m), bi-temporal validity markers, resolution quantifier FP32→FP16→INT8→BINARY→RELEASED.

### 3.2 Twin-Force Controller
Four state variables e, a, τ, r balance mnemonic conservation vs attentional temperature.

### 3.3 Multi-Channel Retrieval
Intent classification → parallel BM25/dense/graph → RRF fusion k_RRF=60 → multi-factor reranking with V(m), similarity, recency → repair loop.

### 3.4 V(m) Value Model
Scalar value V(m)=sigmoid(⟨weights,factors⟩). Operational range approx [0.5,0.73] with default weights. Seven heuristic factors; usage history factor is placeholder 0.5 today. Nelder-Mead adaptation requires ≥10 feedback samples.

### 3.5 Forgetting Pipeline
L1 exponential decay, L2 interference weakening, L3 budget eviction, L4 compliance operations. Community includes PII regex scanning at write path; atomic RTBF erasure, hash-chained audit trails, custom PII governance are Pro `compliance`.

## 4. Integrations

LangGraph CheckpointSaver, MCP stdio server with 7 tools, Beam P2P LAN sharing with AES-256-GCM + HMAC-SHA256 + replay protection, FastAPI server with opt-in API-key auth, rate limiting on POST, CORS, LangChain adapter.

Encryption-at-rest is implemented opt-in via LUMMENNA_DATABASE_ENCRYPTION_MODE; SQLCipher full-database or Fernet field-level, Pro-gated `encryption_at_rest`. Default is none.

Advanced P2P key rotation and durable restart-surviving replay store are Pro-gated `advanced_p2p`.

## 5. Benchmarks at a Glance

All numbers carry scope lines.

- Navigation Efficiency: 2,400 chunks, 324 queries, 8 rooms. Mean pruning ratio 79.9%. Recall retention ≈1.0. Mean latency routed 9.13 ms vs global 8.29 ms — no speedup; ~9–10% latency increase on this synthetic workload.
- End-to-End Memory Quality: 7 sessions, 28 queries, MiniLM embedder. Recall@1 0.964 [0.893,1.000]; Recall@5/10 1.0. Embedding-similarity self-grading of verbatim facts — smoke test, not external quality claim.
- BEIR Subset: 5 datasets, 500 passages/20 queries each, BGE. Hybrid macro nDCG@10 0.439. Subset signal only.
- Performance: 1k/10k/50k corpus with MiniLM. p50 15.8/22.9/51.4 ms; RAM 1,145/1,312/1,731 MB. Host not recorded.
- Stress: 20k chunks @ 79.4 chunks/s ingest; 500 queries @ 113.7 qps; p50 29.4 ms/p99 66.4 ms.
- Forgetting: 10k chunks, 90 days simulated; interference precision 1.0.

## 6. Security and Sovereignty

Sovereign-by-default, embeddings local via ONNX, PII regex scanning at write, file permissions enforced, audit logging to SQLite audit_log. API auth opt-in. Encryption-at-rest opt-in Pro-gated.

## 7. Development Status

Community 1.0.1rc1 is a public release candidate, single-node by design, API may change. 662 tests passing, 11 skipped, 78.7% coverage.

What works: end-to-end lifecycle, FastAPI server, MCP server, LangChain/LangGraph adapters, P2P LAN sharing.

Roadmap items not available: full-corpus BEIR/MTEB leaderboard, validated encryption-at-rest production hardening, RBAC/OIDC SSO, scale-out HA, team analytics, key vault, compliance reporting exports, backup PITR.

## 8. Conclusion

Lummenna demonstrates a structured, lifecycle-aware, sovereign memory substrate for agents. Claims are backed by committed artifacts with explicit scope. No production-grade or enterprise-ready assertions are made for the release candidate.

Dual-licensed AGPL-3.0-or-later Community / Commercial Pro.
