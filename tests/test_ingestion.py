import io
import json
import logging
from collections.abc import Sequence
from pathlib import Path

import pytest

import harbourline_search.ingestion as ingestion
from harbourline_search.access import IdentityMap
from harbourline_search.ingestion import IngestSummary, ingest_snapshot, run_ingestion
from harbourline_search.model_client import ModelUnavailable
from harbourline_search.settings import load_settings
from harbourline_search.storage import DocumentStore, InvalidDocument
from sim.testing import SimulatorFixture


def _identity_map() -> IdentityMap:
    return IdentityMap(
        groups=frozenset({"public", "finance", "operations"}),
        _token_groups=(),
    )


def _make_round(directory: Path, documents: list[dict[str, object]]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    content_dir = directory / "documents"
    content_dir.mkdir()
    manifest_lines = []
    for document in documents:
        content = document["content"]
        if not isinstance(content, bytes):
            raise TypeError("fixture content must be bytes")
        path = f"documents/{document['doc_id']}.txt"
        (directory / path).write_bytes(content)
        manifest_lines.append(
            json.dumps(
                {
                    "doc_id": document["doc_id"],
                    "revision": document.get("revision", 1),
                    "title": document.get("title", str(document["doc_id"])),
                    "doc_type": document.get("doc_type", "policy"),
                    "groups": document.get("groups", ["public"]),
                    "path": path,
                    "tombstone": document.get("tombstone", False),
                }
            )
        )
    (directory / "manifest.jsonl").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    return directory


def _vectors(inputs: Sequence[str]) -> tuple[tuple[float, ...], ...]:
    return tuple((0.25,) + (0.0,) * 511 for _ in inputs)


def test_ingest_indexes_valid_records_and_skips_invalid_groups_or_text(tmp_path: Path) -> None:
    round_dir = _make_round(
        tmp_path / "round1",
        [
            {"doc_id": "valid", "content": b"# Guide\nValid policy text."},
            {"doc_id": "bad-group", "groups": ["unknown"], "content": b"secret text"},
            {"doc_id": "bad-encoding", "content": b"\xff"},
            {"doc_id": "empty", "content": b" \n\t"},
        ],
    )
    store = DocumentStore(tmp_path / "store")
    store.initialize()
    calls: list[tuple[str, ...]] = []

    def embed(batch: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        calls.append(tuple(batch))
        return _vectors(batch)

    output = io.StringIO()
    summary = ingest_snapshot(round_dir, _identity_map(), store, embed, output=output)

    assert (summary.indexed, summary.skipped, summary.chunks) == (1, 3, 1)
    assert len(calls) == 1
    assert store.get_complete_document("valid", 1) is not None
    assert store.get_complete_document("bad-group", 1) is None
    assert "doc_id=bad-group reason=invalid_groups" in output.getvalue()
    assert "invalid_encoding" in output.getvalue()
    assert "empty_content" in output.getvalue()
    assert "secret text" not in output.getvalue()


def test_same_snapshot_skips_complete_document_before_embedding_or_preparation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    round_dir = _make_round(
        tmp_path / "round1", [{"doc_id": "stable", "content": b"Stable fixture text."}]
    )
    store = DocumentStore(tmp_path / "store")
    store.initialize()
    calls: list[tuple[str, ...]] = []

    def embed(batch: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        calls.append(tuple(batch))
        return _vectors(batch)

    first = ingest_snapshot(round_dir, _identity_map(), store, embed)
    prepared: list[bytes] = []
    real_prepare_text = ingestion.prepare_text

    def counted_prepare(content: bytes):
        prepared.append(content)
        return real_prepare_text(content)

    monkeypatch.setattr(ingestion, "prepare_text", counted_prepare)
    second = ingest_snapshot(round_dir, _identity_map(), store, embed)

    assert first.indexed == 1
    assert second.unchanged == 1
    assert len(calls) == 1
    assert prepared == []


def test_failed_document_is_reprepared_while_prior_complete_document_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    round_dir = _make_round(
        tmp_path / "round1",
        [
            {"doc_id": "first", "content": b"First document."},
            {"doc_id": "second", "content": b"Second document."},
        ],
    )
    store = DocumentStore(tmp_path / "store")
    store.initialize()
    summary = IngestSummary()
    first_run_calls = 0

    def fail_on_second(batch: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        nonlocal first_run_calls
        first_run_calls += 1
        if first_run_calls == 2:
            raise ModelUnavailable("model_unavailable")
        return _vectors(batch)

    with pytest.raises(ModelUnavailable):
        ingest_snapshot(round_dir, _identity_map(), store, fail_on_second, summary=summary)
    assert summary.indexed == 1
    assert summary.current_doc_id == "second"
    assert store.get_complete_document("first", 1) is not None
    assert store.get_complete_document("second", 1) is None

    prepared: list[bytes] = []
    real_prepare_text = ingestion.prepare_text

    def counted_prepare(content: bytes):
        prepared.append(content)
        return real_prepare_text(content)

    monkeypatch.setattr(ingestion, "prepare_text", counted_prepare)
    second_run = ingest_snapshot(round_dir, _identity_map(), store, _vectors)

    assert second_run.indexed == 1
    assert second_run.unchanged == 1
    assert prepared == [b"Second document."]
    assert store.get_complete_document("second", 1) is not None


def test_invalid_new_embedding_preserves_previous_complete_document(tmp_path: Path) -> None:
    round_dir = _make_round(
        tmp_path / "round1", [{"doc_id": "mutable", "content": b"Old content."}]
    )
    store = DocumentStore(tmp_path / "store")
    store.initialize()
    ingest_snapshot(round_dir, _identity_map(), store, _vectors)
    old = store.get_complete_document("mutable", 1)

    updated_round = _make_round(
        tmp_path / "round2", [{"doc_id": "mutable", "content": b"New content."}]
    )

    def invalid_embed(batch: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        return ((1.0,),)

    with pytest.raises(InvalidDocument):
        ingest_snapshot(updated_round, _identity_map(), store, invalid_embed)

    assert store.get_complete_document("mutable", 1) == old


def test_run_ingestion_uses_simulator_and_fingerprint_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, simulator: SimulatorFixture
) -> None:
    round_dir = _make_round(
        tmp_path / "round1", [{"doc_id": "simulated", "content": b"Settlement date policy."}]
    )
    identity_path = tmp_path / "identities.json"
    identity_path.write_text(
        json.dumps({"groups": ["public"], "tokens": {"fixture-key": ["public"]}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("EMBED_URL", simulator.url)
    monkeypatch.setenv("EMBED_API_KEY", simulator.key)
    settings = load_settings()
    output = io.StringIO()
    errors = io.StringIO()

    assert (
        run_ingestion(
            settings, round_dir, identity_path=identity_path, output=output, error_output=errors
        )
        == 0
    )
    first_requests = simulator.stats()["requests_total"]
    assert first_requests >= 1
    assert (
        run_ingestion(
            settings, round_dir, identity_path=identity_path, output=output, error_output=errors
        )
        == 0
    )

    assert simulator.stats()["requests_total"] == first_requests
    assert "indexed=1" in output.getvalue()
    assert "unchanged=1" in output.getvalue()
    assert errors.getvalue() == ""


def test_wrong_embedding_key_returns_contract_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, simulator: SimulatorFixture
) -> None:
    round_dir = _make_round(
        tmp_path / "round1", [{"doc_id": "auth-failure", "content": b"Policy text."}]
    )
    identity_path = tmp_path / "identities.json"
    identity_path.write_text(
        json.dumps({"groups": ["public"], "tokens": {"fixture-key": ["public"]}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("EMBED_URL", simulator.url)
    monkeypatch.setenv("EMBED_API_KEY", "wrong-key")
    output = io.StringIO()
    errors = io.StringIO()

    result = run_ingestion(
        load_settings(), round_dir, identity_path=identity_path, output=output, error_output=errors
    )

    assert result == 2
    assert "embedding_unauthorized" in errors.getvalue()
    assert "wrong-key" not in errors.getvalue()
    assert DocumentStore(tmp_path / "store").get_complete_document("auth-failure", 1) is None


def test_contending_ingestion_returns_one_without_database_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_path = tmp_path / "identities.json"
    identity_path.write_text(
        json.dumps({"groups": ["public"], "tokens": {"fixture-key": ["public"]}}),
        encoding="utf-8",
    )
    data_dir = tmp_path / "store"
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    output = io.StringIO()
    errors = io.StringIO()

    with ingestion.ingest_lock(data_dir):
        result = run_ingestion(
            load_settings(),
            tmp_path / "unused-round",
            identity_path=identity_path,
            output=output,
            error_output=errors,
        )

    assert result == 1
    assert "ingestion_locked" in errors.getvalue()
    assert not (data_dir / "harbourline.sqlite3").exists()


def test_ingestion_failure_logs_fixed_reason_without_upstream_or_document_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    round_dir = _make_round(
        tmp_path / "round1",
        [{"doc_id": "safe-doc-id", "content": b"DOCUMENT_TEXT_CANARY"}],
    )
    identity_path = tmp_path / "identities.json"
    identity_path.write_text(
        json.dumps({"groups": ["public"], "tokens": {"fixture-key": ["public"]}}),
        encoding="utf-8",
    )
    data_dir = tmp_path / "store"
    monkeypatch.setenv("DATA_DIR", str(data_dir))

    class FailedModel:
        def __init__(self, _settings) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def embed(self, _inputs):
            raise ModelUnavailable("TOKEN_CANARY PROVIDER_BODY_CANARY")

    monkeypatch.setattr(ingestion, "ModelClient", FailedModel)
    output = io.StringIO()
    errors = io.StringIO()
    with caplog.at_level(logging.INFO):
        result = run_ingestion(
            load_settings(),
            round_dir,
            identity_path=identity_path,
            output=output,
            error_output=errors,
        )

    assert result == 1
    assert "model_unavailable" in errors.getvalue()
    assert "safe-doc-id" in errors.getvalue()
    for canary in ("TOKEN_CANARY", "PROVIDER_BODY_CANARY", "DOCUMENT_TEXT_CANARY"):
        assert canary not in caplog.text
        assert canary not in errors.getvalue()
        assert canary not in output.getvalue()
    assert "ingestion_failed" in caplog.text
    assert any(getattr(record, "doc_id", None) == "safe-doc-id" for record in caplog.records)
