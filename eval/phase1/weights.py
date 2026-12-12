"""Pesos locales del verificador para los contenedores de Skynet (DECISIONS.md §3.64).

B1 no está en Hugging Face ni, antes de desplegar, en el volumen de modelos del
despliegue. Cada ejecución sube sus pesos a un volumen propio, con la etiqueta de
la ejecución, y lo monta de solo lectura en `/tmp/models/verifiers`. Los
contenedores trabajan en `/tmp`, así que la ruta por defecto del servicio
(`./models/verifiers/es-b1-epoch1`) apunta ahí sin pasar ninguna variable. El
volumen de `ragmur_deploy` no se toca.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Final

from eval.phase1 import skynet

FOLDER: Final[str] = "es-b1-epoch1"
MOUNT: Final[str] = "/tmp/models/verifiers"
LOCAL_ENV: Final[str] = "RAGMUR_VERIFIER_DIR"
DEFAULT_LOCAL: Final[Path] = Path.home() / ".local/share/ragmur/models/verifier-b1-epoch1"
UPLOAD_SECONDS: Final[float] = 3600.0
# Precisión desplegada del verificador en Skynet (`docker-compose.cuda.yml`, §3.68).
DEPLOY_NLI_DTYPE: Final[str] = "float16"


def expected_sha256() -> str:
    """La huella fijada en el servicio, sin instanciar `Settings` (no pide secretos)."""
    from ragmur.core.config import Settings

    return str(Settings.model_fields["nli_revision"].default)


def local_dir() -> Path:
    """Carpeta del portátil con los pesos de B1."""
    return Path(os.environ.get(LOCAL_ENV, "").strip() or DEFAULT_LOCAL)


def file_sha256(path: Path) -> str:
    """Huella SHA-256 de un fichero, leída por bloques."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def volume(run_id: str) -> str:
    """Nombre del volumen de pesos de una ejecución."""
    return f"{skynet.prefix(run_id)}-weights"


def mount_args(run_id: str) -> list[str]:
    """Argumentos de `docker run` que montan los pesos de solo lectura."""
    return ["-v", f"{volume(run_id)}:{MOUNT}:ro"]


def service_env() -> list[str]:
    """Ruta absoluta de B1 para el servicio completo, que arranca en `/tmp/code`.

    Ese contenedor no mide candidatos: la variable solo cambia dónde están los
    mismos pesos, con la misma huella.
    """
    return ["-e", f"NLI_MODEL={MOUNT}/{FOLDER}", *deploy_dtype_env()]


def deploy_dtype_env() -> list[str]:
    """La precisión del despliegue, para las etapas que miden el verificador por defecto."""
    return ["-e", f"NLI_DTYPE={DEPLOY_NLI_DTYPE}"]


def _remote_sha256(host: str | None, run_id: str, image: str) -> str | None:
    """Huella de los pesos ya subidos, o `None` si faltan o no se pueden leer.

    Corre con el usuario de la imagen, el mismo del servicio: si él no puede
    leer los pesos, la comprobación falla aquí y no al cargar el modelo.
    """
    try:
        out = skynet.remote(
            host,
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "-v",
            f"{volume(run_id)}:/w:ro",
            "--entrypoint",
            "sha256sum",
            image,
            f"/w/{FOLDER}/model.safetensors",
            timeout=300.0,
        )
    except skynet.SkynetError:
        return None
    return out.split()[0] if out else None


def ensure(host: str | None, run_id: str, image: str) -> None:
    """Deja los pesos de B1 en el volumen de la ejecución, con la huella fijada."""
    expected = expected_sha256()
    source = local_dir()
    weights = source / "model.safetensors"
    if not weights.is_file() or file_sha256(weights) != expected:
        raise skynet.SkynetError(f"pesos de B1 ausentes o distintos en {source}")
    existing = skynet.remote(
        host, "docker", "volume", "ls", "-q", "--filter", f"label={skynet.label(run_id)}"
    )
    if volume(run_id) in existing.split() and _remote_sha256(host, run_id, image) == expected:
        return
    skynet.remote(
        host, "docker", "volume", "create", "--label", skynet.label(run_id), volume(run_id)
    )
    pack = subprocess.Popen(
        [
            "tar",
            "-cf",
            "-",
            "--exclude",
            ".cache",
            # El servicio corre sin root: todo legible aunque en el portátil sea 600.
            "--mode=a+rX",
            "--transform",
            rf"s,^\.,{FOLDER},",
            "-C",
            str(source),
            ".",
        ],
        stdout=subprocess.PIPE,
    )
    unpack = subprocess.run(
        skynet.docker_cmd(
            host,
            "docker",
            "run",
            "--rm",
            "-i",
            "--user",
            "0",
            "--network",
            "none",
            "-v",
            f"{volume(run_id)}:/w",
            "--entrypoint",
            "tar",
            image,
            "--no-same-owner",
            "-xf",
            "-",
            "-C",
            "/w",
        ),
        stdin=pack.stdout,
        check=False,
        capture_output=True,
        timeout=UPLOAD_SECONDS,
    )
    if pack.wait(timeout=60) or unpack.returncode:
        raise skynet.SkynetError(f"no se pudieron subir los pesos de B1: {unpack.stderr!r}")
    if _remote_sha256(host, run_id, image) != expected:
        raise skynet.SkynetError("los pesos de B1 subidos no tienen la huella fijada")


__all__ = [
    "DEPLOY_NLI_DTYPE",
    "FOLDER",
    "MOUNT",
    "deploy_dtype_env",
    "ensure",
    "expected_sha256",
    "mount_args",
    "service_env",
    "volume",
]
