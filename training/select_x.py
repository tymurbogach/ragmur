"""Cifras y reglas de decisión del ciclo X (ver `training/PLAN.md`).

Funciones puras sobre las puntuaciones de `training.score_x`. Una frase se acepta como
apoyada con la regla D7 de `/verify`: apoyo sobre el umbral y, si la contradicción pasa de
0,75, el apoyo además la aventaja en 0,15.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from typing import Any, Final

from eval.phase1.nli_data import apply_verdict, wilson

FALSE_SUPPORT_MAX: Final[float] = 0.05
CURRENT_THRESHOLD: Final[float] = 0.90
MIN_GAIN: Final[float] = 0.05
MAX_DROP: Final[float] = 0.02
ALPHA: Final[float] = 0.05

Rows = Sequence[dict[str, Any]]


def accepted(row: dict[str, Any], threshold: float) -> bool:
    """Dice si `/verify` daría la frase por apoyada con este umbral."""
    verdict = apply_verdict(
        row["entailment"], row["contradiction"], supported=threshold, weak=min(0.5, threshold)
    )
    return verdict == "supported"


def figures(rows: Rows, threshold: float) -> dict[str, Any]:
    """Falso apoyo y recall con su intervalo de Wilson al 95 %."""
    positives = [r for r in rows if r["label"] == "supported"]
    negatives = [r for r in rows if r["label"] != "supported"]
    if not positives or not negatives:
        raise ValueError("hacen falta frases apoyadas y no apoyadas")
    hits = sum(accepted(r, threshold) for r in positives)
    false = sum(accepted(r, threshold) for r in negatives)
    return {
        "threshold": threshold,
        "supported": len(positives),
        "not_supported": len(negatives),
        "recall": hits / len(positives),
        "recall_wilson": list(wilson(hits, len(positives))),
        "false_support": false / len(negatives),
        "false_support_wilson": list(wilson(false, len(negatives))),
    }


def threshold_for(rows: Rows, max_false_support: float) -> float:
    """El umbral más bajo cuyo falso apoyo no pasa del máximo.

    Los candidatos son las propias puntuaciones y el número que va justo después de cada
    una, así que no hay redondeos. Si ni el máximo basta, devuelve algo mayor que 1.
    """
    negatives = [r for r in rows if r["label"] != "supported"]
    allowed = math.floor(max_false_support * len(negatives) + 1e-9)
    # Una negativa deja de aceptarse al subir el umbral por encima de su apoyo.
    scores = sorted((r["entailment"] for r in negatives if accepted(r, 0.0)), reverse=True)
    if len(scores) <= allowed:
        return min((r["entailment"] for r in rows), default=0.0)
    return math.nextafter(scores[allowed], math.inf)


def recall_at(rows: Rows, max_false_support: float = FALSE_SUPPORT_MAX) -> float:
    """Recall con el umbral más bajo que respeta el falso apoyo."""
    return float(figures(rows, threshold_for(rows, max_false_support))["recall"])


def dev_score(dev: Mapping[str, Rows]) -> dict[str, Any]:
    """Nota de un modelo: recall al 5 % por conjunto de práctica y su media."""
    per_set = {name: recall_at(rows) for name, rows in sorted(dev.items())}
    return {"per_set": per_set, "mean": sum(per_set.values()) / len(per_set)}


def eligible(candidate: dict[str, Any], current: dict[str, Any]) -> bool:
    """Puede ir al examen: la media sube lo bastante y ningún conjunto cae."""
    gain = candidate["mean"] - current["mean"]
    worst = min(candidate["per_set"][k] - current["per_set"][k] for k in current["per_set"])
    return bool(gain >= MIN_GAIN - 1e-9 and worst >= -MAX_DROP - 1e-9)


def calibrate(candidate: Mapping[str, Rows], current: Mapping[str, Rows]) -> float:
    """Umbral del finalista: no ser más permisivo que hoy en ninguna práctica."""
    return max(
        threshold_for(rows, figures(current[name], CURRENT_THRESHOLD)["false_support"])
        for name, rows in candidate.items()
    )


def mcnemar_exact(only_candidate: int, only_current: int) -> float:
    """p de McNemar exacta a una cola: ¿acierta el candidato más veces de lo que el azar da?

    Solo cuentan las frases en las que un modelo acierta y el otro no.
    """
    total = only_candidate + only_current
    if total == 0:
        return 1.0
    return float(sum(math.comb(total, k) for k in range(only_candidate, total + 1)) / 2**total)


def paired(
    candidate: Rows, current: Rows, threshold: float, current_threshold: float = CURRENT_THRESHOLD
) -> dict[str, Any]:
    """Comparación frase a frase de las apoyadas, con remuestreo por pregunta."""
    if [r["id"] for r in candidate] != [r["id"] for r in current]:
        raise ValueError("los dos modelos deben puntuar las mismas frases en el mismo orden")
    groups: dict[str, list[int]] = {}
    only_candidate = only_current = 0
    for new, old in zip(candidate, current, strict=True):
        if new["label"] != "supported":
            continue
        a, b = accepted(new, threshold), accepted(old, current_threshold)
        only_candidate += a and not b
        only_current += b and not a
        cell = groups.setdefault(str(new["group"]), [0, 0])
        cell[0] += int(a) - int(b)
        cell[1] += 1
    # Varias frases salen de la misma pregunta: se remuestrean preguntas enteras.
    cells = list(groups.values())
    generator = random.Random(13)
    diffs = sorted(
        sum(c[0] for c in sample) / sum(c[1] for c in sample)
        for sample in (generator.choices(cells, k=len(cells)) for _ in range(10_000))
    )
    return {
        "only_candidate": only_candidate,
        "only_current": only_current,
        "mcnemar_p": mcnemar_exact(only_candidate, only_current),
        "recall_gain_bootstrap_95": [diffs[249], diffs[9749]],
    }


def adopt(exam: dict[str, Any], guard: dict[str, Any]) -> dict[str, bool]:
    """Las tres condiciones preinscritas. `exam` y `guard` llevan `current` y `candidate`."""
    checks = {
        "mcnemar": exam["paired"]["mcnemar_p"] < ALPHA,
        "exam_false_support": exam["candidate"]["false_support"]
        <= exam["current"]["false_support"] + 1e-9,
        "guard_false_support": guard["candidate"]["false_support"]
        <= max(FALSE_SUPPORT_MAX, guard["current"]["false_support"]) + 1e-9,
    }
    checks["adopt"] = all(checks.values())
    return checks
