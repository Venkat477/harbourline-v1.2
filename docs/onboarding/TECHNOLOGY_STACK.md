# Technology Stack

## Runtime and dependencies

**Verified from `pyproject.toml`:** Python `>=3.14,<3.15`, managed with uv `>=0.12.0`. Runtime dependencies are FastAPI, Uvicorn, Pydantic, pydantic-settings, httpx, and qdrant-client, all pinned in project metadata and lockfile. The application uses FastAPI/Pydantic; simulator code uses Python standard-library HTTP/server, threading, hashing, and JSON facilities. `evaluation.runner` uses httpx and subprocesses.

Development dependencies: pytest, Ruff, basedpyright, and httpx2. Ruff targets Python 3.14, line length 100, and configured import/correctness/modernization rules. basedpyright is in standard type-checking mode. `.editorconfig` specifies UTF-8, LF, spaces, and four-space indentation.

## Architecture and storage

The current service is a synchronous FastAPI app. The simulator is a separate threaded HTTP server. The evaluation harness launches processes and uses temporary storage. **No application persistence implementation was found.** `DATA_DIR` exists in settings and Qdrant is declared as a dependency, but neither is used by current app code. Do not assume a vector database architecture from that dependency alone.

## Infrastructure

No container, cloud, orchestration, CI, or deployment manifests were found in the meaningful repository inventory. The README documents local macOS arm64, Windows x86_64, and Linux x86_64/aarch64 usage. Reviewers are described by the contract as running a fixed Linux environment; this is contract context, not a checked-in deployment setup.
