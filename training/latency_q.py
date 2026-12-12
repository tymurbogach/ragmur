"""Q04: latencia de B1 en `float32` y `float16`, medida en pares alternos.

Carga los dos verificadores a la vez. Tras un calentamiento, puntúa cada frase con los dos,
alternando el orden en cada frase, para que el ruido de la máquina caiga igual en ambos.
Escribe el p95 por conjunto en milisegundos, como lo lee `select_q` (`latency_ab.json`).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import torch

from training import score_m, score_x

if TYPE_CHECKING:
    from ragmur.core.config import NliDtype

DTYPES: Final[tuple[NliDtype, NliDtype]] = ("float32", "float16")


def p95(times: list[float]) -> float:
    """Percentil 95 con la misma regla que `score_m.latency`."""
    ordered = sorted(times)
    return ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]


def alternate(
    verifiers: dict[str, score_x.Verifier], rows: list[dict[str, Any]], count: int, warmup: int
) -> dict[str, float]:
    """p95 de cada precisión puntuando las mismas frases en orden alterno."""
    for verifier in verifiers.values():
        score_x.score_rows(verifier, rows[:warmup], 16)
    times: dict[str, list[float]] = {name: [] for name in verifiers}
    for number, row in enumerate(rows[:count]):
        order = list(verifiers) if number % 2 == 0 else list(reversed(verifiers))
        for name in order:
            started = time.perf_counter()
            score_x.score_rows(verifiers[name], [row], 16)
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            times[name].append((time.perf_counter() - started) * 1000)
    return {name: p95(values) for name, values in times.items()} | {"n": float(count)}


def main(argv: list[str] | None = None) -> None:
    """Mide cada fichero y escribe un JSON `{conjunto: {float32, float16, n}}`."""
    parser = argparse.ArgumentParser(description="Q04: latencia en pares alternos")
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--max-length", type=int, default=512)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=20)
    args = parser.parse_args(argv)
    verifiers: dict[str, score_x.Verifier] = {
        dtype: score_m.load("nli", args.model, args.revision, args.max_length, dtype=dtype)
        for dtype in DTYPES
    }
    report: dict[str, dict[str, float]] = {}
    for path in args.inputs:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        report[path.stem] = alternate(verifiers, rows, args.count, args.warmup)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps(report) + "\n")


if __name__ == "__main__":
    main()
