"""Particiones de MessIRve-es: filtro, disyunción por artículo y sellado del examen."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from eval.external.messirve import Query

from eval.external import messirve


def _row(number: int, **changes: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": number,
        "query": f"consulta {number}",
        "docid": f"{number}#0",
        "match_score": 1.0,
        "expanded_search": False,
        "answer_type": "feat_snip",
    }
    return row | changes


def _queries(split: str, start: int, count: int) -> list[Query]:
    return messirve.eligible([_row(n) for n in range(start, start + count)], split)


SIZES = {"p1": 5, "p2": 8, "exam": 6}


@pytest.mark.parametrize(
    "changes",
    [{"match_score": 0.9}, {"expanded_search": True}, {"answer_type": "rich_list"}],
)
def test_eligible_drops_rows_outside_the_filter(changes: dict[str, Any]) -> None:
    assert messirve.eligible([_row(1, **changes)], "train") == []


def test_normalize_ignores_case_accents_and_punctuation() -> None:
    assert messirve.normalize("¿Cuántos  AÑOS?") == messirve.normalize("cuantos anos")


def test_select_keeps_one_query_per_article() -> None:
    rows = [_row(1), _row(2, docid="1#7"), _row(3)]
    chosen, counts = messirve.select(messirve.eligible(rows, "train"), set())
    assert sorted(query.article for query in chosen) == ["1", "3"]
    assert counts["articles"] == 2


def test_select_drops_duplicates_and_blocked_queries() -> None:
    rows = [_row(1, query="¿Qué es?"), _row(2, query="que es"), _row(3, query="fuga")]
    chosen, counts = messirve.select(messirve.eligible(rows, "train"), {"fuga"})
    assert len(chosen) == 1
    assert counts["duplicate"] == 1
    assert counts["blocked"] == 1


def test_partition_is_disjoint_by_article_and_deterministic() -> None:
    train, test = _queries("train", 0, 40), _queries("test", 1000, 20)
    first, _ = messirve.partition(train, test, [], SIZES)
    second, _ = messirve.partition(list(reversed(train)), list(reversed(test)), [], SIZES)
    assert first == second
    articles = [query.article for split in first.values() for query in split]
    assert len(articles) == len(set(articles)) == sum(SIZES.values())


def test_partition_excludes_miracl_train_and_train_texts_from_the_exam() -> None:
    train = _queries("train", 0, 40)
    test = [
        *_queries("test", 1000, 8),
        Query(id="test:x", query="consulta 3", docid="5000#0"),
    ]
    splits, counts = messirve.partition(train, test, ["consulta 1001"], SIZES)
    exam = {query.query for query in splits["exam"]}
    assert "consulta 3" not in exam
    assert "consulta 1001" not in exam
    assert counts["test"]["blocked"] == 2


def test_partition_fails_when_there_are_not_enough_articles() -> None:
    with pytest.raises(ValueError, match="artículos insuficientes"):
        messirve.partition(_queries("train", 0, 4), _queries("test", 1000, 20), [], SIZES)


def test_distractors_fill_to_the_minimum_index_size() -> None:
    assert messirve.distractor_count(120_000) == 180_000
    assert messirve.distractor_count(260_000) == 100_000


def _write_split(tmp_path: Path, name: str, queries: list[Query], sha: str) -> Path:
    payload = [{"id": q.id, "query": q.query, "docid": q.docid} for q in queries]
    messirve.split_path(name, tmp_path).write_text(json.dumps(payload), encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"splits": {name: {"sha256": sha}}}), encoding="utf-8")
    return manifest


def test_the_exam_cannot_be_loaded_without_the_explicit_flag(tmp_path: Path) -> None:
    queries = _queries("test", 0, 3)
    manifest = _write_split(tmp_path, "exam", queries, messirve.fingerprint(queries))
    with pytest.raises(messirve.SealedExamError):
        messirve.load_split("exam", out_dir=tmp_path, manifest=manifest)
    loaded = messirve.load_split("exam", allow_exam=True, out_dir=tmp_path, manifest=manifest)
    assert loaded == queries


def test_load_split_rejects_a_file_that_does_not_match_its_fingerprint(tmp_path: Path) -> None:
    manifest = _write_split(tmp_path, "p1", _queries("train", 0, 3), "0" * 64)
    with pytest.raises(ValueError, match="huella"):
        messirve.load_split("p1", out_dir=tmp_path, manifest=manifest)


def test_main_prints_no_query_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = {
        "counts": {},
        "passages": {},
        "splits": {"exam": {"n": 1, "sha256": "abc", "ids": ["test:secreto"]}},
    }
    monkeypatch.setattr(messirve, "prepare", lambda _root: summary)
    assert messirve.main() == 0
    assert "secreto" not in capsys.readouterr().out
