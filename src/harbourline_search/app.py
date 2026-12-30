import logging
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from .access import IdentityUnavailable, load_identity_map, resolve_bearer
from .answering import answer_question
from .model_client import ModelClient, ModelClientError
from .models import ErrorCode, ErrorDetail, ErrorEnvelope, SearchRequest
from .retrieval import search_documents
from .settings import Settings, load_settings
from .storage import DocumentStore, StoreError

ERRORS: dict[int, tuple[ErrorCode, str]] = {
    400: ("invalid_request", "Invalid request."),
    401: ("unauthorized", "Unauthorized."),
    404: ("not_found", "Not found."),
    405: ("method_not_allowed", "Method not allowed."),
    415: ("unsupported_media_type", "Unsupported media type."),
    500: ("internal", "Internal error."),
    501: ("not_implemented", "Not implemented."),
    503: ("embedding_unavailable", "Embedding unavailable."),
}
_LOGGER = logging.getLogger(__name__)


def error_response(status: int) -> JSONResponse:
    status = status if status in ERRORS else 500
    code, message = ERRORS[status]
    body = ErrorEnvelope(error=ErrorDetail(code=code, message=message, retryable=status == 503))
    return JSONResponse(status_code=status, content=body.model_dump())


def install_error_handlers(app: FastAPI) -> None:
    @app.middleware("http")
    async def safe_boundary(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method == "POST" and request.url.path in {"/search", "/answer"}:
            media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                _LOGGER.warning(
                    "request_rejected",
                    extra={"reason": "unsupported_media_type"},
                )
                return error_response(415)
        try:
            return await call_next(request)
        except Exception:
            _LOGGER.error("request_failed", extra={"reason": "internal"})
            return error_response(500)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        _LOGGER.warning("request_rejected", extra={"reason": "invalid_request"})
        return error_response(400)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        reason = {
            401: "unauthorized",
            404: "not_found",
            405: "method_not_allowed",
            500: "internal",
        }.get(error.status_code, "internal")
        _LOGGER.warning("request_rejected", extra={"reason": reason})
        return error_response(error.status_code)


def create_app(identity_path: Path | None = None, *, settings: Settings | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    install_error_handlers(app)
    app.state.identity_path = identity_path
    app.state.settings = settings if settings is not None else load_settings()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/search")
    def search(request: SearchRequest, http_request: Request) -> JSONResponse:
        groups = _require_identity(http_request)
        started = time.perf_counter()
        try:
            store = DocumentStore(http_request.app.state.settings.data_dir)
            store.validate()
            with ModelClient(http_request.app.state.settings) as client:
                response = search_documents(
                    request.query,
                    request.top_k,
                    request.doc_type,
                    groups,
                    store,
                    client.embed,
                )
        except ModelClientError:
            _LOGGER.warning(
                "search_failed",
                extra={"reason": "embedding_unavailable", "duration_ms": _duration_ms(started)},
            )
            return error_response(503)
        except StoreError:
            _LOGGER.error(
                "search_failed",
                extra={"reason": "storage_unavailable", "duration_ms": _duration_ms(started)},
            )
            return error_response(500)
        _LOGGER.info(
            "search_completed",
            extra={"count": len(response.results), "duration_ms": _duration_ms(started)},
        )
        return JSONResponse(content=response.model_dump())

    @app.post("/answer")
    def answer(request: SearchRequest, http_request: Request) -> JSONResponse:
        groups = _require_identity(http_request)
        started = time.perf_counter()
        try:
            store = DocumentStore(http_request.app.state.settings.data_dir)
            store.validate()
            with ModelClient(http_request.app.state.settings) as client:
                response = answer_question(
                    request.query,
                    request.top_k,
                    request.doc_type,
                    groups,
                    store,
                    client,
                )
        except ModelClientError:
            _LOGGER.warning(
                "answer_failed",
                extra={"reason": "embedding_unavailable", "duration_ms": _duration_ms(started)},
            )
            return error_response(503)
        except StoreError:
            _LOGGER.error(
                "answer_failed",
                extra={"reason": "storage_unavailable", "duration_ms": _duration_ms(started)},
            )
            return error_response(500)
        if response.reason in {"model_unavailable", "invalid_model_output"}:
            _LOGGER.warning(
                "answer_degraded",
                extra={
                    "reason": response.reason,
                    "count": len(response.results),
                    "duration_ms": _duration_ms(started),
                },
            )
        else:
            _LOGGER.info(
                "answer_completed",
                extra={
                    "reason": response.reason or "answered",
                    "count": len(response.results),
                    "duration_ms": _duration_ms(started),
                },
            )
        return JSONResponse(content=response.model_dump())

    return app


def _require_identity(request: Request) -> tuple[str, ...]:
    try:
        identity_map = load_identity_map(request.app.state.identity_path)
    except IdentityUnavailable:
        raise HTTPException(status_code=500) from None
    groups = resolve_bearer(request.headers.getlist("authorization"), identity_map)
    if groups is None:
        raise HTTPException(status_code=401)
    return groups


def _duration_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1_000))
