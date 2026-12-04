"""Barridos de ajuste sobre medidas ya hechas, sin medir nada nuevo (R10).

Un ajuste es cambiar un valor por defecto del servicio (el umbral de apoyo,
el `top_k` final, los candidatos que entran al reordenador, el tamaño de los
fragmentos). Este modulo no cambia ninguno: solo relee volcados ya medidos
y calcula que habria pasado con otros valores. Vocabulario:

- ``par``: un documento con una afirmacion y su etiqueta humana (`apoyo`
  o no apoyo). El verificador da una probabilidad de apoyo por par.
- ``FS`` (respaldo falso): parte de pares sin apoyo que el servicio acepta
  como apoyados. Bajarlo es mejorar.
- ``recall de apoyo``: parte de pares apoyados que el servicio acepta.
  Subirlo es mejorar.
- ``mitad``: `selection` (elige el valor) o `confirmation` (lo confirma).
  Los conjuntos con particion oficial de test nunca eligen: solo se miran
  al final, de lectura.
- ``intervalo de Wilson``: margen que dice entre que valores puede estar
  la tasa real con los casos medidos. Una mejora solo cuenta si queda
  fuera del margen del valor actual (no se solapa con su azar).
- ``recall@k``: parte de preguntas con algun relevante entre los k
  primeros resultados.

Todo es puro: sin red, sin disco, sin modelos. Solo biblioteca estandar y
los ayudantes puros `nli_data` (Wilson) y `search_ext_data` (quitar
duplicados).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from typing import Final, Literal

from eval.phase1.nli_data import wilson
from eval.phase1.search_ext_data import dedup

Half = Literal["selection", "confirmation"]
HALVES: Final[tuple[str, ...]] = ("selection", "confirmation")

THRESHOLD_MIN: Final[float] = 0.50
THRESHOLD_MAX: Final[float] = 0.99
THRESHOLD_STEP: Final[float] = 0.01

Direction = Literal["lower", "higher"]


@dataclass(frozen=True)
class VerifierPair:
    """Un par puntuado: probabilidad maxima de apoyo y etiqueta humana."""

    prob: float
    supported: bool
    half: Half
    official_test: bool = False


@dataclass(frozen=True)
class ThresholdStats:
    """FS y recall a un umbral, con intervalo de Wilson y tamanos."""

    threshold: float
    n: int
    n_pos: int
    n_neg: int
    fs: float
    fs_lo: float
    fs_hi: float
    recall: float
    rec_lo: float
    rec_hi: float


@dataclass(frozen=True)
class ThresholdPoint:
    """Un umbral con sus tasas por mitad y en total."""

    threshold: float
    selection: ThresholdStats
    confirmation: ThresholdStats
    combined: ThresholdStats


@dataclass(frozen=True)
class SearchRow:
    """Una pregunta con sus relevantes y sus listas ordenadas por etapa."""

    query_id: str
    half: Half
    relevant: frozenset[str]
    ranked: dict[str, tuple[str, ...]]


@dataclass(frozen=True)
class RecallCell:
    """Aciertos a un corte, con Wilson y cobertura de la lista."""

    k: int
    hits: int
    n: int
    rate: float
    lo: float
    hi: float
    n_full: int


def threshold_grid(
    lo: float = THRESHOLD_MIN,
    hi: float = THRESHOLD_MAX,
    step: float = THRESHOLD_STEP,
) -> list[float]:
    """Rejilla de umbrales de apoyo de 0,50 a 0,99 en pasos de 0,01."""
    if step <= 0.0:
        raise ValueError("el paso debe ser positivo")
    if lo > hi:
        raise ValueError("el minimo supera al maximo")
    out: list[float] = []
    value = lo
    while value <= hi + 1e-12:
        out.append(round(value, 2))
        value = round(value + step, 10)
    return out


def stats_at(pairs: list[VerifierPair], threshold: float) -> ThresholdStats:
    """FS y recall si se acepta como apoyo todo par con `prob >= threshold`."""
    accepted_pos = sum(1 for pair in pairs if pair.supported and pair.prob >= threshold)
    accepted_neg = sum(1 for pair in pairs if not pair.supported and pair.prob >= threshold)
    n_pos = sum(1 for pair in pairs if pair.supported)
    n_neg = sum(1 for pair in pairs if not pair.supported)
    fs = accepted_neg / n_neg if n_neg else 0.0
    recall = accepted_pos / n_pos if n_pos else 0.0
    fs_lo, fs_hi = wilson(accepted_neg, n_neg)
    rec_lo, rec_hi = wilson(accepted_pos, n_pos)
    return ThresholdStats(
        threshold=threshold,
        n=len(pairs),
        n_pos=n_pos,
        n_neg=n_neg,
        fs=fs,
        fs_lo=fs_lo,
        fs_hi=fs_hi,
        recall=recall,
        rec_lo=rec_lo,
        rec_hi=rec_hi,
    )


def sweep_verifier(pairs: list[VerifierPair], thresholds: list[float]) -> list[ThresholdPoint]:
    """Barre los umbrales y da FS/recall por mitad y en total.

    Las filas de test oficial no eligen nada: se excluyen aqui y solo se
    miran despues con `stats_at` sobre el umbral ya elegido.
    """
    tuneable = [pair for pair in pairs if not pair.official_test]
    points: list[ThresholdPoint] = []
    for threshold in thresholds:
        by_half = {
            half: stats_at([pair for pair in tuneable if pair.half == half], threshold)
            for half in HALVES
        }
        points.append(
            ThresholdPoint(
                threshold=threshold,
                selection=by_half["selection"],
                confirmation=by_half["confirmation"],
                combined=stats_at(tuneable, threshold),
            )
        )
    return points


def pick_by_recall(points: list[ThresholdPoint], current_fs: float) -> ThresholdPoint | None:
    """Mayor recall con FS sin empeorar (`FS <= current_fs`).

    Empate: menor FS, despues menor umbral. Si nada supera al actual,
    devuelve el punto del umbral actual o `None` si no esta en la rejilla.
    """
    eligible = [point for point in points if point.selection.fs <= current_fs + 1e-12]
    if not eligible:
        return None
    best_recall = max(point.selection.recall for point in eligible)
    tied = [point for point in eligible if abs(point.selection.recall - best_recall) < 1e-12]
    tied.sort(key=lambda point: (point.selection.fs, point.threshold))
    return tied[0]


def pick_by_fs(points: list[ThresholdPoint], current_recall: float) -> ThresholdPoint | None:
    """Menor FS con recall sin empeorar (`recall >= current_recall`).

    Empate: mayor recall, despues mayor umbral (menos cambio). Igual que
    arriba, si nada mejora devuelve el punto actual o `None`.
    """
    eligible = [point for point in points if point.selection.recall >= current_recall - 1e-12]
    if not eligible:
        return None
    best_fs = min(point.selection.fs for point in eligible)
    tied = [point for point in eligible if abs(point.selection.fs - best_fs) < 1e-12]
    tied.sort(key=lambda point: (-point.selection.recall, -point.threshold))
    return tied[0]


def improvement_counts(value: float, ref_lo: float, ref_hi: float, direction: Direction) -> bool:
    """Dice si una mejora en confirmacion queda fuera del azar del valor actual.

    En palabras llanas: el valor actual, con los casos medidos, podria
    variar entre `ref_lo` y `ref_hi` por puro azar. La mejora solo cuenta
    si queda fuera de ese margen: por debajo para el FS (`lower`), por
    encima para el recall (`higher`).
    """
    if direction == "lower":
        return value < ref_lo
    return value > ref_hi


def hit_at_k(ranked: list[str], relevant: frozenset[str], k: int) -> bool:
    """Dice si algun relevante sale entre los k primeros (sin duplicados)."""
    if k < 1:
        raise ValueError("k debe ser al menos 1")
    if not relevant:
        return True
    return any(doc_id in relevant for doc_id in dedup(ranked)[:k])


def stored_depths(rows: list[SearchRow], stage: str) -> dict[str, int]:
    """Longitudes minima y maxima guardadas por etapa (profundidad del volcado)."""
    lengths = [len(row.ranked.get(stage, ())) for row in rows]
    if not lengths:
        return {"min": 0, "max": 0}
    return {"min": min(lengths), "max": max(lengths)}


def recall_table(
    rows: list[SearchRow], stages: list[str], ks: list[int]
) -> dict[str, dict[str, dict[int, RecallCell]]]:
    """Aciertos por etapa, mitad y corte, con Wilson y cobertura.

    `n_full` cuenta cuantas listas llegan enteras al corte: con listas mas
    cortas el `@k` solo ve lo guardado y la ganancia hacia ese corte es un
    suelo (podria haber mas aciertos sin guardar), nunca un techo.
    """
    table: dict[str, dict[str, dict[int, RecallCell]]] = {}
    for stage in stages:
        table[stage] = {}
        for half in (*HALVES, "all"):
            subset = [row for row in rows if half == "all" or row.half == half]
            cells: dict[int, RecallCell] = {}
            for k in ks:
                hits = sum(
                    1
                    for row in subset
                    if hit_at_k(list(row.ranked.get(stage, ())), row.relevant, k)
                )
                n_full = sum(1 for row in subset if len(row.ranked.get(stage, ())) >= k)
                lo, hi = wilson(hits, len(subset))
                cells[k] = RecallCell(
                    k=k,
                    hits=hits,
                    n=len(subset),
                    rate=hits / len(subset) if subset else 0.0,
                    lo=lo,
                    hi=hi,
                    n_full=n_full,
                )
            table[stage][half] = cells
    return table


def marginal_gains(hits_by_k: dict[int, int]) -> dict[str, int]:
    """Aciertos que gana cada corte frente al anterior (claves `"5->10"`)."""
    ordered = sorted(hits_by_k)
    gains: dict[str, int] = {}
    for previous, current in pairwise(ordered):
        gains[f"{previous}->{current}"] = hits_by_k[current] - hits_by_k[previous]
    return gains
