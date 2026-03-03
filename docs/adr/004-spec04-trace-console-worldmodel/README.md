# 004-spec04-trace-console-worldmodel

This directory holds context related to ADR 004, detailing the implementation constraints, architectural decisions, and shipped truth concerning the Spec-04 delivery.

Key areas covered in the main ADR document (`../004-spec04-trace-console-worldmodel.md`):
- **Cycle 4**: Decision Trace Ledger (Append-only state, Temporal deterministic workflows, `seq` monotonic allocators).
- **Cycle 5**: Expert Console UI (React Flow, Virtualized Tables, React Query over committed Zod-typed SDK).
- **Cycle 6**: World Model Loop (Deterministic node2vec embeddings via pgvector HNSW, Hybrid Similarity blending).
- **Cycle 7/Ops**: Strict gate validations (`verify` DAG, `schemathesis` contract testing, SDK drift blocking).

Reference the main markdown file for concrete snippets and hard laws governing this topology.