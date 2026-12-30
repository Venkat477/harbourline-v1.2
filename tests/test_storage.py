import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from harbourline_search.storage import (
    Chunk,
    Document,
    DocumentStore,
    InvalidDocument,
    StoreUnavailable,
)


def _document(revision: int = 1, *, doc_id: str = "policy-a") -> Document:
    return Document(
        doc_id=doc_id,
        revision=revision,
        title="Policy A",
        doc_type="policy",
        source_sha256=f"source-{revision}",
        chunker_version="chunk-v1",
        embedding_model="embed-v1",
        ingest_fingerprint=f"fingerprint-{revision}",
    )


def _chunk(chunk_id: str = "chunk-a", *, ordinal: int = 0) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        ordinal=ordinal,
        start_offset=0,
        end_offset=12,
        section="Overview",
        text="Policy text.",
        embedding=(0.0,) * 512,
        chunk_sha256=f"hash-{chunk_id}",
    )


def test_initialize_validates_and_restart_preserves_complete_document(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path / "store")
    store.initialize()
    store.replace_document(_document(), ["public", "ops"], [_chunk()])

    reopened = DocumentStore(tmp_path / "store")
    reopened.validate()
    rows = reopened.accessible_chunks(["public"])

    assert len(rows) == 1
    assert rows[0].document == _document()
    assert rows[0].groups == ("ops", "public")
    assert len(rows[0].chunk.embedding) == 512


def test_initialize_restores_wal_mode_for_existing_store(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    with sqlite3.connect(store.path) as connection:
        connection.execute("PRAGMA journal_mode = DELETE")
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "delete"

    store.initialize()

    with sqlite3.connect(store.path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_initialize_rejects_existing_foreign_key_corruption(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["public"], [_chunk()])
    with sqlite3.connect(store.path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DELETE FROM documents WHERE doc_id = 'policy-a'")

    with pytest.raises(StoreUnavailable):
        store.initialize()


def test_replace_document_is_idempotent_and_replaces_old_revision(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["ops"], [_chunk()])
    store.replace_document(_document(), ["ops"], [_chunk()])

    assert len(store.accessible_chunks(["ops"])) == 1

    store.replace_document(_document(2), ["finance"], [_chunk("chunk-b")])
    rows = store.accessible_chunks(["finance"])
    assert len(rows) == 1
    assert rows[0].document.revision == 2
    assert store.accessible_chunks(["ops"]) == ()


def test_complete_document_lookup_checks_acl_vectors_and_fingerprint(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    document = _document()
    store.replace_document(document, ["ops"], [_chunk()])

    assert store.get_complete_document("policy-a", 1) == document
    assert store.get_complete_document("missing", 1) is None

    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE chunks SET embedding_json = ? WHERE chunk_id = 'chunk-a'",
            ("[]",),
        )
    with pytest.raises(StoreUnavailable):
        store.get_complete_document("policy-a", 1)


def test_failed_transaction_keeps_prior_complete_revision(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["ops"], [_chunk()])
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            """CREATE TRIGGER reject_chunk BEFORE INSERT ON chunks
               BEGIN SELECT RAISE(ABORT, 'injected storage failure'); END"""
        )

    with pytest.raises(StoreUnavailable):
        store.replace_document(_document(2), ["finance"], [_chunk("chunk-b")])

    rows = store.accessible_chunks(["ops"])
    assert len(rows) == 1
    assert rows[0].document.revision == 1
    assert store.accessible_chunks(["finance"]) == ()


def test_concurrent_reads_see_committed_document(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["public"], [_chunk()])

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: store.accessible_chunks(["public"]), range(24)))

    assert all(len(rows) == 1 and rows[0].document.revision == 1 for rows in results)


def test_reader_keeps_complete_snapshot_during_atomic_replacement(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["public"], [_chunk()])
    reader = sqlite3.connect(store.path, isolation_level=None)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT revision FROM documents").fetchone() == (1,)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(
                store.replace_document,
                _document(2),
                ["public"],
                [_chunk("chunk-b")],
            ).result(timeout=2)
        assert reader.execute("SELECT revision FROM documents").fetchone() == (1,)
    finally:
        reader.rollback()
        reader.close()

    assert store.accessible_chunks(["public"])[0].document.revision == 2


def test_missing_store_fails_closed_and_is_not_created_by_validation(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path / "absent")

    with pytest.raises(StoreUnavailable):
        store.validate()

    assert not store.path.exists()


def test_corrupt_and_incompatible_stores_fail_closed(tmp_path: Path) -> None:
    corrupt = DocumentStore(tmp_path / "corrupt")
    corrupt.path.parent.mkdir()
    corrupt.path.write_bytes(b"not sqlite")
    with pytest.raises(StoreUnavailable):
        corrupt.validate()

    incompatible = DocumentStore(tmp_path / "incompatible")
    incompatible.initialize()
    with sqlite3.connect(incompatible.path) as connection:
        connection.execute("UPDATE schema_meta SET version = 99")
    with pytest.raises(StoreUnavailable):
        incompatible.validate()

    malformed = DocumentStore(tmp_path / "malformed")
    malformed.initialize()
    with sqlite3.connect(malformed.path) as connection:
        connection.execute("DROP TABLE chunks")
    with pytest.raises(StoreUnavailable):
        malformed.validate()


def test_acl_is_document_scoped_and_missing_or_invalid_rows_deny_access(
    tmp_path: Path,
) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["ops"], [_chunk()])
    store.replace_document(_document(doc_id="policy-b"), ["finance"], [_chunk("chunk-b")])
    assert [row.document.doc_id for row in store.accessible_chunks(["ops"])] == ["policy-a"]
    assert [row.document.doc_id for row in store.accessible_chunks(["finance"])] == ["policy-b"]

    with sqlite3.connect(store.path) as connection:
        connection.execute("DELETE FROM document_groups WHERE doc_id = 'policy-a'")
    assert store.accessible_chunks(["ops"]) == ()

    with sqlite3.connect(store.path) as connection:
        connection.execute("INSERT INTO document_groups VALUES ('policy-a', 1, '   ')")
    assert store.accessible_chunks(["ops"]) == ()


@pytest.mark.parametrize("replacement_group", ["public", "finance"])
def test_valid_looking_acl_mutation_fails_closed(tmp_path: Path, replacement_group: str) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["ops"], [_chunk()])
    with sqlite3.connect(store.path) as connection:
        connection.execute("DELETE FROM document_groups WHERE doc_id = 'policy-a'")
        connection.execute(
            "INSERT INTO document_groups VALUES ('policy-a', 1, ?)", (replacement_group,)
        )

    with pytest.raises(StoreUnavailable):
        store.accessible_chunks([replacement_group])


def test_empty_acl_is_rejected_and_empty_section_is_valid(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()

    with pytest.raises(InvalidDocument):
        store.replace_document(_document(), [], [_chunk()])

    empty_section = Chunk(
        chunk_id="chunk-empty-section",
        ordinal=0,
        start_offset=0,
        end_offset=12,
        section="",
        text="Policy text.",
        embedding=(0.0,) * 512,
        chunk_sha256="hash-empty-section",
    )
    store.replace_document(_document(), ["public"], [empty_section])
    assert store.accessible_chunks(["public"])[0].chunk.section == ""


def test_invalid_vector_is_rejected_before_publication(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    invalid = Chunk(
        chunk_id="bad",
        ordinal=0,
        start_offset=0,
        end_offset=1,
        section="Overview",
        text="x",
        embedding=(True,) * 512,  # type: ignore[arg-type]
        chunk_sha256="hash",
    )

    with pytest.raises(InvalidDocument):
        store.replace_document(_document(), ["public"], [invalid])
    assert store.accessible_chunks(["public"]) == ()


def test_malformed_persisted_vector_fails_closed(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    store.replace_document(_document(), ["public"], [_chunk()])
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE chunks SET embedding_json = ? WHERE chunk_id = 'chunk-a'",
            ("[true]" + ",0" * 511,),
        )

    with pytest.raises(StoreUnavailable):
        store.accessible_chunks(["public"])

    with sqlite3.connect(store.path) as connection:
        large_integer = "1" + "0" * 400
        connection.execute(
            "UPDATE chunks SET embedding_json = ? WHERE chunk_id = 'chunk-a'",
            ("[" + large_integer + ",0" * 511 + "]",),
        )
    with pytest.raises(StoreUnavailable):
        store.accessible_chunks(["public"])
