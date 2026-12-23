"""Los registros de acceso no deben contener parámetros sensibles."""

import logging

from ragmur.core.logging import AccessQueryFilter, JsonFormatter, error_chain


def test_access_log_omits_query() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %s',
        ("127.0.0.1", "GET", "/v1/documents?owner_id=private", "1.1", 200),
        None,
    )
    AccessQueryFilter().filter(record)
    rendered = JsonFormatter().format(record)
    assert "/v1/documents" in rendered
    assert "private" not in rendered and "owner_id" not in rendered


def test_error_chain_names_the_causes_without_their_messages() -> None:
    try:
        try:
            raise ConnectionError("http://qdrant:6333 private")
        except ConnectionError as exc:
            raise RuntimeError("private") from exc
    except RuntimeError as exc:
        assert error_chain(exc) == "RuntimeError <- ConnectionError"
