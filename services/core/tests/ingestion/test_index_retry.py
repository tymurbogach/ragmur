"""Reintento automático del indexado ante un corte pasajero."""

from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from ragmur.core.config import Settings
from ragmur.ingestion.extractors.core import ExtractionResult
from ragmur.ingestion.indexer import IncompleteCleanupError, Indexer
from ragmur.ingestion.pipeline import IngestionCoordinator


def _coordinator(indexer: Mock, retries: int = 3) -> tuple[IngestionCoordinator, list[float]]:
    settings = Settings(
        api_key_hmac_secret="test-only",
        ingestion_index_retries=retries,
        ingestion_retry_backoff_seconds=2.0,
    )
    coordinator = IngestionCoordinator(Mock(), settings, cast(Indexer, indexer))
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    coordinator.sleep = fake_sleep  # type: ignore[assignment]
    return coordinator, waits


async def _run(coordinator: IngestionCoordinator) -> int:
    extraction = ExtractionResult(fragments=[], page_count=1, warnings=[])
    return await coordinator.index_with_retry(uuid4(), uuid4(), None, "a.txt", extraction)


async def test_retries_after_transient_failure_and_succeeds() -> None:
    indexer = Mock(spec=Indexer)
    indexer.index = AsyncMock(side_effect=[OSError("down"), IncompleteCleanupError("x"), 7])
    coordinator, waits = _coordinator(indexer)
    assert await _run(coordinator) == 7
    assert indexer.index.await_count == 3
    assert waits == [2.0, 4.0]


async def test_gives_up_after_the_last_retry() -> None:
    indexer = Mock(spec=Indexer)
    indexer.index = AsyncMock(side_effect=OSError("down"))
    coordinator, waits = _coordinator(indexer, retries=2)
    with pytest.raises(OSError):
        await _run(coordinator)
    assert indexer.index.await_count == 3
    assert waits == [2.0, 4.0]


async def test_does_not_retry_a_document_without_text() -> None:
    indexer = Mock(spec=Indexer)
    indexer.index = AsyncMock(side_effect=ValueError("no chunks"))
    coordinator, waits = _coordinator(indexer)
    with pytest.raises(ValueError):
        await _run(coordinator)
    assert indexer.index.await_count == 1
    assert waits == []
