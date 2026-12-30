# Architecture

## Current shape

**Verified:** This is a single Python project with three top-level packages: `harbourline_search` (application/helpers), `sim` (standalone local model simulator), and `evaluation` (test harness). There is no implemented service-to-service application pipeline yet. `qdrant-client` appears in project dependencies, but no application source imports or calls Qdrant.

```mermaid
flowchart LR
  CLI[cli.py] --> App[FastAPI app.py]
  App --> Models[models.py]
  CLI --> Settings[settings.py]
  CLI --> Logs[logging.py]
  Helpers[manifest.py + text.py] -. intended ingestion inputs .-> App
  Eval[evaluation.runner] --> Candidate[Candidate CLI / HTTP app]
  Eval --> Simulator[sim package]
  Tests[pytest tests] --> Helpers
  Tests --> Simulator
  Tests --> App
```

The dotted helper relationship is an intended use described by `CONTRACT.md`; current `cli.ingest` does not call those helpers. Current app endpoints do not call the simulator.

## Component dependencies

```mermaid
flowchart TD
  cli --> app
  cli --> settings
  cli --> logging
  app --> models
  manifest --> models
  sim_server[sim.server] --> sim_protocol[sim.protocol]
  sim_server --> sim_state[sim.state]
  sim_protocol --> sim_vectors[sim.vectors]
  sim_main[sim.__main__] --> sim_server
  sim_testing[sim.testing] --> sim_server
  evaluator[evaluation.runner] --> sim_entry[sim entry point]
  evaluator --> app_entry[application entry points]
```

## Runtime boundary

The application entry point uses Uvicorn bound to loopback (`cli.serve`). The simulator uses the standard-library threaded HTTP server, also bound to loopback. The evaluator coordinates candidate and simulator processes and makes HTTP requests. No database, broker, cache, worker, deployment layer, or application DI container is present in the inspected source. The eventual persistence/search/answer architecture remains unspecified beyond `CONTRACT.md`.
