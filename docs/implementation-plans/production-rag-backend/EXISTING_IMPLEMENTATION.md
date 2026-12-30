# Existing Implementation

Onboarding documents were consulted first; facts below were checked against source and tests. The onboarding index notes its evaluator review was structural, so this plan verifies only the relevant evaluator contract and source entry points.

## Current request path

`src/harbourline_search/app.py:create_app` registers public `/health`, `/search`, and `/answer`. `install_error_handlers` checks JSON content type for POSTs, maps Pydantic validation to a safe 400, maps HTTP errors, and catches other exceptions as fixed 500. Both POST handlers currently return 501. There is no auth, retrieval, or model call. `models.py` already declares strict `SearchRequest`, `SearchResult`, `SearchResponse`, `AnswerResponse`, `Citation`, and error models.

`cli.py:serve` loads `settings.py`, configures logging, and runs Uvicorn on loopback. `cli.py:ingest` accepts only `round1`, loads settings, then returns 3 without reading input. `Settings` reads environment variables only and already supplies URL properties for embedding and chat routes.

## Reusable input and model boundary

`manifest.py:load_manifest` reads strict JSONL rows, rejects unsafe paths, and yields bytes. `text.py:prepare_text` decodes UTF-8, removes markup, and returns normalized text plus heading positions; tests cover invalid/empty content and inert document instructions. `identities.json` is the fixture group/token map; its values must remain private in logs and generated docs.

`sim/` implements local embeddings, chat extraction, strict wires and fault controls. `sim/README.md` requires index-based mapping of reversed embedding responses, finite 512-number vectors, exact quoted source text, and bounded inputs. Its controls are test-only. `tests/conftest.py` exposes a free-port simulator fixture.

## Existing verification and limits

`tests/test_health.py`, `test_text.py`, `test_inputs.py`, and `test_simulator.py` cover health, helper/snapshot behavior, and simulator wires/faults. They do not cover service auth/search/answer/ingestion because those paths are not implemented. `evaluation/runner.py` runs the candidate CLI/service, retrieval questions, controls, restart/re-ingestion, and log canaries. `README.md` documents command limits and output location. `tooling.py` wraps pytest, Ruff, and basedpyright through `sys.executable`.

No persistence layer or app-side Qdrant use exists. Qdrant appears only in `pyproject.toml`; `DATA_DIR` is declared in `settings.py` but currently unused.
