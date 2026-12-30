# Onboarding Index

This guide describes the repository as inspected on 2026-12-30. The working tree already contained an untracked root `AGENTS.md`; it was not modified. **Verified** claims are supported by source or tests, **Inferred** claims follow from those facts, and **Unknown** marks gaps.

## Start here

1. [Project overview](PROJECT_OVERVIEW.md)
2. [Architecture](ARCHITECTURE.md)
3. [Module catalog](MODULE_CATALOG.md)
4. [Implementation status](IMPLEMENTATION_STATUS.md)
5. [Onboarding guide](ONBOARDING_GUIDE.md)

## Reference documents

- [Directory structure](DIRECTORY_STRUCTURE.md)
- [Technology stack](TECHNOLOGY_STACK.md)
- [Execution flows](EXECUTION_FLOWS.md)
- [API and integrations](API_AND_INTEGRATIONS.md)
- [Data model](DATA_MODEL.md)
- [Configuration and deployment](CONFIGURATION_AND_DEPLOYMENT.md)
- [Testing guide](TESTING_GUIDE.md)
- [Technical debt and risks](TECHNICAL_DEBT_AND_RISKS.md)
- [File inventory](FILE_INVENTORY.md)
- [Open questions](OPEN_QUESTIONS.md)

## Coverage report

Inspected the application package, simulator, evaluator structure and entry points, all test files, project metadata, repository guidance, contract, READMEs, settings, and fixture inventory. The app has eight substantive modules, with `__init__.py` as package marker; `sim/` and `evaluation/` are separate top-level packages. The supplied snapshot has 27 manifest records; tests verify 22 usable records after invalid-record checks.

Excluded `.git/`, `.venv/`, caches, build/egg-info outputs, full lockfile internals, and individual document bodies. `identities.json` was identified as fixture authorization data; its values are intentionally not reproduced. Evaluator internals were reviewed at entry-point/function level and through repository documentation, not audited line by line. There are no discovered deployment manifests or database schemas to inspect. These limits are reflected in the relevant pages.
