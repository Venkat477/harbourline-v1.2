import json
import logging
import math
import sqlite3
from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import harbourline_search.app as app_module
from harbourline_search.app import create_app
from harbourline_search.model_client import VECTOR_DIMENSION, ModelUnavailable
from harbourline_search.retrieval import search_documents
from harbourline_search.settings import load_settings
from harbourline_search.storage import Chunk, Document, DocumentStore
from sim.testing import SimulatorFixture


def _vector(*values: float) -> tuple[float, ...]:
    return values + (0.0,) * (VECTOR_DIMENSION - len(values))


def _put(
    store: DocumentStore,
    doc_id: str,
    *,
    groups: tuple[str, ...] = ("public",),
    doc_type: str = "policy",
    title: str | None = None,
    text: str = "Shared policy text.",
    vector: tuple[float, ...] = _vector(1.0),
    chunk_id: str | None = None,
) -> None:
    document = Document(
        doc_id=doc_id,
        revision=1,
        title=title or doc_id,
        doc_type=doc_type,
        source_sha256="a" * 64,
        chunker_version="test-v1",
        embedding_model="harbour-embed-1",
        ingest_fingerprint=f"fingerprint-{doc_id}",
    )
    chunk = Chunk(
        chunk_id=chunk_id or f"{doc_id}-chunk-1",
        ordinal=0,
        start_offset=0,
        end_offset=len(text),
        section="Policy",
        text=text,
        embedding=vector,
        chunk_sha256="b" * 64,
    )
    store.replace_document(document, groups, (chunk,))


def _identities(path: Path) -> Path:
    path.write_text(
        json.dumps(
            {
                "groups": ["public", "finance", "operations"],
                "tokens": {"finance-key": ["finance"], "public-key": ["public"]},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_acl_and_type_filter_happen_before_top_k(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    _put(
        store,
        "denied-best",
        groups=("operations",),
        doc_type="runbook",
        vector=_vector(1.0, 0.0),
    )
    _put(
        store,
        "finance-second",
        groups=("finance",),
        doc_type="runbook",
        vector=_vector(0.8, 0.6),
    )
    _put(store, "public-policy", vector=_vector(0.0, 0.8, 0.6))
    calls: list[Sequence[str]] = []

    def embed(inputs: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        calls.append(inputs)
        return (_vector(1.0, 0.0),)

    response = search_documents("query", 1, "runbook", ("finance",), store, embed)

    assert [result.doc_id for result in response.results] == ["finance-second"]
    assert calls == [["query"]]


def test_identical_content_keeps_distinct_allowed_documents_and_stable_ties(
    tmp_path: Path,
) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    _put(store, "zeta", text="Same content.", chunk_id="z-chunk")
    _put(store, "alpha", text="Same content.", chunk_id="a-chunk")

    response = search_documents("query", 5, None, ("finance",), store, lambda _: (_vector(1.0),))

    assert [result.doc_id for result in response.results] == ["alpha", "zeta"]
    assert [result.chunk_id for result in response.results] == ["a-chunk", "z-chunk"]
    assert [result.snippet for result in response.results] == ["Same content.", "Same content."]


def test_top_k_no_hits_zero_vectors_and_snippet_bounds(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    store.initialize()
    long_text = "first\n\t" + "x" * 520
    _put(store, "a", text=long_text, vector=_vector())
    _put(store, "b", text="second", vector=_vector())

    response = search_documents("query", 1, None, (), store, lambda _: (_vector(),))
    assert len(response.results) == 1
    assert response.results[0].score == 0.0
    assert math.isfinite(response.results[0].score)
    assert len(response.results[0].snippet) == 500
    assert "\n" not in response.results[0].snippet

    empty = search_documents("query", 5, "faq", (), store, lambda _: pytest.fail("no embed"))
    assert empty.results == []
    assert empty.degraded is False


def test_search_route_uses_fixture_model_and_returns_contract_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, simulator: SimulatorFixture
) -> None:
    data_dir = tmp_path / "store"
    store = DocumentStore(data_dir)
    store.initialize()
    with monkeypatch.context() as patch:
        patch.setenv("DATA_DIR", str(data_dir))
        patch.setenv("EMBED_URL", simulator.url)
        patch.setenv("EMBED_API_KEY", simulator.key)
        settings = load_settings()

    query = "finance reimbursement eligibility"
    with app_module.ModelClient(settings) as model:
        query_vector = model.embed([query])[0]
    _put(store, "finance-doc", groups=("finance",), vector=query_vector)
    identities = _identities(tmp_path / "identities.json")

    with TestClient(create_app(identities, settings=settings)) as client:
        response = client.post(
            "/search",
            json={"query": query, "top_k": 1},
            headers={"Authorization": "Bearer finance-key"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["degraded"] is False
    assert [result["doc_id"] for result in body["results"]] == ["finance-doc"]
    assert set(body["results"][0]) == {
        "doc_id",
        "revision",
        "chunk_id",
        "title",
        "section",
        "score",
        "snippet",
    }


def test_search_auth_precedes_model_and_store_failures_are_internal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identities = _identities(tmp_path / "identities.json")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "absent"))
    settings = load_settings()
    model_calls: list[str] = []

    class NeverCalledModel:
        def __init__(self, _settings) -> None:
            model_calls.append("constructed")

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def embed(self, _inputs):
            model_calls.append("embedded")
            return (_vector(1.0),)

    monkeypatch.setattr(app_module, "ModelClient", NeverCalledModel)
    app = create_app(identities, settings=settings)
    with TestClient(app) as client:
        denied = client.post("/search", json={"query": "x"})
        store_error = client.post(
            "/search", json={"query": "x"}, headers={"Authorization": "Bearer finance-key"}
        )

    assert denied.status_code == 401
    assert store_error.status_code == 500
    assert store_error.json()["error"]["code"] == "internal"
    assert model_calls == []


def test_search_model_outage_maps_to_retryable_503(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    data_dir = tmp_path / "store"
    store = DocumentStore(data_dir)
    store.initialize()
    _put(store, "finance-doc", groups=("finance",))
    identities = _identities(tmp_path / "identities.json")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    settings = load_settings()

    class FailedModel:
        def __init__(self, _settings) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def embed(self, _inputs):
            raise ModelUnavailable("TOKEN_CANARY upstream response body")

    monkeypatch.setattr(app_module, "ModelClient", FailedModel)
    app = create_app(identities, settings=settings)
    with caplog.at_level(logging.WARNING), TestClient(app) as client:
        response = client.post(
            "/search",
            json={"query": "QUERY_CANARY"},
            headers={"Authorization": "Bearer finance-key"},
        )

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "embedding_unavailable",
            "message": "Embedding unavailable.",
            "retryable": True,
        }
    }
    assert any(
        getattr(record, "reason", None) == "embedding_unavailable" for record in caplog.records
    )
    assert "TOKEN_CANARY" not in caplog.text
    assert "QUERY_CANARY" not in caplog.text


def test_corrupt_store_fails_before_model_client_and_logs_fixed_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    data_dir = tmp_path / "store"
    store = DocumentStore(data_dir)
    store.initialize()
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE schema_meta SET version = 999")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    settings = load_settings()
    identities = _identities(tmp_path / "identities.json")
    model_calls: list[str] = []

    class NeverCalledModel:
        def __init__(self, _settings) -> None:
            model_calls.append("constructed")

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

    monkeypatch.setattr(app_module, "ModelClient", NeverCalledModel)
    with (
        caplog.at_level(logging.ERROR),
        TestClient(create_app(identities, settings=settings)) as client,
    ):
        response = client.post(
            "/search",
            json={"query": "safe query"},
            headers={"Authorization": "Bearer finance-key"},
        )

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal"
    assert model_calls == []
    assert any(
        getattr(record, "reason", None) == "storage_unavailable" for record in caplog.records
    )


@pytest.mark.parametrize(
    ("body", "expected_status"),
    [
        ({"query": "x", "top_k": 5.0}, 400),
        ({"query": "x", "doc_type": None}, 400),
        ({"query": "x", "unexpected": True}, 400),
    ],
)
def test_search_preserves_strict_request_validation(
    body: dict[str, object], expected_status: int
) -> None:
    with TestClient(create_app()) as client:
        response = client.post("/search", json=body)

    assert response.status_code == expected_status
    assert response.json()["error"]["code"] == "invalid_request"


def test_search_preserves_json_media_type_requirement() -> None:
    with TestClient(create_app()) as client:
        response = client.post(
            "/search", content='{"query":"x"}', headers={"Content-Type": "text/plain"}
        )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"
