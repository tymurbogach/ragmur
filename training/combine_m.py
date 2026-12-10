"""M01: reglas para combinar las puntuaciones de varios fragmentos, sin GPU.

Lee las puntuaciones por fragmento (`per_premise`) que `training.score_x` ya guardó en
el ciclo Y y compara tres reglas:

- `d7`: la actual. Máximo de apoyo y máximo de contradicción de fragmentos distintos;
  la contradicción gana salvo que el apoyo supere el umbral con margen.
- `r1`: el apoyo sobre el umbral gana siempre; si no, decide la contradicción.
- `best`: decide solo el fragmento que más apoya, con la regla D7 sobre ese fragmento.

Decide la práctica (`dev_*`). El resto se informa aparte, sin decidir nada.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from eval.phase1.nli_data import apply_verdict

SCORES: Final[Path] = Path("training/.out/y")
RESULTS: Final[Path] = Path("eval/results/m-2026-12-10")
MODELS: Final[tuple[str, ...]] = ("base", "Y1/epoch2", "Y2/epoch2")
PRACTICE: Final[tuple[str, ...]] = ("dev_seahorse", "dev_inferes", "dev_ragtruth")
SPENT: Final[tuple[str, ...]] = ("exam_memerag_es", "guard_eu", "info_ragtruth")
CURRENT: Final[float] = 0.90
CONTRADICTION: Final[float] = 0.75
MAX_FALSE_SUPPORT: Final[float] = 0.05

Row = dict[str, Any]
Rule = Callable[[Row, float], str]


def _d7(entailment: float, contradiction: float, threshold: float) -> str:
    return apply_verdict(entailment, contradiction, supported=threshold, weak=min(0.5, threshold))


def d7(row: Row, threshold: float) -> str:
    """La regla actual de `/verify` sobre los máximos."""
    return _d7(row["entailment"], row["contradiction"], threshold)


def r1(row: Row, threshold: float) -> str:
    """El apoyo sobre el umbral gana aunque otro fragmento contradiga."""
    if row["entailment"] >= threshold:
        return "supported"
    return d7(row, threshold)


def best(row: Row, threshold: float) -> str:
    """Decide el fragmento con más apoyo; la contradicción de los demás no cuenta."""
    pairs = row.get("per_premise") or [(row["entailment"], row["contradiction"])]
    entailment, contradiction = max(pairs, key=lambda pair: pair[0])
    return _d7(entailment, contradiction, threshold)


RULES: Final[dict[str, Rule]] = {"d7": d7, "r1": r1, "best": best}


def figures(rows: Sequence[Row], rule: Rule, threshold: float) -> dict[str, Any]:
    """Recall, falso apoyo, precisión equilibrada y verdades marcadas como contradichas."""
    positives = [r for r in rows if r["label"] == "supported"]
    negatives = [r for r in rows if r["label"] != "supported"]
    verdicts = [rule(r, threshold) for r in positives]
    recall = sum(v == "supported" for v in verdicts) / len(positives)
    false_support = sum(rule(r, threshold) == "supported" for r in negatives) / len(negatives)
    return {
        "threshold": threshold,
        "recall": recall,
        "false_support": false_support,
        "balanced_accuracy": (recall + 1 - false_support) / 2,
        "true_contradicted": sum(v == "contradicted" for v in verdicts),
        "supported": len(positives),
        "not_supported": len(negatives),
    }


def threshold_for(rows: Sequence[Row], rule: Rule, max_false_support: float) -> float:
    """El umbral más bajo con falso apoyo dentro del máximo (búsqueda binaria).

    Toda regla acepta menos al subir el umbral, así que la búsqueda es válida.
    """
    values = sorted(
        {pair[0] for r in rows for pair in (r.get("per_premise") or [])}
        | {r["entailment"] for r in rows}
    )
    candidates = [0.0, *(math.nextafter(v, math.inf) for v in values)]

    def ok(threshold: float) -> bool:
        return bool(figures(rows, rule, threshold)["false_support"] <= max_false_support + 1e-12)

    low, high = 0, len(candidates) - 1
    if not ok(candidates[high]):
        return math.inf
    while low < high:
        middle = (low + high) // 2
        if ok(candidates[middle]):
            high = middle
        else:
            low = middle + 1
    return candidates[low]


def load(tag: str, name: str) -> list[Row] | None:
    """Puntuaciones guardadas, o `None` si ese modelo no se puntuó en ese conjunto."""
    path = SCORES / tag / f"{name}.scores.json"
    if not path.exists():
        return None
    rows: list[Row] = json.loads(path.read_text(encoding="utf-8"))["rows"]
    return rows


def table(names: Sequence[str]) -> dict[str, Any]:
    """Cifras por conjunto, modelo y regla: al umbral 0,90 y con FS <= 5 %."""
    out: dict[str, Any] = {}
    for name in names:
        for tag in MODELS:
            rows = load(tag, name)
            if rows is None:
                continue
            for rule_name, rule in RULES.items():
                threshold = threshold_for(rows, rule, MAX_FALSE_SUPPORT)
                at_five = figures(rows, rule, threshold) if math.isfinite(threshold) else None
                out[f"{name}|{tag}|{rule_name}"] = {
                    "at_current": figures(rows, rule, CURRENT),
                    "at_fs_5": at_five,
                }
    return out


def main() -> None:
    """Escribe `m01-combine.json` y una tabla corta por la salida."""
    report = {
        "practice": table(PRACTICE),
        "spent_descriptive_not_for_decision": table(SPENT),
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "m01-combine.json").write_text(json.dumps(report, indent=2) + "\n")
    for part, rows in report.items():
        sys.stdout.write(f"== {part}\n")
        for key, value in rows.items():
            now, five = value["at_current"], value["at_fs_5"]
            five_text = f"{five['recall'] * 100:5.1f}" if five else "  n/a"
            sys.stdout.write(
                f"{key:38s} 0,90: rec={now['recall'] * 100:5.1f}"
                f" fs={now['false_support'] * 100:5.1f}"
                f" bacc={now['balanced_accuracy'] * 100:5.1f} contra={now['true_contradicted']:4d}"
                f" | rec@fs5={five_text}\n"
            )


if __name__ == "__main__":
    main()
