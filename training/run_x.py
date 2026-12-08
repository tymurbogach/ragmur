"""Lanza el ciclo X en Skynet con un contenedor temporal sin red.

Pasos, cada uno por separado para poder reanudar:

- `up`: crea el contenedor y el volumen, y copia código y datos.
- `base`: X02, mide el modelo actual (práctica, examen, inglés y veto).
- `train ARM...`: X03, entrena cada brazo y puntúa cada época en la práctica.
- `exam ARM EPOCH`: X04, puntúa el finalista en el examen y en el veto.
- `down`: borra contenedor y volumen.

Antes y durante cada trabajo con la GPU se mira que no haya un juego abierto (Skynet es
también el PC de juegos del usuario). Si lo hay, el contenedor se para y sale con código 3.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from eval.phase1 import runner, service, skynet

logger = logging.getLogger(__name__)

HOST: Final[str] = "skynet-ts"
PYTHON: Final[str] = "/app/.venv/bin/python"
STORE: Final[str] = "/app/storage"
# El contenedor corta cada orden antes del límite de 2 horas del lanzador local: así
# no queda un proceso en la GPU sin nadie que vigile si se abre un juego.
REMOTE_SECONDS: Final[int] = 6000
GAME: Final[re.Pattern[str]] = re.compile(
    r"steamapps|XboxGames|Epic Games|Riot Games|EA Games|Battlefield|\\Games\\", re.IGNORECASE
)
DEV: Final[tuple[str, ...]] = ("dev_seahorse", "dev_inferes")
EXAM: Final[tuple[str, ...]] = ("exam_memerag_es", "guard_eu")


@dataclass(frozen=True)
class Cycle:
    """Lo que cambia de un ciclo a otro: nombre, carpetas y código que se copia."""

    run_id: str
    name: str
    modules: tuple[str, ...]

    @property
    def container(self) -> str:
        return f"{skynet.prefix(self.run_id)}-train"

    @property
    def volume(self) -> str:
        return f"{skynet.prefix(self.run_id)}-out"

    @property
    def local_out(self) -> Path:
        return Path("training/.out") / self.name

    @property
    def data(self) -> str:
        return f"/tmp/code/training/.data/{self.name}"

    @property
    def code(self) -> list[str]:
        return [
            "src",
            "training/__init__.py",
            *(f"training/{module}.py" for module in self.modules),
            f"training/.data/{self.name}",
        ]


X: Final[Cycle] = Cycle("x-20261208", "x", ("finetune", "finetune_x", "score_x"))


class GameRunningError(RuntimeError):
    """Hay un juego usando la GPU de Skynet."""


def check_game() -> None:
    """Falla si la lista de procesos de la GPU contiene un juego."""
    processes = skynet.remote(
        HOST, "nvidia-smi", "--query-compute-apps=process_name", "--format=csv,noheader"
    )
    found = [line for line in processes.splitlines() if GAME.search(line)]
    if found:
        raise GameRunningError(f"juego abierto: {found}")


def up(cycle: Cycle) -> None:
    """Contenedor sin red con la imagen ya presente, y copia del código y los datos."""
    check_game()
    label = skynet.label(cycle.run_id)
    skynet.remote(HOST, "docker", "volume", "create", "--label", label, cycle.volume)
    skynet.remote(
        HOST,
        "docker",
        "run",
        "-d",
        "--init",
        "--pull",
        "never",
        "--name",
        cycle.container,
        "--label",
        label,
        "--memory",
        "12g",
        "--shm-size",
        "1g",
        "--gpus",
        "all",
        "--network",
        "none",
        "-v",
        f"{service.MODEL_VOLUME}:/app/models:ro",
        "-v",
        f"{cycle.volume}:{STORE}",
        "-w",
        "/tmp",
        "-e",
        "HF_HUB_OFFLINE=1",
        "-e",
        "MODEL_CACHE_DIR=/app/models/huggingface",
        "-e",
        "API_KEY_HMAC_SECRET=test-only-hmac-secret",
        "-e",
        "DATABASE_URL=postgresql+asyncpg://x:x@127.0.0.1:59999/x",
        "-e",
        "QDRANT_URL=http://127.0.0.1:59998",
        "-e",
        "EMBEDDING_DEVICE=cuda",
        "-e",
        "PYTHONPATH=/tmp/code/src:/tmp/code",
        service.API_IMAGE,
        "sleep",
        "43200",
        timeout=300.0,
    )
    skynet.remote(HOST, "docker", "exec", cycle.container, "mkdir", "-p", "/tmp/code")
    send_code(cycle)


def send_code(cycle: Cycle) -> None:
    """Copia (o vuelve a copiar) código y datos al contenedor."""
    pack = subprocess.Popen(
        runner.code_tar_argv(cycle.code), cwd=runner.REPO_ROOT, stdout=subprocess.PIPE
    )
    unpack = subprocess.run(
        [
            "ssh",
            *skynet.SSH_OPTIONS,
            HOST,
            "docker",
            "exec",
            "-i",
            cycle.container,
            "tar",
            "--no-same-owner",
            "--no-overwrite-dir",
            "-xzf",
            "-",
            "-C",
            "/tmp/code",
        ],
        stdin=pack.stdout,
        check=False,
        timeout=900,
    )
    if pack.wait(timeout=60) or unpack.returncode:
        raise skynet.SkynetError("no se pudo copiar el código al contenedor")


def execute(cycle: Cycle, *command: str) -> None:
    """Ejecuta en el contenedor y vigila que no se abra un juego mientras tanto."""
    check_game()
    logger.info("en Skynet: %s", " ".join(command))
    process = subprocess.Popen(
        [
            "ssh",
            *skynet.SSH_OPTIONS,
            HOST,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            cycle.container,
            "timeout",
            str(REMOTE_SECONDS),
            *command,
        ]
    )
    last = time.monotonic()
    while process.poll() is None:
        time.sleep(5)
        if time.monotonic() - last < 60:
            continue
        last = time.monotonic()
        try:
            check_game()
        except GameRunningError:
            skynet.remote(HOST, "docker", "stop", cycle.container, timeout=120)
            process.kill()
            raise
        except skynet.SkynetError as exc:
            logger.warning("no se pudo mirar la GPU: %s", exc)
    if process.returncode:
        raise skynet.SkynetError(f"la orden salió con {process.returncode}")


def score(cycle: Cycle, tag: str, names: tuple[str, ...], *extra: str) -> None:
    """Puntúa unos ficheros y trae los resultados a `training/.out/<ciclo>/<tag>`."""
    execute(
        cycle,
        PYTHON,
        "-m",
        "training.score_x",
        *(f"{cycle.data}/{name}.jsonl" for name in names),
        "--output",
        f"{STORE}/scores/{tag}",
        *extra,
    )
    target = cycle.local_out / tag
    target.mkdir(parents=True, exist_ok=True)
    for name in names:
        text = skynet.remote(
            HOST,
            "docker",
            "exec",
            cycle.container,
            "cat",
            f"{STORE}/scores/{tag}/{name}.scores.json",
            timeout=600,
        )
        (target / f"{name}.scores.json").write_text(text, encoding="utf-8")


def train_arm(cycle: Cycle, trainer: str, arm: str, epochs: int, dev: tuple[str, ...]) -> None:
    """Entrena un brazo y puntúa cada época en la práctica."""
    execute(
        cycle,
        PYTHON,
        "-m",
        trainer,
        "--arm",
        arm,
        "--train",
        f"{cycle.data}/train.jsonl",
        "--output",
        f"{STORE}/models",
        "--epochs",
        str(epochs),
    )
    report = skynet.remote(
        HOST, "docker", "exec", cycle.container, "cat", f"{STORE}/models/{arm}/report.json"
    )
    (cycle.local_out / arm).mkdir(parents=True, exist_ok=True)
    (cycle.local_out / arm / "report.json").write_text(report, encoding="utf-8")
    for epoch in range(1, epochs + 1):
        score(cycle, f"{arm}/epoch{epoch}", dev, "--model", f"{STORE}/models/{arm}/epoch{epoch}")


def base() -> None:
    """X02: el modelo actual en práctica, examen y veto; MiniCheck en el examen en inglés."""
    score(X, "base", (*DEV, *EXAM))
    score(X, "english", ("exam_memerag_en",), "--english")


def train(arms: list[str], epochs: int) -> None:
    """X03: entrena cada brazo y puntúa cada época en la práctica."""
    for arm in arms:
        train_arm(X, "training.finetune_x", arm, epochs, DEV)


def exam(arm: str, epoch: int) -> None:
    """X04: una lectura del finalista. Falla si ya se leyó el examen con otro."""
    done = [path for path in X.local_out.glob("X*/epoch*/exam_memerag_es.scores.json")]
    if done:
        raise RuntimeError(f"el examen ya se leyó: {done}")
    score(X, f"{arm}/epoch{epoch}", EXAM, "--model", f"{STORE}/models/{arm}/epoch{epoch}")


def down(cycle: Cycle) -> None:
    """Borra el contenedor y el volumen de esta ejecución."""
    for command in (("rm", "-f", cycle.container), ("volume", "rm", cycle.volume)):
        try:
            skynet.remote(HOST, "docker", *command, timeout=180)
        except skynet.SkynetError as exc:
            logger.warning("%s", exc)
    logger.info("recursos restantes: %s", skynet.list_resources(HOST, cycle.run_id))


def main() -> int:
    """Ejecuta un paso."""
    parser = argparse.ArgumentParser(description="Ciclo X en Skynet")
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("up", "code", "base", "down"):
        steps.add_parser(name)
    train_parser = steps.add_parser("train")
    train_parser.add_argument("arms", nargs="+")
    train_parser.add_argument("--epochs", type=int, default=3)
    exam_parser = steps.add_parser("exam")
    exam_parser.add_argument("arm")
    exam_parser.add_argument("epoch", type=int)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ["DOCKER_HOST"] = "unix:///nonexistent"
    try:
        if args.step == "up":
            up(X)
        elif args.step == "code":
            send_code(X)
        elif args.step == "base":
            base()
        elif args.step == "train":
            train(args.arms, args.epochs)
        elif args.step == "exam":
            exam(args.arm, args.epoch)
        else:
            down(X)
    except GameRunningError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
