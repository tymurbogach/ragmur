"""Cargador sellado de mFACE-es (ciclo Q, Q00).

mFACE (Aharoni et al., 2023) da resúmenes de noticias de XLSum juzgados por
personas. Cada fila trae el artículo entero (`input`), un resumen (`summary`),
el sistema que lo escribió y la pregunta q2: «¿todo el resumen se atribuye al
artículo?». Tres evaluadores responden sí (1) o no (0); `q2_avg` es la media.

La etiqueta sale solo de las personas, por mayoría de q2:

- `q2_avg > 0,5`: apoyada (`supported`).
- `q2_avg < 0,5`: no apoyada (`unsupported`).
- `q2_avg == 0,5`: empate (dos evaluadores en desacuerdo). Se quita y se cuenta.

Las columnas `e2e_nli_score`, `e2e_nli_logprob` y `rouge*` son salida de un
modelo o de una métrica automática: no se leen nunca. El lector de PyArrow
solo convierte las columnas de `COLUMNS` (lista cerrada).

Duplicados: dos sistemas a veces escriben el mismo resumen para el mismo
artículo. Se unen en un par. El CSV no dice cuántos evaluadores tuvo cada fila
(el 0,5 delata filas con dos), así que la mayoría de todas las respuestas no
se puede calcular exacta. Regla usada: el par se queda si todas sus filas dan
la misma mayoría; si discrepan, se quita y se cuenta como conflicto.

Los 4 artículos que también están en SEAHORSE `test` (examen M06) se quitan
por su `doc_id`. `eval.external.leak_check --q-exams` lo comprueba además por
contención de texto.

Acceso: el único accesor de las filas de examen es
`eval.external.leak_check.q_exams`. `_load_pairs` es interna (filas antes del
filtro anti-fuga) y solo la usan `q_exams` y la pasada anti-fuga 2 (Q01).

Sellado: este módulo nunca imprime ni registra textos; solo recuentos.
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.csv as pa_csv  # type: ignore[import-untyped]

from eval.external.registry import default_root, ensure_file

logger = logging.getLogger(__name__)

DATASET: Final[str] = "mface"
RELATIVE_PATH: Final[str] = "mface/mface_annotated_data.csv"
LANGUAGE: Final[str] = "spanish"
# Artículos de mFACE-es que también son artículos de SEAHORSE `test` (examen M06):
# `xlsum_spanish-test-184`, `-2354`, `-1889` y `-2833`, emparejados por texto.
SEAHORSE_TEST_DOCS: Final[frozenset[str]] = frozenset({"3214", "3245", "3272", "3285"})
_TEXT_COLUMNS: Final[tuple[str, ...]] = ("id", "doc_id", "lang", "input", "summary", "system")
_SCORE_COLUMNS: Final[tuple[str, ...]] = ("q2_min", "q2_avg", "q2_max")
# Lista cerrada de columnas que se leen. Ninguna puntuación de modelo entra aquí.
COLUMNS: Final[tuple[str, ...]] = (*_TEXT_COLUMNS, *_SCORE_COLUMNS)
_TOLERANCE: Final[float] = 1e-6
_BLOCK_SIZE: Final[int] = 1 << 24  # Bloques de 16 MiB al leer el CSV.

RowLabel = Literal["supported", "unsupported", "tie"]
Label = Literal["supported", "unsupported"]


@dataclass(frozen=True, slots=True)
class MfaceRow:
    """Una fila de mFACE-es tal como viene, con su etiqueta por mayoría."""

    row_id: str
    doc_id: str
    system: str
    article: str
    summary: str
    q2_min: float
    q2_avg: float
    q2_max: float

    @property
    def label(self) -> RowLabel:
        """Mayoría de q2 de esta fila."""
        return row_label(self.q2_avg)

    @property
    def unanimous(self) -> bool:
        """Todos los evaluadores dijeron lo mismo (todos sí o todos no)."""
        return math.isclose(self.q2_min, 1.0, abs_tol=_TOLERANCE) or math.isclose(
            self.q2_max, 0.0, abs_tol=_TOLERANCE
        )


@dataclass(frozen=True, slots=True)
class MfacePair:
    """Un par puntuable: artículo (premisa) y resumen (frase), ya sin duplicados."""

    pair_id: str
    doc_id: str
    article: str
    summary: str
    systems: tuple[str, ...]
    row_ids: tuple[str, ...]
    label: Label
    unanimous: bool


@dataclass
class MfaceCounts:
    """Recuentos por etapa y clase (nunca texto)."""

    stages: dict[str, dict[str, int]] = field(default_factory=dict)
    duplicate_rows_merged: int = 0
    articles: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """Forma serializable para el resumen JSON."""
        return {
            "stages": self.stages,
            "duplicate_rows_merged": self.duplicate_rows_merged,
            "articles": self.articles,
        }


def row_label(q2_avg: float) -> RowLabel:
    """Etiqueta por mayoría de q2 con tolerancia: 0,5 exacto es empate."""
    if math.isclose(q2_avg, 0.5, abs_tol=_TOLERANCE):
        return "tie"
    return "supported" if q2_avg > 0.5 else "unsupported"


def iter_rows(path: Path) -> Iterator[MfaceRow]:
    """Filas en español del CSV, de forma perezosa y solo con `COLUMNS`."""
    reader = pa_csv.open_csv(
        path,
        read_options=pa_csv.ReadOptions(block_size=_BLOCK_SIZE),
        parse_options=pa_csv.ParseOptions(newlines_in_values=True),
        convert_options=pa_csv.ConvertOptions(
            include_columns=list(COLUMNS),
            column_types={
                **{name: pa.string() for name in _TEXT_COLUMNS},
                **{name: pa.float64() for name in _SCORE_COLUMNS},
            },
        ),
    )
    for batch in reader:
        data = batch.to_pydict()
        for index, lang in enumerate(data["lang"]):
            if lang != LANGUAGE:
                continue
            yield MfaceRow(
                row_id=str(data["id"][index]),
                doc_id=str(data["doc_id"][index]),
                system=str(data["system"][index]),
                article=str(data["input"][index]),
                summary=str(data["summary"][index]),
                q2_min=float(data["q2_min"][index]),
                q2_avg=float(data["q2_avg"][index]),
                q2_max=float(data["q2_max"][index]),
            )


def _key(row: MfaceRow) -> tuple[str, str]:
    """Clave de duplicado: mismo artículo y mismo resumen (espacios colapsados)."""
    return " ".join(row.article.split()), " ".join(row.summary.split())


def _class_counts(labels: Iterable[str]) -> dict[str, int]:
    counts = Counter(labels)
    return {name: counts[name] for name in sorted(counts)} | {"total": sum(counts.values())}


def build_pairs(
    rows: Iterable[MfaceRow], *, excluded_docs: frozenset[str] = SEAHORSE_TEST_DOCS
) -> tuple[list[MfacePair], MfaceCounts]:
    """Etiqueta, une duplicados y quita empates, conflictos y artículos excluidos.

    Orden fijo: filas → pares (duplicados unidos) → sin conflictos → sin empates
    → sin artículos excluidos. Cada etapa deja sus recuentos por clase.
    """
    counts = MfaceCounts()
    groups: dict[tuple[str, str], list[MfaceRow]] = {}
    all_rows: list[MfaceRow] = []
    for row in rows:
        all_rows.append(row)
        groups.setdefault(_key(row), []).append(row)
    counts.stages["rows"] = _class_counts(row.label for row in all_rows)
    counts.duplicate_rows_merged = len(all_rows) - len(groups)

    merged: list[tuple[str, list[MfaceRow]]] = []
    for members in groups.values():
        labels = {member.label for member in members}
        merged.append((labels.pop() if len(labels) == 1 else "conflict", members))
    counts.stages["pairs"] = _class_counts(label for label, _ in merged)

    pairs: list[MfacePair] = []
    for label, members in merged:
        if label not in ("supported", "unsupported"):
            continue
        ordered = sorted(members, key=lambda member: int(member.row_id))
        first = ordered[0]
        pairs.append(
            MfacePair(
                pair_id=f"mface-es-{first.row_id}",
                doc_id=first.doc_id,
                article=first.article,
                summary=first.summary,
                systems=tuple(sorted({member.system for member in ordered})),
                row_ids=tuple(member.row_id for member in ordered),
                label="supported" if label == "supported" else "unsupported",
                unanimous=all(member.unanimous for member in ordered),
            )
        )
    counts.stages["without_ties_and_conflicts"] = _class_counts(pair.label for pair in pairs)

    kept = [pair for pair in pairs if pair.doc_id not in excluded_docs]
    counts.stages["without_seahorse_test_docs"] = _class_counts(pair.label for pair in kept)
    counts.articles = {
        "all": len({row.doc_id for row in all_rows}),
        "excluded_seahorse_test": len({row.doc_id for row in all_rows} & excluded_docs),
        "kept": len({pair.doc_id for pair in kept}),
    }
    kept.sort(key=lambda pair: int(pair.row_ids[0]))
    return kept, counts


def _load_pairs(root: Path | None = None) -> tuple[list[MfacePair], MfaceCounts]:
    """Pares de mFACE-es ANTES de la pasada anti-fuga, con el hash comprobado.

    Interna a propósito (guion bajo): no es el examen. El único acceso a las
    filas de examen es `eval.external.leak_check.q_exams`, que además quita lo
    que coincide con lo que B1 vio o con la práctica. Q06 no debe llamar aquí.
    """
    path = ensure_file(RELATIVE_PATH, root if root is not None else default_root())
    pairs, counts = build_pairs(iter_rows(path))
    logger.info("mface-es: %d pares antes del anti-fuga", len(pairs))
    return pairs, counts


def load_articles(root: Path | None = None) -> dict[str, str]:
    """Artículo de cada `doc_id` de mFACE-es, sin excluir ninguno (para comprobar)."""
    path = ensure_file(RELATIVE_PATH, root if root is not None else default_root())
    return {row.doc_id: row.article for row in iter_rows(path)}
