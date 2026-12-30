"""Access-filtered, deterministic in-process vector retrieval."""

import math
from collections.abc import Callable
from dataclasses import dataclass

from .model_client import VECTOR_DIMENSION, InvalidModelResponse
from .models import SearchResponse, SearchResult
from .storage import DocumentStore, StoredChunk

type EmbedQuery = Callable[[list[str]], tuple[tuple[float, ...], ...]]


@dataclass(frozen=True)
class RankedChunk:
    stored: StoredChunk
    score: float


def search_documents(
    query: str,
    top_k: int,
    doc_type: str | None,
    caller_groups: tuple[str, ...],
    store: DocumentStore,
    embed_query: EmbedQuery,
) -> SearchResponse:
    """Filter by ACL in SQLite, embed one query, then score and select results."""
    ranked = retrieve_chunks(query, top_k, doc_type, caller_groups, store, embed_query)
    results = [
        SearchResult(
            doc_id=item.stored.document.doc_id,
            revision=item.stored.document.revision,
            chunk_id=item.stored.chunk.chunk_id,
            title=item.stored.document.title,
            section=item.stored.chunk.section,
            score=item.score,
            snippet=_snippet(item.stored.chunk.text),
        )
        for item in ranked
    ]
    return SearchResponse(results=results, degraded=False)


def retrieve_chunks(
    query: str,
    top_k: int,
    doc_type: str | None,
    caller_groups: tuple[str, ...],
    store: DocumentStore,
    embed_query: EmbedQuery,
) -> tuple[RankedChunk, ...]:
    """Return ranked authorized chunks for both search and answer pipelines."""
    allowed_groups = tuple(sorted({*caller_groups, "public"}))
    candidates = store.accessible_chunks(allowed_groups, doc_type)
    if not candidates:
        return ()

    query_vectors = embed_query([query])
    if len(query_vectors) != 1:
        raise InvalidModelResponse("invalid_query_embedding")
    query_vector = query_vectors[0]
    if len(query_vector) != VECTOR_DIMENSION or any(
        type(value) not in {int, float} or not math.isfinite(value) for value in query_vector
    ):
        raise InvalidModelResponse("invalid_query_embedding")

    scored = [
        RankedChunk(item, _cosine_similarity(query_vector, item.chunk.embedding))
        for item in candidates
    ]
    scored.sort(
        key=lambda item: (
            -item.score,
            item.stored.document.doc_id,
            item.stored.document.revision,
            item.stored.chunk.chunk_id,
        )
    )
    return tuple(scored[:top_k])


def _cosine_similarity(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != VECTOR_DIMENSION or len(right) != VECTOR_DIMENSION:
        raise InvalidModelResponse("invalid_query_embedding")
    left_scale = max(abs(value) for value in left)
    right_scale = max(abs(value) for value in right)
    if left_scale == 0.0 or right_scale == 0.0:
        return 0.0
    scaled_left = tuple(value / left_scale for value in left)
    scaled_right = tuple(value / right_scale for value in right)
    left_norm = math.hypot(*scaled_left)
    right_norm = math.hypot(*scaled_right)
    score = math.fsum(
        (left_value / left_norm) * (right_value / right_norm)
        for left_value, right_value in zip(scaled_left, scaled_right, strict=True)
    )
    return max(-1.0, min(1.0, score))


def _snippet(text: str) -> str:
    return " ".join(text.split())[:500]
