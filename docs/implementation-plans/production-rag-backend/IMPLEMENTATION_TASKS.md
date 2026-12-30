# Implementation Tasks

New files below are **proposed** component boundaries; verify them against local style before creating. Existing source and test paths are evidence-backed. `T1` is a gate for decisions that affect stored shape or response semantics.

## Phase 1 — Preparation and prerequisites

### T1 — Record storage, chunk, conflict, and failure policy
- **Objective:** Freeze decisions needed for compatible implementation.
- **Likely files:** `submission/decisions.md` (existing handover file; update only if authorized as part of implementation), proposed `storage.py`/`chunking.py` designs. Do not alter now.
- **Steps:** Confirm SQLite table/foreign-key contract, deterministic chunk boundary/overlap and stable fingerprint covering every vector-producing setting, shared fixture identity loader/fail-closed behavior, per-document atomic replacement, conflict behavior, malformed-200 handling, retry budgets, corruption behavior, cross-platform advisory one-writer lock, and skip/re-prepare semantics. Keep contract inputs/dependencies fixed; explicitly defer future snapshot reconciliation, upload staging, and multi-tenant auth.
- **Depends on:** none. **Parallel:** initial test inventory can proceed.
- **Acceptance:** Decisions state persisted fields, stable ID/fingerprint rule (including chunk/prefix/preparation/model settings), failure publication rule, one-writer behavior and crash release, answer conflict behavior, bounded retry policy, and that the failed document is re-prepared after an embedding failure while prior complete fingerprint-matching docs are skipped.
- **Tests:** None; this is a design gate.

## Phase 2 — Core implementation

### T2 — Implement persistent document/chunk storage
- **Likely files:** **Proposed** `src/harbourline_search/storage.py`; `settings.py` only if a path distinction is needed.
- **Steps:** Define `documents`, canonical `document_groups`, `chunks`, and schema-version metadata as described in `SOLUTION_DESIGN.md`; parameterized SQLite access; complete-document transaction; replace old document chunks only on full commit; stable upsert and safe read/filter APIs. Ingest creates/validates schema; protected app operations validate before data use. App startup and `/health` must not require an existing store, simulator, or identity map. Use per-operation connections, a bounded busy timeout, and read transactions/WAL for concurrent queries; ingestion runs with the service stopped. Fail protected operations closed on invalid/missing ACL metadata, corruption, or incompatible schema without deleting the store.
- **Depends on:** T1. **Parallel:** T3 can implement pure chunking; T4 can specify client validation.
- **Acceptance:** Ingestion initializes/validates the schema; protected operations validate it before use; app creation and public health work with no store/simulator/identity mapping; store errors return a fixed protected-route failure; concurrent reads see committed data; restart preserves documents; same snapshot upsert makes no duplicates; injected transaction failure exposes prior complete doc or no new doc; canonical ACL remains separate for duplicate text and missing/invalid ACL denies access.
- **Tests:** Storage unit/integration tests for transaction rollback, restart, repeated upsert, concurrent reads, missing/corrupt/incompatible store, missing/invalid ACL, separate permissions, and existing `test_health.py` with an absent store.

### T3 — Add deterministic chunking and section mapping
- **Likely files:** **Proposed** `src/harbourline_search/chunking.py`; reuse `text.py` unchanged.
- **Steps:** Split prepared text with bounded overlap, retain source offsets, derive section via `PreparedText.section_at`, construct deterministic IDs, enforce model input character cap including any prefix.
- **Depends on:** T1. **Parallel:** T2 and T4.
- **Acceptance:** Chunks cover all prepared text, are bounded/non-empty, stable for identical inputs/configuration, include source offsets and correct sections, and remain within embedding input limit including any prefix.
- **Tests:** Boundary, Unicode, heading, short/long text, overlap, deterministic ID and full-coverage tests.

### T4 — Add bounded embedding/chat client and validators
- **Likely files:** **Proposed** `src/harbourline_search/model_client.py`; reuse `Settings.embedding_url` / `answer_url`.
- **Steps:** Use existing `httpx` with `trust_env=False` for the contract’s local/offline model boundary; set explicit timeouts; validate exact request/response shape; map vector records by index; parse Retry-After under a total deadline; never expose response bodies. Retry only eligible transient 429/503 within budget; fail immediately on malformed 200 model responses, 400, or 401.
- **Depends on:** T1. **Parallel:** T2/T3.
- **Acceptance:** Correct wires; valid 512 finite values; rejects bad index/shape/coercion; only bounded retry on eligible 429/503; malformed 200 fails once without retry; timeout remains under API budget and env proxy settings do not redirect calls.
- **Tests:** Unit tests for all malformed variants, HTTP statuses, Retry-After parsing, timeout/retry budget, no retry on malformed 200, and `trust_env=False`; simulator integration.

## Phase 3 — Ingestion, auth, retrieval, and answer integration

### T5 — Implement shared identity loading and fixture bearer authentication
- **Likely files:** **Proposed** `src/harbourline_search/access.py`; `app.py` route composition. Identity file path/packaging needs confirmation during T1.
- **Steps:** Provide the single group/token fixture loader and document-group validator used by ingestion and request auth; fail closed on missing/malformed/unreadable mapping. Resolve exactly one case-insensitive Bearer scheme using constant-time comparisons; return caller groups; no map/token-bearing logs/errors.
- **Depends on:** T1. **Parallel:** T2–T4 after interfaces are agreed. T6 ingestion and T7 search depend on this shared loader.
- **Acceptance:** Known fixture token maps to expected groups; missing, malformed, duplicate, or unknown credentials return 401 before retrieval/model activity; broken identity mapping fails protected operations and ingestion without partial or anonymous access, while public health remains available.
- **Tests:** Loader/group validation and auth unit/API cases; missing/malformed/unreadable map cases for protected routes and ingestion; simulator counters proving no model call on unauthorized request; health with map unavailable.

### T6 — Implement group validation and complete-document ingestion
- **Likely files:** `src/harbourline_search/cli.py`, existing `manifest.py`; proposed `chunking.py`, `model_client.py`, `storage.py`, `access.py`.
- **Steps:** Enforce one local ingestion writer with a cross-platform OS advisory lock (fail fast with exit 1 if busy; process death releases the lock); use T5’s shared identity/group validator; hash source bytes and skip a complete document when the full vector-producing fingerprint is unchanged; prepare changed records with supplied helper; skip unusable records with ID/reason; chunk, embed in batches <=32 and persist each completed document transactionally; emit safe counts and contract exit codes.
- **Depends on:** T2–T5. **Parallel:** T6 and T7 may be developed against agreed interfaces; final integration and evaluation are sequential.
- **Acceptance:** All valid fixture docs indexed; invalid ones skipped; provider 401 stops calls and exits 2; operational errors exit 1; no partial doc or duplicate after repeat. After a later-document embedding outage, rerun skips earlier complete unchanged docs without re-embedding; the failed document’s bytes are reread and `prepare_text` reruns because extracted text is not staged durably.
- **Tests:** Ingest fixture counts, bad groups/text, malformed 200 response immediate failure, rate limit/slow, wrong key, mid-document rollback, sequential rerun and fingerprint skip, failed-document re-prepare, overlapping writer rejection, process-crash lock release, restart/re-ingestion.

### T7 — Implement access-filtered search
- **Likely files:** `app.py`, existing `models.py`; proposed `retrieval.py`, `storage.py`, `model_client.py`, `access.py`.
- **Steps:** Authenticate; embed query; apply public/group ACL and optional type filter before score/top-k; rank allowed chunks deterministically; return distinct results with finite score, section, whitespace-collapsed <=500-character snippet; map provider unavailability to safe 503.
- **Depends on:** T2, T4, T5. **Parallel:** test fixtures can be authored alongside T6.
- **Acceptance:** No forbidden result metadata or content leaks; top-k includes only allowed distinct chunks; deterministic ties and contract request/errors are preserved.
- **Tests:** Search positive/negative access, identical content, type narrowing, top-k ordering/ties, no hits, invalid request/media, provider outage.

### T8 — Implement quote-backed answer pipeline
- **Likely files:** `app.py`, existing `models.py`; proposed `answering.py` and reuse of `retrieval.py` / `model_client.py`.
- **Steps:** Reuse authenticated search; select only allowed passages within combined 6,000 chars; assign call-local source IDs; validate one completed choice and strict quote JSON; require exact source-scoped quote occurrence and derive citations from local mappings; implement no-evidence, model outage, and invalid-output shapes.
- **Depends on:** T7 and T4. **Parallel:** T9 reliability review can run against draft design; implementation integration is sequential.
- **Acceptance:** Only authorized exact quotes produce citations; invalid whole response is rejected; safe abstention/degradation retains allowed search results.
- **Tests:** Valid answer, no evidence, context boundary, invented/unknown source, duplicate source IDs, malformed/truncated response, outage, conflicting source policy.

## Phase 4 — Error handling and reliability

### T9 — Integrate logs, retries, and operational failure boundaries
- **Likely files:** `app.py`, `logging.py`, `cli.py`; proposed `model_client.py`, `storage.py`.
- **Steps:** Normalize all expected failures to contract errors/exit codes; ensure bounded timeouts and retry budgets; emit fixed events plus permitted IDs/counts/durations/reasons only; preserve old complete document on storage/model failure.
- **Depends on:** T4–T8. **Parallel:** test authoring can continue.
- **Acceptance:** No raw upstream errors, request data, document text, answer text, or token enters output; request and ingest remain within documented limits.
- **Tests:** Captured logs, API exception paths, retry exhaustion, unwritable/corrupt store, partial document failure.

## Phase 5 — Testing and evaluation

### T10 — Complete regression/integration suite and visible evaluation
- **Likely files:** existing `tests/` plus new focused test modules; `submission/evaluation.json` is generated by evaluator, not hand-authored.
- **Steps:** Run full `test`, `check`, then clean `evaluate`; inspect access-control controls manually as README requires; run selected fault scenarios; preserve supplied harness/input files.
- **Depends on:** T5–T9. **Parallel:** independent pure unit tests can run in parallel; final evaluator is a sequential gate.
- **Acceptance:** Tests/checks pass; evaluator reaches measurement and records all expected controls, stable IDs after restart/re-ingest, and no confirmed log/access leak. Explain what each control proves and limits.
- **Tests:** All cases in `TEST_STRATEGY.md`; keep total documented review ceilings.

## Phase 6 — Deployment and verification

### T11 — Verify local handover and scope boundary
- **Likely files:** `README.md` only if run instructions need a correction; `submission/decisions.md` for chosen design rationale (implementation owner to authorize edits then).
- **Steps:** Verify documented startup/ingest/serve order, settings and outputs; record decisions and limitations; confirm no deployment/real-auth changes were introduced.
- **Depends on:** T10. Sequential release gate.
- **Acceptance:** Another reviewer can reproduce local checks with fixed supplied environment; no claim of real production deployment readiness.
- **Tests:** Clean documented command sequence and evaluator artifact review.

## Dependency map

`T1 -> (T2, T3, T4, T5) -> (T6, T7) -> T8 -> T9 -> T10 -> T11`. T2/T3/T4/T5 can be parallel after interfaces are agreed; T6 needs T2–T5; T7 needs storage/client/auth; T8 needs T7; final evaluation is serial.

## Requirement traceability

| Requirement | Tasks | Acceptance evidence |
| --- | --- | --- |
| R1 ingestion and invalid-record handling | T5, T6, T9, T10 | Valid/invalid fixture counts, safe skip reasons, exit codes, no document text in output |
| R2 durability, stable chunks, no partial publish | T2, T3, T6, T10 | Rollback, restart/re-ingest identity comparison, duplicate check |
| R3 auth and ACL before top-k/context | T5, T7, T8, T9, T10 | Unauthorized no-model-call test; denied highly relevant document cannot displace allowed result; denied context probe |
| R4 search wire, ranking, snippets, errors | T4, T7, T9, T10 | Contract and boundary API cases, finite score/distinct/tie behavior |
| R5 quote-backed answer and context limit | T4, T8, T10 | Valid substring/citation mapping, malformed output, no-evidence and degraded cases |
| R6 retries, timeouts, liveness | T2, T4, T5, T6, T7, T8, T9, T10 | Fault matrix, budget checks, `/health` without data/model, no retries on malformed 200/400/401 |
| R7 privacy and fail-closed behavior | T2, T5, T6, T7, T8, T9, T10 | Missing/invalid identity/ACL/store cases; captured-log canary scan |
| R8 fixed repository and evaluator compatibility | T1–T11 | No dependency/input/evaluator edits; existing tests/checks and evaluator run against preserved entry points |
