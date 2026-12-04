"""Pares externos para la etapa nli_ext (R07): datos y métricas.

Un par externo une un documento largo con una afirmación (claim) y su
etiqueta humana: apoyada (`supported`) o no apoyada. La etiqueta sale del
conjunto de datos, nunca de un LLM. Este módulo solo prepara esos pares en
el portátil y calcula métricas sobre filas ya puntuadas; el cálculo con GPU
vive en `nli_ext_compute.py` y la orquestación en `nli_ext.py`.

Grupos en orden de prioridad (si el plazo corta, lo primero es lo que más
vale): LLM-AggreFact `test`, AttributionBench `merged_test` y `test_ood`,
AttributionBench `merged_dev` y LLM-AggreFact `dev` (diagnóstico).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Final, Literal

from eval.external import loaders
from eval.phase1 import nli_data

Family = Literal["attributionbench", "llm-aggrefact"]

# Ventanas (windows): trozos en que el verificador parte un documento largo
# para que quepa en su ventana de 512 tokens. Un par con 1 ventana cupo
# entero; con más, el documento excedía la ventana y se recorrió por partes.
WINDOW_BUCKETS: Final[tuple[str, ...]] = ("1", "2-3", "4-8", "9+")


@dataclass(frozen=True, slots=True)
class GroupSpec:
    """Un bloque de pares con su partición oficial y su orden de medida."""

    group_id: str
    family: Family
    split: str


GROUPS: Final[tuple[GroupSpec, ...]] = (
    GroupSpec("aggrefact-test", "llm-aggrefact", "test"),
    GroupSpec("attribution-merged_test", "attributionbench", "merged_test"),
    GroupSpec("attribution-test_ood", "attributionbench", "test_ood"),
    GroupSpec("attribution-merged_dev", "attributionbench", "merged_dev"),
    GroupSpec("aggrefact-dev", "llm-aggrefact", "dev"),
)


def attribution_label(value: str) -> bool:
    """Traduce la etiqueta de AttributionBench a apoyada o no."""
    if value == "attributable":
        return True
    if value == "not attributable":
        return False
    raise ValueError(f"etiqueta de AttributionBench inválida: {value!r}")


def aggrefact_label(value: int) -> bool:
    """Traduce la etiqueta de LLM-AggreFact (1 apoyada, 0 no) a booleano."""
    if value == 1:
        return True
    if value == 0:
        return False
    raise ValueError(f"etiqueta de LLM-AggreFact inválida: {value!r}")


def iter_group_cases(spec: GroupSpec) -> Iterator[loaders.ClaimCase]:
    """Produce los casos de un grupo con el cargador que le toca."""
    if spec.family == "attributionbench":
        yield from loaders.iter_attributionbench_cases(spec.split)
    else:
        yield from loaders.iter_llm_aggrefact_cases(spec.split)


def family_source(spec: GroupSpec, case: loaders.ClaimCase) -> str:
    """Fuente con familia (`attributionbench/X`, `llm-aggrefact/Y`)."""
    return f"{spec.family}/{case.source}"


def case_payload(spec: GroupSpec, case: loaders.ClaimCase) -> dict[str, Any]:
    """Fila compacta que viaja al contenedor (documento y afirmación)."""
    return {
        "id": case.case_id,
        "document": case.document,
        "claim": case.claim,
        "supported": case.supported,
        "source": family_source(spec, case),
        "split": spec.split,
        "family": spec.family,
        "half": case.half,
        "official_test": case.official_test,
    }


def count_group_lines(spec: GroupSpec) -> int:
    """Filas totales del fichero de un grupo, sin convertir a casos.

    Sirve para contar cuántas filas se saltaron (sin referencias): el total
    menos las convertidas. Solo lectura del disco, sin cargar el contenido.
    """
    from eval.external.registry import default_root

    base = default_root()
    if spec.family == "attributionbench":
        path = base / "attributionbench" / f"{spec.split}.jsonl"
        total = 0
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    total += 1
        return total
    import pyarrow.parquet as _parquet  # type: ignore[import-untyped]

    path = base / "llm_aggrefact" / "data" / f"{spec.split}-00000-of-00001.parquet"
    return int(_parquet.ParquetFile(path).metadata.num_rows)


def build_group_payload(spec: GroupSpec) -> tuple[list[dict[str, Any]], int]:
    """Construye las filas de un grupo y cuenta las filas saltadas."""
    rows = [case_payload(spec, case) for case in iter_group_cases(spec)]
    skipped = count_group_lines(spec) - len(rows)
    return rows, max(0, skipped)


def bucket_of(n_windows: int) -> str:
    """Cajón de ventanas de un par (1, 2-3, 4-8 o 9+)."""
    if n_windows <= 1:
        return "1"
    if n_windows <= 3:
        return "2-3"
    if n_windows <= 8:
        return "4-8"
    return "9+"


def is_supported(
    entailment: float,
    contradiction: float,
    supported: float,
    weak: float,
    contradiction_threshold: float,
    conflict_margin: float,
) -> bool:
    """Dice si el servicio aceptaría la afirmación como apoyada.

    Es la misma regla de la ruta `/verify` y de `nli_data.apply_verdict`: la
    contradicción sobre su umbral gana salvo apoyo fuerte con margen, y si no
    el apoyo sobre 0,90 vale `supported`.
    """
    return (
        nli_data.apply_verdict(
            entailment,
            contradiction,
            supported,
            weak,
            contradiction_threshold,
            conflict_margin,
        )
        == "supported"
    )


def rate(positives: int, accepted_pos: int, negatives: int, accepted_neg: int) -> dict[str, Any]:
    """FS y recall con intervalo de Wilson del FS.

    FS (respaldo falso): parte de afirmaciones no apoyadas que el servicio
    acepta como apoyadas. Recall de apoyo: parte de apoyadas que acepta.
    """
    trials = positives + negatives
    false_support = accepted_neg / negatives if negatives else 0.0
    recall = accepted_pos / positives if positives else 0.0
    low, high = nli_data.wilson(accepted_neg, negatives)
    return {
        "n": trials,
        "n_supported": positives,
        "n_not_supported": negatives,
        "fs": round(false_support, 4),
        "recall": round(recall, 4),
        "wilson_lo": round(low, 4),
        "wilson_hi": round(high, 4),
    }


def summarize_scored(
    rows: list[dict[str, Any]],
    supported: float,
    weak: float,
    contradiction_threshold: float,
    conflict_margin: float,
) -> dict[str, Any]:
    """Agrega filas puntuadas en global, por fuente, mitad y ventanas.

    Cada fila trae `gold` (apoyada o no según el dataset), `e` y `c`
    (máximos del verificador), `n_windows` y `rejected` (hipótesis que no
    cabe: en el servicio sería un 422 y se cuenta aparte, nunca como fallo).
    Las rechazadas no entran en ninguna tasa.
    """
    scored = [row for row in rows if not row.get("rejected")]
    rejected = len(rows) - len(scored)
    accepted = [
        (
            row,
            is_supported(
                float(row["e"]),
                float(row["c"]),
                supported,
                weak,
                contradiction_threshold,
                conflict_margin,
            ),
        )
        for row in scored
    ]
    by_source: dict[str, list[tuple[bool, bool]]] = {}
    by_half: dict[str, list[tuple[bool, bool]]] = {"selection": [], "confirmation": []}
    by_bucket: dict[str, list[tuple[bool, bool]]] = {key: [] for key in WINDOW_BUCKETS}
    gold_pos = gold_neg = 0
    acc_pos = acc_neg = 0
    over_window = 0
    for row, verdict in accepted:
        gold = bool(row["gold"])
        pair = (gold, verdict)
        if gold:
            gold_pos += 1
            acc_pos += int(verdict)
        else:
            gold_neg += 1
            acc_neg += int(verdict)
        by_source.setdefault(str(row["source"]), []).append(pair)
        half = str(row["half"])
        if half in by_half:
            by_half[half].append(pair)
        by_bucket[bucket_of(int(row["n_windows"]))].append(pair)
        over_window += int(int(row["n_windows"]) > 1)
    summary: dict[str, Any] = {
        "global": rate(gold_pos, acc_pos, gold_neg, acc_neg),
        "by_source": {
            source: rate(
                sum(1 for gold, _ in pairs if gold),
                sum(1 for gold, ok in pairs if gold and ok),
                sum(1 for gold, _ in pairs if not gold),
                sum(1 for gold, ok in pairs if not gold and ok),
            )
            for source, pairs in sorted(by_source.items())
        },
        "by_half": {
            half: rate(
                sum(1 for gold, _ in pairs if gold),
                sum(1 for gold, ok in pairs if gold and ok),
                sum(1 for gold, _ in pairs if not gold),
                sum(1 for gold, ok in pairs if not gold and ok),
            )
            for half, pairs in by_half.items()
        },
        "by_windows": {
            bucket: rate(
                sum(1 for gold, _ in pairs if gold),
                sum(1 for gold, ok in pairs if gold and ok),
                sum(1 for gold, _ in pairs if not gold),
                sum(1 for gold, ok in pairs if not gold and ok),
            )
            for bucket, pairs in by_bucket.items()
        },
        "n_scored": len(scored),
        "n_rejected": rejected,
        "n_over_window": over_window,
        "over_window_share": round(over_window / len(scored), 4) if scored else 0.0,
    }
    return summary


__all__ = [
    "GROUPS",
    "WINDOW_BUCKETS",
    "Family",
    "GroupSpec",
    "aggrefact_label",
    "attribution_label",
    "bucket_of",
    "build_group_payload",
    "case_payload",
    "count_group_lines",
    "family_source",
    "is_supported",
    "iter_group_cases",
    "rate",
    "summarize_scored",
]
