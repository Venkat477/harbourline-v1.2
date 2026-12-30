# Consolidated Implementation Plan

## Scope and recommendation

Implement the requirements in `CONTRACT.md`: persistent ingestion, fixture bearer auth, pre-top-k ACL-filtered search, and quote-backed answers through the supplied simulator. The minimal recommended design is deterministic chunking, `httpx` model adapters, a local transactional SQLite store, and shared access-aware retrieval. This satisfies the repository constraints without new packages/services. It is not a deployment-ready production architecture because the contract excludes real authentication and deployment.

## Execution sequence

```mermaid
flowchart LR
  A[T1 decisions and interfaces] --> B[T2 storage]
  A --> C[T3 chunking]
  A --> D[T4 model client]
  A --> E[T5 auth]
  B --> F[T6 ingestion]
  C --> F
  D --> F
  E --> F
  B --> G[T7 filtered search]
  D --> G
  E --> G
  G --> H[T8 quote-backed answer]
  H --> I[T9 reliability and logging]
  I --> J[T10 tests and evaluation]
  J --> K[T11 local handover]
```

1. **Prepare:** T1 record storage/schema, chunking, conflicting-source, retry, and corruption policies. Resolve the deployment-scope boundary if actual production deployment is intended.
2. **Core:** T2 persistent store, T3 deterministic chunks, T4 bounded model client, T5 shared fixture identity loading/auth. These can proceed in parallel once their interfaces are agreed.
3. **Integration:** T6 ingestion depends on T2–T5. T7 search depends on T2/T4/T5. T8 answer depends on T7/T4.
4. **Reliability:** T9 normalize failure paths, timeouts/retries, and safe logs.
5. **Testing:** T10 focused unit/API/integration/regression/security tests, then full checks and evaluator scenarios.
6. **Verification:** T11 confirm README workflow and handover decisions. Deployment is not part of this contract.

## Completion definition

Every acceptance criterion in `REQUIREMENT_ANALYSIS.md` is met; no forbidden document reaches top-k or model context; per-document ingestion is complete-or-rollback and idempotent; API and model payloads obey the contract; liveness remains independent from store/model/identity availability while protected operations fail closed; failures remain bounded and safe; existing tests/checks and clean evaluation pass; and implementation decisions and limitations are recorded. A passing evaluator alone is not sufficient evidence for access safety: manually confirm control observations and inspect the authorization/context code path.

## Readiness

**Ready to implement within the take-home contract**, after T1 records the recommended SQLite/chunk/conflict/retry choices. **Not ready to claim production deployment readiness.** If the goal requires real identity, internet-facing service, deployment, SLOs, or large-scale retrieval, clarify those requirements and authorize a broader architecture before coding. See [tasks](IMPLEMENTATION_TASKS.md), [tests](TEST_STRATEGY.md), and [risks](RISKS_AND_DEPENDENCIES.md).

## Explicitly deferred

This core does not add upload endpoints, PDF/Office/image extraction, document byte quotas, user/tenant ownership, concurrent upload workers, durable extraction checkpoints, or a real identity provider. If those capabilities become requirements, plan them separately around authenticated principal/tenant identity, default-private ownership, explicit ACL grants, allowlisted parsers, size/resource limits, resumable idempotent jobs, and a controlled publication lifecycle. The current contract does not authorize or define those decisions.
