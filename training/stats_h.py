"""Estadística del ciclo H: comparar dos verificadores frase a frase, por pregunta.

Las frases de una misma pregunta se parecen entre sí, así que la unidad que se
remuestrea o se permuta es siempre la pregunta. Las reglas están en
`training/PLAN.md`, «Ciclo H, H02». Funciones puras: ningún fichero ni red.

- *Recall*: fracción de frases respaldadas que el verificador acepta.
- *FS* (falso apoyo): fracción de frases sin respaldo que el verificador acepta.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
from numpy.typing import NDArray

SEED: Final = 20261215
DRAWS: Final = 10_000
ALPHA: Final = 0.05
RECALL_MARGIN: Final = 0.05
EXAM_QUESTIONS: Final = 125
PASS_DRAWS: Final = 2_000
INNER_DRAWS: Final = 1_000

Counts = NDArray[np.float64]  # una fila por pregunta, con seis columnas
_POS, _NEG, _BASE_POS, _CAND_POS, _BASE_NEG, _CAND_NEG = range(6)


@dataclass(frozen=True)
class Outcome:
    """Una frase: su pregunta, su etiqueta y si cada verificador la aceptó."""

    group: str
    supported: bool
    base: bool
    candidate: bool


@dataclass(frozen=True)
class Comparison:
    """Cifras del candidato frente a la referencia en las mismas frases."""

    positives: int
    negatives: int
    base_recall: float
    recall: float
    base_fs: float
    fs: float
    p_value: float
    fs_diff_upper: float
    recall_diff_lower: float

    @property
    def passes(self) -> bool:
        """Menos falso apoyo (dos pruebas) sin perder más de 5 puntos de recall."""
        return (
            self.p_value < ALPHA
            and self.fs_diff_upper < 0
            and self.recall_diff_lower >= -RECALL_MARGIN
        )


def table(outcomes: Sequence[Outcome]) -> Counts:
    """Recuentos por pregunta, en orden estable."""
    groups: dict[str, list[float]] = {}
    for item in outcomes:
        cell = groups.setdefault(item.group, [0.0] * 6)
        if item.supported:
            cell[_POS] += 1
            cell[_BASE_POS] += item.base
            cell[_CAND_POS] += item.candidate
        else:
            cell[_NEG] += 1
            cell[_BASE_NEG] += item.base
            cell[_CAND_NEG] += item.candidate
    return np.array([groups[name] for name in sorted(groups)], dtype=np.float64)


def signflip_pvalue(differences: Sequence[int]) -> float:
    """Valor p exacto, de una cola, de la prueba de cambio de signo por pregunta.

    `differences` son, por pregunta, los falsos apoyos de la referencia menos los del
    candidato. La hipótesis nula es que dentro de cada pregunta los dos verificadores
    son intercambiables: entonces cada diferencia tiene la misma probabilidad de salir
    con un signo o con el otro. Se cuenta qué fracción de las combinaciones de signos
    da una suma al menos tan grande como la observada.
    """
    sizes = [abs(value) for value in differences if value]
    observed = sum(differences)
    distribution = np.ones(1)
    for size in sizes:
        following = np.zeros(len(distribution) + 2 * size)
        following[: len(distribution)] += distribution / 2
        following[2 * size :] += distribution / 2
        distribution = following
    first = max(0, observed + sum(sizes))
    return min(1.0, float(distribution[first:].sum()))


def _weights(size: int, draws: int, seed: int) -> Counts:
    """Cuántas veces sale cada pregunta en cada remuestra."""
    generator = np.random.default_rng(seed)
    return generator.multinomial(size, np.full(size, 1 / size), size=draws).astype(np.float64)


def _ratio(numerator: Counts, denominator: Counts) -> Counts:
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.asarray(numerator / denominator)


def _bounds(counts: Counts, weights: Counts) -> tuple[float, float]:
    """Límite superior (95 %) de la diferencia de FS e inferior de la de recall."""
    totals = weights @ counts
    fs = _ratio(totals[:, _CAND_NEG] - totals[:, _BASE_NEG], totals[:, _NEG])
    recall = _ratio(totals[:, _CAND_POS] - totals[:, _BASE_POS], totals[:, _POS])
    upper = float(np.nanpercentile(fs, 100 * (1 - ALPHA)))
    lower = float(np.nanpercentile(recall, 100 * ALPHA))
    return upper, lower


def _figures(counts: Counts, weights: Counts) -> Comparison:
    total = counts.sum(axis=0)
    upper, lower = _bounds(counts, weights)
    differences = (counts[:, _BASE_NEG] - counts[:, _CAND_NEG]).astype(int).tolist()

    def share(hits: int, size: int) -> float:
        return float(total[hits] / total[size]) if total[size] else math.nan

    return Comparison(
        positives=int(total[_POS]),
        negatives=int(total[_NEG]),
        base_recall=share(_BASE_POS, _POS),
        recall=share(_CAND_POS, _POS),
        base_fs=share(_BASE_NEG, _NEG),
        fs=share(_CAND_NEG, _NEG),
        p_value=signflip_pvalue(differences),
        fs_diff_upper=upper,
        recall_diff_lower=lower,
    )


def compare(outcomes: Sequence[Outcome], *, draws: int = DRAWS) -> Comparison:
    """Todas las cifras y las dos pruebas sobre un conjunto."""
    counts = table(outcomes)
    return _figures(counts, _weights(len(counts), draws, SEED))


def pass_probability(
    outcomes: Sequence[Outcome],
    *,
    questions: int = EXAM_QUESTIONS,
    draws: int = PASS_DRAWS,
    inner: int = INNER_DRAWS,
) -> float:
    """Probabilidad de aprobar el examen, estimada remuestreando la práctica.

    Cada muestra toma `questions` preguntas con reemplazo, como si fuera un examen
    del mismo tamaño, y le aplica las mismas pruebas.
    """
    counts = table(outcomes)
    generator = np.random.default_rng(SEED + 1)
    weights = _weights(questions, inner, SEED + 2)
    passed = 0
    for _ in range(draws):
        sample = counts[generator.integers(0, len(counts), size=questions)]
        passed += _figures(sample, weights).passes
    return passed / draws


def wilson(hits: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de Wilson al 95 % de una proporción."""
    if total == 0:
        return (math.nan, math.nan)
    p = hits / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return ((centre - margin) / scale, (centre + margin) / scale)


def _kappa(both: float, only_base: float, only_candidate: float, neither: float) -> float:
    total = both + only_base + only_candidate + neither
    if not total:
        return math.nan
    agreed = (both + neither) / total
    base = (both + only_base) / total
    candidate = (both + only_candidate) / total
    chance = base * candidate + (1 - base) * (1 - candidate)
    return math.nan if chance == 1 else (agreed - chance) / (1 - chance)


def cohen_kappa(outcomes: Sequence[Outcome], *, draws: int = 2_000) -> tuple[float, float, float]:
    """Kappa de Cohen entre los dos verificadores y su intervalo al 95 % por pregunta.

    Kappa mide cuánto coinciden dos jueces descontando lo que coincidirían por azar:
    0 es azar y 1 es acuerdo total.
    """
    groups: dict[str, list[float]] = {}
    for item in outcomes:
        cell = groups.setdefault(item.group, [0.0] * 4)
        cell[(not item.base) * 2 + (not item.candidate)] += 1
    counts = np.array([groups[name] for name in sorted(groups)], dtype=np.float64)
    point = _kappa(*counts.sum(axis=0))
    samples = [_kappa(*row) for row in _weights(len(counts), draws, SEED) @ counts]
    low, high = np.nanpercentile(samples, [2.5, 97.5])
    return point, float(low), float(high)
