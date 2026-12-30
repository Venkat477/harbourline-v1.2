# Technical Debt and Risks

## Verified blockers

- `app.search` and `app.answer` always return 501; `cli.ingest` returns exit 3. The central product flow is not implemented.
- There is no application authentication or group filtering path. This is a contract requirement before retrieval/model context; do not expose this starter as a functioning protected search service.
- No application storage, chunking, ranking, embedding client, answer client, persistence, or idempotent re-ingestion code was found. `DATA_DIR` and qdrant-client are currently unused by app source.
- Tests cover supplied helpers, simulator, fixture shape, and health, but not the missing product paths.
- Deployment, secrets management, and production operations are outside scope and absent from repository artifacts.

## Security and reliability boundaries

The contract treats document/model text as untrusted and requires authorized filtering before model context. Simulator control routes are unauthenticated test controls and should remain local/test-only. The fixture identity map contains bearer fixtures; never copy values into docs or logs. `JsonFormatter` includes the caller-provided log message as `event`, so safety depends on emitting fixed/sanitized messages. Uvicorn access logging is disabled by `configure_logging`.

## Unknowns

There is no implemented retry policy, transaction boundary, concurrency model for application ingestion, or disagreement policy for answers. The contract gives limits and asks for choices, but no implementation establishes them. No claim is made about runtime vulnerability or production readiness beyond the concrete missing functionality above.
