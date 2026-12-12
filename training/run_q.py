"""Lanza el ciclo Q en Skynet con la maquinaria de `run_x` (contenedor sin red).

Pasos: `up` (contenedor, código y práctica), `practice` (Q04: B1 en `float32` y `float16`,
y latencia en pares alternos), `exam` (Q06, una lectura con candado) y `down`.

B1 se lee del volumen de modelos desplegado, montado solo para lectura, y el verificador
comprueba la huella SHA-256 de sus pesos al cargarlo: se mide exactamente lo desplegado.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
from typing import Final

from eval.phase1 import skynet
from training import prepare_q, run_x, select_q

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


def score(
    tag: str,
    dtype: str,
    sets: tuple[str, ...],
    model: tuple[str, str] = (B1_MODEL, B1_SHA256),
    max_length: int | None = 512,
    out: Path = Q.local_out,
) -> list[Path]:
    """Puntúa un modelo y trae las puntuaciones a `<out>/<tag>`."""
    extra = ["--max-length", str(max_length)] if max_length else []
    remote = f"{run_x.STORE}/scores/{out.name}/{tag}"
    run_x.execute(
        Q,
        run_x.PYTHON,
        "-m",
        "training.score_m",
        *(f"{Q.data}/{name}.jsonl" for name in sets),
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
        fetch(f"{remote}/{name}.scores.json", local)
        if out == select_q.EXAM_LOCK.parent:
            record(select_q.EXAM_LOCK, [local])
        paths.append(local)
    return paths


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


EXAM_SETS: Final[tuple[str, ...]] = select_q.EXAM_SETS
MDEBERTA: Final[tuple[str, str]] = (
    "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
    "b5113eb38ab63efdd7f280f8c144ea8b13f978ce",
)
# tag: (precisión, modelo, ventana). mDeBERTa con su ventana de siempre, como en M06.
EXAMINED: Final[dict[str, tuple[str, tuple[str, str], int | None]]] = {
    select_q.B1: ("float32", (B1_MODEL, B1_SHA256), 512),
    select_q.B1_FP16: ("float16", (B1_MODEL, B1_SHA256), 512),
    select_q.MDEBERTA[0]: ("float32", MDEBERTA, None),
}


def open_lock(lock: Path = select_q.EXAM_LOCK) -> dict[str, object]:
    """Crea el candado de una lectura. Falla si ya hay alguna puntuación del examen.

    Un candado sin puntuaciones significa que la lectura falló antes de puntuar: se
    puede repetir sin contar otra lectura.
    """
    if lock.exists():
        found = json.loads(lock.read_text(encoding="utf-8"))
        if found.get("scores"):
            raise RuntimeError("el examen del ciclo Q ya se leyó: no se repite")
    if any(lock.parent.glob("*/*.scores.json")):
        raise RuntimeError("ya hay puntuaciones del examen en disco: no se repite")
    state: dict[str, object] = {"runs": 1, "scores": {}}
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state


def record(lock: Path, paths: list[Path]) -> None:
    """Anota en el candado la huella de cada fichero de puntuación traído."""
    state = json.loads(lock.read_text(encoding="utf-8"))
    for path in paths:
        state["scores"][str(path.relative_to(lock.parent))] = select_q.sha256(path)
    lock.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def exam() -> None:
    """Q06: una lectura de los cuatro exámenes con B1, B1 `float16` y mDeBERTa."""
    lock = select_q.EXAM_LOCK
    open_lock(lock)
    for tag, (dtype, model, window) in EXAMINED.items():
        score(tag, dtype, EXAM_SETS, model, window, lock.parent)


def main() -> int:
    """Ejecuta un paso."""
    parser = argparse.ArgumentParser(description="Ciclo Q en Skynet")
    parser.add_argument("step", choices=("up", "code", "practice", "exam", "down"))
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
        elif args.step == "exam":
            if select_q.EXAM_LOCK.exists():
                open_lock()
            prepare_q.exam()
            run_x.send_code(Q)
            exam()
        else:
            run_x.down(Q)
    except run_x.GameRunningError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
