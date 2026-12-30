# Configuration and Deployment

## Local configuration

`settings.Settings` reads environment variables only; its custom source selection excludes dotenv and secret-file settings. Variables documented by `README.md` are `PORT`, `DATA_DIR`, `SIM_PORT`, `EMBED_URL`, and `EMBED_API_KEY`. The simulator separately reads `SIM_PORT`, `SIM_API_KEY`, and `SIM_FAULTS` in `sim.__main__.settings`. This document intentionally omits key values and credentials. Ports are validated as ASCII digits in range; model URLs reject embedded credentials, queries, and fragments.

The app CLI loads settings and binds Uvicorn to `127.0.0.1`; the simulator also binds loopback. `DATA_DIR` currently has no consuming application code. The simulator and service are separate local processes per the README.

## Commands documented by the repository

Use Python 3.14 and uv. `README.md` documents `uv --no-config sync --frozen`, then `uv --no-config run --frozen --no-sync sim`, `ingest round1`, and `serve`. In the current starter, ingestion exits 3 and search/answer return 501. The commands are documented here, not executed as part of this read-only onboarding.

## Deployment

No Dockerfile, compose file, CI deployment workflow, cloud infrastructure, or service manifest was found. The contract explicitly excludes deployment from the exercise. Production topology, secrets management, TLS, scaling, and operational monitoring are therefore **Unknown** and should not be inferred from loopback development behavior.
