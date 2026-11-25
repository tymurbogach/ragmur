"""Cálculo NLI sobre los preparados (corre en el contenedor ``$P-api``).

Lee ``prepared/nli.json`` (práctica ya seleccionada en el portátil) y, si se
da, ``prepared/eu_dev.json`` (desarrollo EU, 233 afirmaciones), puntúa con el
verificador real del servicio y escribe un JSON con un veredicto por par
para 1, 3 y 5 textos. Los pares EU se puntúan con el mismo verificador y un
solo texto, y salen en `eu_rows`. Además mide la sonda de coste (V03):
calentamiento de un lote, tres repeticiones sobre 64 pares con lote 8,
mediana de ms/par y pico de VRAM. No importa ningún cargador de conjuntos:
solo ``eval.phase1.nli_data`` (selección y veredicto puros) y el servicio.
La única descarga permitida es la de pesos del modelo y su tokenizador desde
Hugging Face, con revisiones fijadas por el registro de
``eval/phase1/candidates.py``.

Se ejecuta con ``PYTHONPATH=/tmp/code/src:/tmp/code`` y el Python del contenedor.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Final

logger = logging.getLogger(__name__)

# Solo pesos seguros (`safetensors`) y ficheros del tokenizador: nunca pesos
# clásicos ni descargas fuera de la lista de patrones.
MODEL_ALLOW_PATTERNS = ["*.json", "*.safetensors"]
TOKENIZER_ALLOW_PATTERNS = ["*.json", "*.txt", "*.model"]


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del cálculo."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.nli_compute")
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--eu-prepared", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--outer-batch", type=int, default=64)
    return parser


def score_all(
    verifier: Any, premises: list[str], hypotheses: list[str], batch_size: int, outer: int
) -> list[tuple[float, float]]:
    """Puntúa por bloques para no cargar la tokenización de golpe."""
    output: list[tuple[float, float]] = []
    for start in range(0, len(premises), outer):
        output.extend(
            verifier.score_pairs(
                premises[start : start + outer], hypotheses[start : start + outer], batch_size
            )
        )
    return output


def candidate_id() -> str:
    """Identifica el candidato medido para el resumen.

    La etapa pasa `NLI_CANDIDATE` al contenedor cuando usa el registro; con el
    mecanismo anterior (N02, `NLI_MODEL` directo) queda `custom`, y sin
    sustitución queda `base`.
    """
    if os.environ.get("NLI_CANDIDATE", "").strip():
        return os.environ["NLI_CANDIDATE"].strip()
    if os.environ.get("NLI_MODEL", "").strip():
        return "custom"
    return "base"


# Sonda de coste (V03): igual para todos los modelos. Lote fijo de 8 (el de
# N03 y el del servicio), un lote de calentamiento y tres repeticiones sobre
# los mismos 64 primeros pares principales; se publica la mediana de ms/par.
PROBE_PAIRS: Final[int] = 64
PROBE_BATCH_SIZE: Final[int] = 8
PROBE_REPEATS: Final[int] = 3


def _cuda_peak_mb() -> float | None:
    """Pico de VRAM asignada por este proceso, en MB (None sin CUDA)."""
    try:
        import torch
    except ImportError:
        return None
    if not torch.cuda.is_available():
        return None
    return round(torch.cuda.max_memory_allocated() / 1_000_000, 1)


def _cuda_reset_peak() -> None:
    """Reinicia el contador de pico de VRAM, si hay CUDA."""
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()


def probe_cost(
    verifier: Any,
    pairs: list[Any],
    batch_size: int = PROBE_BATCH_SIZE,
    repeats: int = PROBE_REPEATS,
) -> dict[str, Any]:
    """Mide el coste del modelo sobre los primeros pares principales.

    Calienta con un lote (`batch_size` pares, sin cronometrar) y repite la
    pasada completa `repeats` veces; publica la mediana de ms/par y el pico
    de VRAM. No cambia ningún valor por defecto del servicio.
    """
    from eval.phase1 import nli_data as _nli_data

    principal = _nli_data.principal_only(
        [_nli_data.Pair(**item) if isinstance(item, dict) else item for item in pairs]
    )
    sample = principal[:PROBE_PAIRS]
    if not sample:
        raise ValueError("sonda sin pares principales")
    premises = [pair.premise for pair in sample]
    hypotheses = [pair.hypothesis for pair in sample]
    verifier.score_pairs(premises[:batch_size], hypotheses[:batch_size], batch_size)
    _cuda_reset_peak()
    per_pair: list[float] = []
    for _ in range(repeats):
        started = time.perf_counter()
        verifier.score_pairs(premises, hypotheses, batch_size)
        per_pair.append((time.perf_counter() - started) * 1000.0 / len(sample))
    ordered = sorted(per_pair)
    median = ordered[len(ordered) // 2]
    return {
        "pairs": len(sample),
        "batch_size": batch_size,
        "warmup_batches": 1,
        "repeats": repeats,
        "ms_per_pair": round(median, 2),
        "peak_mb": _cuda_peak_mb(),
        "cuda_available": _cuda_peak_mb() is not None,
    }


def download_weights(settings: Any) -> float:
    """Descarga previa de pesos y tokenizador; devuelve sus segundos.

    Solo corre con red (`HF_HUB_OFFLINE` distinto de `1`), o sea en la rama de
    candidatos del registro: la base sale de la caché del volumen y su
    comportamiento no cambia. Separa la descarga de la carga para que el
    resumen publique cada coste por separado.
    """
    if os.environ.get("HF_HUB_OFFLINE", "") == "1":
        return 0.0
    from huggingface_hub import snapshot_download

    hub = str(settings.model_cache_dir / "hub")
    started = time.time()
    snapshot_download(
        repo_id=settings.nli_model,
        revision=settings.nli_revision,
        cache_dir=hub,
        allow_patterns=MODEL_ALLOW_PATTERNS,
    )
    if settings.nli_tokenizer:
        snapshot_download(
            repo_id=settings.nli_tokenizer,
            revision=settings.nli_tokenizer_revision,
            cache_dir=hub,
            allow_patterns=TOKENIZER_ALLOW_PATTERNS,
        )
    return round(time.time() - started, 1)


def run(args: argparse.Namespace, started: float) -> dict[str, Any]:
    """Puntúa los pares preparados y devuelve la salida completa."""
    from eval.phase1 import nli_data
    from ragmur.core.config import get_settings
    from ragmur.verification.nli import load_verifier

    pairs_data = json.loads(args.prepared.read_text(encoding="utf-8"))
    pairs = [nli_data.Pair(**item) for item in pairs_data]
    eu_data: list[dict[str, Any]] = []
    if args.eu_prepared is not None:
        eu_data = json.loads(args.eu_prepared.read_text(encoding="utf-8"))
    settings = get_settings()
    download_s = download_weights(settings)
    load_started = time.time()
    verifier = load_verifier(settings)
    load_s = round(time.time() - load_started, 1)
    logger.warning(
        "nli_compute: %d pares (%d EU), dispositivo %s, umbrales %s",
        len(pairs),
        len(eu_data),
        settings.resolved_device,
        [
            settings.verify_supported_threshold,
            settings.verify_weak_threshold,
            settings.verify_contradiction_threshold,
            settings.verify_conflict_margin,
        ],
    )
    probe = probe_cost(verifier, pairs)
    base = score_all(
        verifier,
        [pair.premise for pair in pairs],
        [pair.hypothesis for pair in pairs],
        settings.nli_batch_size,
        args.outer_batch,
    )
    extra: dict[int, list[tuple[float, float]]] = {index: [] for index in range(len(pairs))}
    flat_premises: list[str] = []
    flat_hypotheses: list[str] = []
    flat_owner: list[int] = []
    for index, pair in enumerate(pairs):
        for extra_pair in nli_data.distractors(pairs, pair, 5)[1:]:
            flat_premises.append(extra_pair.premise)
            flat_hypotheses.append(pair.hypothesis)
            flat_owner.append(index)
    for owner, scores in zip(
        flat_owner,
        score_all(
            verifier, flat_premises, flat_hypotheses, settings.nli_batch_size, args.outer_batch
        ),
        strict=True,
    ):
        extra[owner].append(scores)
    rows: list[dict[str, Any]] = []
    for index, pair in enumerate(pairs):
        ent, contra = base[index]
        entry: dict[str, Any] = {
            "id": pair.id,
            "y": pair.label,
            "kind": pair.anno,
            "e": ent,
            "c": contra,
            "v": nli_data.apply_verdict(
                ent,
                contra,
                settings.verify_supported_threshold,
                settings.verify_weak_threshold,
                settings.verify_contradiction_threshold,
                settings.verify_conflict_margin,
            ),
        }
        for key, count in (("v3", 3), ("v5", 5)):
            scored = [base[index], *extra[index][: count - 1]]
            entry[key] = nli_data.apply_verdict(
                max(score[0] for score in scored),
                max(score[1] for score in scored),
                settings.verify_supported_threshold,
                settings.verify_weak_threshold,
                settings.verify_contradiction_threshold,
                settings.verify_conflict_margin,
            )
        rows.append(entry)
    eu_scores = score_all(
        verifier,
        [str(item["premise"]) for item in eu_data],
        [str(item["hypothesis"]) for item in eu_data],
        settings.nli_batch_size,
        args.outer_batch,
    )
    eu_rows: list[dict[str, Any]] = []
    for item, (ent, contra) in zip(eu_data, eu_scores, strict=True):
        eu_rows.append(
            {
                "id": str(item["id"]),
                "y": str(item["label"]),
                "kind": "eu_dev",
                "e": ent,
                "c": contra,
            }
        )
    return {
        "device": settings.resolved_device,
        "candidate": candidate_id(),
        "model": settings.nli_model,
        "revision": settings.nli_revision,
        "tokenizer": settings.nli_tokenizer or settings.nli_model,
        "tokenizer_revision": settings.nli_tokenizer_revision or settings.nli_revision,
        "label_kind": verifier.label_kind,
        "safetensors": verifier.safetensors,
        "download_s": download_s,
        "load_s": load_s,
        "thresholds": [
            settings.verify_supported_threshold,
            settings.verify_weak_threshold,
            settings.verify_contradiction_threshold,
            settings.verify_conflict_margin,
        ],
        "elapsed_s": round(time.time() - started, 1),
        "rows": rows,
        "eu_rows": eu_rows,
        "probe": probe,
    }


def main(argv: list[str] | None = None) -> int:
    """Puntúa los pares preparados y escribe veredictos para 1, 3 y 5 textos.

    Escribe el PID al arrancar (`nli-pid`, para que la etapa detecte un cálculo
    muerto) y un marcador de error (`nli-error`) si la descarga, la carga o la
    puntuación fallan, en lugar de colgar hasta el plazo.
    """
    args = build_parser().parse_args(argv)
    started = time.time()
    logging.basicConfig(
        level=logging.INFO,
        filename=str(args.log) if args.log else None,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        (args.out.parent / "nli-pid").write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        logger.warning("nli_compute: no se pudo escribir nli-pid")
    try:
        payload = run(args, started)
    except Exception as exc:
        detail = "".join(traceback.format_exception_only(exc)).strip().splitlines()
        message = detail[-1] if detail else f"{type(exc).__name__}: {exc}"
        try:
            (args.out.parent / "nli-error").write_text(f"{message}\n", encoding="utf-8")
        except OSError:
            logger.warning("nli_compute: no se pudo escribir nli-error")
        logger.warning("nli_compute falló: %s", message)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    done_pairs = len(payload["rows"])
    sys.stdout.write(f"nli_compute: {done_pairs} pares en {time.time() - started:.0f} s\n")
    (args.out.parent / "nli-done").write_text("ok\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
