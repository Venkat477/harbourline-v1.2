# Testing Guide

## Framework and commands

Tests use pytest, configured in `pyproject.toml` with `tests/` as the test root and `-ra` reporting. The README documents:

```sh
uv --no-config run --frozen --no-sync test -q
uv --no-config run --frozen --no-sync check
uv --no-config run --frozen --no-sync evaluate
```

`check` invokes Ruff format check, Ruff lint, and basedpyright through `tooling.check`. `evaluate` starts temporary processes/storage and writes a report under `submission/`; it is not a read-only command. None of these commands was run during onboarding.

## Existing coverage

- `test_health.py`: public health response.
- `test_text.py`: heading offsets, markup flattening, invalid/empty text, inert instructions, identifiers.
- `test_inputs.py`: snapshot/question consistency, invalid fixture records, duplicate contents/permissions, public documents.
- `test_simulator.py`: embedding/chat wires and transient fault retry behavior, using `tests/conftest.py` and `sim.testing`.

## Gaps

There are no tests for app authentication, search ranking, access filtering, answer citation validation, ingestion, storage restart behavior, or app/model interactions. Those capabilities are also visibly stubbed in source, so gaps are not inferred from missing tests alone. No coverage threshold is configured in `pyproject.toml`.
