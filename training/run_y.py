"""Lanza el ciclo Y en Skynet, con la misma maquinaria que `run_x`.

Pasos: `up`, `code`, `base` (modelo actual solo en práctica), `train ARM...`,
`exam` (el actual y el finalista, una sola vez) y `down`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from typing import Final

from training import run_x, select_y

logger = logging.getLogger(__name__)

Y: Final[run_x.Cycle] = run_x.Cycle(
    "y-20261208", "y", ("filler", "finetune", "finetune_x", "finetune_y", "score_x")
)


def exam() -> None:
    """Puntúa examen y vetos con los dos modelos. Falla si ya se leyó."""
    done = list(Y.local_out.glob("**/exam_seahorse.scores.json"))
    if done:
        raise RuntimeError(f"el examen ya se leyó: {done}")
    selection = json.loads((select_y.RESULTS / "y02-selection.json").read_text(encoding="utf-8"))
    tag = selection["finalist"]
    if tag is None:
        raise RuntimeError("ningún punto pasa a examen")
    run_x.score(Y, "base", select_y.EXAM)
    run_x.score(Y, tag, select_y.EXAM, "--model", f"{run_x.STORE}/models/{tag}")


def main() -> int:
    """Ejecuta un paso."""
    parser = argparse.ArgumentParser(description="Ciclo Y en Skynet")
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("up", "code", "base", "exam", "down"):
        steps.add_parser(name)
    train_parser = steps.add_parser("train")
    train_parser.add_argument("arms", nargs="+")
    train_parser.add_argument("--epochs", type=int, default=3)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ["DOCKER_HOST"] = "unix:///nonexistent"
    try:
        if args.step == "up":
            run_x.up(Y)
        elif args.step == "code":
            run_x.send_code(Y)
        elif args.step == "base":
            run_x.score(Y, "base", select_y.DEV)
        elif args.step == "train":
            for arm in args.arms:
                run_x.train_arm(Y, "training.finetune_y", arm, args.epochs, select_y.DEV)
        elif args.step == "exam":
            exam()
        else:
            run_x.down(Y)
    except run_x.GameRunningError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
