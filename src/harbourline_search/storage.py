"""SQLite persistence for complete document revisions and their chunks."""

import hashlib
import json
import math
import sqlite3
from collections.abc import Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 1
VECTOR_DIMENSION = 512
DATABASE_NAME = "harbourline.sqlite3"
BUSY_TIMEOUT_SECONDS = 2.0


class StoreError(RuntimeError):
    """Base class for safe storage failures."""


class StoreUnavailable(StoreError):
    """The store is absent, corrupt, or incompatible with this application."""


class InvalidDocument(StoreError):
    """A document or vector violates the persisted data contract."""


@dataclass(frozen=True)
class Document:
    doc_id: str
    revision: int
    title: str
    doc_type: str
    source_sha256: str
    chunker_version: str
    embedding_model: str
    ingest_fingerprint: str


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    ordinal: int
    start_offset: int
    end_offset: int
    section: str
    text: str
    embedding: tuple[float, ...]
    chunk_sha256: str


@dataclass(frozen=True)
class StoredChunk:
    document: Document
    groups: tuple[str, ...]
    chunk: Chunk


_SCHEMA = """
CREATE TABLE schema_meta (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    version INTEGER NOT NULL
);
CREATE TABLE documents (
    doc_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 0),
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL CHECK (doc_type IN ('policy', 'runbook', 'faq')),
    source_sha256 TEXT NOT NULL,
    chunker_version TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    ingest_fingerprint TEXT NOT NULL,
    acl_sha256 TEXT NOT NULL,
    PRIMARY KEY (doc_id, revision)
);
CREATE TABLE document_groups (
    doc_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    group_name TEXT NOT NULL,
    PRIMARY KEY (doc_id, revision, group_name),
    FOREIGN KEY (doc_id, revision) REFERENCES documents(doc_id, revision) ON DELETE CASCADE
);
CREATE INDEX document_groups_by_group
    ON document_groups (group_name, doc_id, revision);
CREATE TABLE chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset INTEGER NOT NULL CHECK (end_offset >= start_offset),
    section TEXT NOT NULL,
    text TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    chunk_sha256 TEXT NOT NULL,
    UNIQUE (doc_id, revision, ordinal),
    FOREIGN KEY (doc_id, revision) REFERENCES documents(doc_id, revision) ON DELETE CASCADE
);
CREATE INDEX chunks_by_document ON chunks (doc_id, revision, ordinal);
"""


class DocumentStore:
    """Per-operation SQLite connections; only initialize() creates the schema."""

    def __init__(self, data_dir: Path):
        self.path = data_dir / DATABASE_NAME

    def initialize(self) -> None:
        """Create a new store or validate the existing one without replacing it."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists():
                with closing(self._connect(create=False)) as connection:
                    self._validate_connection(connection)
                    self._validate_integrity(connection)
                    connection.execute("PRAGMA journal_mode = WAL")
                return
            with closing(self._connect(create=True)) as connection, connection:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
                connection.execute(
                    "INSERT INTO schema_meta (singleton, version) VALUES (1, ?)",
                    (SCHEMA_VERSION,),
                )
                self._validate_connection(connection)
                self._validate_integrity(connection)
        except OSError, sqlite3.Error, StoreError:
            raise StoreUnavailable("Document store is unavailable.") from None

    def validate(self) -> None:
        """Check version and required table structure without initializing a store."""
        try:
            with closing(self._connect(create=False)) as connection:
                self._validate_connection(connection)
                self._validate_integrity(connection)
        except OSError, sqlite3.Error:
            raise StoreUnavailable("Document store is unavailable.") from None

    def replace_document(
        self, document: Document, groups: Iterable[str], chunks: Sequence[Chunk]
    ) -> None:
        """Atomically publish a fully validated revision, replacing older revisions."""
        normalized_groups = _validate_groups(groups)
        validated_chunks = tuple(_validate_chunk(chunk) for chunk in chunks)
        _validate_document(document)
        if not normalized_groups:
            raise InvalidDocument("A document must have at least one access group.")
        if not validated_chunks:
            raise InvalidDocument("A document must contain at least one chunk.")
        if len({chunk.chunk_id for chunk in validated_chunks}) != len(validated_chunks):
            raise InvalidDocument("Chunk identifiers must be unique.")
        if len({chunk.ordinal for chunk in validated_chunks}) != len(validated_chunks):
            raise InvalidDocument("Chunk ordinals must be unique.")

        try:
            with closing(self._connect(create=False)) as connection, connection:
                self._validate_connection(connection)
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("DELETE FROM documents WHERE doc_id = ?", (document.doc_id,))
                connection.execute(
                    """INSERT INTO documents
                       (doc_id, revision, title, doc_type, source_sha256, chunker_version,
                        embedding_model, ingest_fingerprint, acl_sha256)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        document.doc_id,
                        document.revision,
                        document.title,
                        document.doc_type,
                        document.source_sha256,
                        document.chunker_version,
                        document.embedding_model,
                        document.ingest_fingerprint,
                        _acl_digest(normalized_groups),
                    ),
                )
                connection.executemany(
                    "INSERT INTO document_groups (doc_id, revision, group_name) VALUES (?, ?, ?)",
                    [(document.doc_id, document.revision, group) for group in normalized_groups],
                )
                connection.executemany(
                    """INSERT INTO chunks
                       (chunk_id, doc_id, revision, ordinal, start_offset, end_offset, section,
                        text, embedding_json, embedding_model, chunk_sha256)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (
                            chunk.chunk_id,
                            document.doc_id,
                            document.revision,
                            chunk.ordinal,
                            chunk.start_offset,
                            chunk.end_offset,
                            chunk.section,
                            chunk.text,
                            json.dumps(chunk.embedding, separators=(",", ":"), allow_nan=False),
                            document.embedding_model,
                            chunk.chunk_sha256,
                        )
                        for chunk in validated_chunks
                    ],
                )
        except InvalidDocument:
            raise
        except OSError, sqlite3.Error:
            raise StoreUnavailable("Document store is unavailable.") from None

    def accessible_chunks(
        self, groups: Iterable[str], doc_type: str | None = None
    ) -> tuple[StoredChunk, ...]:
        """Return only chunks whose explicit ACL intersects the provided groups."""
        caller_groups = _validate_groups(groups)
        if doc_type is not None and doc_type not in {"policy", "runbook", "faq"}:
            raise InvalidDocument("Document type is invalid.")
        if not caller_groups:
            return ()

        placeholders = ",".join("?" for _ in caller_groups)
        try:
            with closing(self._connect(create=False)) as connection, connection:
                self._validate_connection(connection)
                connection.execute("BEGIN")
                query = f"""SELECT d.doc_id, d.revision, d.title, d.doc_type,
                                  d.source_sha256, d.chunker_version, d.embedding_model,
                                  d.ingest_fingerprint, d.acl_sha256, c.chunk_id, c.ordinal,
                                  c.start_offset, c.end_offset, c.section, c.text,
                                  c.embedding_json, c.chunk_sha256
                           FROM documents AS d
                           JOIN chunks AS c USING (doc_id, revision)
                           WHERE EXISTS (
                             SELECT 1 FROM document_groups AS g
                             WHERE g.doc_id = d.doc_id AND g.revision = d.revision
                               AND g.group_name IN ({placeholders})
                           )"""
                parameters: tuple[object, ...] = caller_groups
                if doc_type is not None:
                    query += " AND d.doc_type = ?"
                    parameters += (doc_type,)
                query += " ORDER BY d.doc_id, d.revision, c.ordinal, c.chunk_id"
                rows = connection.execute(query, parameters).fetchall()
                result = []
                for row in rows:
                    embedding = _decode_embedding(row[15])
                    document = Document(*row[:8])
                    chunk = Chunk(
                        chunk_id=row[9],
                        ordinal=row[10],
                        start_offset=row[11],
                        end_offset=row[12],
                        section=row[13],
                        text=row[14],
                        embedding=embedding,
                        chunk_sha256=row[16],
                    )
                    result.append(
                        StoredChunk(
                            document=document,
                            groups=self._document_groups(connection, document, row[8]),
                            chunk=chunk,
                        )
                    )
                return tuple(result)
        except OSError, sqlite3.Error, ValueError, TypeError:
            raise StoreUnavailable("Document store is unavailable.") from None

    def get_complete_document(self, doc_id: str, revision: int) -> Document | None:
        """Return a document only when its ACL and every stored vector validate."""
        if not doc_id or type(revision) is not int or revision < 0:
            raise InvalidDocument("Document identity is invalid.")
        try:
            with closing(self._connect(create=False)) as connection, connection:
                self._validate_connection(connection)
                connection.execute("BEGIN")
                row = connection.execute(
                    """SELECT doc_id, revision, title, doc_type, source_sha256,
                              chunker_version, embedding_model, ingest_fingerprint, acl_sha256
                       FROM documents WHERE doc_id = ? AND revision = ?""",
                    (doc_id, revision),
                ).fetchone()
                if row is None:
                    return None
                document = Document(*row[:8])
                self._document_groups(connection, document, row[8])
                chunks = connection.execute(
                    """SELECT embedding_model, embedding_json FROM chunks
                       WHERE doc_id = ? AND revision = ?""",
                    (doc_id, revision),
                ).fetchall()
                if not chunks:
                    raise StoreUnavailable("Document store is unavailable.")
                for model, embedding in chunks:
                    if model != document.embedding_model:
                        raise StoreUnavailable("Document store is unavailable.")
                    _decode_embedding(embedding)
                return document
        except OSError, sqlite3.Error, ValueError, TypeError:
            raise StoreUnavailable("Document store is unavailable.") from None

    def _document_groups(
        self, connection: sqlite3.Connection, document: Document, expected_digest: str
    ) -> tuple[str, ...]:
        rows = connection.execute(
            "SELECT group_name FROM document_groups WHERE doc_id = ? AND revision = ?",
            (document.doc_id, document.revision),
        ).fetchall()
        groups = tuple(sorted(row[0] for row in rows))
        if not groups or any(not isinstance(group, str) or not group.strip() for group in groups):
            raise StoreUnavailable("Document store is unavailable.")
        if not isinstance(expected_digest, str) or _acl_digest(groups) != expected_digest:
            raise StoreUnavailable("Document store is unavailable.")
        return groups

    def _connect(self, *, create: bool) -> sqlite3.Connection:
        if not create and not self.path.is_file():
            raise StoreUnavailable("Document store is unavailable.")
        connection = sqlite3.connect(
            self.path,
            timeout=BUSY_TIMEOUT_SECONDS,
            isolation_level=None,
        )
        connection.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_SECONDS * 1000)}")
        connection.execute("PRAGMA foreign_keys = ON")
        if create:
            connection.execute("PRAGMA synchronous = FULL")
        return connection

    @staticmethod
    def _validate_integrity(connection: sqlite3.Connection) -> None:
        integrity = connection.execute("PRAGMA quick_check").fetchone()
        if integrity is None or integrity[0] != "ok":
            raise StoreUnavailable("Document store is unavailable.")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise StoreUnavailable("Document store is unavailable.")

    @staticmethod
    def _validate_connection(connection: sqlite3.Connection) -> None:
        try:
            row = connection.execute(
                "SELECT version FROM schema_meta WHERE singleton = 1"
            ).fetchone()
        except sqlite3.Error:
            raise StoreUnavailable("Document store is unavailable.") from None
        if row is None or row[0] != SCHEMA_VERSION:
            raise StoreUnavailable("Document store is unavailable.")
        required = {"schema_meta", "documents", "document_groups", "chunks"}
        found = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not required <= found:
            raise StoreUnavailable("Document store is unavailable.")
        expected_columns = {
            "schema_meta": {"singleton", "version"},
            "documents": {
                "doc_id",
                "revision",
                "title",
                "doc_type",
                "source_sha256",
                "chunker_version",
                "embedding_model",
                "ingest_fingerprint",
                "acl_sha256",
            },
            "document_groups": {"doc_id", "revision", "group_name"},
            "chunks": {
                "chunk_id",
                "doc_id",
                "revision",
                "ordinal",
                "start_offset",
                "end_offset",
                "section",
                "text",
                "embedding_json",
                "embedding_model",
                "chunk_sha256",
            },
        }
        for table, columns in expected_columns.items():
            info = connection.execute(f"PRAGMA table_info({table})").fetchall()
            actual = {column[1] for column in info}
            if not columns <= actual:
                raise StoreUnavailable("Document store is unavailable.")
            primary_key = tuple(
                column[1] for column in sorted(info, key=lambda item: item[5]) if column[5]
            )
            expected_primary_key = {
                "schema_meta": ("singleton",),
                "documents": ("doc_id", "revision"),
                "document_groups": ("doc_id", "revision", "group_name"),
                "chunks": ("chunk_id",),
            }[table]
            if primary_key != expected_primary_key:
                raise StoreUnavailable("Document store is unavailable.")
        expected_foreign_keys = {
            "document_groups": {
                ("documents", "doc_id", "doc_id", "CASCADE"),
                ("documents", "revision", "revision", "CASCADE"),
            },
            "chunks": {
                ("documents", "doc_id", "doc_id", "CASCADE"),
                ("documents", "revision", "revision", "CASCADE"),
            },
        }
        for table, expected in expected_foreign_keys.items():
            actual = {
                (row[2], row[3], row[4], row[6])
                for row in connection.execute(f"PRAGMA foreign_key_list({table})")
            }
            if actual != expected:
                raise StoreUnavailable("Document store is unavailable.")


def _validate_document(document: Document) -> None:
    if (
        not document.doc_id
        or type(document.revision) is not int
        or document.revision < 0
        or not document.title
        or document.doc_type not in {"policy", "runbook", "faq"}
        or not document.source_sha256
        or not document.chunker_version
        or not document.embedding_model
        or not document.ingest_fingerprint
    ):
        raise InvalidDocument("Document metadata is invalid.")


def _validate_groups(groups: Iterable[str]) -> tuple[str, ...]:
    if isinstance(groups, (str, bytes)):
        raise InvalidDocument("Document groups are invalid.")
    normalized = tuple(groups)
    if any(not isinstance(group, str) or not group.strip() for group in normalized):
        raise InvalidDocument("Document groups are invalid.")
    if len(set(normalized)) != len(normalized):
        raise InvalidDocument("Document groups must be unique.")
    return tuple(sorted(normalized))


def _acl_digest(groups: Sequence[str]) -> str:
    canonical = json.dumps(groups, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _validate_chunk(chunk: Chunk) -> Chunk:
    if (
        not chunk.chunk_id
        or type(chunk.ordinal) is not int
        or chunk.ordinal < 0
        or type(chunk.start_offset) is not int
        or type(chunk.end_offset) is not int
        or chunk.start_offset < 0
        or chunk.end_offset < chunk.start_offset
        or not isinstance(chunk.section, str)
        or not chunk.text
        or not chunk.chunk_sha256
    ):
        raise InvalidDocument("Chunk metadata is invalid.")
    if any(type(value) not in {int, float} for value in chunk.embedding):
        raise InvalidDocument("Embedding vector is invalid.")
    try:
        embedding = tuple(float(value) for value in chunk.embedding)
    except TypeError, ValueError, OverflowError:
        raise InvalidDocument("Embedding vector is invalid.") from None
    if len(embedding) != VECTOR_DIMENSION or any(not math.isfinite(value) for value in embedding):
        raise InvalidDocument("Embedding vector is invalid.")
    return Chunk(
        chunk_id=chunk.chunk_id,
        ordinal=chunk.ordinal,
        start_offset=chunk.start_offset,
        end_offset=chunk.end_offset,
        section=chunk.section,
        text=chunk.text,
        embedding=embedding,
        chunk_sha256=chunk.chunk_sha256,
    )


def _decode_embedding(value: object) -> tuple[float, ...]:
    try:
        decoded = json.loads(value)  # type: ignore[arg-type]
    except json.JSONDecodeError, TypeError:
        raise StoreUnavailable("Document store is unavailable.") from None
    if not isinstance(decoded, list):
        raise StoreUnavailable("Document store is unavailable.")
    if any(type(item) not in {int, float} for item in decoded):
        raise StoreUnavailable("Document store is unavailable.")
    try:
        embedding = tuple(float(item) for item in decoded)
    except ValueError, TypeError, OverflowError:
        raise StoreUnavailable("Document store is unavailable.") from None
    if len(embedding) != VECTOR_DIMENSION or any(not math.isfinite(item) for item in embedding):
        raise StoreUnavailable("Document store is unavailable.")
    return embedding
