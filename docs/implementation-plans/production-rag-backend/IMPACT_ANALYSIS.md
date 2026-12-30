# Impact Analysis

Paths below are existing unless marked **Proposed**. New module names are implementation suggestions and should be adjusted to repository conventions during the first task.

| Component | Why affected / proposed change | Compatibility and regression surface |
| --- | --- | --- |
| `src/harbourline_search/cli.py` | Replace ingest stub with validated orchestration; preserve `ingest()` and `serve()` entry points and exit-code contract. | Evaluator imports these functions directly. CLI diagnostics/counts may change; keep fixed safe wording. |
| `app.py` | Replace 501 route bodies with auth, search, and answer service calls; keep middleware/errors and `/health`. | Must retain request/response types and 400/401/415/500/503 envelopes; health remains public. |
| `models.py` | Reuse strict types; add only internal or response constraints if needed. | Avoid API shape drift, coercion, null `doc_type`, or non-finite scores. |
| `settings.py` | Keep existing settings and URL helpers; add a store path only if needed to define the SQLite file beneath `DATA_DIR`. | Environment-only source, validation and safe configuration errors must remain. |
| `manifest.py`, `text.py` | Reuse manifest/path security and prepared text/section offsets; validate groups at ingestion boundary. | Preserve helper semantics already tested; do not duplicate decoding/markup logic. |
| **Proposed** `chunking.py`, `model_client.py`, `storage.py`, `access.py`, `retrieval.py`, `answering.py` | Separate deterministic chunking, bounded model HTTP/wire validation, atomic persistence, caller-group resolution, filtered ranking, and exact answer validation. | Keep responsibilities small; avoid new dependencies and hidden model behavior. Confirm final module boundaries during design task. |
| `logging.py` | Emit fixed event names and safe IDs/counts/durations/reasons from new paths. | `JsonFormatter` serializes arbitrary message text; unsafe call sites can leak despite structured output. |
| `tests/` | Add tests for all new logic and cross-layer invariants while preserving current tests. | Existing helper/simulator tests protect contracts; new tests must verify denied model context, not only response filtering. |
| `evaluation/runner.py`, `questions.json`, `identities.json`, `data/round1/` | Use unchanged as evaluator inputs/behavior reference. | Do not change supplied inputs or evaluator. Current evaluator requires stable IDs, persistence, exit behavior, and safe logs. |
| `pyproject.toml`, `uv.lock`, `README.md`, `CONTRACT.md` | No dependency/build/contract changes planned. Update README only if local run instructions materially change. | Contract and runner are fixed; no extra packages/services or deployment artifacts. |

## Indirect dependencies

The evaluator launches `cli.ingest` and `cli.serve` as subprocesses and tests restart/re-ingestion. Its clean scenario also calls both routes and probes context through simulator controls. Search results feed answer context, so authorization must be a shared retrieval invariant, not duplicated route-specific filtering. Document ACL metadata must survive persistence and apply even when text is duplicated. The simulator’s answer source IDs are call-local; they cannot be trusted as document IDs.

## Compatibility

No public wire-format changes are required: the contract and Pydantic models already specify request, search result, answer, citation, and error shapes. Replacing 501 is the expected behavior change. Keep health and safe error semantics unchanged. Persistent records are new and local; define schema versioning or recreate/migrate policy before any future schema change. For this one-round exercise, no external consumer or deployed database migration is evidenced.

## Deferred product surface

There is no upload API, generic extractor, tenant/owner document model, user-owned ACL policy, or background ingestion job. Adding them would affect routes/models, identity integration, storage, settings, dependencies, tests, limits, and deployment. Those are a later plan, not hidden changes to this core. In particular, do not accept client-submitted ACL groups as trusted authorization data.
