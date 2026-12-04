"""Cargadores con tipos para los conjuntos externos que entran en el ciclo R.

Un cargador (loader) lee un fichero de datos y lo convierte en casos con
respuesta conocida: cada caso trae su pregunta, su respuesta anotada y la
mitad (selection o confirmation) que le toca por el hash de su id. La mitad
sirve para ajustar en una mitad y confirmar en la otra, sin mezclarlas.

Todos los cargadores son generadores perezosos (lazy): devuelven los casos de
uno en uno, sin cargar el fichero entero en memoria. Esto importa porque el
corpus de MIRACL-es tiene más de diez millones de pasajes.

Los cargadores solo abren ficheros del registro (`eval/external/registry.py`),
es decir, conjuntos que ENTRAN según `docs/pruebas-fase-1.md`. Nunca abren
sellados (conjuntos reservados para el examen final) ni particiones de
entrenamiento: MIRACL-es solo `dev`, MLDR-es solo `dev` y `test`.

La raíz de datos es de solo lectura y nunca se escribe en ella.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

import pyarrow.parquet as _parquet  # type: ignore[import-untyped]

from eval.external.registry import default_root
from eval.phase1.nli_data import half_of

logger = logging.getLogger(__name__)

Half = Literal["selection", "confirmation"]
HALVES: tuple[str, str] = ("selection", "confirmation")

MIRACL_DATASET = "miracl-es"
MLDR_DATASET = "mldr-es"
UNIDOC_DATASET = "unidoc-bench"
ATTRIBUTION_DATASET = "attributionbench"
AGGREFACT_DATASET = "llm-aggrefact"

_MIRACL_TOPICS = "miracl_es_qrels/miracl-v1.0-es/topics/topics.miracl-v1.0-es-dev.tsv"
_MIRACL_QRELS = "miracl_es_qrels/miracl-v1.0-es/qrels/qrels.miracl-v1.0-es-dev.tsv"
_MIRACL_CORPUS_DIR = "miracl_es_corpus/miracl-corpus-v1.0-es"
_MIRACL_CORPUS_FILES = 21
_MLDR_DIR = "mldr_es/mldr-v1.0-es"
_MLDR_QRELS_DIR = "mldr_es/qrels"
_UNIDOC_DATA_DIR = "unidoc_bench/data"
_ATTRIBUTION_DIR = "attributionbench"
_AGGREFACT_DATA_DIR = "llm_aggrefact/data"

_ATTRIBUTION_SPLITS = ("merged_dev", "merged_test", "test_ood")
_AGGREFACT_SPLITS = ("dev", "test")


@dataclass(frozen=True, slots=True)
class RetrievalCase:
    """Una pregunta con los documentos que la responden (juicios humanos)."""

    case_id: str
    query: str
    relevant_ids: frozenset[str]
    half: Half
    official_test: bool
    language: str
    dataset: str


@dataclass(frozen=True, slots=True)
class Passage:
    """Un fragmento (MIRACL) o documento (MLDR) del corpus donde buscar."""

    doc_id: str
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class PdfCase:
    """Una pregunta sobre un PDF real, con sus páginas de evidencia."""

    case_id: str
    domain: str
    question: str
    answer: str
    gt_pages: frozenset[str]
    doc_id: str
    question_type: str
    half: Half
    official_test: bool
    language: str


@dataclass(frozen=True, slots=True)
class ClaimCase:
    """Un par (documento, afirmación) con su etiqueta humana de apoyo."""

    case_id: str
    source: str
    document: str
    claim: str
    supported: bool
    half: Half
    official_test: bool
    language: str


def _half_of(case_id: str) -> Half:
    """Mitad del caso por el hash de su id (la misma regla que `nli_data`)."""
    return cast(Half, half_of(case_id))


def by_half[CaseT: (RetrievalCase | PdfCase | ClaimCase)](
    cases: Iterable[CaseT], half: str
) -> list[CaseT]:
    """Filtra los casos quedándose solo con los de la mitad pedida.

    La mitad es estable (sale del id) así que no depende del orden.
    """
    if half not in HALVES:
        raise ValueError(f"mitad inválida: {half!r} (vale selection o confirmation)")
    return [case for case in cases if case.half == half]


def _resolve(root: Path | None) -> Path:
    """Raíz de datos: la dada o la del registro por defecto."""
    return root if root is not None else default_root()


def _read_qrels(path: Path) -> dict[str, set[str]]:
    """Lee un qrels TREC (pregunta, Q0, documento, nota) y agrupa por pregunta."""
    grouped: dict[str, set[str]] = {}
    with path.open(encoding="utf-8") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 4:
                raise ValueError(f"{path}:{lineno}: línea qrels con {len(parts)} campos")
            query_id, _, doc_id, score = parts
            try:
                relevant = int(score) > 0
            except ValueError as exc:
                raise ValueError(f"{path}:{lineno}: nota no entera: {score!r}") from exc
            if relevant:
                grouped.setdefault(query_id, set()).add(doc_id)
    return grouped


def iter_miracl_cases(root: Path | None = None) -> Iterator[RetrievalCase]:
    """Preguntas de MIRACL-es `dev` con sus pasajes relevantes (nota > 0)."""
    base = _resolve(root)
    relevant = _read_qrels(base / _MIRACL_QRELS)
    topics_path = base / _MIRACL_TOPICS
    with topics_path.open(encoding="utf-8") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2 or not parts[1].strip():
                logger.warning("miracl dev:%d: tema sin pregunta, se salta", lineno)
                continue
            topic_id, query = parts[0], parts[1]
            case_id = f"{MIRACL_DATASET}-dev:{topic_id}"
            yield RetrievalCase(
                case_id=case_id,
                query=query,
                relevant_ids=frozenset(relevant.get(topic_id, ())),
                half=_half_of(case_id),
                official_test=False,
                language="es",
                dataset=MIRACL_DATASET,
            )


def iter_miracl_corpus(root: Path | None = None) -> Iterator[Passage]:
    """Los 21 ficheros de pasajes de MIRACL-es, de uno en uno (streaming).

    Las líneas ilegibles se saltan y se cuentan: el corpus es enorme y un
    puñado de líneas rotas no debe tumbar la ingesta.
    """
    base = _resolve(root)
    skipped = 0
    yielded = 0
    for index in range(_MIRACL_CORPUS_FILES):
        path = base / _MIRACL_CORPUS_DIR / f"docs-{index}.jsonl.gz"
        with gzip.open(path, mode="rt", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                    doc_id = str(row["docid"])
                    text = str(row["text"])
                    title = str(row.get("title", ""))
                except (ValueError, KeyError, TypeError):
                    skipped += 1
                    continue
                yielded += 1
                yield Passage(doc_id=doc_id, title=title, text=text)
    if skipped:
        logger.warning("miracl corpus: %d líneas ilegibles saltadas", skipped)
    logger.info("miracl corpus: %d pasajes leídos", yielded)


def iter_mldr_cases(split: str, root: Path | None = None) -> Iterator[RetrievalCase]:
    """Preguntas de MLDR-es (`dev` o `test`) con su documento positivo (qrels)."""
    if split not in ("dev", "test"):
        raise ValueError(f"partición MLDR inválida: {split!r} (vale dev o test)")
    base = _resolve(root)
    relevant = _read_qrels(base / _MLDR_QRELS_DIR / f"qrels.mldr-v1.0-es-{split}.tsv")
    queries_path = base / _MLDR_DIR / f"{split}.jsonl.gz"
    with gzip.open(queries_path, mode="rt", encoding="utf-8") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                query_id = str(row["query_id"])
                query = str(row["query"])
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{queries_path}:{lineno}: pregunta ilegible") from exc
            if not query.strip():
                raise ValueError(f"{queries_path}:{lineno}: pregunta vacía")
            case_id = f"{MLDR_DATASET}-{split}:{query_id}"
            yield RetrievalCase(
                case_id=case_id,
                query=query,
                relevant_ids=frozenset(relevant.get(query_id, ())),
                half=_half_of(case_id),
                official_test=split == "test",
                language="es",
                dataset=MLDR_DATASET,
            )


def iter_mldr_corpus(root: Path | None = None) -> Iterator[Passage]:
    """Los documentos largos de MLDR-es, de uno en uno (streaming)."""
    base = _resolve(root)
    path = base / _MLDR_DIR / "corpus.jsonl.gz"
    with gzip.open(path, mode="rt", encoding="utf-8") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                doc_id = str(row["docid"])
                text = str(row["text"])
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{path}:{lineno}: documento ilegible") from exc
            yield Passage(doc_id=doc_id, title="", text=text)


def _unidoc_case_id(domain: str, question: str) -> str:
    """Id estable: SHA-256 del dominio más la pregunta (no hay id único)."""
    digest = hashlib.sha256(f"{domain}\n{question}".encode()).hexdigest()
    return f"{UNIDOC_DATASET}:{digest}"


def _gt_page_id(image_path: str) -> str:
    """Convierte `images/<dominio>/<doc>/<doc>_page_NNNN.png` en id de página."""
    parts = image_path.split("/")
    if len(parts) != 4 or parts[0] != "images" or not parts[3].endswith(".png"):
        raise ValueError(f"ruta de evidencia inesperada: {image_path!r}")
    return "/".join(parts[1:])[: -len(".png")]


def iter_unidoc_cases(root: Path | None = None) -> Iterator[PdfCase]:
    """Preguntas de UniDoc-Bench (8 parquet, uno por dominio), de una en una.

    La evidencia es de nivel de página (`gt_image_paths`): un fragmento
    cuenta como acierto si sale de una de esas páginas.
    """
    base = _resolve(root)
    data_dir = base / _UNIDOC_DATA_DIR
    for parquet_path in sorted(data_dir.glob("*.parquet")):
        reader = _parquet.ParquetFile(parquet_path)
        for batch in reader.iter_batches(batch_size=256):
            table = batch.to_pylist()
            for row in table:
                domain = str(row["domain"])
                question = str(row["question"])
                answer = str(row["answer"])
                gt_paths = row["gt_image_paths"]
                if not question.strip() or not isinstance(gt_paths, list) or not gt_paths:
                    raise ValueError(f"{parquet_path.name}: fila sin pregunta o evidencia")
                gt_pages = frozenset(_gt_page_id(str(path)) for path in gt_paths)
                docs = {page.split("/")[1] for page in gt_pages}
                if len(docs) != 1:
                    raise ValueError(f"{parquet_path.name}: evidencia en varios PDF")
                doc_id = f"{domain}/{next(iter(docs))}"
                case_id = _unidoc_case_id(domain, question)
                yield PdfCase(
                    case_id=case_id,
                    domain=domain,
                    question=question,
                    answer=answer,
                    gt_pages=gt_pages,
                    doc_id=doc_id,
                    question_type=str(row.get("question_type", "unknown")),
                    half=_half_of(case_id),
                    official_test=True,
                    language="en",
                )


def unidoc_required_pdfs(case: PdfCase) -> tuple[str, ...]:
    """Qué PDF necesita cada caso: `<dominio>/<doc>.pdf` (uno por caso)."""
    pdfs = {f"{page.split('/')[0]}/{page.split('/')[1]}.pdf" for page in case.gt_pages}
    return tuple(sorted(pdfs))


def iter_attributionbench_cases(split: str, root: Path | None = None) -> Iterator[ClaimCase]:
    """Pares (documento, afirmación) de AttributionBench con etiqueta humana."""
    if split not in _ATTRIBUTION_SPLITS:
        raise ValueError(f"partición AttributionBench inválida: {split!r}")
    base = _resolve(root)
    path = base / _ATTRIBUTION_DIR / f"{split}.jsonl"
    skipped = 0
    with path.open(encoding="utf-8") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                label = str(row["attribution_label"])
                references = row["references"]
                claim = str(row["claim"])
                source = str(row["src_dataset"])
                row_id = str(row["id"])
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{path}:{lineno}: fila ilegible") from exc
            if label == "attributable":
                supported = True
            elif label == "not attributable":
                supported = False
            else:
                raise ValueError(f"{path}:{lineno}: etiqueta inválida: {label!r}")
            # Un puñado de filas HAGRID de `test_ood` no trae citas: sin
            # documento no hay nada que verificar y se saltan (se cuentan).
            if not isinstance(references, list) or not references:
                skipped += 1
                continue
            if not claim.strip():
                raise ValueError(f"{path}:{lineno}: afirmación vacía")
            case_id = f"{ATTRIBUTION_DATASET}:{row_id}"
            yield ClaimCase(
                case_id=case_id,
                source=source,
                document="\n\n".join(str(reference) for reference in references),
                claim=claim,
                supported=supported,
                half=_half_of(case_id),
                official_test=split != "merged_dev",
                language="en",
            )
    if skipped:
        logger.warning("attributionbench %s: %d filas sin referencias saltadas", split, skipped)


def iter_llm_aggrefact_cases(split: str, root: Path | None = None) -> Iterator[ClaimCase]:
    """Pares (documento, afirmación) de LLM-AggreFact (etiqueta 1 = apoyada)."""
    if split not in _AGGREFACT_SPLITS:
        raise ValueError(f"partición LLM-AggreFact inválida: {split!r}")
    base = _resolve(root)
    path = base / _AGGREFACT_DATA_DIR / f"{split}-00000-of-00001.parquet"
    reader = _parquet.ParquetFile(path)
    for batch in reader.iter_batches(batch_size=512):
        for row in batch.to_pylist():
            raw_label = row["label"]
            label = int(raw_label)
            if label not in (0, 1):
                raise ValueError(f"{path.name}: etiqueta inválida: {raw_label!r}")
            claim = str(row["claim"])
            if not claim.strip():
                raise ValueError(f"{path.name}: afirmación vacía")
            case_id = f"{AGGREFACT_DATASET}:{row['contamination_identifier']}"
            yield ClaimCase(
                case_id=case_id,
                source=str(row["dataset"]),
                document=str(row["doc"]),
                claim=claim,
                supported=label == 1,
                half=_half_of(case_id),
                official_test=split == "test",
                language="en",
            )


__all__ = [
    "AGGREFACT_DATASET",
    "ATTRIBUTION_DATASET",
    "HALVES",
    "MIRACL_DATASET",
    "MLDR_DATASET",
    "UNIDOC_DATASET",
    "ClaimCase",
    "Half",
    "Passage",
    "PdfCase",
    "RetrievalCase",
    "by_half",
    "iter_attributionbench_cases",
    "iter_llm_aggrefact_cases",
    "iter_miracl_cases",
    "iter_miracl_corpus",
    "iter_mldr_cases",
    "iter_mldr_corpus",
    "iter_unidoc_cases",
    "unidoc_required_pdfs",
]
