"""M03 y M06: elección y examen del ciclo M con las reglas de `training/PLAN.md`.

- `screen`: umbral, nota y predicción de adopción de cada candidato en la práctica.
- Las mismas funciones (`compare`) sirven en M06 para el examen.

El modelo actual de cada idioma es la referencia: mDeBERTa con 0,90 y `d7` en español,
MiniCheck con 0,9582 en inglés.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import numpy as np

from training import combine_m

SCORES: Final[Path] = Path("training/.out/m")
RESULTS: Final[Path] = Path("eval/results/m-2026-12-10")
PRACTICE: Final[dict[str, dict[str, float]]] = {
    "es": {"dev_seahorse": 0.10, "dev_inferes": 0.05},
    "en": {"dev_ragtruth": 0.10, "dev_aggrefact": 0.10},
}
CURRENT: Final[dict[str, tuple[str, str, float]]] = {
    "es": ("es-mdeberta", "d7", 0.90),
    "en": ("en-minicheck", "binary", 0.9582),
}
MAX_BACC_DROP: Final[float] = 0.02
MAX_LATENCY_RATIO: Final[float] = 3.0
MAX_PEAK_GIB: Final[float] = 6.0
DRAWS: Final[int] = 2000

Row = dict[str, Any]


def binary(row: Row, threshold: float) -> str:
    """Inglés: apoyada si el apoyo pasa el umbral; nunca `contradicted`."""
    return "supported" if row["entailment"] >= threshold else "unsupported"


RULES: Final[dict[str, combine_m.Rule]] = {**combine_m.RULES, "binary": binary}


def rules_for(language: str) -> tuple[str, ...]:
    """Reglas que se prueban en cada idioma."""
    return ("binary",) if language == "en" else ("d7", "best")


def threshold(sets: Mapping[str, Sequence[Row]], targets: Mapping[str, float], rule: str) -> float:
    """El umbral más bajo que cumple la meta de FS en todos los conjuntos."""
    return max(combine_m.threshold_for(sets[name], RULES[rule], targets[name]) for name in targets)


def _counts(rows: Sequence[Row], rule: str, value: float) -> dict[str, np.ndarray]:
    """Por grupo: apoyadas, no apoyadas, aciertos y falsos apoyos."""
    groups: dict[str, list[int]] = {}
    for row in rows:
        accepted = RULES[rule](row, value) == "supported"
        cell = groups.setdefault(str(row["group"]), [0, 0, 0, 0])
        if row["label"] == "supported":
            cell[0] += 1
            cell[2] += int(accepted)
        else:
            cell[1] += 1
            cell[3] += int(accepted)
    table = np.array(list(groups.values()), dtype=float)
    return {"pos": table[:, 0], "neg": table[:, 1], "tp": table[:, 2], "fp": table[:, 3]}


def _bacc(counts: Mapping[str, np.ndarray], weights: np.ndarray) -> np.ndarray:
    pos, neg = weights @ counts["pos"], weights @ counts["neg"]
    tp, fp = weights @ counts["tp"], weights @ counts["fp"]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.asarray((tp / pos + 1 - fp / neg) / 2)


def compare(
    candidate: Mapping[str, Sequence[Row]],
    current: Mapping[str, Sequence[Row]],
    picked: tuple[str, float],
    reference: tuple[str, float],
    targets: Mapping[str, float],
    language: str,
) -> dict[str, Any]:
    """Las condiciones de adopción de M02 sobre unos conjuntos (práctica o examen)."""
    sets: dict[str, Any] = {}
    diffs = []
    generator = np.random.default_rng(13)
    for name in targets:
        new_rows, old_rows = candidate[name], current[name]
        if [r["id"] for r in new_rows] != [r["id"] for r in old_rows]:
            raise ValueError(f"{name}: los dos modelos deben puntuar las mismas frases")
        new = combine_m.figures(new_rows, RULES[picked[0]], picked[1])
        old = combine_m.figures(old_rows, RULES[reference[0]], reference[1])
        sets[name] = {"candidate": new, "current": old}
        new_counts = _counts(new_rows, *picked)
        old_counts = _counts(old_rows, *reference)
        size = len(new_counts["pos"])
        weights = generator.multinomial(size, np.full(size, 1 / size), size=DRAWS).astype(float)
        diffs.append(_bacc(new_counts, weights) - _bacc(old_counts, weights))
    gain = np.mean(np.vstack(diffs), axis=0)
    low, high = np.nanpercentile(gain, [2.5, 97.5])
    mean_new = float(np.mean([s["candidate"]["balanced_accuracy"] for s in sets.values()]))
    mean_old = float(np.mean([s["current"]["balanced_accuracy"] for s in sets.values()]))
    checks = {
        "false_support": all(
            s["candidate"]["false_support"] <= max(targets[n], s["current"]["false_support"]) + 1e-9
            for n, s in sets.items()
        ),
        "balanced_accuracy_gain": bool(low > 0),
        "no_set_drop": all(
            s["candidate"]["balanced_accuracy"]
            >= s["current"]["balanced_accuracy"] - MAX_BACC_DROP - 1e-9
            for s in sets.values()
        ),
    }
    if language == "es":
        checks["true_contradicted"] = sum(
            s["candidate"]["true_contradicted"] for s in sets.values()
        ) <= sum(s["current"]["true_contradicted"] for s in sets.values())
    checks["pass"] = all(checks.values())
    return {
        "sets": sets,
        "mean_balanced_accuracy": {"candidate": mean_new, "current": mean_old},
        "gain_95": [float(low), float(high)],
        "checks": checks,
    }


def load(name: str, sets: Sequence[str]) -> tuple[dict[str, list[Row]], dict[str, Any]] | None:
    """Puntuaciones y coste de un candidato, o `None` si falta algún conjunto."""
    rows: dict[str, list[Row]] = {}
    cost: dict[str, Any] = {}
    for set_name in sets:
        path = SCORES / name / f"{set_name}.scores.json"
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        rows[set_name] = data["rows"]
        cost[set_name] = {"p95_ms": data["latency"].get("p95_ms"), "peak_gib": data["peak_gib"]}
    return rows, cost


def screen() -> dict[str, Any]:
    """Todos los candidatos puntuados, por idioma, y el finalista de cada uno."""
    report: dict[str, Any] = {}
    for language, targets in PRACTICE.items():
        name, rule, value = CURRENT[language]
        loaded = load(name, list(targets))
        if loaded is None:
            continue
        current_rows, current_cost = loaded
        points: dict[str, Any] = {}
        for folder in sorted(p.name for p in SCORES.iterdir() if p.name.startswith(language + "-")):
            found = load(folder, list(targets))
            if found is None:
                continue
            rows, cost = found
            for rule_name in rules_for(language):
                value_picked = threshold(rows, targets, rule_name)
                if not math.isfinite(value_picked):
                    points[f"{folder}|{rule_name}"] = {"threshold": None, "eligible": False}
                    continue
                result = compare(
                    rows, current_rows, (rule_name, value_picked), (rule, value), targets, language
                )
                ratio = max(
                    (cost[s]["p95_ms"] or 0) / max(current_cost[s]["p95_ms"] or 1, 1e-9)
                    for s in targets
                )
                peak = max(cost[s]["peak_gib"] for s in targets)
                affordable = ratio <= MAX_LATENCY_RATIO and peak <= MAX_PEAK_GIB
                points[f"{folder}|{rule_name}"] = result | {
                    "threshold": value_picked,
                    "cost": {"latency_ratio": ratio, "peak_gib": peak, "affordable": affordable},
                    "eligible": bool(result["checks"]["pass"] and affordable),
                }
        eligible = [k for k, v in points.items() if v["eligible"]]
        finalist = max(
            eligible,
            key=lambda k: points[k]["mean_balanced_accuracy"]["candidate"],
            default=None,
        )
        report[language] = {"current": CURRENT[language], "points": points, "finalist": finalist}
    return report


def main() -> None:
    """Escribe `m03-screening.json` (o `m05-screening.json`, con los puntos B) y una tabla."""
    parser = argparse.ArgumentParser(description="Selección del ciclo M")
    parser.add_argument("step", choices=("screen", "m05"))
    args = parser.parse_args()
    report = screen()
    RESULTS.mkdir(parents=True, exist_ok=True)
    phase = "m03" if args.step == "screen" else "m05"
    (RESULTS / f"{phase}-screening.json").write_text(json.dumps(report, indent=2) + "\n")
    for language, part in report.items():
        sys.stdout.write(f"== {language} finalista: {part['finalist']}\n")
        for key, point in part["points"].items():
            if point.get("threshold") is None:
                sys.stdout.write(f"{key:34s} sin umbral que cumpla las metas\n")
                continue
            sets = " ".join(
                f"{n[4:]}: rec={s['candidate']['recall'] * 100:5.1f}"
                f" fs={s['candidate']['false_support'] * 100:4.1f}"
                f" bacc={s['candidate']['balanced_accuracy'] * 100:5.1f}"
                f"(hoy {s['current']['balanced_accuracy'] * 100:4.1f})"
                for n, s in point["sets"].items()
            )
            cost = point["cost"]
            sys.stdout.write(
                f"{key:34s} t={point['threshold']:.4f} {sets} | ganancia95="
                f"[{point['gain_95'][0] * 100:+.1f},{point['gain_95'][1] * 100:+.1f}]"
                f" latx{cost['latency_ratio']:.1f} {cost['peak_gib']:.1f}GiB"
                f" pasa={point['checks']['pass']} elegible={point['eligible']}\n"
            )


if __name__ == "__main__":
    main()
