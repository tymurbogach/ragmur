"""Maneja los recursos desechables del ciclo J en Skynet, desde el portátil.

Órdenes: ``up`` (para el despliegue y levanta Qdrant y el contenedor de cálculo),
``index``, ``status``, ``serve``, ``ollama``, ``tunnel``, ``down`` (borra lo temporal
y vuelve a arrancar el despliegue; con ``--purge`` borra también el índice).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from eval.external.messirve import OUT_DIR, REPO_ROOT

HOST: Final = "skynet"
PREFIX: Final = "ragmur-p2-j"
NETWORK: Final = f"{PREFIX}-net"
QDRANT: Final = f"{PREFIX}-qdrant"
VOLUME: Final = f"{PREFIX}-qdrant-data"
API: Final = f"{PREFIX}-api"
OLLAMA: Final = f"{PREFIX}-ollama"
SEARCH_PORT: Final = 18200
OLLAMA_PORT: Final = 11435
DEPLOY: Final = tuple(
    f"ragmur_deploy-{name}-1" for name in ("answer", "api", "ollama", "postgres", "qdrant")
)
PYTHON: Final = "/app/.venv/bin/python"
# Variables extra para el contenedor de cálculo, p. ej. ``EVAL_API_ENV=BM25_LANGUAGE=english``.
EXTRA_ENV: Final = tuple(
    item for item in os.environ.get("EVAL_API_ENV", "").split(",") if "=" in item
)


def ssh(
    args: Sequence[str], *, check: bool = True, stdin: bytes | None = None, timeout: float = 300
) -> str:
    done = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=15", "-o", "BatchMode=yes", HOST, *args],
        input=stdin,
        capture_output=True,
        timeout=timeout,
    )
    if check and done.returncode != 0:
        raise SystemExit(f"{' '.join(args[:6])}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode(errors="replace").strip()


def docker(*args: str, check: bool = True, timeout: float = 300) -> str:
    return ssh(["docker", *args], check=check, timeout=timeout)


def put(local: Path, remote: str) -> None:
    ssh(["docker", "exec", "-i", API, "tee", remote, ">", "NUL"], stdin=local.read_bytes())


def copy_code() -> None:
    docker("exec", API, "mkdir", "-p", "/tmp/code", "/tmp/data")
    core = subprocess.run(
        [
            "tar", "-czf", "-", "--exclude=__pycache__",
            "-C", str(REPO_ROOT / "services" / "core"), "src",
            "-C", str(REPO_ROOT), "eval/__init__.py", "eval/phase1", "eval/external",
        ],
        capture_output=True,
        check=True,
    )  # fmt: skip
    ssh(["docker", "exec", "-i", API, "tar", "-xzf", "-", "-C", "/tmp/code"], stdin=core.stdout)


def up() -> None:
    docker("stop", *DEPLOY, check=False)
    docker("network", "create", NETWORK, check=False)
    running = docker("ps", "--format", "{{.Names}}").splitlines()
    if QDRANT not in running:
        docker("rm", "-f", QDRANT, check=False)
        docker(
            "run", "-d", "--name", QDRANT, "--network", NETWORK,
            "-v", f"{VOLUME}:/qdrant/storage", "qdrant/qdrant:v1.19.0",
        )  # fmt: skip
    if API not in running:
        docker("rm", "-f", API, check=False)
        docker(
            "run", "-d", "--init", "--name", API, "--network", NETWORK, "--gpus", "all",
            "--memory", "10g", "--tmpfs", "/app/storage:mode=1777",
            "-p", f"127.0.0.1:{SEARCH_PORT}:8000",
            "-v", "ragmur_deploy_model_data:/app/models:ro", "-w", "/tmp",
            "-e", "HF_HUB_OFFLINE=1", "-e", "MODEL_CACHE_DIR=/app/models/huggingface",
            "-e", "STORAGE_DIR=/app/storage", "-e", "EMBEDDING_DEVICE=cuda",
            "-e", "NLI_DTYPE=float16",
            "-e", "DATABASE_URL=postgresql+asyncpg://ragmur:x@127.0.0.1:5432/x",
            "-e", "API_KEY_HMAC_SECRET=test-only-hmac-secret",
            "-e", f"QDRANT_URL=http://{QDRANT}:6333",
            "-e", "PYTHONPATH=/tmp/code/src:/tmp/code",
            *(arg for item in EXTRA_ENV for arg in ("-e", item)),
            "ragmur_deploy-api:latest", "sleep", "infinity",
        )  # fmt: skip
    copy_code()


def index() -> None:
    for name in ("passages.jsonl.gz", "decoys.json"):
        put(OUT_DIR / name, f"/tmp/data/{name}")
    docker("exec", API, "rm", "-f", "/tmp/data/index-done", "/tmp/data/index-error")
    docker(
        "exec", "-d", API, PYTHON, "-m", "eval.phase1.router_index",
        "--data", "/tmp/data", "--log", "/tmp/data/index.log",
    )  # fmt: skip


def status() -> None:
    sys.stdout.write(docker("ps", "--format", "{{.Names}}:{{.State}}") + "\n")
    files = docker("exec", API, "ls", "/tmp/data", check=False)
    sys.stdout.write(files + "\n")
    log = docker("exec", API, "tail", "-n", "6", "/tmp/data/index.log", check=False)
    sys.stdout.write(log + "\n")


def serve() -> None:
    # ``EVAL_SERVE_ENV=RRF_K=10`` cambia un ajuste solo para el buscador, sin reindexar.
    extra = [
        arg
        for item in os.environ.get("EVAL_SERVE_ENV", "").split(",")
        if "=" in item
        for arg in ("-e", item)
    ]
    docker("exec", "-d", *extra, API, PYTHON, "-m", "eval.phase1.router_server")


def restart() -> None:
    """Reinicia el contenedor de cálculo: para el buscador y conserva código y datos."""
    docker("restart", API)


def ollama() -> None:
    docker("rm", "-f", OLLAMA, check=False)
    docker(
        "run", "-d", "--name", OLLAMA, "--gpus", "all",
        "-p", f"127.0.0.1:{OLLAMA_PORT}:11434",
        "-v", "ragmur_ollama_eval:/root/.ollama",
        "-e", "OLLAMA_KEEP_ALIVE=30m", "-e", "OLLAMA_CONTEXT_LENGTH=4096",
        "ollama/ollama:0.40.14",
    )  # fmt: skip


def tunnel() -> None:
    subprocess.run(
        [
            "ssh", "-f", "-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30",
            "-L", f"{SEARCH_PORT}:127.0.0.1:{SEARCH_PORT}",
            "-L", f"{OLLAMA_PORT}:127.0.0.1:{OLLAMA_PORT}", HOST,
        ],
        check=True,
    )  # fmt: skip


def down(purge: bool) -> None:
    docker("rm", "-f", API, QDRANT, OLLAMA, check=False)
    docker("network", "rm", NETWORK, check=False)
    if purge:
        docker("volume", "rm", VOLUME, check=False)
    docker("start", *DEPLOY)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.phase1.router_remote")
    parser.add_argument(
        "command",
        choices=["up", "code", "index", "status", "serve", "restart", "ollama", "tunnel", "down"],
    )
    parser.add_argument("--purge", action="store_true")
    args = parser.parse_args()
    if args.command == "down":
        down(args.purge)
    else:
        {
            "up": up, "code": copy_code, "index": index, "status": status,
            "serve": serve, "restart": restart, "ollama": ollama, "tunnel": tunnel,
        }[args.command]()  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
