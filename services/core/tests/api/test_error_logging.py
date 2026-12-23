"""Un 503 deja en el log qué falló, sin el mensaje del error."""

import logging
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from ragmur.main import create_app


async def _cause() -> None:
    try:
        raise RuntimeError("private text")
    except RuntimeError as exc:
        raise HTTPException(503, detail="Search unavailable") from exc


async def _disk() -> None:
    raise OSError("private path")


@pytest.mark.parametrize(
    ("route", "error"), [(_cause, "RuntimeError"), (_disk, "OSError")], ids=["cause", "dependency"]
)
async def test_503_logs_the_error_type_and_not_its_message(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, route: object, error: str
) -> None:
    # `configure_logging` sustituye los manejadores y dejaría a `caplog` sin registros.
    monkeypatch.setattr("ragmur.main.configure_logging", Mock())
    app = create_app()
    app.add_api_route("/boom", route)  # type: ignore[arg-type]
    with caplog.at_level(logging.WARNING, logger="ragmur.main"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            response = await http.get("/boom")

    assert response.status_code == 503
    records = [record.__dict__ for record in caplog.records if record.name == "ragmur.main"]
    assert [(record["path"], record["error"]) for record in records] == [("/boom", error)]
    assert "private" not in caplog.text and "private" not in str(records)
