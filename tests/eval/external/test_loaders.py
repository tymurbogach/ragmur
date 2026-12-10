"""Tests de los cargadores externos con ficheros inventados en `tmp_path`.

Ningún test toca los datos reales ni la red: cada formato se reconstruye en
miniatura (gz, jsonl, tsv, parquet) con contenido inventado.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest
from eval.phase1.nli_data import half_of

from eval.external import loaders

MIRACL_TOPICS = "miracl_es_qrels/miracl-v1.0-es/topics/topics.miracl-v1.0-es-dev.tsv"
MIRACL_QRELS = "miracl_es_qrels/miracl-v1.0-es/qrels/qrels.miracl-v1.0-es-dev.tsv"
MIRACL_CORPUS = "miracl_es_corpus/miracl-corpus-v1.0-es"


def _write(path: Path, content: str) -> None:
    """Escribe un fichero de texto creando sus carpetas."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_gz(path: Path, lines: list[str]) -> None:
    """Escribe un jsonl.gz con las líneas dadas."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, mode="wt", encoding="utf-8") as stream:
        for line in lines:
            stream.write(line + "\n")


def _miracl_root(tmp_path: Path) -> Path:
    """Raíz inventada con temas, qrels y 21 ficheros de corpus."""
    _write(tmp_path / MIRACL_TOPICS, "t1\tPrimera pregunta inventada de prueba\nt2\tSegunda\n")
    _write(tmp_path / MIRACL_QRELS, "t1\tQ0\td1\t1\nt1\tQ0\td2\t0\nt2\tQ0\td3\t1\n")
    corpus = [
        '{"docid": "d1", "title": "Titulo uno", "text": "Texto del pasaje uno"}',
        '{"docid": "d3", "title": "Titulo tres", "text": "Texto del pasaje tres"}',
    ]
    _write_gz(tmp_path / MIRACL_CORPUS / "docs-0.jsonl.gz", corpus)
    for index in range(1, 21):
        _write_gz(tmp_path / MIRACL_CORPUS / f"docs-{index}.jsonl.gz", [])
    return tmp_path


def test_miracl_cases_map_qrels_scores(tmp_path: Path) -> None:
    root = _miracl_root(tmp_path)
    cases = {case.case_id: case for case in loaders.iter_miracl_cases(root)}
    assert set(cases) == {"miracl-es-dev:t1", "miracl-es-dev:t2"}
    assert cases["miracl-es-dev:t1"].relevant_ids == frozenset({"d1"})
    assert cases["miracl-es-dev:t2"].relevant_ids == frozenset({"d3"})
    first = cases["miracl-es-dev:t1"]
    assert first.query == "Primera pregunta inventada de prueba"
    assert first.official_test is False
    assert first.language == "es"
    assert first.dataset == "miracl-es"


def test_miracl_corpus_streams_passages(tmp_path: Path) -> None:
    root = _miracl_root(tmp_path)
    passages = list(loaders.iter_miracl_corpus(root))
    assert [(p.doc_id, p.title) for p in passages] == [("d1", "Titulo uno"), ("d3", "Titulo tres")]
    assert all(isinstance(p.text, str) and p.text for p in passages)


def test_half_matches_half_of_and_ignores_order(tmp_path: Path) -> None:
    root = _miracl_root(tmp_path)
    cases = list(loaders.iter_miracl_cases(root))
    for case in cases:
        assert case.half == half_of(case.case_id)
    forward = [case.case_id for case in loaders.by_half(cases, "selection")]
    backward = [case.case_id for case in loaders.by_half(list(reversed(cases)), "selection")]
    assert set(forward) == set(backward)
    assert len(forward) + len(loaders.by_half(cases, "confirmation")) == len(cases)


def test_by_half_rejects_unknown_half() -> None:
    with pytest.raises(ValueError, match="mitad inválida"):
        loaders.by_half([], "mitad")


def _mldr_root(tmp_path: Path) -> Path:
    """Raíz inventada con dev, test, qrels y corpus de MLDR-es."""
    for split in ("dev", "test"):
        _write_gz(
            tmp_path / f"mldr_es/mldr-v1.0-es/{split}.jsonl.gz",
            [
                json.dumps(
                    {
                        "query_id": "q1",
                        "query": "Pregunta larga inventada uno",
                        "positive_passages": [],
                    }
                ),
                json.dumps(
                    {
                        "query_id": "q2",
                        "query": "Pregunta larga inventada dos",
                        "positive_passages": [],
                    }
                ),
            ],
        )
        _write(tmp_path / f"mldr_es/qrels/qrels.mldr-v1.0-es-{split}.tsv", "q1\tQ0\tdoc-a\t1\n")
    _write_gz(
        tmp_path / "mldr_es/mldr-v1.0-es/corpus.jsonl.gz",
        ['{"docid": "doc-a", "text": "Documento largo inventado"}'],
    )
    return tmp_path


def test_mldr_dev_and_test_flags(tmp_path: Path) -> None:
    root = _mldr_root(tmp_path)
    dev = list(loaders.iter_mldr_cases("dev", root))
    test = list(loaders.iter_mldr_cases("test", root))
    assert [case.case_id for case in dev] == ["mldr-es-dev:q1", "mldr-es-dev:q2"]
    assert dev[0].relevant_ids == frozenset({"doc-a"})
    assert dev[1].relevant_ids == frozenset()
    assert all(not case.official_test for case in dev)
    assert all(case.official_test for case in test)
    assert all(case.language == "es" for case in (*dev, *test))


def test_mldr_rejects_train_split(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="partición MLDR inválida"):
        list(loaders.iter_mldr_cases("train", tmp_path))


def test_mldr_corpus_entries(tmp_path: Path) -> None:
    root = _mldr_root(tmp_path)
    passages = list(loaders.iter_mldr_corpus(root))
    assert [(p.doc_id, p.text) for p in passages] == [("doc-a", "Documento largo inventado")]


def _unidoc_root(tmp_path: Path) -> Path:
    """Raíz inventada con un parquet de UniDoc-Bench de dos preguntas."""
    table = pa.table(
        {
            "question": ["¿Pregunta inventada número uno?", "¿Pregunta inventada número dos?"],
            "answer": ["Respuesta una", "Respuesta dos"],
            "gt_image_paths": [
                ["images/finance/111/111_page_0002.png", "images/finance/111/111_page_0003.png"],
                ["images/legal/222/222_page_0001.png"],
            ],
            "question_type": ["comparison", "extraction"],
            "answer_type": ["text_only", "image_only"],
            "domain": ["finance", "legal"],
            "longdoc_image_paths": [[], []],
        }
    )
    target = tmp_path / "unidoc_bench/data/fake-00000-of-00001.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, target)
    return tmp_path


def test_unidoc_pages_doc_and_stable_id(tmp_path: Path) -> None:
    root = _unidoc_root(tmp_path)
    first = list(loaders.iter_unidoc_cases(root))
    second = list(loaders.iter_unidoc_cases(root))
    assert [case.case_id for case in first] == [case.case_id for case in second]
    assert first[0].gt_pages == frozenset(
        {"finance/111/111_page_0002", "finance/111/111_page_0003"}
    )
    assert first[0].doc_id == "finance/111"
    assert first[0].domain == "finance"
    assert first[0].question_type == "comparison"
    assert first[0].answer_type == "text_only"
    assert first[1].answer_type == "image_only"
    assert first[0].official_test is True
    assert first[0].language == "en"
    assert loaders.unidoc_required_pdfs(first[0]) == ("finance/111.pdf",)
    assert loaders.unidoc_required_pdfs(first[1]) == ("legal/222.pdf",)
    for case in first:
        assert case.half == half_of(case.case_id)


def _attribution_root(tmp_path: Path) -> Path:
    """Raíz inventada con las tres particiones de AttributionBench."""
    rows = [
        {
            "question": "q",
            "claim": "Afirmación que sí apoya el documento inventado",
            "claim_raw_string": "x",
            "response": "r",
            "references": ["Documento inventado número uno con contexto suficiente"],
            "attribution_label": "attributable",
            "src_dataset": "FakeSet",
            "id": "caso-1",
        },
        {
            "question": "q",
            "claim": "Afirmación que no apoya el documento inventado",
            "claim_raw_string": "x",
            "response": "r",
            "references": ["Documento inventado número dos con contexto suficiente"],
            "attribution_label": "not attributable",
            "src_dataset": "FakeSet",
            "id": "caso-2",
        },
    ]
    for split in ("merged_dev", "merged_test", "test_ood"):
        _write(
            tmp_path / f"attributionbench/{split}.jsonl",
            "\n".join(json.dumps(row) for row in rows) + "\n",
        )
    return tmp_path


def test_attribution_label_mapping_and_flags(tmp_path: Path) -> None:
    root = _attribution_root(tmp_path)
    dev = list(loaders.iter_attributionbench_cases("merged_dev", root))
    ood = list(loaders.iter_attributionbench_cases("test_ood", root))
    assert [case.supported for case in dev] == [True, False]
    assert dev[0].case_id == "attributionbench:caso-1"
    assert dev[0].source == "FakeSet"
    assert "Documento inventado número uno" in dev[0].document
    assert all(case.language == "en" for case in dev)
    assert all(not case.official_test for case in dev)
    assert all(case.official_test for case in ood)


def test_attribution_rejects_bad_label(tmp_path: Path) -> None:
    _write(
        tmp_path / "attributionbench/merged_dev.jsonl",
        json.dumps(
            {
                "question": "q",
                "claim": "Afirmación inventada con etiqueta rara",
                "references": ["Documento inventado"],
                "attribution_label": "quizás",
                "src_dataset": "FakeSet",
                "id": "caso-x",
            }
        )
        + "\n",
    )
    with pytest.raises(ValueError, match="etiqueta inválida"):
        list(loaders.iter_attributionbench_cases("merged_dev", tmp_path))


def _aggrefact_root(tmp_path: Path) -> Path:
    """Raíz inventada con dev y test de LLM-AggreFact en parquet."""
    for split in ("dev", "test"):
        table = pa.table(
            {
                "dataset": ["FakeNews"],
                "doc": ["Documento inventado para la prueba de etiquetas"],
                "claim": ["Afirmación inventada para la prueba de etiquetas"],
                "label": [1 if split == "dev" else 0],
                "contamination_identifier": [f"fake-{split}-1"],
            }
        )
        target = tmp_path / f"llm_aggrefact/data/{split}-00000-of-00001.parquet"
        target.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, target)
    return tmp_path


def test_aggrefact_label_mapping_and_flags(tmp_path: Path) -> None:
    root = _aggrefact_root(tmp_path)
    dev = list(loaders.iter_llm_aggrefact_cases("dev", root))
    test = list(loaders.iter_llm_aggrefact_cases("test", root))
    assert dev[0].supported is True
    assert test[0].supported is False
    assert dev[0].case_id == "llm-aggrefact:fake-dev-1"
    assert dev[0].source == "FakeNews"
    assert dev[0].official_test is False
    assert test[0].official_test is True
    assert dev[0].language == "en"


def test_aggrefact_rejects_bad_label(tmp_path: Path) -> None:
    table = pa.table(
        {
            "dataset": ["FakeNews"],
            "doc": ["Documento inventado"],
            "claim": ["Afirmación inventada con etiqueta rara"],
            "label": [2],
            "contamination_identifier": ["fake-x"],
        }
    )
    target = tmp_path / "llm_aggrefact/data/dev-00000-of-00001.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, target)
    with pytest.raises(ValueError, match="etiqueta inválida"):
        list(loaders.iter_llm_aggrefact_cases("dev", tmp_path))


RAGBENCH = "open_ragbench/pdf/arxiv"


def _ragbench_root(tmp_path: Path) -> Path:
    """Raíz inventada de Open RAGBench: dos artículos y dos preguntas."""
    papers = {
        "1111.00001v1": {
            "id": "1111.00001v1",
            "title": "Titulo inventado uno",
            "abstract": "Resumen inventado uno",
            "sections": [
                {"section_id": 0, "text": "# Intro\nTexto uno", "tables": {}, "images": {}},
                {
                    "section_id": 1,
                    "text": "# Datos\n![table_0](table_0)\n![img-0.jpeg](img-0.jpeg)",
                    "tables": {"table_0": "| a | b |"},
                    "images": {"img-0.jpeg": "QkFTRTY0"},
                },
            ],
        },
        "2222.00002v1": {
            "id": "2222.00002v1",
            "title": "Titulo inventado dos",
            "abstract": "Resumen inventado dos",
            "sections": [],
        },
    }
    for doc_id, paper in papers.items():
        _write(tmp_path / RAGBENCH / "corpus" / f"{doc_id}.json", json.dumps(paper))
    queries = {
        "q-b": {"query": "Pregunta inventada b", "type": "extractive", "source": "text-table"},
        "q-a": {"query": "Pregunta inventada a", "type": "abstractive", "source": "text"},
    }
    qrels = {
        "q-b": {"doc_id": "1111.00001v1", "section_id": 1},
        "q-a": {"doc_id": "1111.00001v1", "section_id": 0},
    }
    _write(tmp_path / RAGBENCH / "queries.json", json.dumps(queries))
    _write(tmp_path / RAGBENCH / "qrels.json", json.dumps(qrels))
    return tmp_path


def test_ragbench_cases_sorted_with_label_and_half(tmp_path: Path) -> None:
    root = _ragbench_root(tmp_path)
    cases = list(loaders.iter_open_ragbench_cases(root))
    assert [case.case_id for case in cases] == ["open-ragbench:q-a", "open-ragbench:q-b"]
    assert cases[1].doc_id == "1111.00001v1" and cases[1].section_id == 1
    assert cases[1].query_type == "extractive" and cases[1].source == "text-table"
    assert cases[0].language == "en"
    for case in cases:
        assert case.half == half_of(case.case_id)


def test_ragbench_rejects_unlabelled_query_and_bad_section(tmp_path: Path) -> None:
    root = _ragbench_root(tmp_path)
    qrels_path = root / RAGBENCH / "qrels.json"
    qrels = json.loads(qrels_path.read_text(encoding="utf-8"))
    del qrels["q-a"]
    qrels_path.write_text(json.dumps(qrels), encoding="utf-8")
    with pytest.raises(ValueError, match="mismas preguntas"):
        list(loaders.iter_open_ragbench_cases(root))
    qrels["q-a"] = {"doc_id": "1111.00001v1", "section_id": -1}
    qrels_path.write_text(json.dumps(qrels), encoding="utf-8")
    with pytest.raises(ValueError, match="sección inválida"):
        list(loaders.iter_open_ragbench_cases(root))


def test_ragbench_papers_keep_tables_and_drop_image_bytes(tmp_path: Path) -> None:
    root = _ragbench_root(tmp_path)
    papers = {paper.doc_id: paper for paper in loaders.iter_open_ragbench_papers(root)}
    first = papers["1111.00001v1"]
    assert first.title == "Titulo inventado uno"
    assert len(first.sections) == 2
    assert first.sections[1].tables == (("table_0", "| a | b |"),)
    assert first.sections[1].image_ids == ("img-0.jpeg",)
    assert "QkFTRTY0" not in repr(first)
    assert papers["2222.00002v1"].sections == ()
    assert papers["2222.00002v1"].abstract == "Resumen inventado dos"


def test_ragbench_paper_rejects_wrong_id_or_order(tmp_path: Path) -> None:
    root = _ragbench_root(tmp_path)
    path = root / RAGBENCH / "corpus" / "1111.00001v1.json"
    paper = json.loads(path.read_text(encoding="utf-8"))
    paper["sections"][1]["section_id"] = 5
    path.write_text(json.dumps(paper), encoding="utf-8")
    with pytest.raises(ValueError, match="desordenada"):
        list(loaders.iter_open_ragbench_papers(root))
    paper["sections"][1]["section_id"] = 1
    paper["id"] = "otro"
    path.write_text(json.dumps(paper), encoding="utf-8")
    with pytest.raises(ValueError, match="otro id"):
        list(loaders.iter_open_ragbench_papers(root))


def test_ragbench_corpus_digest_changes_with_any_file(tmp_path: Path) -> None:
    root = _ragbench_root(tmp_path)
    count, digest = loaders.open_ragbench_corpus_digest(root)
    assert count == 2
    assert loaders.open_ragbench_corpus_digest(root) == (count, digest)
    path = root / RAGBENCH / "corpus" / "2222.00002v1.json"
    path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert loaders.open_ragbench_corpus_digest(root)[1] != digest
