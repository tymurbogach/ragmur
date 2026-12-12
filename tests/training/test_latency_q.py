"""Tests de la latencia en pares alternos del ciclo Q."""

from __future__ import annotations

from typing import Any

import pytest

from training import latency_q, score_x


def test_p95_rule() -> None:
    assert latency_q.p95([float(n) for n in range(1, 101)]) == 95.0
    assert latency_q.p95([3.0]) == 3.0


def test_alternate_swaps_the_order_on_each_row(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    def fake(verifier: Any, rows: list[dict[str, Any]], batch_size: int) -> list[Any]:
        calls.extend((verifier, len(rows)) for _ in [0])
        return []

    monkeypatch.setattr(score_x, "score_rows", fake)
    rows = [{"id": str(n)} for n in range(4)]
    verifiers: dict[str, Any] = {"float32": "a", "float16": "b"}
    result = latency_q.alternate(verifiers, rows, count=4, warmup=2)
    timed = [name for name, size in calls[2:] if size == 1]
    assert timed == ["a", "b", "b", "a", "a", "b", "b", "a"]
    assert set(result) == {"float32", "float16", "n"}
    assert result["n"] == 4.0
