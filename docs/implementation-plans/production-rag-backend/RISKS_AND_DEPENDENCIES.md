# Risks and Dependencies

| Risk | Level | Evidence / impact | Mitigation |
| --- | --- | --- | --- |
| Access control applied after top-k or only to response | **Critical** | Contract says filter before top-k/model context; this is the core data leakage failure. | Centralize ACL filtering in retrieval and assert again before answer context; test denied markers and identical-content docs. |
| “Production-safe” interpreted as real deployment/auth | **High** | Contract explicitly excludes deployment and real authentication and uses local fixture identities. | Keep this plan in contract scope; require separate product/security scope for real users, identity provider, TLS, ops, and deployment. |
| Partial index exposed on ingest crash/provider failure | **High** | Contract forbids half-embedded docs and asks preserve previous complete index or publish only complete docs. | Stage complete document in memory and commit per-doc transaction; rollback on failure; test process/storage failure. |
| SQLite full-scan ranking does not scale | **Medium** | Chosen for fixed small local snapshot and no new dependency; no scale target exists. | Record corpus-size constraint; measure 22 valid docs. Revisit store/ranking only if scope adds scale or latency targets. |
| No source file byte limit or general parser | **Medium** | Contract has fixed text input; `manifest.load_manifest` reads all bytes and the contract defines only chunk/model character limits. | Keep supplied snapshot bounded by repository input. Before uploads, define byte/page/archive limits, parser allowlist, dependency policy, and resource isolation. |
| Fixture identity loading path/packaging unclear | **Medium** | `identities.json` is root fixture; Settings has no path field. | Confirm loader location in T1; preserve test runner import behavior; fail protected requests and ingestion closed on unreadable/malformed mapping while keeping `/health` independent; test no partial/anonymous access. |
| Arbitrary event text leaks private data | **High** | `JsonFormatter` serializes `record.getMessage()` directly. | Use fixed event names and structured safe fields; never log exception bodies or provider responses; canary-test logs. |
| Model output is malformed or manipulates context | **High** | Simulator deliberately emits invalid quote/source/JSON cases; document instructions are inert input. | Treat output as untrusted; strict schema and exact source-scoped quote validation; reject whole invalid response. |
| Retry loops violate evaluator budget or amplify outage | **High** | Contract limits API/ingestion time and says no retry unchanged 400/401; persistent outage flags remain failing. | One explicit total deadline; honor Retry-After only if it fits; stop on auth/schema errors; test exhaustion. |
| Nondeterministic chunks/ranking break persistence checks | **Medium** | Evaluator compares selected tuples across restart/re-ingest; stable IDs required. | Freeze chunk algorithm/config and stable ID seed; deterministic tie-break; regression compare identities. |
| Schema evolution corrupts local store | **Medium** | No database schema exists today; a new schema is planned. | Include schema version and safe compatibility check; do not auto-delete unknown/corrupt store; document recovery/manual rebuild. |
| Conflicting sources produce a misleading answer | **High** | Contract asks candidate to choose disagreement behavior but supplies no precedence rule. | Recommended return both relevant exact quotes/citations without adjudication; record and test decision in T1. |
| Public fixture credentials mistaken for production auth | **High** | README calls them fixture credentials; real auth is out of scope. | Keep fixture mapping local, never log values, explicitly label non-production; block deployment claim. |
| Multi-user upload or tenant ACL assumptions leak across users | **High (later scope)** | No upload endpoint, tenant/user ownership schema, or real identity provider exists. | Do not accept client-supplied group claims in this core. A later scope must establish trusted principal/tenant mapping, default-private ownership, explicit ACL grant rules, quotas, audit, and tests before uploads. |

## Dependencies

- Existing pinned Python 3.14/uv environment, FastAPI/Pydantic/httpx, pytest/Ruff/basedpyright. Do not alter metadata or install anything.
- Existing fixture identity/group map, `round1` manifest/data, model simulator and fault controls, evaluator/questions.
- Owner decision on local storage and conflict policy; plan recommends SQLite/per-document atomicity and non-adjudicating conflicting quotes.
- `DATA_DIR`, `Settings.embedding_url`, and `Settings.answer_url` already exist. No cloud, auth provider, queue, cache, or deployment integration is available or planned.

## Rollback and release boundary

For this local exercise, preserve a prior document’s committed rows when new embedding/upsert fails and stop the service before ingestion. If a schema incompatibility is detected, fail safely and preserve the store for manual inspection; do not destructively reset it. Deployment rollback, migrations on a live shared database, and real production incident response are **out of scope** and need a separate design.
