"""Lanza el ciclo L en Skynet con la maquinaria de `run_x` (contenedor sin red).

Pasos: `prepare` (en el portátil: escribe la práctica en `training/.data/l`), `up` (contenedor
y código), `practice` (L01: mDeBERTa en `float16` sobre la práctica), `exam` (L04: esXNLI B, una
lectura con candado) y `down`.
Los pasos de GPU corren en WSL de Skynet con `scripts/skynet-job.sh`.

B1 ya tiene sus puntuaciones de práctica en `float16` (Q04, `training/.out/q/b1-fp16`).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
from typing import Final

from eval.phase1 import skynet
from training import prepare_l, run_q, run_x, select_l

logger = logging.getLogger(__name__)

L: Final[run_x.Cycle] = run_x.Cycle(
    "l-20261213", "l", ("score_x", "score_m", "select_q", "prepare_q")
)
DATA: Final[Path] = Path("training/.data/l")
MDEBERTA_TAG: Final[str] = "mdeberta-fp16"


def score(
    tag: str,
    dtype: str,
    sets: tuple[str, ...],
    model: tuple[str, str],
    max_length: int | None,
    out: Path,
    lock: Path | None = None,
) -> list[Path]:
    """Puntúa un modelo en el contenedor de L y trae las puntuaciones a `<out>/<tag>`."""
    extra = ["--max-length", str(max_length)] if max_length else []
    remote = f"{run_x.STORE}/scores/{out.name}/{tag}"
    run_x.execute(
        L,
        run_x.PYTHON,
        "-m",
        "training.score_m",
        *(f"{L.data}/{name}.jsonl" for name in sets),
        "--output",
        remote,
        "--model",
        model[0],
        "--revision",
        model[1],
        *extra,
        "--dtype",
        dtype,
    )
    paths = []
    for name in sets:
        local = out / tag / f"{name}.scores.json"
        text = skynet.remote(
            run_x.HOST,
            "docker",
            "exec",
            L.container,
            "cat",
            f"{remote}/{name}.scores.json",
            timeout=600,
        )
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text(text, encoding="utf-8")
        if lock is not None:
            run_q.record(lock, [local])
        paths.append(local)
    return paths


def practice() -> None:
    """L01: mDeBERTa en `float16`, con su ventana de siempre, sobre la práctica de Q04 y los
    tres exámenes de Q06, que en L son práctica."""
    sets = (*run_q.PRACTICE, *prepare_l.Q06_AS_PRACTICE)
    score(MDEBERTA_TAG, "float16", sets, run_q.MDEBERTA, None, L.local_out)


def exam(lock: Path = select_l.EXAM_LOCK) -> None:
    """L04: una lectura de esXNLI B con B1 y mDeBERTa en `float16`, con candado.

    El candado se crea antes de puntuar y anota la huella de cada fichero traído. Si ya
    hay alguna puntuación del examen, se niega (`run_q.open_lock`).
    """
    run_q.open_lock(lock)
    examined = (
        ("b1-fp16", (run_q.B1_MODEL, run_q.B1_SHA256), 512),
        (MDEBERTA_TAG, run_q.MDEBERTA, None),
    )
    if tuple(tag for tag, _, _ in examined) != select_l.EXAM_MODELS:
        raise RuntimeError("los modelos del examen no son los preinscritos")
    for tag, model, window in examined:
        score(tag, "float16", (select_l.EXAM_SET,), model, window, lock.parent, lock)


def main() -> int:
    """Ejecuta un paso."""
    parser = argparse.ArgumentParser(description="Ciclo L en Skynet")
    parser.add_argument("step", choices=("prepare", "up", "code", "practice", "exam", "down"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ["DOCKER_HOST"] = "unix:///nonexistent"
    try:
        if args.step == "prepare":
            counts = prepare_l.practice(data=DATA)
            logger.info("práctica preparada: %s", json.dumps(counts))
        elif args.step == "up":
            if not DATA.is_dir():
                raise SystemExit(f"falta {DATA}: ejecuta antes el paso prepare y copia la carpeta")
            run_x.up(L)
        elif args.step == "code":
            run_x.send_code(L)
        elif args.step == "practice":
            run_x.send_code(L)
            practice()
        elif args.step == "exam":
            if not (DATA / f"{select_l.EXAM_SET}.jsonl").is_file():
                raise SystemExit("falta el examen: ejecuta antes `prepare_l exam`")
            run_x.send_code(L)
            exam()
        else:
            run_x.down(L)
    except run_x.GameRunningError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
