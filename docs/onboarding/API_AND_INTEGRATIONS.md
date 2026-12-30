# API and Integrations

## Implemented application API

| Route | Current behavior | Evidence |
| --- | --- | --- |
| `GET /health` | Public 200 JSON health response | `app.create_app`, `tests/test_health.py` |
| `POST /search` | Request model is declared; route returns safe 501 | `app.search` |
| `POST /answer` | Request model is declared; route returns safe 501 | `app.answer` |

`models.SearchRequest` is strict, rejects extra fields and non-coercible types, limits query length and top-k, and requires optional `doc_type` to be omitted rather than null. `app.install_error_handlers` defines stable error envelopes for validation, media type, HTTP errors, and uncaught exceptions.

## Contract target (not current behavior)

`CONTRACT.md` specifies bearer-authenticated POST endpoints, group-based pre-retrieval filtering, simulator embeddings, validated answer quotes, and safe degradation. These are requirements, not working integrations. Do not describe the fixture token map or copy credentials into documentation.

## Simulator API

The local simulator exposes `POST /v1/embeddings` and `POST /v1/chat/completions`, plus unauthenticated loopback-only test controls under `/sim/*`. See [`sim/README.md`](../../sim/README.md) for exact wires and fault behavior. `sim.server.Handler` performs bearer/schema checks; `sim.protocol` validates model payloads; `sim.vectors` builds lexical hash vectors. The app currently makes no calls to either model route.

## Other integrations

No external production API, message broker, cache, or database integration is implemented. `httpx` and `qdrant-client` are declared dependencies; only the former is used by the evaluation harness, while no Qdrant application usage was found.
