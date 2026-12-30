# Data Model

## Supplied snapshot

`data/round1/manifest.jsonl` contains document metadata with `doc_id`, revision, title, `doc_type`, groups, relative path, and tombstone flag. `manifest.ManifestRow` models these fields; `load_manifest` validates JSON rows, rejects unsafe paths, and yields `ManifestDocument(row, content)`. The test fixture confirms 27 records and checks invalid groups/text separately. Documents are text fixtures under `data/round1/documents/`.

`identities.json` provides fixture group/token mappings used by tests and evaluator. It is sensitive fixture material for documentation purposes: values are not reproduced here. Do not log or copy token values.

## Prepared text and API models

`text.PreparedText` contains normalized text and heading offsets; `section_at(offset)` resolves the nearest prior heading. Search, response, and citation shapes are declared in `models.py`. These are in-memory schemas, not persisted records.

## Persistence status

No database schema, migration, repository abstraction, chunk entity, vector-store adapter, or persistence implementation was found. `DATA_DIR` is a setting and Qdrant is listed in `pyproject.toml`, but current application code does not use either to store data. Restart durability, chunk identity, and re-ingestion behavior remain unimplemented requirements in `CONTRACT.md`.
