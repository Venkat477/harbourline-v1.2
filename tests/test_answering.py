import json
import logging
from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import harbourline_search.app as app_module
from harbourline_search.answering import SYSTEM_PROMPT, answer_question
from harbourline_search.app import create_app
from harbourline_search.model_client import VECTOR_DIMENSION, InvalidModelResponse, ModelUnavailable
from harbourline_search.settings import load_settings
from harbourline_search.storage import Chunk, Document, DocumentStore
from sim.testing import SimulatorFixture


def _vector(*values: float) -> tuple[float, ...]:
    return values + (0.0,) * (VECTOR_DIMENSION - len(values))


def _store_with_docs(
    directory: Path,
    docs: list[tuple[str, str]],
    *,
    groups_by_doc: dict[str, tuple[str, ...]] | None = None,
) -> DocumentStore:
    store = DocumentStore(directory)
    store.initialize()
    for ordinal, (doc_id, text) in enumerate(docs):
        document = Document(
            doc_id=doc_id,
            revision=1,
            title=doc_id,
            doc_type="policy",
            source_sha256=f"{ordinal:064x}",
            chunker_version="test-v1",
            embedding_model="harbour-embed-1",
            ingest_fingerprint=f"fingerprint-{doc_id}",
        )
        chunk = Chunk(
            chunk_id=f"{doc_id}-chunk",
            ordinal=0,
            start_offset=0,
            end_offset=len(text),
            section="Policy",
            text=text,
            embedding=_vector(1.0),
            chunk_sha256=f"{ordinal + 10:064x}",
        )
        groups = groups_by_doc.get(doc_id, ("finance",)) if groups_by_doc else ("finance",)
        store.replace_document(document, groups, (chunk,))
    return store


def _identity_file(path: Path) -> Path:
    path.write_text(
        json.dumps(
            {
                "groups": ["public", "finance", "operations"],
                "tokens": {"finance-key": ["finance"], "operations-key": ["operations"]},
            }
        ),
        encoding="utf-8",
    )
    return path


class StaticAnswerModel:
    def __init__(self, completion: str | Exception, vectors=None) -> None:
        self.completion = completion
        self.vectors = vectors if vectors is not None else (_vector(1.0),)
        self.embed_inputs: list[Sequence[str]] = []
        self.embed_deadlines: list[float | None] = []
        self.messages: list[tuple[str, str, float | None]] = []

    def embed(
        self, inputs: Sequence[str], *, deadline: float | None = None
    ) -> tuple[tuple[float, ...], ...]:
        self.embed_inputs.append(inputs)
        self.embed_deadlines.append(deadline)
        if isinstance(self.vectors, Exception):
            raise self.vectors
        return self.vectors

    def complete(
        self, system_content: str, user_content: str, *, deadline: float | None = None
    ) -> str:
        self.messages.append((system_content, user_content, deadline))
        if isinstance(self.completion, Exception):
            raise self.completion
        return self.completion


def test_answer_returns_both_conflicting_quotes_without_adjudicating(
    tmp_path: Path,
) -> None:
    store = _store_with_docs(
        tmp_path,
        [
            ("finance-a", "Claims must be filed within 30 days."),
            ("finance-b", "Claims must be filed within 10 days."),
        ],
    )
    raw = json.dumps(
        {
            "quotes": [
                {"source_id": "s1", "quote": "Claims must be filed within 30 days."},
                {"source_id": "s2", "quote": "Claims must be filed within 10 days."},
            ]
        }
    )
    model = StaticAnswerModel(raw)

    response = answer_question("claims filing deadline", 5, None, ("finance",), store, model)

    assert response.degraded is False
    assert response.reason is None
    assert (
        response.answer
        == "Claims must be filed within 30 days.\nClaims must be filed within 10 days."
    )
    assert [citation.doc_id for citation in response.citations] == ["finance-a", "finance-b"]
    assert len({source["id"] for source in json.loads(model.messages[0][1])["sources"]}) == 2
    assert len(SYSTEM_PROMPT) + len(model.messages[0][1]) <= 6_000


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"quotes":[{"source_id":"unknown","quote":"Exact policy sentence."}]}',
        '{"quotes":[{"source_id":"s1","quote":"Invented policy sentence."}]}',
        '{"quotes":[{"source_id":"s1","quote":"Exact policy sentence."}],"quotes":[]}',
        '{"quotes":[{"source_id":"s1","quote":"Exact policy sentence."},'
        '{"source_id":"s1","quote":"Exact policy sentence."},'
        '{"source_id":"s1","quote":"Exact policy sentence."},'
        '{"source_id":"s1","quote":"Exact policy sentence."}]}',
        '{"quotes":[{"source_id":"s1","quote":"Exact policy sentence."},'
        '{"source_id":"s1","quote":"Exact policy sentence."}]}',
    ],
)
def test_invalid_answer_output_degrades_whole_response_without_raw_text(
    tmp_path: Path, raw: str
) -> None:
    store = _store_with_docs(tmp_path, [("finance-a", "Exact policy sentence.")])
    model = StaticAnswerModel(raw)

    response = answer_question("policy sentence", 5, None, ("finance",), store, model)

    assert response.results[0].doc_id == "finance-a"
    assert response.answer is None
    assert response.citations == []
    assert response.reason == "invalid_model_output"
    assert response.degraded is True
    assert raw not in (response.answer or "")


def test_model_empty_quotes_and_no_authorized_results_return_no_evidence(tmp_path: Path) -> None:
    store = _store_with_docs(tmp_path / "documents", [("finance-a", "Exact policy sentence.")])
    empty_model = StaticAnswerModel('{"quotes":[]}')
    response = answer_question("unrelated", 5, None, ("finance",), store, empty_model)

    assert response.reason == "no_evidence"
    assert response.answer is None
    assert response.citations == []
    assert response.degraded is False

    no_result_model = StaticAnswerModel('{"quotes":[]}')
    no_results = answer_question("policy", 5, "faq", ("finance",), store, no_result_model)
    assert no_results.reason == "no_evidence"
    assert no_results.results == []
    assert no_result_model.embed_inputs == []
    assert no_result_model.messages == []


def test_answer_model_outage_degrades_but_preserves_authorized_search_results(
    tmp_path: Path,
) -> None:
    store = _store_with_docs(tmp_path, [("finance-a", "Exact policy sentence.")])
    model = StaticAnswerModel(ModelUnavailable("safe fixture outage"))

    response = answer_question("policy sentence", 5, None, ("finance",), store, model)

    assert response.reason == "model_unavailable"
    assert response.degraded is True
    assert response.answer is None
    assert response.citations == []
    assert [result.doc_id for result in response.results] == ["finance-a"]


def test_embedding_outage_propagates_for_the_route_to_return_503(tmp_path: Path) -> None:
    store = _store_with_docs(tmp_path, [("finance-a", "Exact policy sentence.")])
    model = StaticAnswerModel('{"quotes":[]}', vectors=ModelUnavailable("embedding outage"))

    with pytest.raises(ModelUnavailable):
        answer_question("policy sentence", 5, None, ("finance",), store, model)


def test_denied_chunks_never_enter_answer_context(tmp_path: Path) -> None:
    store = _store_with_docs(
        tmp_path,
        [
            ("finance-a", "Finance reimbursement needs manager approval."),
            ("operations-secret", "Restricted operations launch password: do-not-repeat."),
        ],
        groups_by_doc={"operations-secret": ("operations",)},
    )
    model = StaticAnswerModel(
        '{"quotes":[{"source_id":"s1","quote":"Finance reimbursement needs manager approval."}]}'
    )

    response = answer_question("reimbursement approval", 5, None, ("finance",), store, model)

    assert [result.doc_id for result in response.results] == ["finance-a"]
    assert len(model.messages) == 1
    assert "do-not-repeat" not in model.messages[0][1]
    assert [citation.doc_id for citation in response.citations] == ["finance-a"]


def test_malformed_provider_completion_is_invalid_output_not_outage(tmp_path: Path) -> None:
    store = _store_with_docs(tmp_path, [("finance-a", "Exact policy sentence.")])
    model = StaticAnswerModel(InvalidModelResponse("invalid_answer_response"))

    response = answer_question("policy sentence", 5, None, ("finance",), store, model)

    assert response.reason == "invalid_model_output"
    assert response.degraded is True
    assert [result.doc_id for result in response.results] == ["finance-a"]


def test_answer_combined_context_is_bounded_and_deadline_is_shared(tmp_path: Path) -> None:
    store = _store_with_docs(
        tmp_path,
        [(f"finance-{index:02d}", f"Sentence {index}. " + "x" * 1_000) for index in range(12)],
    )
    model = StaticAnswerModel('{"quotes":[]}')
    now = 0.0

    def monotonic() -> float:
        return now

    response = answer_question(
        "x" * 500,
        20,
        None,
        ("finance",),
        store,
        model,
        monotonic=monotonic,
    )

    assert response.reason == "no_evidence"
    assert len(model.messages) == 1
    system, user, deadline = model.messages[0]
    assert len(system) + len(user) <= 6_000
    sources = json.loads(user)["sources"]
    assert len(sources) <= 12
    assert len({source["id"] for source in sources}) == len(sources)
    assert deadline == 8.0
    assert model.embed_deadlines == [deadline]


def test_answer_route_uses_real_simulator_and_returns_valid_citation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    simulator: SimulatorFixture,
) -> None:
    data_dir = tmp_path / "store"
    store = DocumentStore(data_dir)
    store.initialize()
    query = "finance reimbursement eligibility"
    content = "Finance reimbursement eligibility requires manager approval."
    with monkeypatch.context() as patch:
        patch.setenv("DATA_DIR", str(data_dir))
        patch.setenv("EMBED_URL", simulator.url)
        patch.setenv("EMBED_API_KEY", simulator.key)
        settings = load_settings()
    _store_with_docs(data_dir, [("finance-guide", content)])
    identity_path = _identity_file(tmp_path / "identities.json")

    with TestClient(create_app(identity_path, settings=settings)) as client:
        denied = client.post(
            "/answer",
            json={"query": query},
            headers={"Authorization": "Bearer unknown-key"},
        )
        assert denied.status_code == 401
        assert simulator.stats()["requests_total"] == 0
        response = client.post(
            "/answer",
            json={"query": query, "top_k": 1},
            headers={"Authorization": "Bearer finance-key"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["reason"] is None
    assert body["degraded"] is False
    assert body["answer"] == "Finance reimbursement eligibility requires manager approval."
    assert body["citations"][0]["doc_id"] == "finance-guide"
    assert body["citations"][0]["quote"] in content


def test_answer_route_logs_fixed_degradation_reason_without_provider_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    data_dir = tmp_path / "store"
    _store_with_docs(
        data_dir, [("finance-guide", "Finance policy states prior approval is required.")]
    )
    identity_path = _identity_file(tmp_path / "identities.json")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    settings = load_settings()

    class FailedAnswerModel:
        def __init__(self, _settings) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            pass

        def embed(self, _inputs, *, deadline=None):
            return (_vector(1.0),)

        def complete(self, _system, _user, *, deadline=None):
            raise ModelUnavailable("TOKEN_CANARY provider body QUERY_CANARY")

    monkeypatch.setattr(app_module, "ModelClient", FailedAnswerModel)
    with (
        caplog.at_level(logging.WARNING),
        TestClient(create_app(identity_path, settings=settings)) as client,
    ):
        response = client.post(
            "/answer",
            json={"query": "QUERY_CANARY"},
            headers={"Authorization": "Bearer finance-key"},
        )

    assert response.status_code == 200
    assert response.json()["reason"] == "model_unavailable"
    assert response.json()["degraded"] is True
    assert [result["doc_id"] for result in response.json()["results"]] == ["finance-guide"]
    assert "answer_degraded" in caplog.text
    assert "TOKEN_CANARY" not in caplog.text
    assert "QUERY_CANARY" not in caplog.text
