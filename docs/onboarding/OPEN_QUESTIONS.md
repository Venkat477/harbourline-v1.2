# Open Questions

These questions require a project owner or candidate decision; the repository does not answer them with implementation.

1. Which persistent store and document/chunk schema should be used? `DATA_DIR` and Qdrant are present in metadata, but no storage code chooses either.
2. What chunking, overlap, embedding batching, ranking, and deterministic tie-breaking strategy should complete search while meeting the contract?
3. How should ingestion publish a new snapshot atomically, and what should happen after a partial embedding/storage failure?
4. How should `/answer` behave when authorized sources disagree? The contract explicitly asks for a decision but code makes none.
5. What retry/backoff and timeout budget should the app use for transient simulator faults, within contract limits?
6. What should be logged for ingestion and request outcomes while keeping queries, text, bodies, and tokens out of logs?
7. How will auth, access filtering, model-output validation, persistence/restart, and failure boundaries be tested before the app is considered complete?
8. Is any deployment or production architecture intentionally out of scope? No deployment manifests or production integrations are present.

These are questions, not recommendations or inferred requirements beyond the cited contract and code gaps.
