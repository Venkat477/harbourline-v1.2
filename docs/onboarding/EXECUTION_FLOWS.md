# Execution Flows

## Current application requests

```mermaid
sequenceDiagram
  participant C as Client
  participant M as FastAPI middleware
  participant R as Route
  C->>M: GET /health
  M->>R: Dispatch
  R-->>C: 200 {status: ok}
  C->>M: POST /search or /answer
  M->>M: Check application/json
  M->>R: Pydantic request validation
  R-->>C: 501 not_implemented
```

`app.safe_boundary` rejects unsupported content types on the two POST paths, catches unhandled exceptions as safe 500s, and uses registered handlers for validation and HTTP errors. Both route functions currently return 501 immediately. They do not authenticate, retrieve, filter, call a model, or produce citations.

## Ingestion command

`cli.main` dispatches to `ingest`; `cli.ingest` accepts only `round1`, loads settings, then prints a fixed “not implemented” message and returns 3. It does not invoke `manifest.load_manifest`, `text.prepare_text`, or any storage/model client.

## Simulator request

```mermaid
sequenceDiagram
  participant Client
  participant Handler as sim.server.Handler
  participant State as sim.state.State
  participant Protocol as sim.protocol
  participant Vector as sim.vectors
  Client->>Handler: Model HTTP request
  Handler->>Handler: Route, body, bearer and schema checks
  Handler->>State: Record request / choose configured fault
  Handler->>Protocol: Validate/format response
  Protocol->>Vector: Tokenize and hash embedding input
  Handler-->>Client: JSON model response or fault
```

Answer behavior is deterministic extraction from supplied passages. Fault controls are simulator-only. The evaluator coordinates process startup, calls routes/scenarios, and writes measurement output; see `evaluation.runner.evaluate` and `README.md` “Measure and check”. No app-to-simulator request flow exists yet.
