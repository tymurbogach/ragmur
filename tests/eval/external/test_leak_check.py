"""Tests del control anti-fuga externo con datos inventados.

El lado sellado se inyecta a mano (`SealedSets`): ningún test abre los
sellados reales. El lado externo es una raíz inventada en `tmp_path`.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest
from eval.external.leak_check import ScanStats, SealedSets

from eval.external import leak_check

LONG_QUERY = "Esta es una pregunta inventada lo bastante larga para contar"
LONG_CLAIM = "Esta afirmación inventada es lo bastante larga para contar"
LONG_DOC = "Este documento inventado es lo bastante largo para contar siempre"
LONG_PASSAGE = "Este pasaje inventado de corpus es lo bastante largo para contar"


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_gz(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, mode="wt", encoding="utf-8") as stream:
        for line in lines:
            stream.write(line + "\n")


def _make_root(tmp_path: Path) -> Path:
    """Raíz externa mínima con todos los formatos que revisa el control."""
    _write(
        tmp_path / "miracl_es_qrels/miracl-v1.0-es/topics/topics.miracl-v1.0-es-dev.tsv",
        f"t1\t{LONG_QUERY} uno\n",
    )
    _write(
        tmp_path / "miracl_es_qrels/miracl-v1.0-es/qrels/qrels.miracl-v1.0-es-dev.tsv",
        "t1\tQ0\td1\t1\n",
    )
    corpus = json.dumps({"docid": "d1", "title": "T", "text": LONG_PASSAGE})
    _write_gz(tmp_path / "miracl_es_corpus/miracl-corpus-v1.0-es/docs-0.jsonl.gz", [corpus])
    for index in range(1, 21):
        _write_gz(tmp_path / f"miracl_es_corpus/miracl-corpus-v1.0-es/docs-{index}.jsonl.gz", [])
    for split in ("dev", "test"):
        _write_gz(
            tmp_path / f"mldr_es/mldr-v1.0-es/{split}.jsonl.gz",
            [json.dumps({"query_id": "q1", "query": f"{LONG_QUERY} {split}"})],
        )
        _write(tmp_path / f"mldr_es/qrels/qrels.mldr-v1.0-es-{split}.tsv", "q1\tQ0\tdoc-a\t1\n")
    _write_gz(
        tmp_path / "mldr_es/mldr-v1.0-es/corpus.jsonl.gz",
        [json.dumps({"docid": "doc-a", "text": LONG_PASSAGE})],
    )
    table = pa.table(
        {
            "question": [f"{LONG_QUERY} pdf"],
            "answer": ["Respuesta inventada del PDF"],
            "gt_image_paths": [["images/finance/1/1_page_0001.png"]],
            "question_type": ["comparison"],
            "answer_type": ["text_only"],
            "domain": ["finance"],
            "longdoc_image_paths": [[]],
        }
    )
    target = tmp_path / "unidoc_bench/data/fake-00000-of-00001.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, target)
    row = {
        "question": "q",
        "claim": LONG_CLAIM,
        "references": [LONG_DOC],
        "attribution_label": "attributable",
        "src_dataset": "FakeSet",
        "id": "caso-1",
    }
    for split in ("merged_dev", "merged_test", "test_ood"):
        _write(tmp_path / f"attributionbench/{split}.jsonl", json.dumps(row) + "\n")
    for split in ("dev", "test"):
        aggr = pa.table(
            {
                "dataset": ["FakeNews"],
                "doc": [LONG_DOC],
                "claim": [f"{LONG_CLAIM} {split}"],
                "label": [1],
                "contamination_identifier": [f"fake-{split}"],
            }
        )
        aggr_target = tmp_path / f"llm_aggrefact/data/{split}-00000-of-00001.parquet"
        aggr_target.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(aggr, aggr_target)
    return tmp_path


def _empty_sealed() -> SealedSets:
    return SealedSets(ids=frozenset(), text_hashes=frozenset(), sources=())


def test_normalize_text_folds_and_strips() -> None:
    assert leak_check.normalize_text("  Hola,  MUNDO... —¿Qué TAL? ") == "hola mundo qué tal"
    assert leak_check.normalize_text("ﬁne") == "fine"


def test_text_hash_ignores_case_and_punctuation() -> None:
    first = leak_check.text_hash(" ¡Esta oración inventada es lo bastante larga para contar! ")
    second = leak_check.text_hash("esta oración inventada es lo bastante larga para contar")
    assert first == second != ""


def test_text_hash_ignores_short_texts() -> None:
    assert leak_check.text_hash("") == ""
    assert leak_check.text_hash("hola") == ""
    assert leak_check.text_hash("1") == ""


def test_find_overlaps_clean_with_empty_sealed(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    offenders, stats = leak_check.find_overlaps(_empty_sealed(), include_corpus=True, root=root)
    assert offenders == []
    assert stats.cases == 1 + 2 + 1 + 3 + 2
    assert stats.passages == 1 + 1


def test_find_overlaps_flags_seeded_text(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    disguised = f"¡¡{LONG_CLAIM.upper()}...!!"
    sealed = SealedSets(
        ids=frozenset(),
        text_hashes=frozenset({leak_check.text_hash(disguised)}),
        sources=("inventado",),
    )
    offenders, _ = leak_check.find_overlaps(sealed, include_corpus=False, root=root)
    assert "attributionbench:caso-1" in offenders


def test_find_overlaps_flags_seeded_id(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    sealed = SealedSets(
        ids=frozenset({"miracl-es-dev:t1"}), text_hashes=frozenset(), sources=("inventado",)
    )
    offenders, _ = leak_check.find_overlaps(sealed, include_corpus=False, root=root)
    assert offenders == ["miracl-es-dev:t1"]


def test_find_overlaps_corpus_only_when_requested(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    sealed = SealedSets(
        ids=frozenset(),
        text_hashes=frozenset({leak_check.text_hash(LONG_PASSAGE)}),
        sources=("inventado",),
    )
    full, _ = leak_check.find_overlaps(sealed, include_corpus=True, root=root)
    assert "miracl-es:passage:d1" in full
    fast, _ = leak_check.find_overlaps(sealed, include_corpus=False, root=root)
    assert full and fast == []


def test_load_sealed_tolerates_missing_files(tmp_path: Path) -> None:
    sealed = leak_check.load_sealed(repo_root=tmp_path)
    assert isinstance(sealed.ids, frozenset)
    assert isinstance(sealed.text_hashes, frozenset)


def test_main_clean_reports_count(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(leak_check, "load_sealed", lambda repo_root=None: _empty_sealed())
    monkeypatch.setattr(
        leak_check,
        "find_overlaps",
        lambda sealed, **kwargs: ([], ScanStats(cases=5)),
    )
    assert leak_check.main([]) == 0
    assert capsys.readouterr().out == "anti-fuga externa en verde: 5 casos revisados\n"


def test_main_overlap_lists_ids_and_hides_sealed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sealed_text = "Este texto sellado inventado es largo y nunca debe imprimirse"
    monkeypatch.setattr(leak_check, "load_sealed", lambda repo_root=None: _empty_sealed())
    monkeypatch.setattr(
        leak_check,
        "find_overlaps",
        lambda sealed, **kwargs: (["externo:caso-9"], ScanStats(cases=3, passages=2)),
    )
    assert leak_check.main(["--fast"]) == 1
    out = capsys.readouterr().out
    assert "externo:caso-9" in out
    assert sealed_text not in out
