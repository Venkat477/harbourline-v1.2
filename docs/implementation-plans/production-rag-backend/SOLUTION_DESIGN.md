# Solution Design

## Recommendation

Implement a small, layered local RAG pipeline using SQLite (stdlib) under configured `DATA_DIR`. The supplied corpus is small (tests verify 22 usable records), dependencies/build metadata are fixed, and the contract makes Qdrant optional. SQLite provides durable storage and atomic per-document transactions without a new service. Rank allowed vectors in-process; this is deliberately sized for the exercise, not a horizontal-scale design.

**Alternative:** Qdrant local mode uses the already-pinned client and vector search, but introduces local collection lifecycle/atomic publication concerns and does not solve access control by itself. Choose it only if the owner prioritizes vector-index behavior over the simpler transactional store. Do not add a dependency or external service either way.

## Proposed components

- **Proposed `access.py`:** provide one shared loader/validator for fixture group/token mappings, used by ingestion and protected-request auth; parse exactly one Bearer header; constant-time compare token candidates; produce caller groups. Load lazily for protected requests or retain a safe unavailable state: missing/malformed/unreadable mapping makes `/search` and `/answer` return a fixed internal error and makes ingestion exit safely, but must never abort app creation or make `/health` depend on identity data. Never return or log the map or token.
- **Proposed `chunking.py`:** deterministic bounded chunks over `prepare_text` output, preserving character offsets for sections. Use stable ID derived from document ID, revision, ordinal and content hash. A starting policy is paragraph/sentence-aware chunks capped near 800 characters with about 120-character overlap; tune only against supplied corpus/evaluator, keeping each prefixed embedding input under 4,000 characters.
- **Proposed `model_client.py`:** `httpx` calls to `Settings.embedding_url` / `answer_url`, bounded timeouts and retry budget, explicit status/wire validation. Map embedding response by integer index, reject booleans/coercion/non-finite or wrong-size vectors. Enforce chat’s 6,000-character content budget.
- **Proposed `storage.py`:** SQLite schema with document metadata, a canonical `document_groups` ACL relation, and chunk rows keyed by document/revision with section, text, vector, stable chunk ID, and completeness/version metadata. Join chunks to the ACL relation at read time. Missing or malformed ACL metadata fails closed. Store each document’s complete chunk set in one transaction; only replace that document after all chunks embed and validate. Preserve prior complete version on error.
- **Proposed `retrieval.py`:** authenticate upstream, load/filter ACL-allowed chunks and optional type before score/top-k; rank by vector similarity and use stable `(doc_id, revision, chunk_id)` only to break equal-score ties; return validated bounded snippets. Equal content remains separate records.
- **Proposed `answering.py`:** select authorized passages within context budget, assign call-local source IDs and keep a private mapping to retrieved chunks; validate single stopped choice and JSON quote shape; require exact quote occurrence under mapped source, then derive citations solely from mapping.
- Existing `cli.py` orchestrates offline ingestion; `app.py` composes service calls while retaining error middleware and health route.

## Proposed SQLite contract

This is a plan decision, not an existing database schema. Keep it small, normalized, versioned, and local under `DATA_DIR`:

| Table | Proposed columns and invariants |
| --- | --- |
| `schema_meta` | `version` (single active schema version). Refuse incompatible versions; never silently delete/recreate an existing store. |
| `documents` | Composite primary key `(doc_id, revision)`; `title`, `doc_type`, `source_sha256`, `chunker_version`, `embedding_model`, `ingest_fingerprint`, and `acl_sha256`. Only fully embedded/validated document revisions are visible as ready. |
| `document_groups` | `(doc_id, revision, group_name)` primary key and foreign key to `documents`; add lookup index on `(group_name, doc_id, revision)`. Canonical ACL source; rows only for manifest groups validated against fixture identity groups. `public` is an ordinary explicit group. |
| `chunks` | `chunk_id` primary key; `(doc_id, revision)` foreign key; `ordinal`, `start_offset`, `end_offset`, `section`, `text`, 512-coordinate `embedding_json`, and `chunk_sha256`; unique `(doc_id, revision, ordinal)`. The embedding model/dimension are checked before insert. |

Illustrative logical DDL (T1 should turn this into the exact schema; this is not an existing file):

```sql
CREATE TABLE schema_meta (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), version INTEGER NOT NULL);
CREATE TABLE documents (
  doc_id TEXT NOT NULL, revision INTEGER NOT NULL, title TEXT NOT NULL,
  doc_type TEXT NOT NULL CHECK (doc_type IN ('policy','runbook','faq')),
  source_sha256 TEXT NOT NULL, chunker_version TEXT NOT NULL,
  embedding_model TEXT NOT NULL, ingest_fingerprint TEXT NOT NULL,
  acl_sha256 TEXT NOT NULL,
  PRIMARY KEY (doc_id, revision)
);
CREATE TABLE document_groups (
  doc_id TEXT NOT NULL, revision INTEGER NOT NULL, group_name TEXT NOT NULL,
  PRIMARY KEY (doc_id, revision, group_name),
  FOREIGN KEY (doc_id, revision) REFERENCES documents(doc_id, revision) ON DELETE CASCADE
);
CREATE TABLE chunks (
  chunk_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, revision INTEGER NOT NULL,
  ordinal INTEGER NOT NULL, start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL,
  section TEXT NOT NULL, text TEXT NOT NULL, embedding_json TEXT NOT NULL,
  embedding_model TEXT NOT NULL, chunk_sha256 TEXT NOT NULL,
  UNIQUE (doc_id, revision, ordinal),
  FOREIGN KEY (doc_id, revision) REFERENCES documents(doc_id, revision) ON DELETE CASCADE
);
```

Enable foreign keys on every connection and validate each decoded vector has exactly 512 finite numeric coordinates before it enters `chunks`. A public document has a `document_groups` row for `public`; do not interpret an absent ACL row as public.

Offsets index `PreparedText.text`. The deterministic chunk ID includes document ID, revision, ordinal, chunker version, and content fingerprint. The ingest fingerprint covers source digest, title/type/groups, text-preparation version, all chunk parameters, the explicit no-prefix choice and input-template version, embedding model/dimension, and any other vector-producing setting. Store a canonical serialized config hash and require it to change whenever a vector-producing choice changes; then an unsafe embedding skip cannot occur. Persist vector numbers as JSON text for this small corpus; decode and validate length/finite values before scoring. `document_groups` is the canonical document-scoped ACL relation and joins to chunks through `documents`. Store a SHA-256 digest of the sorted ACL group names in `documents.acl_sha256`; recompute and compare it before returning chunks, failing closed on mismatch. This detects accidental or partial ACL-row corruption, but does not authenticate against an actor able to edit both the group rows and digest. Validate groups against the fixture identity map during ingestion. Wrap replacement of a complete document revision and all its chunk rows in one transaction; old complete rows remain until commit succeeds. The plan does not introduce a durable extracted-text staging table for the fixed text snapshot.

For unchanged documents, hash source bytes and compare the stored source/chunker/model fingerprint before running text preparation or embeddings. Skip unchanged complete documents. If the provider fails after extraction but before commit, the prepared text exists only in process memory: retrying the command rereads/re-prepares that failed document, while already complete matching documents are skipped. This trades repeated cheap UTF-8 preparation for simpler atomicity and avoids a second sensitive document-text copy. Persisted extraction checkpoints are a later extension for expensive parsers/uploads.

## Ingestion flow

```mermaid
sequenceDiagram
  participant CLI as cli.ingest
  participant M as manifest.load_manifest
  participant T as prepare_text + chunker
  participant E as model_client
  participant DB as SQLite store
  CLI->>M: load round1 records
  loop each record
    M-->>CLI: row + content bytes
    CLI->>CLI: validate groups against fixture identities
    CLI->>T: prepare text, deterministic chunks/sections
    T-->>CLI: complete candidate document
    CLI->>E: bounded embedding batches
    E-->>CLI: validate and index vectors by response index
    CLI->>DB: transactionally replace complete document
  end
  CLI-->>CLI: safe counts, skipped IDs/reasons, exit status
```

Skip invalid group/text records as specified. Structural manifest/I/O or operational failures use contract exit codes. Stop further model calls on 401. Model all chunks for a document before its transaction so a provider failure cannot publish a partial document. The service is stopped during ingestion per README; the store transaction still protects against crash/partial document writes.

## Request and answer flow

```mermaid
sequenceDiagram
  participant C as Client
  participant A as app route
  participant Auth as access resolver
  participant R as filtered retrieval
  participant E as embedding API
  participant L as answer API
  C->>A: POST /search or /answer
  A->>A: content type + strict request validation
  A->>Auth: validate bearer and resolve groups
  Auth-->>A: caller groups or 401
  A->>E: embed query
  E-->>R: validated vector (index matched)
  R->>R: ACL/type filter before score/top-k
  R-->>A: allowed deterministic results
  opt /answer and usable context
    A->>L: bounded authorized passages + call-local IDs
    L-->>A: candidate quote JSON
    A->>A: exact text/source mapping validation
  end
  A-->>C: contract response or safe fixed error
```

Authentication must precede any retrieval or model call. Validate the request before model calls; a request validation 400 is acceptable without auth ordering beyond the contract’s no retrieval/model guarantee. Filter ACL before ranking and again at context construction as a defense-in-depth invariant. Do not adjudicate conflicting sources. If both conflicting sources are present in authorized retrieval results and fit the context budget, return both exact relevant quotes/citations without selecting a winner. Do not guarantee both will be retrieved when top-k or context limits exclude one; report only supported evidence and make no claim that the conflict was resolved. No source-precedence rule exists.

### Search ranking

1. Generate one query vector via `/v1/embeddings`; validate its single indexed 512-finite-number result.
2. Ask SQLite for chunks whose parent document is public or has at least one `document_groups.group_name` in the authenticated caller’s server-derived groups. Apply optional `doc_type` in the same candidate query. Do not select top-k before ACL filtering.
3. Compute cosine similarity for these allowed vectors in process. Rank descending by score; break exact score ties by `(doc_id, revision, chunk_id)`. This first version uses vector score only; lexical reranking is optional in the contract and not needed for a clear baseline.
4. Return at most requested `top_k` distinct chunks, finite scores and excerpts <=500 characters with whitespace collapsed. Use stored offsets and the helper’s section label. Never reveal denied IDs/counts.

This full scan is practical for the tested 22 valid documents and avoids an ANN dependency/service. Measure before expanding corpus size. A larger approved corpus may require a vector index, tenant-aware index filtering, and new performance requirements.

### Answer generation

`answering.py` is a proposed internal module, not an existing one. It calls the same retrieval service as `/search`; no alternate path may bypass auth/ACL. If usable authorized context exists, select passages and build one system and one user message whose combined content (including JSON syntax) is <=6,000 characters. Assign unique call-local IDs and hold the ID-to-chunk map only for that request. The answer simulator returns up to three exact quotes. Require one completed choice with `finish_reason="stop"`, strict JSON, known call-local IDs, non-empty quotes <=500 characters, and each quote as an exact substring of the text sent for that ID. Reject any invalid quote in the whole reply; never trust model-supplied document IDs. Join valid quotes with newlines and derive citations from the mapping. If no allowed context/quotes, return `no_evidence`; answer outage or invalid output returns the specified degraded 200 shape while retaining allowed search results.

## Retry, errors, and observability

Use one bounded client policy with per-call timeout below the 10-second request ceiling and total operation budget below evaluator limits. Use `httpx` with `trust_env=False` for the local/offline model boundary. Honor `Retry-After` only when it fits budget; retry only transient status failures 429/503, not 400/401. A malformed 200 response is deliberately treated as a protocol failure and fails immediately without retry, even though the simulator can classify a `bad_response` scenario as transient; record this choice in the decisions note. Invalid embedding vectors fail ingestion without publishing that document; query embedding unavailability yields 503 `embedding_unavailable`. Answer outage/invalid output keeps authorized search results and returns the contract’s degraded 200 shape. Log only event names, IDs, counts, durations, and fixed reasons; never exception bodies, URLs containing secrets, queries, text, model output, or bearer values.

## Ingestion serialization and formats

The current interface is `ingest round1`, not an HTTP upload API. Support one ingestion process for the local store at a time; acquire a cross-platform OS advisory lock using standard-library facilities and fail fast with exit code 1 (operational failure) if another ingestion owns it. The OS releases the lock after process death; add a crash-recovery test. Sequential same-snapshot reruns are idempotent. Do not run ingest while `serve` is active, per README. There is no multi-user or cross-host writer contract.

`manifest.load_manifest` supplies bytes and `text.prepare_text` is the extraction boundary. It supports UTF-8 content and flattens Markdown/HTML-like markup; it is not a parser for PDF, DOCX, images, or arbitrary binary files. Current code has no source-file byte limit. Do not claim future formats work automatically. If uploads/formats are later approved, add an allowlisted extractor registry, format-specific parsers, explicit maximum bytes/pages/expanded archive size, per-format tests, malware/parser isolation review, and approved dependencies. Those additions are outside the fixed dependency contract.

## State and security

Keep ACL groups canonical in the `document_groups` relation and join them when reading chunks; public access is the explicit `public` group, otherwise group intersection is required. `doc_type` only narrows. Keep content as inert data; never fetch document URLs or follow instructions. Database transaction is per complete document, with stable deterministic chunk IDs and idempotent upsert/delete of that document’s old chunks. The ingest CLI creates and validates the schema; app protected routes open/validate it before data operations. A missing store is allowed so `GET /health` stays public and works without data or simulator. If storage is missing, corrupt, or incompatible, protected operations fail with the fixed safe internal envelope and never auto-delete or serve partial data. `GET /health` remains a liveness check independent of store, simulator, and identity mapping. Use a connection per operation with bounded SQLite busy timeout and WAL/read transactions for concurrent searches; ingestion remains a stopped-service workflow. No deployment topology or real identity provider is proposed because the contract excludes them.

The contract supplies only one fixed snapshot and no revision/removal lifecycle. Full-snapshot reconciliation for documents removed or newly invalid in a future snapshot is out of scope; do not leave stale records silently if that scope changes. Revisit generation-based reconciliation before adding more rounds or mutable snapshots.
