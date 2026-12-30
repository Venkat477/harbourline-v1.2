# Project Overview

## Purpose

**Verified:** Harbourline Search is a Python take-home starter for an internal assistant that is intended to ingest documents, apply group-based access control, search them, and return quote-backed answers. The product requirements are in [`CONTRACT.md`](../../CONTRACT.md); the operational recipes are in [`README.md`](../../README.md).

The repository is deliberately incomplete. `src/harbourline_search/app.py` returns `501 not_implemented` for both POST endpoints, and `src/harbourline_search/cli.py` exits with code 3 for ingestion. The working behavior is currently limited to health, configuration/error boundaries, document-manifest and text helpers, a local model simulator, and an evaluation harness.

## Capabilities present

- FastAPI app exposes public `GET /health` with an `ok` response.
- Strict Pydantic request/response types and safe error envelopes are defined.
- Manifest loading checks paths and yields document bytes; text preparation flattens markup and tracks headings.
- A local HTTP simulator provides deterministic lexical embeddings, extractive quotes, fault injection, and test controls.
- Pytest fixtures cover helper inputs, health, and simulator protocol behavior.

## Intended workflow

The contract describes a local flow: start the simulator, ingest `round1` while the app is stopped, then run the service and exercise `/search` or `/answer`. The evaluator is intended to run repeatable retrieval and control scenarios in temporary processes/storage. Because ingestion and POST handlers are stubs, the intended flow does not currently complete successfully.

## Users and boundaries

The fictional users are internal assistant callers with fixture-defined groups. The contract explicitly excludes UI, deployment, real authentication, model downloads, agents, and multi-round revisions. Fixture credentials are not reproduced here. No production usage or deployment is evidenced.
