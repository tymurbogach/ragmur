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


@pytest.mark.parametrize(
    ("system", "group"),
    [
        ("human", "human"),
        ("xxl-best_rouge", "best_rouge"),
        ("xxl_positive_only-best_nli", "best_nli"),
        ("xxl_controlled_multi_nli-best_rouge", "controlled"),
    ],
)
def test_system_group(system: str, group: str) -> None:
    assert prepare_q.system_group(system) == group


def test_write_keeps_metadata_out_of_text(tmp_path: Path) -> None:
    rows = [{"id": "a", "premises": ["p"], "hypothesis": "h", "meta": {"genre": "x"}}]
    prepare_q.write(tmp_path, "exam_x", rows)
    meta = json.loads((tmp_path / "exam_x.meta.json").read_text(encoding="utf-8"))
    assert meta == {"a": {"genre": "x"}}


def test_system_group_rejects_unknown_names() -> None:
    with pytest.raises(ValueError, match="desconocido"):
        prepare_q.system_group("xxl-other")
