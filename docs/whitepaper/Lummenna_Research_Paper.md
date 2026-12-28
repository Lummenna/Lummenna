# Lummenna: A Sovereign Spatial Memory Architecture for Agentic LLM Systems

**Authors:** QuantumindSSI Research  
**Version:** 1.0.1rc1 Release Candidate  
**Date:** October 2026  
**License:** AGPL-3.0-or-later Community / Commercial Pro

## Abstract

Large language model agents require persistent, structured memory beyond fixed context windows to support long-horizon reasoning, personalisation and task continuity. Existing approaches rely on flat vector retrieval, external cloud services, or append-only context buffers that scale poorly and compromise data sovereignty.

We present Lummenna, a local-first sovereign memory framework that organises agentic memory as a spatial memory palace of rooms, loci and chunks with explicit lifecycle management. The architecture integrates a Twin-Force Controller for mnemonic value regulation, multi-channel retrieval with reciprocal rank fusion, and a four-stage forgetting pipeline inspired by neuroscience literature. All computation runs on-device using ONNX Runtime and SQLite.

We evaluate Lummenna on eleven committed benchmark suites. Navigation efficiency on a synthetic 2,400-chunk palace shows mean pruning ratio 0.799 with recall retention ≈1.0, with no latency improvement over flat global search on this workload. End-to-end memory quality on 7 sessions and 28 queries achieves Recall@1 0.964 [0.893,1.000] with MiniLM embeddings using embedding-similarity self-grading. BEIR subset evaluation with BGE shows hybrid macro nDCG@10 0.439 across five datasets. Performance measurements on 1k/10k/50k corpora report p50 latencies 15.8/22.9/51.4 ms with RAM 1,145/1,312/1,731 MB, host unrecorded. Stress testing demonstrates 79.4 chunks/s ingest sustained across 20k chunks.

Lummenna is released as Community 1.0.1rc1 under AGPL-3.0-or-later. All claims are traceable to committed artifacts with explicit scope lines. No production-grade assertions are made for the release candidate.

**Keywords:** agentic memory, long-term memory, LLM agents, spatial memory, forgetting, sovereignty, retrieval augmented generation

## 1. Introduction

### 1.1 Problem Statement

Large language models demonstrate remarkable in-context reasoning yet remain constrained by finite context windows. As agents engage in extended multi-turn interactions, the effective context window shrinks due to the “lost in the middle” phenomenon and attention dilution (Liu et al., 2024). Retrieval-Augmented Generation extends reach but typically treats memory as an unstructured flat collection of vectors, lacking lifecycle awareness, spatial organisation and value regulation (Anthropic, 2023).

Cloud-hosted memory services introduce data sovereignty risks for regulated domains and create dependency on external API availability and cost (Kalliamvakou, 2024). Existing long-term memory benchmarks evaluate fact retrieval rather than consolidation, interference handling or managed forgetting (Maharana et al., 2024; Yu et al., 2026).

### 1.2 Research Questions

RQ1: Can a spatial topology of memory improve retrieval efficiency while preserving recall under limited context?
RQ2: How do heuristic value models and forgetting mechanisms affect long-term memory quality in autonomous agents?
RQ3: What performance characteristics can be achieved with a fully on-device implementation using commodity hardware?

### 1.3 Contributions

1. A sovereign, local-first memory architecture with explicit spatial organisation inspired by hippocampal place-cell topology.
2. Twin-Force Controller for value regulation and a four-stage forgetting pipeline with decay, interference, eviction and compliance.
3. Multi-channel retrieval with reciprocal rank fusion and value-aware reranking.
4. Committed benchmark artifacts with scope lines for reproducibility.

## 2. Related Work

### 2.1 Vector Databases and RAG

Vector search systems such as FAISS, Chroma and Weaviate provide scalable similarity search but lack structured lifecycle management. RAG pipelines retrieve context dynamically yet suffer from prompt pollution and hallucination under large corpora (Yuan et al., 2024).

### 2.2 Long-Term Memory for LLMs

MemGPT introduces a hierarchical virtual memory with paging semantics (Packer et al., 2023). MemoryBank implements Ebbinghaus-inspired decay curves (Zhong et al., 2024). LongMemEval and LoCoMo provide conversational memory benchmarks (Chan et al., 2024; Maharana et al., 2024). Recent surveys taxonomise agentic memory into episodic, semantic and procedural stores (Yu et al., 2026; Li et al., 2024).

### 2.3 Forgetting and Consolidation

Strategic forgetting frameworks model importance for compact memory maintenance (SF-AMS, arXiv 2025). Oblivion casts forgetting as decay-driven accessibility reduction rather than explicit deletion (arXiv 2026). FOREVER introduces spaced replay schedules inspired by Ebbinghaus curves (ACL 2026). Neuroscience literature on hippocampal replay and interference informs our design (Wu and Foster, 2014).

### 2.4 Spatial Memory

Hippocampal place-cell replay captures environmental topology to support navigation (Wu and Foster, 2014). Brain-inspired models use memory-replay mechanisms to consolidate episodic traces (PMC 9496859). These findings motivate our memory palace abstraction.

## 3. Background

Memory-Augmented Generation extends LLMs with external stores. Effective context windows are smaller than advertised maximums, degrading beyond ~4k tokens in practice (Paulsen, 2025). Agentic memory systems require unified management of short-term and long-term stores with explicit retrieval control (ACL Anthology 2026).

## 4. Methods

### 4.1 System Architecture

Lummenna operates entirely on-device. Embeddings use ONNX Runtime with MiniLM-L6-v2 ~33 MB INT8 export. Storage uses single-file SQLite with WAL, FTS5 and virtual tables. Default sovereignty mode blocks external calls.

### 4.2 Memory Palace Topology

Rooms group loci, loci group chunks. Schema reserves vector_mean column for centroid caching; not populated in current release. Bi-temporal validity markers and resolution quantifier FP32→FP16→INT8→BINARY→RELEASED support lifecycle.

### 4.3 Twin-Force Controller

Four state variables e, a, τ, r balance conservation vs attention. Value model V(m)=sigmoid(⟨weights,factors⟩) with operational range ~[0.5,0.73]. Adaptation requires ≥10 feedback samples.

### 4.4 Multi-Channel Retrieval

Intent classification routes to room subset. Parallel BM25, dense and graph retrieval fuse via RRF k=60. Final reranking combines V(m), similarity, recency and goal relevance.

### 4.5 Forgetting Pipeline

L1 exponential decay, L2 interference weakening, L3 budget eviction, L4 compliance. Community provides PII regex scanning. Pro `compliance` feature adds atomic RTBF erasure and hash-chained audit trails.

### 4.6 Sovereignty and Security

Sovereign-by-default. API auth opt-in. Encryption-at-rest implemented opt-in via LUMMENNA_DATABASE_ENCRYPTION_MODE, SQLCipher full-DB or Fernet field-level, Pro-gated `encryption_at_rest`, default none. P2P Beam uses AES-256-GCM + HMAC-SHA256 with replay protection; advanced key rotation Pro-gated `advanced_p2p`.

## 5. Experiments

### 5.1 Benchmark Suite

Eleven suites committed under benchmarks/ with JSON results and markdown reports. Artifacts include e2e, navigation, BEIR subset, performance, stress, forgetting, ablation, TFC sensitivity.

### 5.2 Navigation Efficiency

Dataset: 2,400 chunks, 8 rooms, 324 queries, 3 seeds, bootstrap 1,000 samples.

Results: mean pruning ratio 0.7994, median 0.75, routing accuracy 1.0. Recall retention ≈1.0 across k. Mean latency routed 9.13 ms vs global 8.29 ms; oracle vs global ratio_of_means 0.926×, ratio_of_p50s 0.879×. No latency improvement on this synthetic workload.

### 5.3 End-to-End Memory Quality

7 sessions, 28 queries, MiniLM embedder, embedding-similarity self-grading of verbatim facts. Recall@1 0.964 [0.893,1.000], Recall@5/10 1.0. Smoke test, not external quality claim.

### 5.4 BEIR Subset

5 datasets × 500 passages × 20 queries each, BGE-small-en-v1.5 hybrid macro nDCG@10 0.439. Per-dataset nDCG@10 hybrid: nfcorpus 0.3322, scifact 0.4281, fiqa 0.4031, argua 0.4935, scidocs 0.5399.

### 5.5 Performance

1k/10k/50k corpora with MiniLM. p50 15.8/22.9/51.4 ms, p95 25.4/39.0/82.9 ms. RAM 1,145/1,312/1,731 MB. Host not recorded.

### 5.6 Stress

20,000 chunks, ingest 79.4 Hz, query 113.7 Hz, p50 29.42 ms, p99 66.38 ms, peak traced memory 1.51 GB.

### 5.7 Ablation

Dense-only 10.6 ms vs FULL config 78.8 ms in committed run; accuracy identical across configs. Corpus too easy to discriminate.

## 6. Results

Quantitative findings are reported with confidence intervals and scope lines. Navigation recall is preserved with ~80% pruning but latency increases. End-to-end recall is high under self-grading. BEIR subset shows moderate retrieval quality. Performance scales with corpus size.

## 7. Discussion

### 7.1 Interpretation

Spatial organisation enables pruning with recall retention. Value regulation and forgetting provide mechanisms for long-term stability. Sovereign execution eliminates external dependencies.

### 7.2 Limitations

Community 1.0.1rc1 is a release candidate, single-node by design, API may change. No published container image. Effective context limitations persist. Host not recorded in perf artifacts. Benchmarks are synthetic or subsets; no full BEIR/MTEB leaderboard. Encryption-at-rest default off. Vector_mean column not populated.

### 7.3 Ethics and Sovereignty

Local-first design supports data residency requirements. PII scanning is heuristic. Audit logging provides provenance. Dual licensing enables commercial use without AGPL obligations.

## 8. Conclusion

Lummenna demonstrates a sovereign spatial memory architecture for agentic LLM systems with committed evaluation artifacts. Future work includes full-corpus BEIR/MTEB evaluation, validated encryption-at-rest production hardening, RBAC/OIDC SSO, scale-out HA, team analytics.

## References

Maharana, A., et al., 2024. LoCoMo: Long-term Conversational Memory for LLM Agents. *ACL*.

Yu, Y., et al., 2026. Agentic Memory: Learning Unified Long-Term and Short-Term Memory Management for Large Language Model Agents. *ACL*, 21457–21483.

Packer, C., et al., 2023. MemGPT: Towards Lifelong Memory-Enabled Conversational Agents. *arXiv:2310.08560*.

Zhong, M., et al., 2024. MemoryBank: A Memory-Augmented Framework for Lifelong Learning. *ICLR*.

Wu, X. and Foster, D.J., 2014. Hippocampal Replay Captures the Unique Topological Structure of a Novel Environment. *Journal of Neuroscience*, 34(19), pp.6459-6469.

Liu, N.F., et al., 2024. Lost in the Middle: How Language Models Use Long Contexts. *TACL*.

Chan, S., et al., 2024. Evaluating Very Long-Term Conversational Memory of LLM Agents. *ACL*.

## Appendices

A. Artifact Provenance Map  
B. Reproducibility Checklist  
C. Claim Ledger with Source Paths
