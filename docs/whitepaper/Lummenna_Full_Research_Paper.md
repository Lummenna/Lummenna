# Lummenna: A Sovereign Spatial Memory Architecture for Agentic LLM Systems

**QuantumindSSI Research**  
Community 1.0.1rc1 Release Candidate  
October 2026

## Abstract

Large language model agents require persistent, structured memory beyond fixed context windows to support long-horizon reasoning, personalisation and task continuity. Existing approaches rely on flat vector retrieval, external cloud services, or append-only context buffers that scale poorly and compromise data sovereignty.

We present Lummenna, a local-first sovereign memory framework that organises agentic memory as a spatial memory palace of rooms, loci and chunks with explicit lifecycle management. The architecture integrates a Twin-Force Controller for mnemonic value regulation, multi-channel retrieval with reciprocal rank fusion, and a four-stage forgetting pipeline inspired by neuroscience literature. All computation runs on-device using ONNX Runtime and SQLite.

We evaluate Lummenna on eleven committed benchmark suites. Navigation efficiency on a synthetic 2,400-chunk palace shows mean pruning ratio 0.799 with recall retention ≈1.0, with no latency improvement over flat global search on this workload. End-to-end memory quality on 7 sessions and 28 queries achieves Recall@1 0.964 [0.893,1.000] with MiniLM embeddings using embedding-similarity self-grading. BEIR subset evaluation with BGE shows hybrid macro nDCG@10 0.439 across five datasets. Performance measurements on 1k/10k/50k corpora report p50 latencies 15.8/22.9/51.4 ms with RAM 1,145/1,312/1,731 MB, host unrecorded. Stress testing demonstrates 79.4 chunks/s ingest sustained across 20k chunks.

Lummenna is released as Community 1.0.1rc1 under AGPL-3.0-or-later. All claims are traceable to committed artifacts with explicit scope lines. No production-grade assertions are made for the release candidate.

**Keywords:** agentic memory, long-term memory, LLM agents, spatial memory, forgetting, sovereignty, retrieval augmented generation

## 1. Introduction

Large language models demonstrate remarkable in-context reasoning yet remain constrained by finite context windows. As agents engage in extended multi-turn interactions, the effective context window shrinks due to the “lost in the middle” phenomenon and attention dilution (Liu et al., 2024). Retrieval-Augmented Generation extends reach but typically treats memory as an unstructured flat collection of vectors, lacking lifecycle awareness, spatial organisation and value regulation (Yuan et al., 2024).

Cloud-hosted memory services introduce data sovereignty risks for regulated domains and create dependency on external API availability and cost. Existing long-term memory benchmarks evaluate fact retrieval rather than consolidation, interference handling or managed forgetting (Maharana et al., 2024; Yu et al., 2026).

We propose a sovereign, local-first memory architecture inspired by hippocampal place-cell topology and memory consolidation. Lummenna organises memories spatially, regulates mnemonic value via a Twin-Force Controller, and implements decay-driven forgetting.

Contributions:
1. A sovereign spatial memory architecture with explicit lifecycle management
2. Twin-Force Controller for value regulation and four-stage forgetting pipeline
3. Multi-channel retrieval with value-aware reranking
4. Committed benchmark artifacts with scope lines for reproducibility

## 2. Related Work

Vector databases provide scalable similarity search but lack structured lifecycle management. MemGPT introduces hierarchical virtual memory with paging semantics (Packer et al., 2023). MemoryBank implements Ebbinghaus-inspired decay curves (Zhong et al., 2024). LongMemEval and LoCoMo provide conversational memory benchmarks (Chan et al., 2024; Maharana et al., 2024).

Strategic forgetting frameworks model importance for compact memory maintenance (SF-AMS, 2025). Oblivion casts forgetting as decay-driven accessibility reduction (2026). FOREVER introduces spaced replay schedules inspired by Ebbinghaus curves (ACL 2026).

Hippocampal place-cell replay captures environmental topology to support navigation (Wu and Foster, 2014). Brain-inspired models use memory-replay mechanisms to consolidate episodic traces. These findings motivate our memory palace abstraction.

## 3. Methods

### 3.1 System Architecture

Lummenna operates entirely on-device. Embeddings use ONNX Runtime with MiniLM-L6-v2 ~33 MB INT8 export. Storage uses single-file SQLite with WAL, FTS5 and virtual tables. Default sovereignty mode blocks external calls.

### 3.2 Memory Palace Topology

Rooms group loci, loci group chunks. Schema reserves vector_mean column for centroid caching; not populated in current release. Bi-temporal validity markers and resolution quantifier FP32→FP16→INT8→BINARY→RELEASED support lifecycle.

### 3.3 Twin-Force Controller

Four state variables e, a, τ, r balance conservation vs attention. Value model V(m)=sigmoid(⟨weights,factors⟩) with operational range ~[0.5,0.73]. Adaptation requires ≥10 feedback samples.

### 3.4 Multi-Channel Retrieval

Intent classification routes to room subset. Parallel BM25, dense and graph retrieval fuse via RRF k=60. Final reranking combines V(m), similarity, recency and goal relevance.

### 3.5 Forgetting Pipeline

L1 exponential decay, L2 interference weakening, L3 budget eviction, L4 compliance. Community provides PII regex scanning. Pro compliance feature adds atomic RTBF erasure and hash-chained audit trails.

## 4. Experiments

Eleven suites committed under benchmarks/ with JSON results and markdown reports.

Navigation: 2,400 chunks, 8 rooms, 324 queries, 3 seeds, bootstrap 1,000 samples. Mean pruning ratio 0.7994, median 0.75, routing accuracy 1.0. Recall retention ≈1.0. Mean latency routed 9.13 ms vs global 8.29 ms; oracle vs global ratio_of_means 0.926×.

End-to-End: 7 sessions, 28 queries, MiniLM. Recall@1 0.9643 [0.8929,1.000]. Embedding-similarity self-grading.

BEIR subset: 5 datasets × 500 passages × 20 queries, BGE. Hybrid macro nDCG@10 0.439.

Performance: 1k/10k/50k p50 15.8/22.9/51.4 ms, RAM 1,145/1,312/1,731 MB, host unrecorded.

Stress: 20,000 chunks, ingest 79.4 Hz, query 113.7 Hz, p50 29.42 ms, p99 66.38 ms.

## 5. Discussion

Spatial organisation enables pruning with recall retention. Value regulation and forgetting provide mechanisms for long-term stability. Sovereign execution eliminates external dependencies.

Limitations: Community 1.0.1rc1 is release candidate, single-node by design, API may change. No published container image. Host not recorded in perf artifacts. Benchmarks are synthetic or subsets. Encryption-at-rest default off.

Ethics: Local-first design supports data residency. PII scanning heuristic. Dual licensing enables commercial use.

## 6. Conclusion

Lummenna demonstrates a sovereign spatial memory architecture for agentic LLM systems with committed evaluation artifacts.

## References

Maharana, A., et al., 2024. LoCoMo: Long-term Conversational Memory for LLM Agents. ACL.

Yu, Y., et al., 2026. Agentic Memory: Learning Unified Long-Term and Short-Term Memory Management for Large Language Model Agents. ACL, 21457–21483.

Packer, C., et al., 2023. MemGPT: Towards Lifelong Memory-Enabled Conversational Agents. arXiv:2310.08560.

Zhong, M., et al., 2024. MemoryBank: A Memory-Augmented Framework for Lifelong Learning. ICLR.

Wu, X. and Foster, D.J., 2014. Hippocampal Replay Captures the Unique Topological Structure of a Novel Environment. Journal of Neuroscience, 34(19), pp.6459-6469.

Liu, N.F., et al., 2024. Lost in the Middle: How Language Models Use Long Contexts. TACL.

Chan, S., et al., 2024. Evaluating Very Long-Term Conversational Memory of LLM Agents. ACL.
