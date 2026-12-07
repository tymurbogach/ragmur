"""Conecta un LLM real al servicio `answer` del despliegue de Skynet y lo comprueba.

Uso, desde la raíz del repositorio:

    uv run python deploy/connect_llm.py

Pide la clave sin mostrarla (o la lee de `--key-file`). Después:

1. Trae el `.env.answer` de Skynet, añade los ajustes del LLM y conserva lo demás.
2. Lo devuelve a Skynet y recrea solo el contenedor `answer`.
3. Ejecuta `deploy/smoke_answer.py` con el documento de prueba.

AVISO: los modelos "Contributor" de OpenCode Go entrenan con lo que reciben. Con ellos,
`answer` solo puede usarse con documentos de prueba o públicos (`DECISIONS.md` §3.53).
Sin dependencias nuevas: solo biblioteca estándar.
"""

import argparse
import getpass
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

HOST = os.environ.get("SMOKE_HOST", "skynet-ts")
DEPLOY_DIR = os.environ.get("SMOKE_DEPLOY_DIR", r"C:\Users\Timur\ragmur-deploy-20261207")
COMPOSE = "docker compose -p ragmur_deploy -f docker-compose.deploy.yml -f docker-compose.cuda.yml"
DEFAULT_MODEL = "openai/muse-spark-1.3-contributor"
DEFAULT_BASE = "https://opencode.ai/inference/go/openai/v1"
# Un modelo que razona gasta parte del límite antes de escribir la respuesta.
MAX_TOKENS = "2048"


def merge_env(current: str, updates: dict[str, str]) -> str:
    """Devuelve `current` con las claves de `updates` sustituidas o añadidas.

    Los valores van entre comillas simples para que Compose los tome literalmente.
    """
    for name, value in updates.items():
        if "'" in value or "\n" in value:
            raise ValueError(f"{name} no puede contener comillas simples ni saltos de línea")
    pending = dict(updates)
    lines = []
    for line in current.splitlines():
        name = line.split("=", 1)[0]
        lines.append(f"{name}='{pending.pop(name)}'" if name in pending else line)
    lines += [f"{name}='{value}'" for name, value in pending.items()]
    return "\n".join(lines) + "\n"


def read_value(text: str, name: str) -> str:
    """Valor de `name` en un fichero de entorno, sin comillas; vacío si no está."""
    for line in text.splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def run(argv: list[str], env: dict[str, str] | None = None) -> None:
    """Ejecuta una orden y falla si ella falla. No imprime los argumentos."""
    subprocess.run(argv, check=True, timeout=900, env=env)


def main() -> None:
    """Configura `answer` y ejecuta el humo."""
    parser = argparse.ArgumentParser(description="Conecta un LLM a `answer` en Skynet")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--api-base", default=DEFAULT_BASE)
    parser.add_argument("--key-file", type=Path, help="si falta, se pide por teclado")
    parser.add_argument("--no-smoke", action="store_true")
    args = parser.parse_args()
    key = (
        args.key_file.read_text(encoding="utf-8")
        if args.key_file
        else getpass.getpass("Clave de API (no se muestra): ")
    ).strip()
    if not key:
        raise SystemExit("No hay clave: no se cambia nada")
    headers = {"x-opencode-session": f"answer-{uuid.uuid4().hex}", "User-Agent": "rag-answer/0.1"}
    remote_file = f"{HOST}:{DEPLOY_DIR.replace(chr(92), '/')}/.env.answer"
    with tempfile.TemporaryDirectory() as folder:
        local = Path(folder) / ".env.answer"
        run(["scp", "-q", remote_file, str(local)])
        merged = merge_env(
            local.read_text(encoding="utf-8"),
            {
                "LLM_MODEL": args.model,
                "LLM_API_BASE": args.api_base,
                "LLM_API_KEY": key,
                "LLM_EXTRA_HEADERS": json.dumps(headers),
                "LLM_MAX_TOKENS": MAX_TOKENS,
            },
        )
        local.write_text(merged, encoding="utf-8")
        run(["scp", "-q", str(local), remote_file])
    run(["ssh", HOST, f"cd /d {DEPLOY_DIR} & {COMPOSE} up -d --no-deps --no-build --wait answer"])
    sys.stdout.write(f"answer configurado con {args.model}\n")
    if not args.no_smoke:
        env = os.environ | {
            "SMOKE_ADMIN_TOKEN": read_value(merged, "ADMIN_TOKEN"),
            "SMOKE_MODEL": args.model,
        }
        run([sys.executable, str(Path(__file__).with_name("smoke_answer.py"))], env=env)


if __name__ == "__main__":
    main()
