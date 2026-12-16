"""Métricas y reglas de decisión del ciclo J. Funciones puras, sin red."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import comb
from typing import Any, Final

import numpy as np

from eval.external.messirve import article_of
from eval.phase1.nli_data import wilson

TOP: Final = 5
MIN_GAIN: Final = 0.03
ALPHA: Final = 0.025
MAX_PARAGRAPH_DROP: Final = 0.005
MAX_TRIGGER_RATE: Final = 0.30


def article_hit(docids: Sequence[str], gold: str, k: int = TOP) -> bool:
    """Algún fragmento de los `k` primeros es del artículo de oro."""
    article = article_of(gold)
    return any(article_of(docid) == article for docid in docids[:k])


def paragraph_hit(docids: Sequence[str], gold: str, k: int = TOP) -> bool:
    """Algún fragmento de los `k` primeros es del párrafo de oro."""
    return gold in docids[:k]


def rate(hits: Sequence[bool]) -> dict[str, Any]:
    """Proporción de aciertos con su intervalo de Wilson al 95 %."""
    n, ok = len(hits), sum(hits)
    low, high = wilson(ok, n)
    return {"n": n, "hits": ok, "rate": ok / n if n else 0.0, "wilson": [low, high]}


def percentiles(values: Sequence[float]) -> dict[str, float]:
    """p50, p95 y máximo, redondeados."""
    if not values:
        return {"n": 0}
    data = np.asarray(values, dtype=float)
    return {
        "n": len(values),
        "p50": round(float(np.percentile(data, 50)), 1),
        "p95": round(float(np.percentile(data, 95)), 1),
        "max": round(float(data.max()), 1),
    }


def mcnemar_one_sided(rescued: int, broken: int) -> float:
    """p exacto de ver `rescued` o más mejoras entre los pares discordantes."""
    n = rescued + broken
    if n == 0:
        return 1.0
    return float(sum(comb(n, k) for k in range(rescued, n + 1)) / 2**n)


@dataclass(frozen=True, slots=True)
class Outcome:
    """Aciertos de una consulta con el sistema base (a) y con el router (r)."""

    article_a: bool
    article_r: bool
    paragraph_a: bool
    paragraph_r: bool


def outcome(a: Sequence[str], r: Sequence[str], gold: str) -> Outcome:
    return Outcome(
        article_a=article_hit(a, gold),
        article_r=article_hit(r, gold),
        paragraph_a=paragraph_hit(a, gold),
        paragraph_r=paragraph_hit(r, gold),
    )


def compare(outcomes: Sequence[Outcome]) -> dict[str, Any]:
    """Rescatadas, rotas, ganancia neta y criterios estadísticos 1 a 3 del plan."""
    n = len(outcomes)
    rescued = sum(o.article_r and not o.article_a for o in outcomes)
    broken = sum(o.article_a and not o.article_r for o in outcomes)
    paragraph_diff = sum(int(o.paragraph_r) - int(o.paragraph_a) for o in outcomes)
    gain = (rescued - broken) / n if n else 0.0
    p_value = mcnemar_one_sided(rescued, broken)
    passes = {
        "gain": gain >= MIN_GAIN,
        "mcnemar": p_value < ALPHA,
        "paragraph": n > 0 and paragraph_diff / n >= -MAX_PARAGRAPH_DROP,
    }
    return {
        "n": n,
        "article_a": rate([o.article_a for o in outcomes]),
        "article_r": rate([o.article_r for o in outcomes]),
        "paragraph_a": rate([o.paragraph_a for o in outcomes]),
        "paragraph_r": rate([o.paragraph_r for o in outcomes]),
        "rescued": rescued,
        "broken": broken,
        "discordant_rate": (rescued + broken) / n if n else 0.0,
        "gain": gain,
        "paragraph_gain": paragraph_diff / n if n else 0.0,
        "p_value": p_value,
        "passes": passes,
    }


def pass_probability(
    outcomes: Sequence[Outcome], replicas: int = 10_000, seed: int = 20261216
) -> float:
    """Parte de los remuestreos emparejados que cumple los criterios 1 a 3."""
    n = len(outcomes)
    if n == 0:
        return 0.0
    article = np.array([int(o.article_r) - int(o.article_a) for o in outcomes])
    paragraph = np.array([int(o.paragraph_r) - int(o.paragraph_a) for o in outcomes])
    rng = np.random.default_rng(seed)
    passed = 0
    for _ in range(replicas):
        index = rng.integers(0, n, n)
        sample = article[index]
        rescued = int((sample == 1).sum())
        broken = int((sample == -1).sum())
        if (rescued - broken) / n < MIN_GAIN:
            continue
        if paragraph[index].sum() / n < -MAX_PARAGRAPH_DROP:
            continue
        if mcnemar_one_sided(rescued, broken) < ALPHA:
            passed += 1
    return passed / replicas
