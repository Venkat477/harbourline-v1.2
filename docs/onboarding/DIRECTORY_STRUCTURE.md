# Directory Structure

```text
src/harbourline_search/  FastAPI app, CLI, settings, schemas, helpers, logging, tooling
sim/                     Local deterministic model server, protocol, state and test fixture
evaluation/              Evaluation runner and scenario reporting
tests/                   Pytest coverage for health, fixtures/helpers and simulator
data/round1/             JSONL manifest and document fixtures
submission/              Candidate handover material and AI-session history directory
docs/onboarding/         This generated onboarding set
```

## Important files

- `src/harbourline_search/app.py`: app creation, media type and exception boundary, health/search/answer routes.
- `src/harbourline_search/cli.py`: `serve`, `ingest`, and command dispatcher.
- `src/harbourline_search/models.py`: strict request, response, citation, and error models.
- `src/harbourline_search/manifest.py`, `text.py`: supplied ingestion helpers.
- `sim/server.py`, `protocol.py`, `state.py`, `vectors.py`: simulator HTTP handling, validation/model behavior, controls, and lexical vectors.
- `evaluation/runner.py`: local process orchestration, measurement, controls, and output writing.
- `CONTRACT.md`: behavioral requirements; `README.md`: setup and run guide; `pyproject.toml` / `uv.lock`: package and dependency metadata.

`.gitignore` excludes local virtual environments, caches, `.store`, evaluation temporary data, build outputs, and `.env`. These generated or local paths are omitted from the source inventory. No separate infrastructure or deployment directory was found.
