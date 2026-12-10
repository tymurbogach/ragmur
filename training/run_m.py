"""Lanza el ciclo M en Skynet con la maquinaria de `run_x` (contenedor sin red).

Pasos: `up` (contenedor y datos), `weights` (copia los pesos candidatos descargados
en el portátil), `screen NOMBRE...` (M03, solo práctica) y `down`.

Los pesos se descargan aquí, en el portátil, con revisión fijada: el contenedor no
tiene red. Ningún candidato pide ejecutar código de su repositorio.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from eval.phase1 import skynet
from training import run_x

logger = logging.getLogger(__name__)

M: Final[run_x.Cycle] = run_x.Cycle(
    "m-20261210",
    "m",
    ("filler", "finetune", "finetune_x", "finetune_y", "score_x", "score_m"),
)
LOCAL_WEIGHTS: Final[Path] = Path.home() / ".local/share/ragmur/models"
REMOTE_WEIGHTS: Final[str] = f"{run_x.STORE}/weights"
DOWNLOADS: Final[dict[str, tuple[str, str]]] = {
    "bge-m3-zeroshot": (
        "MoritzLaurer/bge-m3-zeroshot-v2.0",
        "9abf1c8aaeb82a2447809c20753ed0b106b76652",
    ),
    "xlmr-large-xnli": (
        "joeddav/xlm-roberta-large-xnli",
        "b227ee8435ceadfa86dc1368a34254e2838bf242",
    ),
    "minicheck-deberta": (
        "lytang/MiniCheck-DeBERTa-v3-Large",
        "2f2d01a54fa022a7ffadb76260e1ea8bc88c82bb",
    ),
}
NEEDS_BIN: Final[frozenset[str]] = frozenset({"minicheck-deberta"})
TRAINED: Final[dict[str, str]] = {"y1": "verifier-y1-epoch2", "y2": "verifier-y2-epoch2"}
ES: Final[tuple[str, ...]] = ("dev_seahorse", "dev_inferes")
EN: Final[tuple[str, ...]] = ("dev_ragtruth", "dev_aggrefact")
MDEBERTA: Final[tuple[str, str]] = (
    "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
    "b5113eb38ab63efdd7f280f8c144ea8b13f978ce",
)
MINICHECK: Final[tuple[str, str]] = (
    "lytang/MiniCheck-RoBERTa-Large",
    "74c8919647e61ed0f71bc177d94f10930f090068",
)


@dataclass(frozen=True)
class Candidate:
    """Un punto de la lista cerrada de M02."""

    kind: str
    model: str
    revision: str
    sets: tuple[str, ...]
    max_length: int | None = None
    joined: bool = False
    # XLM-R-large no publica `tokenizer.json`; bge-m3 trae el mismo `sentencepiece.bpe.model`
    # (misma huella SHA-256), así que su tokenizador da los mismos ids.
    tokenizer: str | None = None


def _local(name: str) -> str:
    return f"{REMOTE_WEIGHTS}/{name}"


CANDIDATES: Final[dict[str, Candidate]] = {
    "es-mdeberta": Candidate("nli", *MDEBERTA, ES),
    "es-y1": Candidate("nli", _local("y1"), "main", ES),
    "es-y2": Candidate("nli", _local("y2"), "main", ES),
    "es-xlmr": Candidate(
        "nli", _local("xlmr-large-xnli"), "main", ES, tokenizer=_local("bge-m3-zeroshot")
    ),
    "es-bgem3": Candidate("nli", _local("bge-m3-zeroshot"), "main", ES, 512),
    "es-bgem3-join": Candidate("nli", _local("bge-m3-zeroshot"), "main", ES, 2048, True),
    "en-minicheck": Candidate("minicheck", *MINICHECK, EN),
    "en-minicheck-join": Candidate("minicheck", *MINICHECK, EN, joined=True),
    "en-minicheck-deberta": Candidate("minicheck", _local("minicheck-deberta"), "main", EN),
    "en-y2": Candidate("nli", _local("y2"), "main", EN),
    "en-bgem3": Candidate("nli", _local("bge-m3-zeroshot"), "main", EN, 512),
    "en-bgem3-join": Candidate("nli", _local("bge-m3-zeroshot"), "main", EN, 2048, True),
}


def download() -> None:
    """Descarga en el portátil los pesos con revisión fijada, sin la carpeta ONNX."""
    from huggingface_hub import snapshot_download

    for name, (repo, revision) in DOWNLOADS.items():
        snapshot_download(
            repo,
            revision=revision,
            local_dir=LOCAL_WEIGHTS / name,
            allow_patterns=[
                "*.json",
                "*.safetensors",
                "*.model",
                "*.txt",
                # Solo MiniCheck-DeBERTa no publica `safetensors`.
                *(["pytorch_model.bin"] if name in NEEDS_BIN else []),
            ],
            ignore_patterns=["onnx/*"],
        )


def send_weights() -> None:
    """Copia al volumen del contenedor los pesos descargados y los entrenados en Y."""
    folders = {**{name: name for name in DOWNLOADS}, **TRAINED}
    skynet.remote(run_x.HOST, "docker", "exec", M.container, "mkdir", "-p", REMOTE_WEIGHTS)
    for remote, local in folders.items():
        source = LOCAL_WEIGHTS / local
        pack = subprocess.Popen(
            ["tar", "-cf", "-", "--exclude", ".cache", "-C", str(source), "."],
            stdout=subprocess.PIPE,
        )
        target = f"{REMOTE_WEIGHTS}/{remote}"
        # Windows parte en palabras una orden `sh -c`: cada paso va en su propia orden.
        skynet.remote(run_x.HOST, "docker", "exec", M.container, "mkdir", "-p", target)
        unpack = subprocess.run(
            [
                "ssh",
                *skynet.SSH_OPTIONS,
                run_x.HOST,
                "docker",
                "exec",
                "-i",
                M.container,
                "tar",
                "--no-same-owner",
                "-xf",
                "-",
                "-C",
                target,
            ],
            stdin=pack.stdout,
            check=False,
            timeout=3600,
        )
        if pack.wait(timeout=60) or unpack.returncode:
            raise skynet.SkynetError(f"no se pudieron copiar los pesos {remote}")
        logger.info("pesos copiados: %s", remote)


def screen(names: list[str]) -> None:
    """M03: puntúa cada candidato en la práctica de su idioma."""
    for name in names:
        candidate = CANDIDATES[name]
        extra = [
            "--kind",
            candidate.kind,
            "--model",
            candidate.model,
            "--revision",
            candidate.revision,
        ]
        if candidate.max_length:
            extra += ["--max-length", str(candidate.max_length)]
        if candidate.joined:
            extra.append("--joined")
        if candidate.tokenizer:
            extra += ["--tokenizer", candidate.tokenizer]
        run_x.execute(
            M,
            run_x.PYTHON,
            "-m",
            "training.score_m",
            *(f"{M.data}/{set_name}.jsonl" for set_name in candidate.sets),
            "--output",
            f"{run_x.STORE}/scores/{name}",
            *extra,
        )
        target = M.local_out / name
        target.mkdir(parents=True, exist_ok=True)
        for set_name in candidate.sets:
            text = skynet.remote(
                run_x.HOST,
                "docker",
                "exec",
                M.container,
                "cat",
                f"{run_x.STORE}/scores/{name}/{set_name}.scores.json",
                timeout=600,
            )
            (target / f"{set_name}.scores.json").write_text(text, encoding="utf-8")


def main() -> int:
    """Ejecuta un paso."""
    parser = argparse.ArgumentParser(description="Ciclo M en Skynet")
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("download", "up", "code", "weights", "down"):
        steps.add_parser(name)
    screen_parser = steps.add_parser("screen")
    screen_parser.add_argument("names", nargs="+", choices=sorted(CANDIDATES))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ["DOCKER_HOST"] = "unix:///nonexistent"
    try:
        if args.step == "download":
            download()
        elif args.step == "up":
            run_x.up(M)
        elif args.step == "code":
            run_x.send_code(M)
        elif args.step == "weights":
            send_weights()
        elif args.step == "screen":
            screen(args.names)
        else:
            run_x.down(M)
    except run_x.GameRunningError as exc:
        logger.error("%s", exc)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
