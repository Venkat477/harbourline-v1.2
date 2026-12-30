# Repository Guidelines

## Project Structure

Application code lives in `src/harbourline_search/`; the local model simulator is in `sim/`, and the evaluator is in `evaluation/`. Pytest tests are under `tests/`. `data/round1/` contains the supplied manifest and document fixtures. Read `CONTRACT.md` before changing behavior; it defines the required API and operational semantics. `README.md` documents setup and workflows.

## Development Commands

Use Python 3.14 and uv (the lockfile and package metadata are fixed). From the repository root:

```sh
uv --no-config sync --frozen
uv --no-config run --frozen --no-sync test -q
uv --no-config run --frozen --no-sync check
uv --no-config run --frozen --no-sync evaluate
```

`test` runs pytest, `check` runs Ruff formatting/lint checks and basedpyright, and `evaluate` runs the retrieval/control evaluation. Start the local model with `uv --no-config run --frozen --no-sync sim`; run `ingest round1` and `serve` as described in `README.md`. Do not add dependencies or alter the supplied lock/build metadata.

## Coding Style

Follow `.editorconfig`: UTF-8, LF endings, four spaces, and a final newline. Ruff targets Python 3.14, uses a 100-character line limit, and checks imports plus the configured correctness and modernization rules. Keep application changes under `src/harbourline_search/`; use descriptive `snake_case` names for Python modules, functions, and variables, and `PascalCase` for classes. Keep simulator and evaluator behavior aligned with their documented protocol.

## Testing

Add or update pytest cases in `tests/` using the existing `test_*.py` naming pattern. Cover normal behavior, malformed inputs, access boundaries, and relevant simulator faults when changing those areas. Run the focused test file during development, then the full `test` and `check` commands above. Use `sys.executable` for test subprocesses; tests must not invoke nested uv commands or download packages.

## Commits and Pull Requests

The available Git history contains only the `Untouched starter` commit, so it does not establish a message convention. Use a short imperative subject (for example, `Validate search response citations`). A pull request should summarize behavior changes, link the relevant issue or contract section, and report tests/checks run. Include request/response examples for API changes and evaluation output for retrieval changes.

## Security and Configuration

Treat documents and model output as untrusted input. Never log queries, document/model text, request bodies, or tokens. Read settings from the documented environment variables; do not add `.env` or secret-file loading. Keep authorization and access filtering consistent with `CONTRACT.md`.
