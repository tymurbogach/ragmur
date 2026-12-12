"""M03: puntúa candidatos del ciclo M por el camino de `/verify`.

Igual que `training.score_x`, con tres opciones más:

- `--kind minicheck`: usa la clase del verificador en inglés del servicio.
- `--max-length N`: ventana más larga para modelos de contexto largo (bge-m3).
- `--joined`: une los fragmentos de una frase en un solo texto antes de puntuar.
- `--dtype float16`: pesos en media precisión, solo con CUDA (ciclo Q, `NLI_DTYPE`).

Guarda también la memoria máxima de la GPU y la latencia p95 por frase de una muestra
puntuada de una en una, como la pide `/verify`.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import torch

from training import score_x

if TYPE_CHECKING:
    from ragmur.core.config import NliDtype

logger = logging.getLogger(__name__)

JOIN: Final[str] = "\n\n"


DTYPES: Final[tuple[str, ...]] = ("float32", "float16")


def load(
    kind: str,
    model: str,
    revision: str,
    max_length: int | None,
    tokenizer: str | None = None,
    dtype: NliDtype = "float32",
) -> score_x.Verifier:
    """El verificador del servicio sobre un modelo local o del caché.

    `dtype` sigue el mismo camino que `NLI_DTYPE` en el servicio. MiniCheck se
    queda en su carga actual y no acepta `float16`.
    """
    from ragmur.core.config import get_settings
    from ragmur.verification.minicheck import MiniCheckVerifier
    from ragmur.verification.nli import NliVerifier

    settings = get_settings()
    device, cache = settings.resolved_device, settings.model_cache_dir
    if kind == "minicheck":
        if dtype != "float32":
            raise ValueError("--dtype float16 only applies to --kind nli")
        return MiniCheckVerifier(model, revision, device, cache, max_windows=100_000)
    verifier = NliVerifier(
        model, revision, device, cache, max_windows=100_000, tokenizer_name=tokenizer, dtype=dtype
    )
    if max_length is not None:
        limit = int(getattr(verifier.model.config, "max_position_embeddings", 512)) - 2
        verifier.max_length = min(max_length, limit)
    return verifier


def joined(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cada frase contra un único texto con todos sus fragmentos."""
    return [row | {"premises": [JOIN.join(row["premises"])]} for row in rows]


def latency(verifier: score_x.Verifier, rows: list[dict[str, Any]], count: int) -> dict[str, float]:
    """p50 y p95 en milisegundos de puntuar una frase con todos sus fragmentos."""
    times: list[float] = []
    for row in rows[:count]:
        started = time.perf_counter()
        score_x.score_rows(verifier, [row], 16)
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    if not times:
        return {}
    return {
        "p50_ms": times[len(times) // 2],
        "p95_ms": times[min(len(times) - 1, math.ceil(0.95 * len(times)) - 1)],
        "n": float(len(times)),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Opciones de la línea de órdenes."""
    parser = argparse.ArgumentParser(description="M03: puntúa un candidato")
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kind", choices=("nli", "minicheck"), default="nli")
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", default="main")
    parser.add_argument("--max-length", type=int, default=None)
    parser.add_argument(
        "--tokenizer", default=None, help="carpeta de un tokenizador con el mismo vocabulario"
    )
    parser.add_argument("--joined", action="store_true")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--latency", type=int, default=200, help="frases para medir p95")
    parser.add_argument(
        "--dtype", choices=DTYPES, default="float32", help="precisión de los pesos (NLI_DTYPE)"
    )
    args = parser.parse_args(argv)
    if args.kind == "minicheck" and args.dtype != "float32":
        parser.error("--dtype float16 only applies to --kind nli")
    return args


def main(argv: list[str] | None = None) -> None:
    """Puntúa cada fichero y escribe `<nombre>.scores.json` con memoria y latencia."""
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    verifier = load(
        args.kind, args.model, args.revision, args.max_length, args.tokenizer, args.dtype
    )
    args.output.mkdir(parents=True, exist_ok=True)
    for path in args.inputs:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if args.joined:
            rows = joined(rows)
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        started = time.monotonic()
        scored = score_x.score_rows(verifier, rows, args.batch_size)
        seconds = round(time.monotonic() - started, 1)
        timing = latency(verifier, rows, args.latency)
        peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0.0
        report = {
            "model": args.model,
            "kind": args.kind,
            "max_length": getattr(verifier, "max_length", None),
            "joined": args.joined,
            "dtype": args.dtype,
            "seconds": seconds,
            "latency": timing,
            "peak_gib": round(peak, 2),
            "rows": scored,
        }
        (args.output / f"{path.stem}.scores.json").write_text(json.dumps(report), encoding="utf-8")
        logger.info(
            "%s: %d filas en %s s, p95 %s, %.2f GiB",
            path.stem,
            len(scored),
            seconds,
            timing.get("p95_ms"),
            peak,
        )
    sys.stdout.write("ok\n")


if __name__ == "__main__":
    main()
