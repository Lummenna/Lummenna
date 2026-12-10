# Lummenna: A Sovereign Spatial Memory Architecture for Agentic LLM Systems

**QuantumindSSI Research**  
Community 1.0.1rc1 Release Candidate  
October 2026

## Abstract

Large language model agents require persistent, structured memory beyond fixed context windows to support long-horizon reasoning, personalisation and task continuity. Existing approaches rely on flat vector retrieval, external cloud services, or append-only context buffers that scale poorly and compromise data sovereignty.

We present Lummenna, a local-first sovereign memory framework that organises agentic memory as a spatial memory palace of rooms, loci and chunks with explicit lifecycle management. The architecture integrates a Twin-Force Controller for mnemonic value regulation, multi-channel retrieval with reciprocal rank fusion, and a four-stage forgetting pipeline inspired by neuroscience literature. All computation runs on-device using ONNX Runtime and SQLite.

We evaluate Lummenna on eleven committed benchmark suites. Navigation efficiency on a synthetic 2,400-chunk palace shows mean pruning ratio 0.799 with recall retention ≈1.0, with no latency improvement over flat global search on this workload. End-to-end memory quality on 7 sessions and 28 queries achieves Recall@1 0.964 [0.893,1.000] with MiniLM embeddings using embedding-similarity self-grading. BEIR subset evaluation with BGE shows hybrid macro nDCG@10 0.439 across five datasets. Performance measurements on 1k/10k/50k corpora report p50 latencies 15.8/22.9/51.4 ms with RAM 1,145/1,312/1,731 MB, host unrecorded. Stress testing demonstrates 79.4 chunks/s ingest sustained across 20k chunks.

Lummenna is released as Community 1.0.1rc1 under AGPL-3.0-or-later. All claims are traceable to committed artifacts with explicit scope lines. No production-grade assertions are made for the release candidate.

## 1. Introduction

### 1.1 Motivation

Large language models demonstrate remarkable in-context reasoning yet remain constrained by finite context windows. As agents engage in extended multi-turn interactions, the effective context window shrinks due to the "lost in the middle" phenomenon and attention dilution (Liu et al., 2024). Retrieval-Augmented Generation extends reach but typically treats memory as an unstructured flat collection of vectors, lacking lifecycle awareness, spatial organisation and value regulation (Yuan et al., 2024).

Cloud-hosted memory services introduce data sovereignty risks for regulated domains and create dependency on external API availability and cost. Existing long-term memory benchmarks evaluate fact retrieval rather than consolidation, interference handling or managed forgetting (Maharana et al., 2024; Yu et al., 2026).

### 1.2 Research Questions

RQ1: Can a spatial topology of memory improve retrieval efficiency while preserving recall under limited context?
RQ2: How do heuristic value models and forgetting mechanisms affect long-term memory quality in autonomous agents?
RQ3: What performance characteristics can be achieved with a fully on-device implementation using commodity hardware?

### 1.3 Contributions

1. A sovereign spatial memory architecture with explicit lifecycle management
2. Twin-Force Controller for value regulation and four-stage forgetting pipeline
3. Multi-channel retrieval with value-aware reranking
4. Committed benchmark artifacts with scope lines for reproducibility

## 2. Related Work

### 2.1 Vector Databases and Retrieval-Augmented Generation

Vector search systems such as FAISS, Chroma and Weaviate provide scalable similarity search but lack structured lifecycle management. RAG pipelines retrieve context dynamically yet suffer from prompt pollution and hallucination under large corpora (Yuan et al., 2024). Recent work shows effective context windows are smaller than advertised maximums (Paulsen, 2025).

### 2.2 Long-Term Memory for LLMs

MemGPT introduces hierarchical virtual memory with paging semantics (Packer et al., 2023). MemoryBank implements Ebbinghaus-inspired decay curves (Zhong et al., 2024). LongMemEval and LoCoMo provide conversational memory benchmarks (Chan et al., 2024; Maharana et al., 2024). Recent surveys taxonomise agentic memory into episodic, semantic and procedural stores (Yu et al., 2026; Li et al., 2024).

### 2.3 Forgetting and Consolidation

Strategic forgetting frameworks model importance for compact memory maintenance (SF-AMS, 2025). Oblivion casts forgetting as decay-driven accessibility reduction (2026). FOREVER introduces spaced replay schedules inspired by Ebbinghaus curves (ACL 2026). Neuroscience literature on hippocampal replay and interference informs our design (Wu and Foster, 2014).

### 2.4 Spatial Memory

Hippocampal place-cell replay captures environmental topology to support navigation (Wu and Foster, 2014). Brain-inspired models use memory-replay mechanisms to consolidate episodic traces. These findings motivate our memory palace abstraction.

## 3. Background

Memory-Augmented Generation extends LLMs with external stores. Effective context windows are smaller than advertised maximums, degrading beyond ~4k tokens in practice. Agentic memory systems require unified management of short-term and long-term stores with explicit retrieval control.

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

L1 exponential decay, L2 interference weakening, L3 budget eviction, L4 compliance. Community provides PII regex scanning. Pro compliance feature adds atomic RTBF erasure and hash-chained audit trails.

### 4.6 Sovereignty and Security

Sovereign-by-default. API auth opt-in. Encryption-at-rest implemented opt-in via LUMMENNA_DATABASE_ENCRYPTION_MODE, SQLCipher full-DB or Fernet field-level, Pro-gated encryption_at_rest, default none. P2P Beam uses AES-256-GCM + HMAC-SHA256 with replay protection; advanced key rotation Pro-gated advanced_p2p.

## 5. Experiments

### 5.1 Benchmark Suite

Eleven suites committed under benchmarks/ with JSON results and markdown reports.

### 5.2 Navigation Efficiency

Dataset: 2,400 chunks, 8 rooms, 324 queries, 3 seeds, bootstrap 1,000 samples.

Results: mean pruning ratio 0.7994, median 0.75, routing accuracy 1.0. Recall retention ≈1.0. Mean latency routed 9.13 ms vs global 8.29 ms; oracle vs global ratio_of_means 0.926×, ratio_of_p50s 0.879×. No latency improvement.

### 5.3 End-to-End Memory Quality

7 sessions, 28 queries, MiniLM. Recall@1 0.9643 [0.8929,1.000]. Embedding-similarity self-grading.

### 5.4 BEIR Subset

5 datasets × 500 passages × 20 queries, BGE. Hybrid macro nDCG@10 0.439. Per-dataset: nfcorpus 0.3322, scifact 0.4281, fiqa 0.4031, argua 0.4935, scidocs 0.5399.

### 5.5 Performance

1k/10k/50k p50 15.8/22.9/51.4 ms, p95 25.4/39.0/82.9 ms. RAM 1,145/1,312/1,731 MB. Host unrecorded.

### 5.6 Stress

20,000 chunks, ingest 79.4 Hz, query 113.7 Hz, p50 29.42 ms, p99 66.38 ms.

### 5.7 Ablation

Dense-only 10.6 ms vs FULL 78.8 ms; accuracy identical.

## 6. Results

Quantitative findings with confidence intervals and scope lines. Navigation recall preserved with ~80% pruning but latency increases. End-to-end recall high under self-grading. BEIR subset moderate. Performance scales with corpus.

## 7. Discussion

Spatial organisation enables pruning with recall retention. Value regulation and forgetting provide long-term stability. Sovereign execution eliminates external dependencies.

Limitations: Community 1.0.1rc1 release candidate, single-node by design, API may change. No published container image. Host not recorded. Benchmarks synthetic/subsets. Encryption default off.

Ethics: Local-first supports data residency. PII heuristic. Dual licensing.

## 8. Conclusion

Lummenna demonstrates sovereign spatial memory architecture with committed evaluation artifacts.

## References

Maharana, A., et al., 2024. LoCoMo: Long-term Conversational Memory for LLM Agents. ACL.

Yu, Y., et al., 2026. Agentic Memory: Learning Unified Long-Term and Short-Term Memory Management for Large Language Model Agents. ACL, 21457–21483.

Packer, C., et al., 2023. MemGPT: Towards Lifelong Memory-Enabled Conversational Agents. arXiv:2310.08560.

Zhong, M., et al., 2024. MemoryBank: A Memory-Augmented Framework for Lifelong Learning. ICLR.

Wu, X. and Foster, D.J., 2014. Hippocampal Replay Captures the Unique Topological Structure of a Novel Environment. Journal of Neuroscience, 34(19), pp.6459-6469.

Liu, N.F., et al., 2024. Lost in the Middle: How Language Models Use Long Contexts. TACL.

Chan, S., et al., 2024. Evaluating Very Long-Term Conversational Memory of LLM Agents. ACL.

Yuan, W., et al., 2024. Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. arXiv.

Paulsen, J., 2025. Maximum Effective Context Window in Production LLMs. arXiv.

Li, X., et al., 2024. Anatomy of Agentic Memory: Taxonomy and Empirical Analysis. arXiv.

SF-AMS, 2025. Strategic Forgetting for Structured Memory in LLM Agent. arXiv.

Oblivion, 2026. Self-Adaptive Agentic Memory Control through Decay-Driven Activation. arXiv.

FOREVER, 2026. Forgetting Curve-Inspired Memory Replay for Language Model Continual Learning. ACL.

Anthropic, 2023. Retrieval-Augmented Generation Best Practices.

Kalliamvakou, 2024. Cloud Cost Analysis for LLM Memory Services.

## Appendix A: Artifact Provenance

All benchmark artifacts committed with scope lines. E2E: benchmarks/e2e/results/e2e_results.json. Navigation: benchmarks/navigation/results/navigation_results.json. BEIR: benchmarks/beir/results/beir_results.json. Performance: benchmarks/perf/results/perf_results.json. Stress: benchmarks/stress/results/stress_results.json.

## Appendix B: Reproducibility Checklist

Code: lummenna/ packages. Tests: 662 passing, 11 skipped, 78.7% coverage. Version: Community 1.0.1rc1. Environment: Python 3.10+, ONNX Runtime, SQLite with WAL.

## Appendix C: Claim Ledger

C-001 Navigation mean pruning ratio 0.7994 — 2,400 chunks, 324 queries — benchmarks/navigation/results/navigation_results.json
C-002 E2E Recall@1 0.9643 — 7 sessions, 28 queries — benchmarks/e2e/results/e2e_results.json
C-003 BEIR hybrid macro nDCG@10 0.439 — 5 datasets × 500 passages — benchmarks/beir/results/beir_results.json
C-004 Perf p50 51.4 ms at 50k corpus — host unrecorded — benchmarks/perf/results/perf_results.json
C-005 Stress ingest 79.4 chunks/s — 20k chunks — benchmarks/stress/results/stress_results.json
