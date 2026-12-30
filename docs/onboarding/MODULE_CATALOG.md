# Module Catalog

Status below describes checked-in code, not the contract’s intended final behavior.

| Module | Entry points and responsibility | Dependencies / status |
| --- | --- | --- |
| `src/harbourline_search/app.py` | `create_app`, `install_error_handlers`, `error_response`; health and POST routes | FastAPI and models; health/boundary implemented, search and answer scaffolded as 501. |
| `models.py` | `StrictModel`, `SearchRequest`, `SearchResult`, `SearchResponse`, `AnswerResponse`, error/citation models | Pydantic; schema definitions implemented, not evidence of route behavior. |
| `settings.py` | `Settings`, URL properties, validators, `load_settings` | Pydantic Settings; environment-only settings validation implemented. |
| `cli.py` | `serve`, `ingest`, `main` | app, settings, logging, Uvicorn; serving entry point exists, ingestion scaffold exits 3. |
| `manifest.py` | `ManifestRow`, `ManifestDocument`, `load_manifest` | Pydantic, filesystem; manifest/path loading implemented. |
| `text.py` | `PreparedText`, `_PlainHTML`, `prepare_text` | Python HTML parser and regex; decoding/flattening/headings implemented. |
| `logging.py` | `JsonFormatter`, `configure_logging` | stdlib logging/JSON; configured structured logging implemented. |
| `tooling.py` | `_run`, `test`, `check`, `fix` | subprocess and Python module runner; developer command wrappers implemented. |
| `sim/` | `__main__.main`, `server.Handler`, protocol validators/completion, `State`, `vectors.embed`, `testing.running_simulator` | stdlib; local simulator and fixture implemented. Controls are test-only. |
| `evaluation/runner.py` | `evaluate`, `measure`, `validate_questions`, `main` | subprocess, temporary dirs, httpx; evaluation harness implemented. It writes a report when run. |

## Interactions and data

`cli.serve` creates the FastAPI app and loads settings. `app.py` uses models for validation/output shapes. Manifest and text helpers are currently standalone: no ingestion path calls them. The simulator accepts model requests; no current app route calls it. `evaluation.runner` coordinates candidate and simulator processes and checks transport, retrieval, controls, persistence/re-ingestion observations, and logs.

Tests and evidence by module are listed in [Testing Guide](TESTING_GUIDE.md). There are no background workers, broker consumers, repository classes, or implemented persistence modules in the inspected source.
