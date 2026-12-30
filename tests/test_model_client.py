import math
from collections.abc import Callable

import httpx
import pytest

from harbourline_search.model_client import (
    MAX_ANSWER_OUTPUT_CHARS,
    MAX_MODEL_RESPONSE_BYTES,
    InvalidModelResponse,
    ModelClient,
    ModelClientError,
    ModelUnauthorized,
    ModelUnavailable,
    parse_retry_after,
    validate_chat_response,
    validate_embedding_response,
)
from harbourline_search.settings import Settings, load_settings
from sim.testing import SimulatorFixture


def _settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("EMBED_URL", "http://model.invalid/base/path")
    monkeypatch.setenv("EMBED_API_KEY", "model-test-key")
    return load_settings()


def _embedding_body(count: int = 1) -> dict[str, object]:
    return {
        "model": "harbour-embed-1",
        "dimensions": 512,
        "data": [
            {"index": index, "embedding": [float(index + 1)] + [0.0] * 511}
            for index in reversed(range(count))
        ],
    }


def _first_record(body: dict[str, object]) -> dict[str, object]:
    records = body["data"]
    assert isinstance(records, list)
    record = records[0]
    assert isinstance(record, dict)
    return record


def _response(status: int, body: object, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


def test_embedding_wire_matches_by_index_and_disables_environment_proxies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _response(200, _embedding_body(2))

    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:8080")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:8080")
    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        vectors = client.embed(["one", "two"])
        assert client._client.trust_env is False

    assert len(captured) == 1
    assert str(captured[0].url) == "http://model.invalid/base/path/v1/embeddings"
    assert captured[0].headers["Authorization"] == "Bearer model-test-key"
    assert captured[0].read() == b'{"model":"harbour-embed-1","input":["one","two"]}'
    assert vectors[0][0] == 1.0
    assert vectors[1][0] == 2.0
    assert len(vectors[0]) == 512


def test_chat_wire_and_completed_choice_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[httpx.Request] = []
    body = {
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": '{"quotes":[]}'},
                "finish_reason": "stop",
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return _response(200, body)

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        content = client.complete("Instructions", '{"question":"q","sources":[]}')

    assert content == '{"quotes":[]}'
    assert captured[0].url.path == "/base/path/v1/chat/completions"
    assert captured[0].read() == (
        b'{"model":"harbour-answer-1","messages":[{"role":"system",'
        b'"content":"Instructions"},{"role":"user","content":"{\\"question\\":'
        b'\\"q\\",\\"sources\\":[]}"}]}'
    )


def test_chat_enforces_combined_content_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    with ModelClient(
        _settings(monkeypatch), transport=httpx.MockTransport(lambda _: _response(200, {}))
    ) as client:
        with pytest.raises(ValueError):
            client.complete("x" * 3_001, "y" * 3_000)


def test_embedding_input_limits_are_rejected_before_http(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(200, _embedding_body(len(request.read())))

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        invalid_batches = [[], [""], ["\ud800"], ["x" * 4_001], ["x"] * 33]
        for batch in invalid_batches:
            with pytest.raises(ValueError):
                client.embed(batch)

    assert calls == 0


@pytest.mark.parametrize(
    "mutate",
    [
        lambda body: body.update(extra=True),
        lambda body: body.update(model="wrong-model"),
        lambda body: body.update(dimensions=True),
        lambda body: body.update(data=[]),
        lambda body: _first_record(body).update(index=True),
        lambda body: _first_record(body).update(embedding=[0.0] * 511),
        lambda body: _first_record(body).update(embedding=[True] + [0.0] * 511),
        lambda body: _first_record(body).update(embedding=["1"] + [0.0] * 511),
        lambda body: _first_record(body).update(embedding=[math.inf] + [0.0] * 511),
        lambda body: _first_record(body).update(embedding=[10**500] + [0.0] * 511),
    ],
    ids=[
        "extra-key",
        "wrong-model",
        "boolean-dimension",
        "missing-record",
        "boolean-index",
        "short-vector",
        "boolean-coordinate",
        "string-coordinate",
        "infinite-coordinate",
        "overflowing-coordinate",
    ],
)
def test_malformed_embedding_responses_are_rejected(
    mutate: Callable[[dict[str, object]], None],
) -> None:
    body = _embedding_body()
    mutate(body)
    with pytest.raises(InvalidModelResponse):
        validate_embedding_response(body, 1)


def test_duplicate_and_out_of_range_embedding_indexes_are_rejected() -> None:
    duplicate = _embedding_body(2)
    _first_record(duplicate)["index"] = 0
    with pytest.raises(InvalidModelResponse):
        validate_embedding_response(duplicate, 2)

    out_of_range = _embedding_body()
    _first_record(out_of_range)["index"] = 1
    with pytest.raises(InvalidModelResponse):
        validate_embedding_response(out_of_range, 1)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [{"index": True, "message": {}, "finish_reason": "stop"}]},
        {
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "x", "extra": 1},
                    "finish_reason": "stop",
                }
            ]
        },
        {
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "x"},
                    "finish_reason": "length",
                }
            ]
        },
    ],
)
def test_malformed_chat_responses_are_rejected(body: object) -> None:
    with pytest.raises(InvalidModelResponse):
        validate_chat_response(body)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", 0.0),
        ("1", 1.0),
        ("1.25", 1.25),
        (None, None),
        ("-1", None),
        ("NaN", None),
        ("1 day", None),
    ],
)
def test_retry_after_parser_accepts_only_finite_nonnegative_seconds(
    value: str | None, expected: float | None
) -> None:
    assert parse_retry_after(value) == expected


def test_eligible_rate_limit_retries_once_and_honors_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    now = [0.0]
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return (
            _response(429, {"error": {}}, {"Retry-After": "1"})
            if calls == 1
            else _response(200, _embedding_body())
        )

    def sleeper(delay: float) -> None:
        sleeps.append(delay)
        now[0] += delay

    with ModelClient(
        _settings(monkeypatch),
        transport=httpx.MockTransport(handler),
        sleeper=sleeper,
        monotonic=lambda: now[0],
    ) as client:
        assert len(client.embed(["one"])) == 1

    assert calls == 2
    assert sleeps == [1.0]


def test_retry_without_retry_after_is_immediate_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(429, {}) if calls == 1 else _response(200, _embedding_body())

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        assert len(client.embed(["one"])) == 1

    assert calls == 2


def test_invalid_retry_after_stops_without_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(503, {}, {"Retry-After": "later"})

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ModelUnavailable):
            client.embed(["one"])

    assert calls == 1


@pytest.mark.parametrize(
    ("status", "exception"),
    [(400, ModelClientError), (401, ModelUnauthorized)],
)
def test_client_does_not_retry_400_or_401(
    monkeypatch: pytest.MonkeyPatch, status: int, exception: type[Exception]
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(status, {"error": {}})

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(exception):
            client.embed(["one"])

    assert calls == 1


def test_persistent_503_retries_at_most_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    now = [0.0]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(503, {"error": {}}, {"Retry-After": "2"})

    with ModelClient(
        _settings(monkeypatch),
        transport=httpx.MockTransport(handler),
        sleeper=lambda delay: now.__setitem__(0, now[0] + delay),
        monotonic=lambda: now[0],
    ) as client:
        with pytest.raises(ModelUnavailable):
            client.embed(["one"])

    assert calls == 2
    assert now == [2.0]


def test_retry_is_skipped_when_retry_after_exhausts_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(429, {}, {"Retry-After": "1"})

    with ModelClient(
        _settings(monkeypatch),
        transport=httpx.MockTransport(handler),
        operation_timeout=1,
        monotonic=lambda: 0.0,
    ) as client:
        with pytest.raises(ModelUnavailable):
            client.embed(["one"])

    assert calls == 1


def test_external_deadline_caps_model_operation_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(429, {}, {"Retry-After": "1"})

    with ModelClient(
        _settings(monkeypatch),
        transport=httpx.MockTransport(handler),
        operation_timeout=8.0,
        monotonic=lambda: 10.0,
    ) as client:
        with pytest.raises(ModelUnavailable):
            client.embed(["one"], deadline=10.5)

    assert calls == 1


def test_malformed_200_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(200, {"model": "harbour-embed-1", "dimensions": 512, "data": []})

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(InvalidModelResponse):
            client.embed(["one"])

    assert calls == 1


def test_oversized_embedding_response_is_rejected_before_json_parse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b" " * (MAX_MODEL_RESPONSE_BYTES + 1))

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(InvalidModelResponse, match="model_response_too_large"):
            client.embed(["one"])


def test_compressed_model_response_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=httpx.ByteStream(b'{"choices":[]}'),
            headers={"Content-Encoding": "gzip"},
        )

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(InvalidModelResponse, match="compressed_model_response"):
            client.complete("system", "user")


@pytest.mark.parametrize(
    "raw_body",
    [
        b'{"model":"wrong","model":"harbour-embed-1","dimensions":512,"data":[]}',
        b'{"model":"harbour-embed-1","dimensions":512,"data":[],"extra":NaN}',
    ],
    ids=["duplicate-json-key", "non-finite-json-constant"],
)
def test_non_strict_json_provider_responses_are_rejected(
    monkeypatch: pytest.MonkeyPatch, raw_body: bytes
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(raw_body))

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(InvalidModelResponse):
            client.embed(["one"])


def test_oversized_answer_content_is_rejected() -> None:
    body = {
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "x" * (MAX_ANSWER_OUTPUT_CHARS + 1)},
                "finish_reason": "stop",
            }
        ]
    }
    with pytest.raises(InvalidModelResponse):
        validate_chat_response(body)


def test_network_failure_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("private transport text", request=request)

    with ModelClient(_settings(monkeypatch), transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ModelUnavailable) as error:
            client.embed(["one"])

    assert str(error.value) == "model_transport_failure"
    assert calls == 1


def test_model_client_uses_simulator_for_both_contracts(
    simulator: SimulatorFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    simulator.flags("rate_limit")
    monkeypatch.setenv("EMBED_URL", simulator.url)
    monkeypatch.setenv("EMBED_API_KEY", simulator.key)
    with ModelClient(load_settings()) as client:
        vectors = client.embed(["refunds", "settlement"])
        answer = client.complete(
            "Quote supplied evidence.",
            '{"question":"refunds expire","sources":['
            '{"id":"s1","text":"Refund requests expire after 30 days."}]}',
        )

    assert len(vectors) == 2
    assert all(len(vector) == 512 for vector in vectors)
    assert '"quotes"' in answer
    assert simulator.stats()["faults_injected"]["rate_limit"] == 1
