"""Humo de `answer` contra el `core` real de un despliegue en Skynet.

Qué hace (todo desde el portátil, por SSH):

1. Crea un tenant y una clave de prueba con la CLI de `core`.
2. Sube un documento pequeño y espera a que quede indexado.
3. Llama a `answer` (con el LLM de mentira de `deploy/stub_llm.py` o con el LLM
   configurado en `SMOKE_MODEL`) y comprueba la respuesta: citas, veredicto de `core` y que
   la clave de otro tenant no ve nada.
4. Comprueba la configuración en caliente y borra los tenants (y con ellos, los documentos).
   Para borrar, para la API de `core` unos segundos, porque `delete-tenant` lo exige.

Requisitos: el despliegue en marcha, `answer` configurado con `LLM_MODEL=openai/stub-model`,
`LLM_API_BASE=http://stub:9000/v1` y `ADMIN_TOKEN`, y el contenedor `stub` en la red.
Variables: `SMOKE_HOST` (por defecto `skynet-ts`), `SMOKE_DEPLOY_DIR` (carpeta del compose
en Skynet), `SMOKE_ADMIN_TOKEN` (obligatoria) y `SMOKE_MODEL` (modelo activo esperado,
por defecto `openai/stub-model`).
Sin dependencias nuevas: solo biblioteca estándar.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

HOST = os.environ.get("SMOKE_HOST", "skynet-ts")
ADMIN_TOKEN = os.environ.get("SMOKE_ADMIN_TOKEN", "")
MODEL = os.environ.get("SMOKE_MODEL", "openai/stub-model")
CORE = "http://127.0.0.1:18000"
ANSWER = "http://127.0.0.1:18100"
API_CONTAINER = os.environ.get("SMOKE_API_CONTAINER", "ragmur_deploy-api-1")
DEPLOY_DIR = os.environ.get("SMOKE_DEPLOY_DIR", r"C:\Users\Timur\ragmur-deploy-20261207")
COMPOSE = "docker compose -p ragmur_deploy -f docker-compose.deploy.yml -f docker-compose.cuda.yml"
DOCUMENT = (
    "Condiciones de entrega. El plazo de entrega estándar es de 48 horas. "
    "El transporte no está incluido en el precio."
)


def remote(command: str) -> str:
    """Ejecuta una orden en Skynet por SSH y devuelve su salida."""
    done = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=20", HOST, command],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return done.stdout.strip()


def cli(*args: str) -> str:
    """Ejecuta la CLI de `core` dentro de su contenedor."""
    return remote(
        f"docker exec {API_CONTAINER} /app/.venv/bin/python -m ragmur.cli {' '.join(args)}"
    )


def delete_tenants(tenant_ids: list[str]) -> None:
    """Borra los tenants de prueba. `delete-tenant` exige la API de `core` parada.

    Para la API, borra con un contenedor de un solo uso del mismo servicio y la arranca
    otra vez. Espera hasta 3 minutos a que vuelva a estar sana.
    """
    remote(f"docker stop {API_CONTAINER}")
    try:
        for tenant_id in tenant_ids:
            try:
                remote(
                    f"cd /d {DEPLOY_DIR} & {COMPOSE} run --rm --no-deps -T "
                    "--entrypoint /app/.venv/bin/python api -m ragmur.cli "
                    f"delete-tenant {tenant_id}"
                )
            except subprocess.SubprocessError:
                sys.stdout.write(f"Aviso: no se pudo borrar el tenant {tenant_id}\n")
    finally:
        remote(f"docker start {API_CONTAINER}")
        deadline = time.time() + 180
        health = ""
        while time.time() < deadline and health != "healthy":
            time.sleep(5)
            health = remote(f"docker inspect --format {{{{.State.Health.Status}}}} {API_CONTAINER}")
        sys.stdout.write(f"core tras la limpieza: {health}\n")


def call(
    method: str, url: str, body: object | None = None, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, object]]:
    """Petición JSON; devuelve estado y cuerpo, también en errores 4xx y 5xx."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("content-type", "application/json")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def upload(key: str) -> str:
    """Sube el documento de prueba y devuelve su id."""
    boundary = uuid.uuid4().hex
    body = (
        f'--{boundary}\r\ncontent-disposition: form-data; name="file"; filename="plazo.txt"\r\n'
        f"content-type: text/plain\r\n\r\n{DOCUMENT}\r\n--{boundary}--\r\n"
    ).encode()
    request = urllib.request.Request(f"{CORE}/v1/documents", data=body, method="POST")
    request.add_header("content-type", f"multipart/form-data; boundary={boundary}")
    request.add_header("X-API-Key", key)
    with urllib.request.urlopen(request, timeout=120) as response:
        return str(json.loads(response.read())["document_id"])


def wait_indexed(key: str, document_id: str) -> None:
    """Espera hasta 3 minutos a que el documento esté listo."""
    deadline = time.time() + 180
    while time.time() < deadline:
        _, body = call("GET", f"{CORE}/v1/documents/{document_id}", headers={"X-API-Key": key})
        if body.get("status") == "indexed":
            return
        time.sleep(2)
    raise SystemExit("El documento no llegó a `indexed`")


def check(condition: bool, message: str) -> None:
    """Falla con un mensaje claro; imprime OK si pasa."""
    sys.stdout.write(("OK   " if condition else "FALLA ") + message + "\n")
    if not condition:
        raise SystemExit(1)


def main() -> None:
    """Recorre el humo completo y limpia lo que crea."""
    if not ADMIN_TOKEN:
        raise SystemExit("Falta SMOKE_ADMIN_TOKEN")
    tunnel = subprocess.Popen(
        ["ssh", "-N", "-L", "18000:127.0.0.1:8000", "-L", "18100:127.0.0.1:8100", HOST]
    )
    tenant_ids: list[str] = []
    try:
        time.sleep(3)
        tenant = cli("create-tenant", f"smoke-answer-{uuid.uuid4().hex[:8]}")
        tenant_ids.append(tenant)
        other = cli("create-tenant", f"smoke-answer-{uuid.uuid4().hex[:8]}")
        tenant_ids.append(other)
        key = re.search(r"rgm_\S+", cli("issue-key", tenant))
        other_key = re.search(r"rgm_\S+", cli("issue-key", other))
        if key is None or other_key is None:
            raise SystemExit("No se pudo emitir la clave de prueba")
        headers = {"X-API-Key": key.group(0)}
        document_id = upload(key.group(0))
        wait_indexed(key.group(0), document_id)

        status, ready = call("GET", f"{ANSWER}/ready")
        check(status == 200, f"/ready de answer {status}: {ready}")
        question = {"query": "¿Cuál es el plazo de entrega?", "top_k": 3}
        status, body = call("POST", f"{ANSWER}/v1/answer", question, headers)
        check(status == 200, f"/v1/answer responde 200 (fue {status})")
        sys.stdout.write(f"respuesta: {body.get('answer')!r}\n")
        check(bool(body.get("answer")) and not body.get("abstained"), "hay respuesta redactada")
        check(len(body.get("citations", [])) >= 1, "la respuesta trae al menos una cita")  # type: ignore[arg-type]
        check(body.get("verification_status") == "ok", "core verificó la respuesta")
        summary = body["verification"]["summary"]  # type: ignore[index]
        check(summary["supported"] >= 1, f"core la da por apoyada: {summary}")

        status, nothing = call(
            "POST", f"{ANSWER}/v1/answer", question, {"X-API-Key": other_key.group(0)}
        )
        check(
            status == 200 and nothing.get("abstained") is True,
            "otro tenant no ve el documento (abstención)",
        )
        status, _ = call("POST", f"{ANSWER}/v1/answer", question, {"X-API-Key": "rgm_no_vale"})
        check(status == 401, f"clave inválida da 401 (fue {status})")

        admin = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        status, config = call("GET", f"{ANSWER}/v1/config/llm", headers=admin)
        check(status == 200 and config.get("model") == MODEL, "config activa")
        status, _ = call("PUT", f"{ANSWER}/v1/config/llm", {"model": "evil/model"}, admin)
        check(status == 422, "un modelo fuera de la lista da 422")
        sys.stdout.write("Humo de answer completo.\n")
    finally:
        if tenant_ids:
            delete_tenants(tenant_ids)
        tunnel.terminate()


if __name__ == "__main__":
    main()
