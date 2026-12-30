import json
import logging

from harbourline_search.logging import JsonFormatter


def test_json_formatter_emits_only_approved_operational_fields() -> None:
    record = logging.LogRecord(
        name="harbourline_search.test",
        level=logging.WARNING,
        pathname="test_logging.py",
        lineno=1,
        msg="safe_event",
        args=(),
        exc_info=None,
    )
    record.doc_id = "fixture-doc"
    record.count = 3
    record.duration_ms = 12
    record.reason = "model_unavailable"
    record.query = "QUERY_CANARY"
    record.document_text = "DOCUMENT_CANARY"
    record.token = "TOKEN_CANARY"
    record.url = "http://model.invalid/?key=URL_CANARY"

    formatted = JsonFormatter().format(record)
    body = json.loads(formatted)

    assert body == {
        "time": body["time"],
        "level": "WARNING",
        "logger": "harbourline_search.test",
        "event": "safe_event",
        "doc_id": "fixture-doc",
        "count": 3,
        "duration_ms": 12,
        "reason": "model_unavailable",
    }
    assert all(
        canary not in formatted
        for canary in (
            "QUERY_CANARY",
            "DOCUMENT_CANARY",
            "TOKEN_CANARY",
            "URL_CANARY",
        )
    )


def test_json_formatter_emits_ingestion_counts() -> None:
    record = logging.LogRecord(
        "harbourline_search.ingestion",
        logging.INFO,
        "ingestion.py",
        1,
        "ingestion_completed",
        (),
        None,
    )
    record.indexed = 20
    record.unchanged = 2
    record.skipped = 1
    record.chunks = 41

    body = json.loads(JsonFormatter().format(record))

    assert body["indexed"] == 20
    assert body["unchanged"] == 2
    assert body["skipped"] == 1
    assert body["chunks"] == 41
