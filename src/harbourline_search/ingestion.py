"""Prepare, embed, fingerprint, and atomically publish the fixed text snapshot."""

import hashlib
import json
import logging
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from .access import IdentityMap, IdentityUnavailable, load_identity_map, validate_document_groups
from .chunking import (
    CHUNKER_VERSION,
    DEFAULT_CHUNK_CHARS,
    DEFAULT_OVERLAP_CHARS,
    chunk_text,
)
from .ingest_lock import IngestLockBusy, ingest_lock
from .manifest import load_manifest
from .model_client import (
    EMBEDDING_MODEL,
    MAX_EMBEDDING_BATCH,
    MAX_EMBEDDING_INPUT_CHARS,
    VECTOR_DIMENSION,
    InvalidModelResponse,
    ModelClient,
    ModelClientError,
    ModelUnauthorized,
    ModelUnavailable,
)
from .settings import Settings
from .storage import Chunk, Document, DocumentStore, InvalidDocument, StoreError
from .text import prepare_text

TEXT_PREPARATION_VERSION = "prepare-text-v1"
EMBEDDING_PREFIX = ""
PREFIX_TEMPLATE_VERSION = "no-prefix-v1"
_LOGGER = logging.getLogger(__name__)

type EmbedBatch = Callable[[Sequence[str]], tuple[tuple[float, ...], ...]]


@dataclass
class IngestSummary:
    indexed: int = 0
    unchanged: int = 0
    skipped: int = 0
    chunks: int = 0
    current_doc_id: str | None = None


def default_round_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "round1"


def ingest_snapshot(
    round_dir: Path,
    identity_map: IdentityMap,
    store: DocumentStore,
    embed_batch: EmbedBatch,
    *,
    summary: IngestSummary | None = None,
    output: TextIO = sys.stdout,
) -> IngestSummary:
    """Index usable manifest records and leave each committed document complete."""
    progress = summary if summary is not None else IngestSummary()
    for item in load_manifest(round_dir):
        row = item.row
        progress.current_doc_id = row.doc_id
        if row.tombstone:
            _skip(progress, row.doc_id, "tombstone_out_of_scope", output)
            continue
        if item.content is None:
            _skip(progress, row.doc_id, "missing_content", output)
            continue
        try:
            groups = validate_document_groups(identity_map, row.groups)
        except ValueError:
            _skip(progress, row.doc_id, "invalid_groups", output)
            continue

        source_sha256 = hashlib.sha256(item.content).hexdigest()
        fingerprint = _document_fingerprint(
            doc_id=row.doc_id,
            revision=row.revision,
            title=row.title,
            doc_type=row.doc_type,
            groups=groups,
            source_sha256=source_sha256,
        )
        document = Document(
            doc_id=row.doc_id,
            revision=row.revision,
            title=row.title,
            doc_type=row.doc_type,
            source_sha256=source_sha256,
            chunker_version=CHUNKER_VERSION,
            embedding_model=EMBEDDING_MODEL,
            ingest_fingerprint=fingerprint,
        )
        existing = store.get_complete_document(row.doc_id, row.revision)
        if existing == document:
            progress.unchanged += 1
            progress.current_doc_id = None
            continue

        try:
            prepared = prepare_text(item.content)
        except ValueError as error:
            reason = str(error)
            if reason not in {"invalid_encoding", "empty_content"}:
                reason = "invalid_content"
            _skip(progress, row.doc_id, reason, output)
            continue

        chunks = chunk_text(
            prepared,
            doc_id=row.doc_id,
            revision=row.revision,
            document_fingerprint=fingerprint,
            max_chars=DEFAULT_CHUNK_CHARS,
            overlap_chars=DEFAULT_OVERLAP_CHARS,
            embedding_prefix=EMBEDDING_PREFIX,
            max_embedding_chars=MAX_EMBEDDING_INPUT_CHARS,
            chunker_version=CHUNKER_VERSION,
        )
        vectors: list[tuple[float, ...]] = []
        for batch_start in range(0, len(chunks), MAX_EMBEDDING_BATCH):
            chunk_batch = chunks[batch_start : batch_start + MAX_EMBEDDING_BATCH]
            batch_vectors = embed_batch([chunk.embedding_input for chunk in chunk_batch])
            if len(batch_vectors) != len(chunk_batch):
                raise InvalidDocument("Embedding batch result count is invalid.")
            vectors.extend(batch_vectors)

        if len(vectors) != len(chunks):
            raise InvalidDocument("Document embedding count is invalid.")
        stored_chunks = tuple(
            Chunk(
                chunk_id=chunk.chunk_id,
                ordinal=chunk.ordinal,
                start_offset=chunk.start_offset,
                end_offset=chunk.end_offset,
                section=chunk.section,
                text=chunk.text,
                embedding=vector,
                chunk_sha256=chunk.chunk_sha256,
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        )
        store.replace_document(document, groups, stored_chunks)
        progress.indexed += 1
        progress.chunks += len(stored_chunks)
        progress.current_doc_id = None
    return progress


def run_ingestion(
    settings: Settings,
    round_dir: Path | None = None,
    *,
    identity_path: Path | None = None,
    output: TextIO = sys.stdout,
    error_output: TextIO = sys.stderr,
) -> int:
    """Run one locked ingestion, mapping failures to the contract exit codes."""
    summary = IngestSummary()
    started = time.perf_counter()
    _LOGGER.info("ingestion_started")
    try:
        with ingest_lock(settings.data_dir):
            identity_map = load_identity_map(identity_path)
            store = DocumentStore(settings.data_dir)
            store.initialize()
            directory = round_dir if round_dir is not None else default_round_dir()
            with ModelClient(settings) as client:
                ingest_snapshot(
                    directory,
                    identity_map,
                    store,
                    client.embed,
                    summary=summary,
                    output=output,
                )
    except IngestLockBusy:
        _print_failure(error_output, "ingestion_locked", summary, started)
        _print_summary(output, summary)
        return 1
    except ModelUnauthorized:
        _print_failure(error_output, "embedding_unauthorized", summary, started)
        _print_summary(output, summary)
        return 2
    except IdentityUnavailable:
        _print_failure(error_output, "identity_unavailable", summary, started)
        _print_summary(output, summary)
        return 1
    except InvalidModelResponse:
        _print_failure(error_output, "invalid_model_response", summary, started)
        _print_summary(output, summary)
        return 1
    except ModelUnavailable:
        _print_failure(error_output, "model_unavailable", summary, started)
        _print_summary(output, summary)
        return 1
    except ModelClientError, StoreError, OSError, ValueError, TypeError, OverflowError:
        _print_failure(error_output, "ingestion_failed", summary, started)
        _print_summary(output, summary)
        return 1
    _LOGGER.info(
        "ingestion_completed",
        extra={
            "indexed": summary.indexed,
            "unchanged": summary.unchanged,
            "skipped": summary.skipped,
            "chunks": summary.chunks,
            "duration_ms": _duration_ms(started),
            "reason": "complete",
        },
    )
    _print_summary(output, summary)
    return 0


def _document_fingerprint(
    *,
    doc_id: str,
    revision: int,
    title: str,
    doc_type: str,
    groups: tuple[str, ...],
    source_sha256: str,
) -> str:
    config = {
        "doc_id": doc_id,
        "revision": revision,
        "title": title,
        "doc_type": doc_type,
        "groups": list(groups),
        "source_sha256": source_sha256,
        "text_preparation_version": TEXT_PREPARATION_VERSION,
        "chunker_version": CHUNKER_VERSION,
        "chunk_chars": DEFAULT_CHUNK_CHARS,
        "overlap_chars": DEFAULT_OVERLAP_CHARS,
        "embedding_prefix": EMBEDDING_PREFIX,
        "prefix_template_version": PREFIX_TEMPLATE_VERSION,
        "embedding_model": EMBEDDING_MODEL,
        "embedding_dimension": VECTOR_DIMENSION,
        "max_embedding_input_chars": MAX_EMBEDDING_INPUT_CHARS,
    }
    canonical = json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _skip(summary: IngestSummary, doc_id: str, reason: str, output: TextIO) -> None:
    summary.skipped += 1
    summary.current_doc_id = None
    _LOGGER.warning("ingestion_document_skipped", extra={"doc_id": doc_id, "reason": reason})
    print(f"Skipped document doc_id={doc_id} reason={reason}.", file=output)


def _print_failure(output: TextIO, reason: str, summary: IngestSummary, started: float) -> None:
    suffix = f" doc_id={summary.current_doc_id}" if summary.current_doc_id else ""
    extra: dict[str, str | int] = {
        "reason": reason,
        "duration_ms": _duration_ms(started),
        "indexed": summary.indexed,
        "unchanged": summary.unchanged,
        "skipped": summary.skipped,
        "chunks": summary.chunks,
    }
    if summary.current_doc_id is not None:
        extra["doc_id"] = summary.current_doc_id
    _LOGGER.error("ingestion_failed", extra=extra)
    print(f"Ingestion stopped reason={reason}{suffix}.", file=output)


def _duration_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1_000))


def _print_summary(output: TextIO, summary: IngestSummary) -> None:
    print(
        "Ingestion summary "
        f"indexed={summary.indexed} unchanged={summary.unchanged} "
        f"skipped={summary.skipped} chunks={summary.chunks}.",
        file=output,
    )
