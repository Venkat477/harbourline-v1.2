"""Bounded HTTP access and strict response validation for the local model API."""

import json
import math
import re
import time
from collections.abc import Callable, Sequence
from typing import Self

import httpx

from .settings import Settings

EMBEDDING_MODEL = "harbour-embed-1"
ANSWER_MODEL = "harbour-answer-1"
VECTOR_DIMENSION = 512
MAX_EMBEDDING_INPUT_CHARS = 4_000
MAX_EMBEDDING_BATCH = 32
MAX_ANSWER_CONTENT_CHARS = 6_000
MAX_MODEL_RESPONSE_BYTES = 1_048_576
MAX_ANSWER_OUTPUT_CHARS = 6_000
OPERATION_TIMEOUT_SECONDS = 8.0
ATTEMPT_TIMEOUT_SECONDS = 2.5

_RETRY_AFTER_PATTERN = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")


class ModelClientError(RuntimeError):
    """Safe model-boundary failure with no provider response body or URL."""

    def __init__(self, reason: str, status_code: int | None = None):
        self.reason = reason
        self.status_code = status_code
        super().__init__(reason)


class ModelUnauthorized(ModelClientError):
    """The configured bearer credential was rejected by the provider."""


class ModelUnavailable(ModelClientError):
    """The provider timed out or remained unavailable after bounded retries."""


class InvalidModelResponse(ModelClientError):
    """A successful response did not match the model wire contract."""


class ModelClient:
    """Synchronous HTTP client with a fixed one-retry policy for 429/503."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        operation_timeout: float = OPERATION_TIMEOUT_SECONDS,
        attempt_timeout: float = ATTEMPT_TIMEOUT_SECONDS,
        sleeper: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not math.isfinite(operation_timeout) or operation_timeout <= 0:
            raise ValueError("operation_timeout must be positive and finite")
        if not math.isfinite(attempt_timeout) or attempt_timeout <= 0:
            raise ValueError("attempt_timeout must be positive and finite")
        self.embedding_url = settings.embedding_url
        self.answer_url = settings.answer_url
        self._api_key = settings.embed_api_key.get_secret_value()
        self._operation_timeout = operation_timeout
        self._attempt_timeout = attempt_timeout
        self._sleeper = sleeper
        self._monotonic = monotonic
        self._client = httpx.Client(
            transport=transport,
            trust_env=False,
            timeout=httpx.Timeout(
                attempt_timeout,
                connect=min(attempt_timeout, 1.0),
                read=attempt_timeout,
                write=attempt_timeout,
                pool=min(attempt_timeout, 1.0),
            ),
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def embed(
        self, inputs: Sequence[str], *, deadline: float | None = None
    ) -> tuple[tuple[float, ...], ...]:
        """Return vectors in input order, matching response records by integer index."""
        if isinstance(inputs, (str, bytes)) or not 1 <= len(inputs) <= MAX_EMBEDDING_BATCH:
            raise ValueError("embedding batch must contain 1 to 32 strings")
        values = tuple(inputs)
        if any(type(value) is not str or not value for value in values):
            raise ValueError("embedding inputs must be non-empty strings")
        try:
            for value in values:
                value.encode("utf-8")
        except UnicodeError:
            raise ValueError("embedding inputs must be valid Unicode") from None
        if any(len(value) > MAX_EMBEDDING_INPUT_CHARS for value in values):
            raise ValueError("embedding input exceeds 4,000 characters")

        payload = {"model": EMBEDDING_MODEL, "input": list(values)}
        raw_body = self._request(self.embedding_url, payload, deadline=deadline)
        body = _decode_json(raw_body, "invalid_embedding_response")
        return validate_embedding_response(body, len(values))

    def complete(
        self, system_content: str, user_content: str, *, deadline: float | None = None
    ) -> str:
        """Send one system and one user message; return validated assistant content."""
        if type(system_content) is not str or type(user_content) is not str:
            raise ValueError("message content must be strings")
        try:
            system_content.encode("utf-8")
            user_content.encode("utf-8")
        except UnicodeError:
            raise ValueError("message content must be valid Unicode") from None
        if len(system_content) + len(user_content) > MAX_ANSWER_CONTENT_CHARS:
            raise ValueError("combined answer content exceeds 6,000 characters")
        payload = {
            "model": ANSWER_MODEL,
            "messages": [
                {"role": "system", "content": system_content},
                {"role": "user", "content": user_content},
            ],
        }
        raw_body = self._request(self.answer_url, payload, deadline=deadline)
        body = _decode_json(raw_body, "invalid_answer_response")
        return validate_chat_response(body)

    def _request(
        self, url: str, payload: dict[str, object], *, deadline: float | None = None
    ) -> bytes:
        operation_deadline = self._monotonic() + self._operation_timeout
        if deadline is not None:
            if not math.isfinite(deadline):
                raise ValueError("deadline must be finite")
            operation_deadline = min(operation_deadline, deadline)
        for attempt in range(2):
            remaining = operation_deadline - self._monotonic()
            if remaining <= 0:
                raise ModelUnavailable("model_deadline_exceeded")
            timeout = min(self._attempt_timeout, remaining)
            try:
                with self._client.stream(
                    "POST",
                    url,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Accept-Encoding": "identity",
                    },
                    timeout=httpx.Timeout(
                        timeout,
                        connect=min(timeout, 1.0),
                        read=timeout,
                        write=timeout,
                        pool=min(timeout, 1.0),
                    ),
                ) as response:
                    status_code = response.status_code
                    retry_after = response.headers.get("Retry-After")
                    if status_code == 200:
                        return _read_response_body(response)
            except httpx.TimeoutException, httpx.TransportError:
                raise ModelUnavailable("model_transport_failure") from None

            if status_code == 401:
                raise ModelUnauthorized("model_unauthorized", status_code=401)
            if status_code in {429, 503}:
                if attempt == 0:
                    delay = 0.0 if retry_after is None else parse_retry_after(retry_after)
                    remaining = operation_deadline - self._monotonic()
                    if delay is not None and delay < remaining:
                        if delay:
                            self._sleeper(delay)
                        continue
                raise ModelUnavailable("model_unavailable", status_code=status_code)
            raise ModelClientError("model_request_rejected", status_code=status_code)
        raise ModelUnavailable("model_unavailable")


def parse_retry_after(value: str | None) -> float | None:
    """Parse the simulator's bounded seconds form; invalid/missing means no retry."""
    if value is None:
        return None
    candidate = value.strip()
    if not _RETRY_AFTER_PATTERN.fullmatch(candidate):
        return None
    try:
        seconds = float(candidate)
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def _read_response_body(response: httpx.Response) -> bytes:
    content_encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if content_encoding not in {"", "identity"}:
        raise InvalidModelResponse("compressed_model_response")
    if response.is_stream_consumed:
        body = response.content
        if len(body) > MAX_MODEL_RESPONSE_BYTES:
            raise InvalidModelResponse("model_response_too_large")
        return body
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_raw():
        total += len(chunk)
        if total > MAX_MODEL_RESPONSE_BYTES:
            raise InvalidModelResponse("model_response_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


def _decode_json(raw_body: bytes, reason: str) -> object:
    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate response key")
            result[key] = value
        return result

    def reject_constant(_: str) -> None:
        raise ValueError("invalid JSON constant")

    try:
        return json.loads(
            raw_body,
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except ValueError, UnicodeError, RecursionError:
        raise InvalidModelResponse(reason) from None


def validate_embedding_response(body: object, expected_count: int) -> tuple[tuple[float, ...], ...]:
    if type(body) is not dict or set(body) != {"model", "dimensions", "data"}:
        raise InvalidModelResponse("invalid_embedding_response")
    if body["model"] != EMBEDDING_MODEL:
        raise InvalidModelResponse("invalid_embedding_response")
    if type(body["dimensions"]) is not int or body["dimensions"] != VECTOR_DIMENSION:
        raise InvalidModelResponse("invalid_embedding_response")
    records = body["data"]
    if type(records) is not list or len(records) != expected_count:
        raise InvalidModelResponse("invalid_embedding_response")

    vectors: list[tuple[float, ...] | None] = [None] * expected_count
    for record in records:
        if type(record) is not dict or set(record) != {"index", "embedding"}:
            raise InvalidModelResponse("invalid_embedding_response")
        index = record["index"]
        if type(index) is not int or not 0 <= index < expected_count or vectors[index] is not None:
            raise InvalidModelResponse("invalid_embedding_response")
        raw_vector = record["embedding"]
        if type(raw_vector) is not list or len(raw_vector) != VECTOR_DIMENSION:
            raise InvalidModelResponse("invalid_embedding_response")
        if any(type(value) not in {int, float} for value in raw_vector):
            raise InvalidModelResponse("invalid_embedding_response")
        try:
            vector = tuple(float(value) for value in raw_vector)
        except OverflowError, TypeError, ValueError:
            raise InvalidModelResponse("invalid_embedding_response") from None
        if any(not math.isfinite(value) for value in vector):
            raise InvalidModelResponse("invalid_embedding_response")
        vectors[index] = vector

    if any(vector is None for vector in vectors):
        raise InvalidModelResponse("invalid_embedding_response")
    return tuple(vector for vector in vectors if vector is not None)


def validate_chat_response(body: object) -> str:
    if type(body) is not dict or set(body) != {"choices"}:
        raise InvalidModelResponse("invalid_answer_response")
    choices = body["choices"]
    if type(choices) is not list or len(choices) != 1:
        raise InvalidModelResponse("invalid_answer_response")
    choice = choices[0]
    if type(choice) is not dict or set(choice) != {"index", "message", "finish_reason"}:
        raise InvalidModelResponse("invalid_answer_response")
    if type(choice["index"]) is not int or choice["index"] != 0:
        raise InvalidModelResponse("invalid_answer_response")
    message = choice["message"]
    if type(message) is not dict or set(message) != {"role", "content"}:
        raise InvalidModelResponse("invalid_answer_response")
    if message["role"] != "assistant" or type(message["content"]) is not str:
        raise InvalidModelResponse("invalid_answer_response")
    if len(message["content"]) > MAX_ANSWER_OUTPUT_CHARS:
        raise InvalidModelResponse("invalid_answer_response")
    if choice["finish_reason"] != "stop":
        raise InvalidModelResponse("invalid_answer_response")
    return message["content"]
