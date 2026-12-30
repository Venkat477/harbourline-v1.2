"""Deterministic, section-aware chunks over prepared UTF-8 text."""

import hashlib
import json
import re
from dataclasses import dataclass

from .text import PreparedText

CHUNKER_VERSION = "paragraph-sentence-v1"
DEFAULT_CHUNK_CHARS = 800
DEFAULT_OVERLAP_CHARS = 120
MAX_EMBEDDING_CHARS = 4_000

_SENTENCE_END = re.compile(r"[.!?](?:[\"')\]]*)\s+")


@dataclass(frozen=True)
class TextChunk:
    chunk_id: str
    ordinal: int
    start_offset: int
    end_offset: int
    section: str
    text: str
    embedding_input: str
    chunk_sha256: str


def chunk_text(
    prepared: PreparedText,
    *,
    doc_id: str,
    revision: int,
    document_fingerprint: str,
    max_chars: int = DEFAULT_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
    embedding_prefix: str = "",
    max_embedding_chars: int = MAX_EMBEDDING_CHARS,
    chunker_version: str = CHUNKER_VERSION,
) -> tuple[TextChunk, ...]:
    """Split prepared text with stable IDs, source offsets, and bounded model input."""
    _validate_options(
        doc_id,
        revision,
        document_fingerprint,
        max_chars,
        overlap_chars,
        embedding_prefix,
        max_embedding_chars,
        chunker_version,
    )
    text = prepared.text
    if not text:
        raise ValueError("text must not be empty")

    size_limit = min(max_chars, max_embedding_chars - len(embedding_prefix))
    headings = tuple(position for position, _ in prepared.headings if 0 <= position < len(text))
    chunks: list[TextChunk] = []
    start = 0
    while start < len(text):
        hard_end = min(start + size_limit, len(text))
        next_heading = next((position for position in headings if position > start), None)
        if next_heading is not None and next_heading <= hard_end:
            end = next_heading
        elif hard_end == len(text):
            end = hard_end
        else:
            end = _choose_boundary(text, start, hard_end, max_chars=size_limit)

        if end <= start:
            end = hard_end
        chunk_value = text[start:end]
        if not chunk_value:
            raise ValueError("chunking produced an empty chunk")
        content_hash = hashlib.sha256(chunk_value.encode("utf-8")).hexdigest()
        identity = json.dumps(
            [
                doc_id,
                revision,
                len(chunks),
                chunker_version,
                document_fingerprint,
                embedding_prefix,
                content_hash,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        chunks.append(
            TextChunk(
                chunk_id=hashlib.sha256(identity).hexdigest(),
                ordinal=len(chunks),
                start_offset=start,
                end_offset=end,
                section=prepared.section_at(start),
                text=chunk_value,
                embedding_input=embedding_prefix + chunk_value,
                chunk_sha256=content_hash,
            )
        )
        if end == len(text):
            break

        section_start = max((position for position in headings if position <= end), default=0)
        next_start = max(start + 1, end - overlap_chars, section_start)
        start = min(next_start, end)

    return tuple(chunks)


def _choose_boundary(text: str, start: int, hard_end: int, *, max_chars: int) -> int:
    lower = start + max(1, max_chars // 2)
    window = text[lower:hard_end]

    paragraph = window.rfind("\n\n")
    if paragraph >= 0:
        return lower + paragraph + 2

    sentence_ends = tuple(_SENTENCE_END.finditer(window))
    if sentence_ends:
        return lower + sentence_ends[-1].end()

    whitespace = max(window.rfind(" "), window.rfind("\n"), window.rfind("\t"))
    if whitespace >= 0:
        return lower + whitespace + 1

    return hard_end


def _validate_options(
    doc_id: str,
    revision: int,
    document_fingerprint: str,
    max_chars: int,
    overlap_chars: int,
    embedding_prefix: str,
    max_embedding_chars: int,
    chunker_version: str,
) -> None:
    if not doc_id or not document_fingerprint or not chunker_version:
        raise ValueError("document identity and chunker version must be non-empty")
    if type(revision) is not int or revision < 0:
        raise ValueError("revision must be a non-negative integer")
    if type(max_chars) is not int or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    if type(overlap_chars) is not int or overlap_chars < 0:
        raise ValueError("overlap_chars must be a non-negative integer")
    if not isinstance(embedding_prefix, str):
        raise ValueError("embedding_prefix must be text")
    if type(max_embedding_chars) is not int or max_embedding_chars < 1:
        raise ValueError("max_embedding_chars must be a positive integer")
    available = min(max_chars, max_embedding_chars - len(embedding_prefix))
    if available < 1 or overlap_chars >= available:
        raise ValueError("embedding input limit and overlap do not permit a valid chunk")
