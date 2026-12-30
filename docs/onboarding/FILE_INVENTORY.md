# File Inventory

## Application (`src/harbourline_search/`)

| File | Purpose | Inspection |
| --- | --- | --- |
| `app.py` | FastAPI middleware, safe errors, routes | Read |
| `cli.py` | serve/ingest command entry points | Read |
| `settings.py` | environment-only settings and validation | Read |
| `models.py` | strict request/response types | Read |
| `manifest.py` | JSONL manifest and contained document loading | Read |
| `text.py` | decode/flatten text and heading offsets | Read |
| `logging.py` | JSON formatter and logger configuration | Read |
| `tooling.py` | test/check/fix wrappers | Read |
| `__init__.py` | package marker | Read |

## Other code and tests

| Area | Files | Inspection |
| --- | --- | --- |
| Simulator | `sim/__main__.py`, `server.py`, `protocol.py`, `state.py`, `vectors.py`, `testing.py`, `README.md`, `__init__.py` | Source inspected; protocol docs reviewed |
| Evaluator | `evaluation/runner.py`, `__init__.py` | Entry points and major functions inventoried; not line-by-line audited |
| Tests | `tests/conftest.py`, `test_health.py`, `test_inputs.py`, `test_simulator.py`, `test_text.py` | Read |
| Fixtures | `data/round1/manifest.jsonl`, `data/round1/documents/*`, `questions.json`, `identities.json` | Paths and manifest/test references reviewed; document bodies and identity values not inventoried |

## Guidance and metadata

Read `AGENTS.md` (already untracked before onboarding; preserved), `README.md`, `CONTRACT.md`, `pyproject.toml`, `.editorconfig`, `.gitignore`, and `submission/decisions.md`. `uv.lock` was identified but not inspected line by line. `.git`, `.venv`, caches, `harbourline_search.egg-info`, and generated/build paths were excluded. No deployment manifests were found.
