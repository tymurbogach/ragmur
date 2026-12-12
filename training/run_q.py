"""Lanza el ciclo Q en Skynet con la maquinaria de `run_x` (contenedor sin red).

Pasos: `up` (contenedor, código y práctica), `practice` (Q04: B1 en `float32` y `float16`,
y latencia en pares alternos) y `down`.

B1 se lee del volumen de modelos desplegado, montado solo para lectura, y el verificador
comprueba la huella SHA-256 de sus pesos al cargarlo: se mide exactamente lo desplegado.
"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
from typing import Final

from eval.phase1 import skynet
from training import prepare_q, run_x

logger = logging.getLogger(__name__)

Q: Final[run_x.Cycle] = run_x.Cycle(
    "q-20261212", "q", ("score_x", "score_m", "latency_q", "select_q", "prepare_q")
)
B1_MODEL: Final[str] = "/app/models/verifiers/es-b1-epoch1"
B1_SHA256: Final[str] = "c367452f57f482fb90ca489b7b29c861dcd8c99ad74730090b7dde6e40fa599a"
PRACTICE: Final[tuple[str, ...]] = (
    "dev_seahorse",
    "dev_inferes",
    "exam_memerag_es",
    "practice_constructed",
)


def fetch(remote: str, local: Path) -> None:
    """Trae un fichero del volumen del contenedor al portátil."""
    text = skynet.remote(run_x.HOST, "docker", "exec", Q.container, "cat", remote, timeout=600)
    local.parent.mkdir(parents=True, exist_ok=True)
    local.write_text(text, encoding="utf-8")


def score(tag: str, dtype: str, sets: tuple[str, ...]) -> None:
    """Puntúa B1 con una precisión y trae las puntuaciones a `training/.out/q/<tag>`."""
    run_x.execute(
        Q,
        run_x.PYTHON,
        "-m",
        "training.score_m",
        *(f"{Q.data}/{name}.jsonl" for name in sets),
        "--output",
        f"{run_x.STORE}/scores/{tag}",
        "--model",
        B1_MODEL,
        "--revision",
        B1_SHA256,
        "--max-length",
        "512",
        "--dtype",
        dtype,
    )
    for name in sets:
        fetch(
            f"{run_x.STORE}/scores/{tag}/{name}.scores.json",
            Q.local_out / tag / f"{name}.scores.json",
        )


def practice() -> None:
    """Q04: B1 `float32`, B1 `float16` y la latencia en pares alternos."""
    score("b1-fp32", "float32", PRACTICE)
    score("b1-fp16", "float16", PRACTICE)
    remote = f"{run_x.STORE}/scores/latency_ab.json"
    run_x.execute(
        Q,
        run_x.PYTHON,
        "-m",
        "training.latency_q",
        *(f"{Q.data}/{name}.jsonl" for name in PRACTICE),
        "--output",
        remote,
        "--model",
        B1_MODEL,
        "--revision",
        B1_SHA256,
    )
    fetch(remote, Q.local_out / "latency_ab.json")


def main() -> int:
    """Ejecuta un paso."""
    parser = argparse.ArgumentParser(description="Ciclo Q en Skynet")
    parser.add_argument("step", choices=("up", "code", "practice", "down"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ["DOCKER_HOST"] = "unix:///nonexistent"
    try:
        if args.step == "up":
            prepare_q.practice()
            run_x.up(Q)
        elif args.step == "code":
            run_x.send_code(Q)
        elif args.step == "practice":
            run_x.send_code(Q)
            practice()
        else:
            run_x.down(Q)
    except run_x.GameRunningError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
