# Requirement Analysis

## Objective

Build the unfinished Harbourline Search service into a safe local RAG backend that ingests `round1`, performs access-controlled vector search, and returns quote-backed answers. The expected system behavior is defined by [`CONTRACT.md`](../../../CONTRACT.md), which takes precedence over the phrase “production-safe” where scope differs.

## Confirmed requirements

- **R1 — Ingestion:** Persist valid document chunks; validate fixture groups; skip invalid groups/text with ID and fixed reason only.
- **R2 — Durability:** Keep stable chunk identities/results across restart and same-snapshot re-ingestion; never publish a partially embedded document.
- **R3 — Authorization:** Authenticate known fixture bearer tokens before retrieval/model calls; allow only public or intersecting groups; filter before top-k/context; identical text does not merge permissions.
- **R4 — Search API:** Preserve strict request shape (`query`, `top_k`, optional `doc_type`), media checks, safe errors, distinct ranked results, deterministic score ties, finite scores, bounded plain snippets, and helper-derived sections.
- **R5 — Answer API:** Use supplied answer simulator; enforce context budget; validate completion and exact source-mapped quotes; reject the whole bad response and build citations only from trusted mappings.
- **R6 — Reliability:** Use bounded timeouts/retries; do not retry unchanged 400/401; stop ingestion model calls on 401; keep liveness available without data/model services.
- **R7 — Data safety:** Keep private data out of logs/errors, treat source/model text as inert, and fail closed on missing or invalid authorization/storage state.
- **R8 — Repository compatibility:** Preserve fixed dependencies, lock/build metadata, supplied inputs, CLI entry points, and evaluator compatibility. No UI, extra service/package, deployment, real auth provider, or model download.

## Acceptance criteria

1. `ingest round1` indexes all valid records, skips invalid rows with safe reasons, exits with documented codes, and does not leave partial documents.
2. Search returns only allowed distinct chunks before top-k selection; unknown/malformed auth returns 401 without model requests; metadata filtering only narrows results.
3. `/answer` uses the same authorized retrieval, validates exact model quotes against call-local authorized source mappings, and returns the contract’s success/abstention/degraded shapes.
4. Store survives restart and same-snapshot re-ingestion without duplicate selected chunks or unstable IDs.
5. Simulator faults and malformed vectors/output produce the specified safe behavior; logs contain no request/query/document/model/token contents.
6. Existing health/helper/simulator tests continue passing; visible evaluator observes retrieval, controls, persistence, and log checks.

## Constraints and ambiguity

**Confirmed:** `CONTRACT.md` defines a fixed local exercise, not a real production deployment. It says storage, chunking, retry, context, abstention, and source-disagreement decisions are to be chosen. It excludes real authentication and deployment.

**Recommendation:** interpret “production-safe” as robust handling within those fixed constraints. Use SQLite from Python’s standard library for the small, local snapshot: atomic transactions, no new dependency, and explicit ACL filtering. Qdrant is already declared but the README says it is optional; use it only if the owner prefers vector-store semantics and accepts additional local-mode complexity. This does not claim internet-facing readiness, TLS, rate limiting, at-rest encryption, real identity lifecycle, or deployment operations.

**Unknown / confirm before implementation:** If the intended target includes multi-user production deployment, real authentication, service-level availability, or large corpora, the contract and current dependencies are insufficient. Also document the chosen behavior for materially conflicting authorized passages; this plan recommends returning both directly relevant exact quotes without choosing a winner.

## Questions assessed against this repository

| Question | Contract-grounded answer / plan decision | Scope |
| --- | --- | --- |
| What is the SQLite contract? | The contract does not prescribe a schema. Proposed normalized tables are `documents`, `document_groups`, `chunks`, and `schema_meta`; exact fields are in `SOLUTION_DESIGN.md`. | Core decision, record in T1. |
| Where do chunks and embeddings live? | Each ready chunk row stores text, offsets, section, stable ID, embedding model and a validated 512-number vector. ACL stays canonical in `document_groups` and joins to chunks. | Core. |
| What retrieval strategy? | Embed query through supplied endpoint; filter by public/group ACL and optional `doc_type` before scoring/top-k; cosine similarity over allowed local vectors; stable identity key breaks ties. | Core. |
| How does answering work? | Proposed `answering.py` receives allowed search chunks, sends bounded passages and call-local IDs to `/v1/chat/completions`, validates exact source-scoped quotes, and creates citations from its private mapping. The supplied model is extractive, not a general reasoning model. | Core. |
| New files and formats? | Current CLI reads only the fixed `round1` manifest. There is no upload route. `prepare_text` handles UTF-8 text and flattens Markdown/HTML-like markup; it is not a PDF/Office parser. New formats will not be seamless. | Later work. |
| File-size limits? | No source document byte limit is specified. Contract limits embedding inputs to 4,000 characters, batches to 32, and combined answer message content to 6,000 characters; snippets and quotes are capped at 500 characters. `sim.server.MAX_BODY_SIZE` is 4 MiB for simulator HTTP request bodies, not a source-file limit. Add an explicit upload limit before accepting user files. | Chunk/model limits core; upload byte cap later. |
| Concurrent ingestion? | Ingestion is CLI-only and README instructs stopping the service. Concurrent ingestion processes are not defined. Plan one writer at a time; reject an overlapping invocation safely. | Core local operating policy. |
| Embedding outage after extraction? | Core extraction is inexpensive text preparation in memory. Do not persist a partial document; completed documents with matching source/config fingerprint can be skipped on rerun. The failed document is reread/re-prepared and re-embedded. Persisted extracted staging for resume is deferred. | Core behavior; staging later if extraction cost justifies it. |
| Multiple users uploading files? | No upload API, user-owned document model, tenant boundary, or real identity provider exists; fixed contract excludes those. | Later work; requires a separate identity/tenant and upload design. |
| How ACL is captured and resolved? | For the fixed corpus, read document `groups` from the manifest, validate against known fixture groups, persist canonical group rows, map the request bearer token to caller groups through the fixture identity map, then filter before ranking/context. The client never supplies trusted caller groups. | Core fixture ACL. |

The later-work boundary is intentional: implementing upload APIs, multiple parsers, resumable asynchronous jobs, simultaneous writers, user/tenant ownership, quotas, and production identity would conflict with fixed inputs, fixed dependencies, and the contract’s deployment/auth exclusions. Do not silently add these to the core tasks.
