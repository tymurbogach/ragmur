"""Ciclo D: nota de «no tiene respuesta» sin redactor.

Usa solo lo que ``answer`` recibe de ``/v1/search``: las notas del reordenador de los
fragmentos y sus textos. Se ajusta en MLQA y se examina en NoMIRACL (otro corpus), con el
listón congelado antes de abrir el examen. Plan y puertas en
``eval/results/d-2026-12-20/plan.md``.

Comandos:

- ``fit``: ajusta una regresión logística por idioma y congela pesos y listón.
- ``exam``: aviso nuevo frente al corte de hoy en NoMIRACL (puertas de D1).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import numpy as np

from eval.phase1 import final_score as scoring
from eval.phase1 import panel, topk, writer_g

RESULTS: Final = Path("eval/results/d-2026-12-20")
FIT_SETS: Final = {"es": ("trap", "sel"), "en": ("trap", "sel")}
EXAM_SETS: Final = (("es", "nomtest"), ("en", "nomtest"), ("en", "nomiracl"))
FEATURES: Final = ("best", "gap", "mean", "cover_first", "cover_max")
RIDGE: Final = 1e-3
_WORD = re.compile(r"\w+")


def words(text: str) -> set[str]:
    """Palabras con contenido: minúsculas, sin tildes, de 4 letras o más, o números."""
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return {w for w in _WORD.findall(folded) if len(w) >= 4 or w.isdigit()}


def features(question: str, chunks: Sequence[Mapping[str, Any]]) -> list[float]:
    """Los cinco rasgos del plan, en el orden de ``FEATURES``."""
    scores = [float(chunk["score"]) for chunk in chunks]
    ordered = sorted(scores, reverse=True)
    second = ordered[1] if len(ordered) > 1 else ordered[0]
    asked = words(question)

    def cover(text: str) -> float:
        return len(asked & words(text)) / len(asked) if asked else 0.0

    # Los fragmentos llegan ordenados por nota: el primero es el mejor.
    covers = [cover(str(chunk["text"])) for chunk in chunks]
    return [ordered[0], ordered[0] - second, sum(scores) / len(scores), covers[0], max(covers)]


def label(case: Mapping[str, Any], lang: str) -> int | None:
    """1 trampa, 0 buena (respuesta delante), ``None`` si no es ninguna de las dos.

    La etiqueta humana de NoMIRACL y la respuesta escrita solo deciden la población;
    nunca entran como rasgo.
    """
    if case["kind"] == "trap":
        return 1
    if case["golds"]:
        golds = [scoring.plain(gold, lang) for gold in case["golds"]]
        texts = [scoring.plain(str(chunk["text"]), lang) for chunk in case["chunks"]]
        return 0 if any(topk.has_gold(t, g) for t in texts for g in golds) else None
    return 0 if any(chunk.get("label") for chunk in case["chunks"]) else None


def population(lang: str, which: str) -> dict[str, tuple[list[float], int]]:
    out: dict[str, tuple[list[float], int]] = {}
    for case in panel.cases(lang, which):
        target = label(case, lang)
        if target is not None:
            out[case["id"]] = (features(case["question"], case["chunks"]), target)
    return out


def fit_logistic(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Regresión logística con Newton y una penalización pequeña. Devuelve media, escala y pesos."""
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale == 0] = 1.0
    z = np.hstack([np.ones((len(x), 1)), (x - mean) / scale])
    w = np.zeros(z.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-z @ w))
        grad = z.T @ (p - y) + RIDGE * w
        hess = (z * (p * (1 - p))[:, None]).T @ z + RIDGE * np.eye(len(w))
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-10:
            break
    return mean, scale, w


def probability(model: Mapping[str, Any], row: Sequence[float]) -> float:
    z = (np.asarray(row) - np.asarray(model["mean"])) / np.asarray(model["scale"])
    w = np.asarray(model["weights"])
    return float(1 / (1 + np.exp(-(w[0] + z @ w[1:]))))


def model_path(lang: str) -> Path:
    return RESULTS / f"model-{lang}.json"


def fit(lang: str) -> dict[str, Any]:
    """Ajusta en MLQA y congela el listón con la falsa alarma del corte de hoy."""
    rows: dict[str, tuple[list[float], int]] = {}
    for which in FIT_SETS[lang]:
        rows.update(population(lang, which))
    x = np.asarray([features for features, _ in rows.values()])
    y = np.asarray([target for _, target in rows.values()], dtype=float)
    mean, scale, weights = fit_logistic(x, y)
    model: dict[str, Any] = {
        "lang": lang,
        "features": list(FEATURES),
        "mean": mean.tolist(),
        "scale": scale.tolist(),
        "weights": weights.tolist(),
        "fit_sets": list(FIT_SETS[lang]),
        "fit_cases": {"traps": int(y.sum()), "good": int(len(y) - y.sum())},
    }
    cut = writer_g.CUTS[lang]
    good = [features for features, target in rows.values() if target == 0]
    alarm = sum(features[0] < cut for features in good) / len(good)
    scores = sorted((probability(model, features) for features in good), reverse=True)
    # Listón: el que avisa en la misma parte de las buenas que el corte de hoy.
    count = round(alarm * len(scores))
    model["threshold"] = scores[count - 1] if count else scores[0] + 1e-9
    model["matched_false_alarm_percent"] = round(100 * alarm, 2)
    RESULTS.mkdir(parents=True, exist_ok=True)
    model_path(lang).write_text(json.dumps(model, indent=2) + "\n", "utf-8")
    return model


def load(lang: str) -> dict[str, Any]:
    return dict(json.loads(model_path(lang).read_text("utf-8")))


def compare(
    rows: Mapping[str, tuple[list[float], int]],
    old: Callable[[list[float]], bool],
    new: Callable[[list[float]], bool],
) -> dict[str, Any]:
    traps = {i: f for i, (f, t) in rows.items() if t == 1}
    good = {i: f for i, (f, t) in rows.items() if t == 0}
    before = {i: {"flag": old(f)} for i, f in traps.items()}
    after = {i: {"flag": new(f)} for i, f in traps.items()}
    alarms_before = {i: {"flag": old(f)} for i, f in good.items()}
    alarms_after = {i: {"flag": new(f)} for i, f in good.items()}
    return {
        "traps_warned": writer_g.paired(before, after, "flag"),
        "false_alarm": writer_g.paired(alarms_before, alarms_after, "flag"),
    }


def under(cut: float) -> Callable[[list[float]], bool]:
    """Aviso de hoy: la mejor nota del reordenador queda bajo el corte."""
    return lambda row: row[0] < cut


def over(model: Mapping[str, Any], threshold: float) -> Callable[[list[float]], bool]:
    """Aviso nuevo: la probabilidad de trampa llega al listón."""
    return lambda row: probability(model, row) >= threshold


def exam() -> dict[str, Any]:
    """Puertas de D1: listón congelado y, aparte, la curva a igual falsa alarma."""
    out: dict[str, Any] = {}
    for lang, which in EXAM_SETS:
        model = load(lang)
        cut = writer_g.CUTS[lang]
        rows = population(lang, which)
        frozen = compare(rows, under(cut), over(model, model["threshold"]))
        good = [f for f, t in rows.values() if t == 0]
        alarm = sum(f[0] < cut for f in good) / len(good)
        scores = sorted((probability(model, f) for f in good), reverse=True)
        count = round(alarm * len(scores))
        matched = scores[count - 1] if count else scores[0] + 1e-9
        curve = compare(rows, under(cut), over(model, matched))
        out[f"{lang}:{which}"] = {"frozen": frozen, "same_false_alarm": curve}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "exam.json").write_text(json.dumps(out, indent=2) + "\n", "utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.answerability")
    parser.add_argument("command", choices=("fit", "exam"))
    args = parser.parse_args()
    result = {lang: fit(lang) for lang in FIT_SETS} if args.command == "fit" else exam()
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
