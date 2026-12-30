import pytest

from harbourline_search.chunking import chunk_text
from harbourline_search.text import PreparedText, prepare_text


def _chunk(prepared: PreparedText, **overrides: object):
    options: dict[str, object] = {
        "doc_id": "policy-a",
        "revision": 3,
        "document_fingerprint": "fingerprint-a",
        "max_chars": 120,
        "overlap_chars": 20,
    }
    options.update(overrides)
    return chunk_text(prepared, **options)  # type: ignore[arg-type]


def test_short_text_produces_one_bounded_chunk_with_full_offsets() -> None:
    prepared = prepare_text(b"A short policy.")

    chunks = _chunk(prepared)

    assert len(chunks) == 1
    assert chunks[0].start_offset == 0
    assert chunks[0].end_offset == len(prepared.text)
    assert chunks[0].text == prepared.text
    assert chunks[0].section == ""


def test_chunks_cover_all_text_with_bounded_overlap_and_stable_identity() -> None:
    prepared = prepare_text(("First sentence. Second sentence. Third sentence.\n\n" * 20).encode())

    chunks = _chunk(prepared, max_chars=100, overlap_chars=16)
    repeated = _chunk(prepared, max_chars=100, overlap_chars=16)

    assert len(chunks) > 1
    assert chunks == repeated
    assert chunks[0].start_offset == 0
    assert chunks[-1].end_offset == len(prepared.text)
    assert all(0 < len(chunk.text) <= 100 for chunk in chunks)
    assert all(chunk.end_offset - chunk.start_offset == len(chunk.text) for chunk in chunks)
    assert all(
        next_chunk.start_offset <= chunk.end_offset
        for chunk, next_chunk in zip(chunks, chunks[1:], strict=False)
    )
    assert all(
        next_chunk.start_offset >= chunk.start_offset + 1
        for chunk, next_chunk in zip(chunks, chunks[1:], strict=False)
    )
    assert all(
        chunk.end_offset - next_chunk.start_offset <= 16
        for chunk, next_chunk in zip(chunks, chunks[1:], strict=False)
    )
    assert all(
        prepared.text[chunk.start_offset : chunk.end_offset] == chunk.text for chunk in chunks
    )
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)


def test_boundary_selection_prefers_paragraph_and_sentence_endings() -> None:
    paragraph = "Alpha sentence. Beta sentence.\n\n" + ("Long continuation. " * 20)
    prepared = PreparedText(text=paragraph, headings=())
    chunks = _chunk(prepared, max_chars=40, overlap_chars=5)

    assert chunks[0].text.endswith("\n\n")

    sentences = PreparedText(text="One. Two. Three. Four. " * 10, headings=())
    sentence_chunks = _chunk(sentences, max_chars=24, overlap_chars=4)
    assert sentence_chunks[0].text.endswith(" ")
    assert sentence_chunks[0].text.rstrip().endswith(".")


def test_heading_boundaries_assign_the_correct_section_without_crossing() -> None:
    text = "Opening words.\nFirst section text.\nSecond section text."
    first = text.index("First section")
    second = text.index("Second section")
    prepared = PreparedText(text=text, headings=((first, "First"), (second, "Second")))

    chunks = _chunk(prepared, max_chars=30, overlap_chars=8)

    assert chunks[0].section == ""
    assert any(chunk.section == "First" for chunk in chunks)
    assert any(chunk.section == "Second" for chunk in chunks)
    assert all(chunk.section == prepared.section_at(chunk.start_offset) for chunk in chunks)
    assert any(chunk.end_offset == second for chunk in chunks)


def test_unicode_offsets_are_python_character_offsets() -> None:
    prepared = PreparedText(text="🙂 café 漢字. " * 12, headings=())

    chunks = _chunk(prepared, max_chars=25, overlap_chars=5)

    assert chunks[0].start_offset == 0
    assert chunks[-1].end_offset == len(prepared.text)
    assert all(
        prepared.text[chunk.start_offset : chunk.end_offset] == chunk.text for chunk in chunks
    )
    assert all(chunk.end_offset - chunk.start_offset == len(chunk.text) for chunk in chunks)


def test_long_unbroken_text_with_zero_overlap_always_progresses() -> None:
    prepared = PreparedText(text="x" * 1_001, headings=())

    chunks = _chunk(prepared, max_chars=100, overlap_chars=0)

    assert [chunk.start_offset for chunk in chunks] == list(range(0, 1_001, 100))
    assert chunks[-1].end_offset == 1_001
    assert all(len(chunk.text) <= 100 for chunk in chunks)


def test_prefix_counts_toward_embedding_input_limit() -> None:
    prepared = PreparedText(text="abcdefghijklmnopqrstuvwxyz", headings=())

    chunks = _chunk(
        prepared,
        max_chars=20,
        overlap_chars=2,
        embedding_prefix="SYS:",
        max_embedding_chars=10,
    )

    assert all(len(chunk.embedding_input) <= 10 for chunk in chunks)
    assert all(chunk.embedding_input == "SYS:" + chunk.text for chunk in chunks)


def test_chunk_identity_changes_with_document_fingerprint() -> None:
    prepared = PreparedText(text="Stable content.", headings=())

    original = _chunk(prepared)[0]
    changed = _chunk(prepared, document_fingerprint="fingerprint-b")[0]

    assert original.chunk_id != changed.chunk_id
    assert original.chunk_sha256 == changed.chunk_sha256


@pytest.mark.parametrize(
    "options",
    [
        {"max_chars": 0},
        {"max_chars": 10, "overlap_chars": 10},
        {"embedding_prefix": "long", "max_embedding_chars": 4},
        {"revision": True},
    ],
)
def test_invalid_chunk_options_are_rejected(options: dict[str, object]) -> None:
    prepared = PreparedText(text="Some source text.", headings=())

    with pytest.raises(ValueError):
        _chunk(prepared, **options)
