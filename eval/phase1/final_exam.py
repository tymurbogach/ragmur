"""U03: examen final con los sellados (una sola lectura por conjunto).

El script puntúa cada par con el mismo camino que `/verify`: el verificador
multilingüe de `load_verifier`, el umbral de la configuración y la regla D7 de
`apply_verdict`. Comprueba además que `english_route` mandaría todos los pares
al modelo multilingüe, que es lo que el servicio hace con premisas en español.

Dos modos por conjunto:

- `--split dev`: ensayo con datos de práctica (InferES temas 1-5, EU dev). No
  toca ningún sellado. Sirve para encontrar fallos del script antes del examen.
- `--split test`: examen. Exige `--confirm-final`, rechaza escribir sobre un
  resultado existente y solo guarda conteos, nunca texto de los sellados.

El pre-registro del examen está en `TASKS.md` (U03) y en `DECISIONS.md` §3.49.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import yaml  # type: ignore[import-untyped]

from eval import inferes
from eval.phase1.nli_data import (
    FALSE_SUPPORT_MAX,
    FALSE_SUPPORT_WILSON_MAX,
    SUPPORT_RECALL_MIN,
    apply_verdict,
    wilson,
)
from ragmur.api.routes.verify import english_route
from ragmur.core.config import get_settings
from ragmur.verification.nli import load_verifier

INFERES_DIR: Final[Path] = Path("eval/.datasets/inferes")
EU_DEV: Final[Path] = Path("eval/eu_nli_dev.yaml")
EU_TEST: Final[Path] = Path("eval/eu_nli_test.yaml")
EXPECTED: Final[dict[tuple[str, str], dict[str, int]]] = {
    ("inferes", "dev"): {"supported": 80, "unsupported": 80, "contradicted": 80},
    ("inferes", "test"): {"supported": 60, "unsupported": 60, "contradicted": 60},
    ("eu", "dev"): {"supported": 74, "unsupported": 80, "contradicted": 79},
    ("eu", "test"): {"supported": 25, "unsupported": 24, "contradicted": 21},
}
LABELS: Final[tuple[str, ...]] = ("supported", "unsupported", "contradicted")
VERDICTS: Final[tuple[str, ...]] = ("supported", "weak", "unsupported", "contradicted")


@dataclass(frozen=True, slots=True)
class ExamPair:
    """Un par premisa-afirmación con su etiqueta humana."""

    id: str
    premise: str
    hypothesis: str
    label: str


def load_inferes(split: str) -> tuple[list[ExamPair], str]:
    """Carga la selección congelada de InferES (dev: train 1-5; test: test 6 y 10)."""
    partition = "train" if split == "dev" else "test"
    path = INFERES_DIR / f"{partition}.csv"
    rows = inferes.select_rows(inferes.load_rows(path, partition), partition)
    pairs = [
        ExamPair(
            id=row["ID"],
            premise=row["Premise"],
            hypothesis=row["Hypothesis"],
            label=inferes.LABELS[row["Label"]],
        )
        for row in rows
    ]
    return pairs, hashlib.sha256(path.read_bytes()).hexdigest()


def load_eu(split: str) -> tuple[list[ExamPair], str]:
    """Carga las afirmaciones del yaml EU del `split` pedido y comprueba su etiqueta."""
    path = EU_DEV if split == "dev" else EU_TEST
    raw = path.read_bytes()
    cases = yaml.safe_load(raw)
    pairs: list[ExamPair] = []
    for case in cases:
        if case.get("split") != split:
            raise ValueError(f"caso {case.get('id')!r} no es {split}")
        for index, claim in enumerate(case["claims"]):
            if claim["label"] not in LABELS:
                raise ValueError(f"etiqueta inválida en {case.get('id')!r}#{index}")
            pairs.append(
                ExamPair(
                    id=f"{case['id']}#{index}",
                    premise=case["premise"],
                    hypothesis=claim["text"],
                    label=claim["label"],
                )
            )
    return pairs, hashlib.sha256(raw).hexdigest()


def rate(numerator: int, denominator: int) -> dict[str, Any]:
    """Proporción con su intervalo de Wilson al 95 %."""
    low, high = wilson(numerator, denominator)
    return {
        "numerator": numerator,
        "denominator": denominator,
        "rate": numerator / denominator if denominator else None,
        "wilson_95": [low, high],
    }


def judge(false_support: dict[str, Any], recall: dict[str, Any]) -> str:
    """Veredicto del examen con el criterio congelado antes de abrir los sellados.

    - `PASS`: respaldo falso <= 0,05 y recall >= 0,50 en la cifra puntual.
    - `COMPATIBLE`: no llega a `PASS`, pero el respaldo falso puntual es <= 0,10
      y los datos no excluyen los objetivos (el límite inferior de Wilson del
      respaldo falso es <= 0,05 y el superior del recall es >= 0,50). Con pocas
      negativas la muestra no demuestra ni descarta el objetivo.
    - `FAIL`: cualquier otro caso.

    El criterio antiguo de la fase 1 (Wilson superior <= 0,10) se informa aparte
    en `wilson_upper_le_010`: con 120 negativas solo se cumple con 5 fallos o menos.
    """
    fs, rc = false_support["rate"], recall["rate"]
    if fs is None or rc is None:
        return "FAIL"
    if fs <= FALSE_SUPPORT_MAX and rc >= SUPPORT_RECALL_MIN:
        return "PASS"
    compatible = (
        fs <= FALSE_SUPPORT_WILSON_MAX
        and false_support["wilson_95"][0] <= FALSE_SUPPORT_MAX
        and recall["wilson_95"][1] >= SUPPORT_RECALL_MIN
    )
    return "COMPATIBLE" if compatible else "FAIL"


def score(pairs: list[ExamPair]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Puntúa los pares con el camino del servicio y devuelve filas y configuración."""
    settings = get_settings()
    verifier = load_verifier(settings)
    routed = [english_route(pair.hypothesis, [pair.premise]) for pair in pairs]
    if any(routed):
        raise RuntimeError(f"{sum(routed)} pares irían al verificador en inglés")
    scores = verifier.score_pairs(
        [pair.premise for pair in pairs],
        [pair.hypothesis for pair in pairs],
        settings.nli_batch_size,
    )
    rows: list[dict[str, Any]] = []
    for pair, (ent, contra) in zip(pairs, scores, strict=True):
        verdict = apply_verdict(
            ent,
            contra,
            settings.verify_supported_threshold,
            settings.verify_weak_threshold,
            settings.verify_contradiction_threshold,
            settings.verify_conflict_margin,
        )
        rows.append(
            {
                "id": pair.id,
                "expected": pair.label,
                "verdict": verdict,
                "entailment": ent,
                "contradiction": contra,
            }
        )
    config = {
        "model": settings.nli_model,
        "revision": settings.nli_revision,
        "device": settings.resolved_device,
        "thresholds": {
            "supported": settings.verify_supported_threshold,
            "weak": settings.verify_weak_threshold,
            "contradicted": settings.verify_contradiction_threshold,
            "conflict_margin": settings.verify_conflict_margin,
        },
    }
    return rows, config


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Matriz de confusión, respaldo falso, recall y reservas informativas."""
    matrix = {label: Counter({verdict: 0 for verdict in VERDICTS}) for label in LABELS}
    for row in rows:
        matrix[row["expected"]][row["verdict"]] += 1
    counts = {label: sum(matrix[label].values()) for label in LABELS}
    negatives = counts["unsupported"] + counts["contradicted"]
    false_n = matrix["unsupported"]["supported"] + matrix["contradicted"]["supported"]
    accepted_n = false_n + matrix["unsupported"]["weak"] + matrix["contradicted"]["weak"]
    false_support = rate(false_n, negatives)
    recall = rate(matrix["supported"]["supported"], counts["supported"])
    return {
        "counts": counts,
        "confusion_matrix": {label: dict(matrix[label]) for label in LABELS},
        "false_support": false_support,
        "supported_recall": recall,
        "contradiction_recall": rate(
            matrix["contradicted"]["contradicted"], counts["contradicted"]
        ),
        "negatives_supported_or_weak": rate(accepted_n, negatives),
        "wilson_upper_le_010": false_support["wilson_95"][1] <= FALSE_SUPPORT_WILSON_MAX,
        "outcome": judge(false_support, recall),
    }


def environment() -> dict[str, Any]:
    """Commit, estado del árbol y hardware, para que el resultado sea reproducible."""
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    cpu = next(
        (
            line.partition(":")[2].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        "unknown",
    )
    return {
        "commit": commit,
        "tree_clean": not dirty,
        "platform": platform.platform(),
        "cpu": cpu,
        "python": sys.version.split()[0],
    }


def main() -> None:
    """Punto de entrada: puntúa un conjunto y escribe el resumen y las filas."""
    parser = argparse.ArgumentParser(description="U03: examen final con los sellados")
    parser.add_argument("--set", choices=("inferes", "eu"), required=True, dest="data_set")
    parser.add_argument("--split", choices=("dev", "test"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--details", type=Path, required=True)
    parser.add_argument("--confirm-final", action="store_true")
    args = parser.parse_args()
    if args.split == "test":
        if not args.confirm_final:
            raise SystemExit("El examen sellado exige --confirm-final")
        if args.output.exists() or args.details.exists():
            raise SystemExit("Resultado del examen ya existente: no se repite")
    env = environment()
    if args.split == "test" and not env["tree_clean"]:
        raise SystemExit("El examen exige el árbol de Git limpio (código congelado)")
    pairs, sha256 = load_inferes(args.split) if args.data_set == "inferes" else load_eu(args.split)
    expected = EXPECTED[(args.data_set, args.split)]
    found = dict(Counter(pair.label for pair in pairs))
    if found != expected:
        raise SystemExit(f"Recuento inesperado {found} frente a {expected}")
    rows, config = score(pairs)
    result = {
        "date": datetime.now(UTC).isoformat(),
        "set": args.data_set,
        "split": args.split,
        "source_sha256": sha256,
        "pairs": len(pairs),
        **config,
        "environment": env,
        **summarize(rows),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.details.parent.mkdir(parents=True, exist_ok=True)
    args.details.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    args.output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    sys.stdout.write(json.dumps({k: result[k] for k in ("set", "split", "outcome")}) + "\n")


if __name__ == "__main__":
    main()
