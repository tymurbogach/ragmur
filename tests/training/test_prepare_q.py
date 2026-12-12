"""Tests de la preparación de la práctica del ciclo Q."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from training import prepare_q, select_q


def test_checked_rejects_a_file_with_another_hash(tmp_path: Path) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no es el preinscrito"):
        prepare_q.checked(path, "q/constructed/practice.jsonl")


def test_checked_accepts_the_preregistered_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setitem(select_q.INPUT_SHA256, "x", select_q.sha256(path))
    assert prepare_q.checked(path, "x") == path


def test_metadata_keeps_breakdown_fields_and_never_text() -> None:
    rows: list[dict[str, object]] = [
        {
            "id": "a",
            "premises": ["texto"],
            "hypothesis": "frase",
            "label": "supported",
            "type": "date",
            "class": "positive",
            "subtype": "year",
            "detail": "verbatim",
        }
    ]
    meta = prepare_q.metadata(rows)
    assert meta == {
        "a": {"type": "date", "class": "positive", "subtype": "year", "detail": "verbatim"}
    }
    assert "texto" not in json.dumps(meta)
