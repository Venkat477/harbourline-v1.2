# Onboarding Guide

## Suggested reading order

1. Read [`CONTRACT.md`](../../CONTRACT.md) for the target behavior and scope boundaries.
2. Read [`README.md`](../../README.md) for environment and local workflows; note that the current starter is unfinished.
3. Read `pyproject.toml`, then `models.py` and `settings.py` to understand dependencies, request schemas, and safe configuration.
4. Read `manifest.py` and `text.py` for the supplied document helpers and their tested guarantees.
5. Read `app.py` and `cli.py` to see the actual request/CLI entry points and placeholders.
6. Read `sim/README.md`, then `sim/server.py`, `protocol.py`, `state.py`, and `vectors.py` for the local model boundary.
7. Read `tests/` to see verified fixtures and behavior, then `evaluation/runner.py` to understand measurement and controls.

## Running and debugging

The documented environment is Python 3.14 with uv. Setup and command examples are in README sections “Preflight and installation,” “Run,” and “Measure and check.” The simulator can be run independently; its test fixture is `sim.testing.running_simulator`. The evaluator uses temporary process/storage orchestration and writes an output file. It was not run for this onboarding because it changes local files and starts processes.

In the current repository, expect health to return 200, `/search` and `/answer` to return 501, and `ingest round1` to exit 3. This is verified by `app.py` and `cli.py`, not a runtime test performed here.

## Safely extending

Treat fixture documents and model output as untrusted. Follow `CONTRACT.md` for access filtering, strict model validation, safe error responses, and logging limits. Preserve supplied dependency/build metadata and entry points. Before implementing a module, inspect its contract and tests; do not treat schema declarations as proof that an endpoint works.

## First three modules

Study `models.py` first (shared API data contracts), `app.py` second (HTTP boundary and current route stubs), and `manifest.py`/`text.py` third (existing ingestion helpers). Then follow the contract into `cli.py` and the simulator boundary.
