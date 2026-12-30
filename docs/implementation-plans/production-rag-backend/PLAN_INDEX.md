# Production RAG Backend Plan

**Status: Ready for implementation within the repository contract; not a production deployment plan.** The repository contract explicitly excludes deployment and real authentication. This plan treats “production-safe” as safe request handling, authorization, indexing, model-boundary validation, durability, and failure behavior for the supplied local service. The requested uploads, future file formats, and multi-user ingestion questions are addressed as deferred scope in [requirement analysis](REQUIREMENT_ANALYSIS.md); they are not smuggled into the fixed-input implementation. Real identity infrastructure, service hardening, and deployment require a separately approved scope.

## Documents

1. [Requirement analysis](REQUIREMENT_ANALYSIS.md)
2. [Existing implementation](EXISTING_IMPLEMENTATION.md)
3. [Impact analysis](IMPACT_ANALYSIS.md)
4. [Solution design](SOLUTION_DESIGN.md)
5. [Edge cases and failures](EDGE_CASES_AND_FAILURES.md)
6. [Implementation tasks](IMPLEMENTATION_TASKS.md)
7. [Test strategy](TEST_STRATEGY.md)
8. [Risks and dependencies](RISKS_AND_DEPENDENCIES.md)
9. [Consolidated implementation plan](IMPLEMENTATION_PLAN.md)

## Recommendation

Implement the complete contract flow: validated ingestion into a durable local SQLite index, deterministic chunking and embedding, authenticated group-filtered retrieval, and exact quote validation for answers. Keep the existing HTTP envelopes and public health behavior. Use the supplied simulator and evaluator as integration evidence. Do not add dependencies or alter supplied build metadata.

The plan uses proposed module names where the repository has no implementation yet; those are design suggestions, not existing paths. The answer behavior for conflicting authorized sources is a recommendation that should be recorded in the decisions note. If “production-safe” means deployment to a real environment with real authentication, this plan is not sufficient and requires a separate scope before implementation.

## Completion gates

- All contract behaviors map to tasks and acceptance tests.
- Denied documents never reach top-k output or answer-model context.
- Ingestion is deterministic, durable, re-ingest-safe, and publishes no partial document.
- API/model outputs are strictly validated; errors and logs do not reveal user or document text.
- `test`, `check`, and the visible `evaluate` run succeed within the documented limits.

Source evidence: `CONTRACT.md`; `README.md`; `src/harbourline_search/{app,cli,models,settings,manifest,text,logging,tooling}.py`; `sim/README.md`; `tests/`.
