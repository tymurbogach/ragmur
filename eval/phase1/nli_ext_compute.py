"""Cálculo nli_ext sobre los preparados (corre en el contenedor ``$P-api``).

Lee los preparados por grupos que dejó el portátil (documento largo y
afirmación con su etiqueta humana), puntúa cada par con el verificador real
del servicio y escribe una salida por grupo con el máximo de entailment y de
contradicción, el número de ventanas usadas y las hipótesis rechazadas por
longitud (en el servicio serían un 422: se cuentan aparte).

No importa ningún cargador de conjuntos: solo los preparados ya escritos en
el portátil y el verificador del servicio. La única descarga permitida es la
de pesos ya resuelta por la etapa (la base sale de la caché de solo lectura).
La decisión de aceptado o no la calcula el portátil con la misma regla de
`/verify`; aquí solo se registra la medida por par.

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
from typing import Any

logger = logging.getLogger(__name__)

# Pares por llamada al verificador: cada documento largo abre varias ventanas
# y el verificador falla si una llamada supera `verify_max_windows` (2000).
OUTER_BATCH = 64


def build_parser() -> argparse.ArgumentParser:
    """Define la línea de órdenes del cálculo."""
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.nli_ext_compute")
    parser.add_argument("--prepared-dir", type=Path, required=True)
    parser.add_argument("--groups", nargs="+", required=True)
    parser.add_argument("--skip", nargs="*", default=[])
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--log", type=Path, default=None)
    parser.add_argument("--outer-batch", type=int, default=OUTER_BATCH)
    return parser


def count_windows(
    tokenizer: Any, max_length: int, premise: str, hypothesis: str, stride: int
) -> int:
    """Ventanas que un par abriría con el paso dado (misma fórmula del servicio).

    El servicio cuenta, por llamada, `1 + max(0, (largo - paso - 1) //
    (presupuesto - paso))` por premisa; aquí se replica con el paso del lote
    para que lo registrado coincida con lo puntuado.
    """
    special = int(tokenizer.num_special_tokens_to_add(pair=True))
    hyp_len = len(tokenizer(hypothesis, add_special_tokens=False)["input_ids"])
    budget = max_length - special - hyp_len
    length = len(tokenizer(premise, add_special_tokens=False)["input_ids"])
    return 1 + max(0, (length - budget + budget - stride - 1) // (budget - stride))


def batch_stride(tokenizer: Any, max_length: int, hypotheses: list[str]) -> int:
    """Paso común del lote desde el presupuesto menor (como el servicio)."""
    special = int(tokenizer.num_special_tokens_to_add(pair=True))
    budgets = [
        max_length - special - len(tokenizer(text, add_special_tokens=False)["input_ids"])
        for text in hypotheses
    ]
    return min(50, min(budgets) - 1)


def score_group(
    verifier: Any,
    pairs: list[dict[str, Any]],
    batch_size: int,
    outer_batch: int,
) -> tuple[list[dict[str, Any]], int]:
    """Puntúa un grupo por lotes y devuelve filas más hipótesis rechazadas.

    Una hipótesis que no cabe con los tokens especiales se rechaza sin
    puntuar (el servicio la devolvería como 422): se marca y se cuenta
    aparte, nunca como fallo ni como acierto.
    """
    rows: list[dict[str, Any]] = []
    rejected = 0
    pending: list[dict[str, Any]] = []
    for pair in pairs:
        try:
            verifier.check_hypothesis(str(pair["claim"]))
        except ValueError:
            rejected += 1
            rows.append({"id": str(pair["id"]), "rejected": True})
            continue
        pending.append(pair)
    max_length = int(verifier.max_length)
    tokenizer = verifier.tokenizer
    for start in range(0, len(pending), outer_batch):
        batch = pending[start : start + outer_batch]
        premises = [str(item["document"]) for item in batch]
        hypotheses = [str(item["claim"]) for item in batch]
        stride = batch_stride(tokenizer, max_length, hypotheses)
        windows = [
            count_windows(tokenizer, max_length, premise, hypothesis, stride)
            for premise, hypothesis in zip(premises, hypotheses, strict=True)
        ]
        scores = verifier.score_pairs(premises, hypotheses, batch_size)
        for item, window_count, (ent, contra) in zip(batch, windows, scores, strict=True):
            rows.append(
                {
                    "id": str(item["id"]),
                    "e": float(ent),
                    "c": float(contra),
                    "n_windows": int(window_count),
                    "rejected": False,
                }
            )
    return rows, rejected


def run_group(
    args: argparse.Namespace,
    verifier: Any,
    batch_size: int,
    group: str,
    started: float,
) -> dict[str, Any]:
    """Puntúa un grupo y escribe su salida al terminarlo (punto de control)."""
    prepared = args.prepared_dir / f"nli_ext-{group}.json"
    pairs = json.loads(prepared.read_text(encoding="utf-8"))
    if not isinstance(pairs, list):
        raise ValueError(f"preparado ilegible para el grupo {group}")
    rows, _ = score_group(verifier, pairs, batch_size, args.outer_batch)
    payload = {
        "group": group,
        "n_pairs": len(pairs),
        "n_rows": len(rows),
        "rows": rows,
        "elapsed_s": round(time.time() - started, 1),
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = args.out_dir / f"{group}.json.tmp"
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp_path.replace(args.out_dir / f"{group}.json")
    return payload


def run(args: argparse.Namespace, started: float) -> dict[str, Any]:
    """Puntúa los grupos pedidos y devuelve el resumen del cálculo."""
    from ragmur.core.config import get_settings
    from ragmur.verification.nli import load_verifier

    settings = get_settings()
    load_started = time.time()
    verifier = load_verifier(settings)
    load_s = round(time.time() - load_started, 1)
    logger.warning(
        "nli_ext_compute: grupos %s, dispositivo %s, umbrales %s",
        args.groups,
        settings.resolved_device,
        [
            settings.verify_supported_threshold,
            settings.verify_weak_threshold,
            settings.verify_contradiction_threshold,
            settings.verify_conflict_margin,
        ],
    )
    groups_done: list[str] = []
    groups_rows = 0
    for group in args.groups:
        if group in args.skip:
            continue
        payload = run_group(args, verifier, settings.nli_batch_size, group, started)
        groups_done.append(group)
        groups_rows += int(payload["n_rows"])
        logger.warning("nli_ext_compute: grupo %s con %d filas", group, payload["n_rows"])
    return {
        "device": settings.resolved_device,
        "model": settings.nli_model,
        "revision": settings.nli_revision,
        "thresholds": [
            settings.verify_supported_threshold,
            settings.verify_weak_threshold,
            settings.verify_contradiction_threshold,
            settings.verify_conflict_margin,
        ],
        "load_s": load_s,
        "elapsed_s": round(time.time() - started, 1),
        "groups": groups_done,
        "n_rows": groups_rows,
    }


def main(argv: list[str] | None = None) -> int:
    """Puntúa los grupos y deja marcadores de proceso, error y fin.

    Escribe el PID al arrancar (`nli-ext-pid`, para que la etapa detecte un
    cálculo muerto) y un marcador de error (`nli-ext-error`) si la carga o la
    puntuación fallan, en lugar de colgar hasta el plazo. Cada grupo deja su
    propio fichero al terminarlo, así un reintento retoma los que falten.
    """
    args = build_parser().parse_args(argv)
    started = time.time()
    logging.basicConfig(
        level=logging.INFO,
        filename=str(args.log) if args.log else None,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    try:
        (args.out_dir / "nli-ext-pid").write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        logger.warning("nli_ext_compute: no se pudo escribir nli-ext-pid")
    try:
        payload = run(args, started)
    except Exception as exc:
        detail = "".join(traceback.format_exception_only(exc)).strip().splitlines()
        message = detail[-1] if detail else f"{type(exc).__name__}: {exc}"
        try:
            (args.out_dir / "nli-ext-error").write_text(f"{message}\n", encoding="utf-8")
        except OSError:
            logger.warning("nli_ext_compute: no se pudo escribir nli-ext-error")
        logger.warning("nli_ext_compute falló: %s", message)
        return 1
    (args.out_dir / "nli-ext-summary.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    done_pairs = int(payload["n_rows"])
    elapsed = round(time.time() - started, 1)
    sys.stdout.write(f"nli_ext_compute: {done_pairs} filas en {elapsed:.0f} s\n")
    (args.out_dir / "nli-ext-done").write_text("ok\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
