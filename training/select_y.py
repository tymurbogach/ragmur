"""Cifras, selección y examen del ciclo Y (ver `training/PLAN.md`).

Tres pasos sobre las puntuaciones de `training/.out/y/`:

- `dev`: nota de cada punto guardado en la práctica y elección del finalista.
- `describe`: el finalista en los conjuntos ya gastados, sin el examen. No decide.
- `exam`: lectura única del examen y los vetos para el finalista elegido.

La regla R1 se calcula al lado, solo como información: nunca decide.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from eval.phase1.nli_data import apply_verdict

from training import select_x
from training.select_x import CURRENT_THRESHOLD, Rows

SCORES: Final[Path] = Path("training/.out/y")
RESULTS: Final[Path] = Path("eval/results/y-2026-12-08")
DEV: Final[tuple[str, ...]] = ("dev_seahorse", "dev_inferes", "dev_ragtruth")
EXAM: Final[tuple[str, ...]] = ("exam_seahorse", "exam_memerag_es", "guard_eu", "info_ragtruth")
CONTRADICTION: Final[float] = 0.75
MEMERAG_RECALL_DROP: Final[float] = 0.02


def contradicted(row: Mapping[str, Any], threshold: float) -> bool:
    """Dice si `/verify` marcaría la frase como contradicha."""
    verdict = apply_verdict(
        row["entailment"], row["contradiction"], supported=threshold, weak=min(0.5, threshold)
    )
    return verdict == "contradicted"


def true_contradicted(rows: Rows, threshold: float) -> int:
    """Frases ciertas que saldrían como contradichas."""
    return sum(contradicted(r, threshold) for r in rows if r["label"] == "supported")


def figures(rows: Rows, threshold: float) -> dict[str, Any]:
    """Las cifras de X más las frases ciertas marcadas como contradichas."""
    return select_x.figures(rows, threshold) | {
        "true_contradicted": true_contradicted(rows, threshold)
    }


def rule_r1(rows: Rows, threshold: float) -> dict[str, Any]:
    """Informativo: el apoyo sobre el umbral gana aunque otro fragmento contradiga."""
    positives = [r for r in rows if r["label"] == "supported"]
    negatives = [r for r in rows if r["label"] != "supported"]
    return {
        "recall": sum(r["entailment"] >= threshold for r in positives) / len(positives),
        "false_support": sum(r["entailment"] >= threshold for r in negatives) / len(negatives),
        "true_contradicted": sum(
            r["entailment"] < threshold and r["contradiction"] >= CONTRADICTION for r in positives
        ),
    }


def point(candidate: Mapping[str, Rows], current: Mapping[str, Rows]) -> dict[str, Any]:
    """Nota, umbral y contradichas de un punto guardado frente al modelo actual."""
    threshold = select_x.calibrate(candidate, current)
    return {
        "score": select_x.dev_score(candidate),
        "threshold": threshold,
        "true_contradicted": sum(true_contradicted(r, threshold) for r in candidate.values()),
        "figures": {name: figures(rows, threshold) for name, rows in candidate.items()},
    }


def eligible(candidate: dict[str, Any], current: dict[str, Any]) -> bool:
    """Puede ir al examen: cumple lo de X y no marca más verdades como contradichas."""
    return bool(
        select_x.eligible(candidate["score"], current["score"])
        and candidate["true_contradicted"] <= current["true_contradicted"]
    )


def choose(points: Mapping[str, dict[str, Any]], current: dict[str, Any]) -> str | None:
    """El punto elegible con mayor nota, o ninguno."""
    passing = [name for name, value in points.items() if eligible(value, current)]
    return max(passing, key=lambda name: points[name]["score"]["mean"], default=None)


def compare(candidate: Rows, current: Rows, threshold: float) -> dict[str, Any]:
    """Los dos modelos en un conjunto, frase a frase."""
    return {
        "current": figures(current, CURRENT_THRESHOLD),
        "candidate": figures(candidate, threshold),
        "paired": select_x.paired(candidate, current, threshold),
        "rule_r1_info": {
            "current": rule_r1(current, CURRENT_THRESHOLD),
            "candidate": rule_r1(candidate, threshold),
        },
    }


def adopt(
    seahorse: dict[str, Any], memerag: dict[str, Any], guard: dict[str, Any]
) -> dict[str, bool]:
    """Las cinco condiciones preinscritas."""
    checks = {
        "seahorse_mcnemar": seahorse["paired"]["mcnemar_p"] < select_x.ALPHA,
        "seahorse_false_support": seahorse["candidate"]["false_support"]
        <= seahorse["current"]["false_support"] + 1e-9,
        "seahorse_true_contradicted": seahorse["candidate"]["true_contradicted"]
        <= seahorse["current"]["true_contradicted"],
        "memerag_veto": (
            memerag["candidate"]["false_support"] <= memerag["current"]["false_support"] + 1e-9
            and memerag["candidate"]["true_contradicted"] <= memerag["current"]["true_contradicted"]
            and memerag["candidate"]["recall"]
            >= memerag["current"]["recall"] - MEMERAG_RECALL_DROP - 1e-9
        ),
        "guard_false_support": guard["candidate"]["false_support"]
        <= max(select_x.FALSE_SUPPORT_MAX, guard["current"]["false_support"]) + 1e-9,
    }
    checks["adopt"] = all(checks.values())
    return checks


def load(tag: str, names: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
    """Puntuaciones de un modelo en varios conjuntos."""
    return {
        name: json.loads((SCORES / tag / f"{name}.scores.json").read_text(encoding="utf-8"))["rows"]
        for name in names
    }


def select_dev() -> dict[str, Any]:
    """Práctica: nota de cada punto y finalista."""
    current_rows = load("base", DEV)
    current = {
        "score": select_x.dev_score(current_rows),
        "threshold": CURRENT_THRESHOLD,
        "true_contradicted": sum(
            true_contradicted(r, CURRENT_THRESHOLD) for r in current_rows.values()
        ),
        "figures": {n: figures(r, CURRENT_THRESHOLD) for n, r in current_rows.items()},
    }
    tags = sorted(str(p.parent.relative_to(SCORES)) for p in SCORES.glob("Y*/epoch*/dev_*.json"))
    points = {tag: point(load(tag, DEV), current_rows) for tag in dict.fromkeys(tags)}
    return {
        "current": current,
        "points": {
            name: value | {"eligible": eligible(value, current)} for name, value in points.items()
        },
        "finalist": choose(points, current),
    }


def read_exam(tag: str, threshold: float) -> dict[str, Any]:
    """Examen y vetos del finalista."""
    candidate, current = load(tag, EXAM), load("base", EXAM)
    sets = {name: compare(candidate[name], current[name], threshold) for name in EXAM}
    return {
        "finalist": tag,
        "threshold": threshold,
        "sets": sets,
        "checks": adopt(sets["exam_seahorse"], sets["exam_memerag_es"], sets["guard_eu"]),
    }


def auc(rows: Rows) -> float:
    """Probabilidad de que una frase apoyada puntúe más que una no apoyada."""
    positives = [r["entailment"] for r in rows if r["label"] == "supported"]
    negatives = [r["entailment"] for r in rows if r["label"] != "supported"]
    wins = sum((p > n) + 0.5 * (p == n) for p in positives for n in negatives)
    return float(wins / (len(positives) * len(negatives)))


def describe(tag: str, threshold: float) -> dict[str, Any]:
    """El finalista en los conjuntos ya gastados, sin leer `exam_seahorse` ni decidir."""
    names = tuple(name for name in EXAM if name != "exam_seahorse")
    candidate, current = load(tag, names), load("base", names)
    practice = load(tag, DEV)["dev_seahorse"], load("base", DEV)["dev_seahorse"]
    return {
        "note": "descriptive_not_for_decision; exam_seahorse was not read",
        "finalist": tag,
        "threshold": threshold,
        "predicted_exam_from_practice": select_x.paired(*practice, threshold),
        "sets": {
            name: compare(candidate[name], current[name], threshold)
            | {"auc": {"current": auc(current[name]), "candidate": auc(candidate[name])}}
            for name in names
        },
    }


def main() -> None:
    """Ejecuta un paso y guarda su informe."""
    parser = argparse.ArgumentParser(description="Selección y examen del ciclo Y")
    parser.add_argument("step", choices=("dev", "describe", "exam"))
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    if args.step == "dev":
        report, name = select_dev(), "y02-selection.json"
    else:
        selection = json.loads((RESULTS / "y02-selection.json").read_text(encoding="utf-8"))
        tag = selection["finalist"]
        if tag is None:
            raise SystemExit("ningún punto pasa a examen")
        threshold = selection["points"][tag]["threshold"]
        if args.step == "describe":
            report, name = describe(tag, threshold), "y03-descriptive.json"
        else:
            report, name = read_exam(tag, threshold), "y03-exam.json"
    text = json.dumps(report, indent=2) + "\n"
    (RESULTS / name).write_text(text, encoding="utf-8")
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
