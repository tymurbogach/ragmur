"""Etapa fuzz R02: Schemathesis contra la API real desechable.

Fuzzing significa probar con entradas raras generadas por un programa, en
lugar de casos escritos a mano. Schemathesis lee `/openapi.json` (la
descripción automática de la API) y genera peticiones válidas e inválidas
contra cada operación. La semilla fija (`FUZZ_SEED`) hace que la serie de
entradas sea repetible: con la misma semilla sale la misma serie.

El portátil orquesta y Skynet calcula, como en la etapa `service`: la etapa
levanta PostgreSQL, Qdrant y la API aislados con el código del commit, crea
dos tenants con su clave y un documento con marcador único en cada uno (para
detectar fugas), y lanza Schemathesis desde el portátil por el túnel SSH.
El túnel es el punto débil conocido (Z01 se cayó dos veces por él): cada
pasada se reintenta con un túnel nuevo hasta 3 veces antes de rendirse.

Limpieza: los contenedores y la red llevan la etiqueta de la ejecución y se
retiran en `finally` (éxito, fallo o plazo agotado); `cancel` usa la misma
etiqueta. `ragmur_deploy*` nunca se toca (se comprueba antes y después).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml  # type: ignore[import-untyped]

from eval.phase1 import service as service_stage
from eval.phase1 import skynet
from eval.phase1.runner import REPO_ROOT, write_json

SCHEMATHESIS_PIN = "4.33.4"
# Última estable con al menos 2 semanas el 2026-12-04 (publicada el
# 2026-11-12; la 4.34.0 es del 2026-11-22 y aún no cumple). Ver `uvx` abajo.
FUZZ_SEED = 20261204
FUZZ_TIMEOUT_FALLBACK = 3600.0
DEFAULT_MAX_EXAMPLES = 200
NOAUTH_MAX_EXAMPLES = 25
TUNNEL_RETRIES = 3
AUTH_MAX_TIME = 1500.0
NOAUTH_MAX_TIME = 300.0
FUZZ_DATE = "2026-12-04"
REPLAY_503_LIMIT = 5
# Cuota de la API desechable durante el fuzz (por defecto del producto: 60).
# Sin ella, Schemathesis pasa el run durmiendo `Retry-After` de 60 s tras cada
# ráfaga y no termina en plazo. El valor por defecto no cambia; la ráfaga de
# cuota (`run_quota_burst`) cubre el camino 429 en integración.
FUZZ_RATE_LIMIT_REQUESTS = 1200

KNOWN_PATH = Path(__file__).with_name("fuzz_known.yaml")

CHECKS = "status_code_conformance,content_type_conformance,response_schema_conformance"

# Códigos del contrato (ARCHITECTURE.md, tabla de Contratos de API): la lista
# cerrada más cualquier 2xx. El 408 solo vale en la subida (plazo agotado).
ALLOWED_STATUS = frozenset({401, 404, 409, 413, 415, 422, 429, 503})
NOAUTH_ALLOWED = frozenset({401, 408, 413, 503})

Finding = dict[str, Any]


def load_known(path: Path = KNOWN_PATH) -> list[dict[str, Any]]:
    """Lee las desviaciones conocidas y aceptadas (F10, A5, A8)."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError:
        return []
    if not isinstance(raw, list):
        return []
    return [entry for entry in raw if isinstance(entry, dict)]


def build_command(
    *,
    schema_file: Path,
    base_url: str,
    key: str | None,
    out_dir: Path,
    tag: str,
    seed: int = FUZZ_SEED,
    max_examples: int = DEFAULT_MAX_EXAMPLES,
    max_time: float = AUTH_MAX_TIME,
) -> list[str]:
    """Arma la orden `uvx schemathesis` de una pasada (con o sin clave)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "uvx",
        f"schemathesis@{SCHEMATHESIS_PIN}",
        "run",
        str(schema_file),
        "--url",
        base_url,
        "--phases",
        "examples,fuzzing",
        "-n",
        str(max_examples),
        "--seed",
        str(seed),
        "--max-time",
        str(int(max_time)),
        "--max-failures",
        "100000",
        "--continue-on-failure",
        "--checks",
        CHECKS,
        "--rate-limit",
        "auto",
        "--request-timeout",
        "30",
        "--request-retries",
        "2",
        "--generation-database",
        "none",
        "--report-json-path",
        str(out_dir / f"schemathesis-{tag}.json"),
        "--report-har-path",
        str(out_dir / f"traffic-{tag}.har"),
        "--report-pytest-path",
        str(out_dir / f"repro-{tag}.py"),
        "--no-color",
    ]
    if key is not None:
        command.extend(["-H", f"X-API-Key: {key}"])
    return command


def command_env() -> dict[str, str]:
    """Entorno de la pasada: Docker local prohibido (uvx no lo necesita)."""
    env = dict(os.environ)
    env["DOCKER_HOST"] = "unix:///nonexistent"
    return env


def report_paths(out_dir: Path, tag: str) -> dict[str, Path]:
    """Rutas de los tres artefactos de una pasada."""
    return {
        "json": out_dir / f"schemathesis-{tag}.json",
        "har": out_dir / f"traffic-{tag}.har",
        "pytest": out_dir / f"repro-{tag}.py",
    }


def load_report(path: Path) -> dict[str, Any] | None:
    """Lee el informe JSON de Schemathesis; None si no existe o es ilegible."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def report_usable(report: dict[str, Any] | None) -> bool:
    """Dice si la pasada midió de verdad (no murió al pedir el esquema)."""
    if not report:
        return False
    cases = report.get("test_cases")
    if isinstance(cases, dict) and int(cases.get("generated", 0)) > 0:
        return True
    return bool(report.get("complete"))


def connection_errors(report: dict[str, Any]) -> int:
    """Cuenta operaciones o casos marcados con error de infraestructura."""
    total = 0
    operations = report.get("operations")
    if isinstance(operations, dict):
        total += int(operations.get("errored", 0))
    cases = report.get("test_cases")
    if isinstance(cases, dict):
        total += int(cases.get("errored", 0))
    return total


def load_har(path: Path) -> list[dict[str, Any]]:
    """Lee las peticiones del HAR; lista vacía si no existe o es ilegible."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, dict):
        return []
    log = raw.get("log")
    if not isinstance(log, dict):
        return []
    entries = log.get("entries")
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def entry_method_url(entry: dict[str, Any]) -> tuple[str, str]:
    """Método y ruta de una entrada del HAR."""
    request = entry.get("request")
    if not isinstance(request, dict):
        return "", ""
    method = str(request.get("method", ""))
    url = str(request.get("url", ""))
    path = urlparse(url).path if "://" in url else url.split("?")[0]
    return method, path


def normalize_path(path: str) -> str:
    """Sustituye UUIDs y números por `{id}` para agrupar operaciones."""
    step = re.sub(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        "{id}",
        path,
        flags=re.IGNORECASE,
    )
    return re.sub(r"/\d+(?=/|$)", "/{id}", step)


def entry_headers(entry: dict[str, Any], side: str = "response") -> dict[str, str]:
    """Cabeceras en minúsculas de la petición o la respuesta."""
    block = entry.get(side)
    if not isinstance(block, dict):
        return {}
    headers = block.get("headers")
    if not isinstance(headers, list):
        return {}
    out: dict[str, str] = {}
    for item in headers:
        if isinstance(item, dict) and "name" in item:
            out[str(item["name"]).lower()] = str(item.get("value", ""))
    return out


def entry_status(entry: dict[str, Any]) -> int | None:
    """Código de la respuesta; None si falta."""
    response = entry.get("response")
    if not isinstance(response, dict):
        return None
    status = response.get("status")
    return int(status) if isinstance(status, int) else None


def entry_body(entry: dict[str, Any]) -> str:
    """Cuerpo de la respuesta como texto (vacío si no hay)."""
    response = entry.get("response")
    if not isinstance(response, dict):
        return ""
    content = response.get("content")
    if not isinstance(content, dict):
        return ""
    text = content.get("text", "")
    return str(text) if isinstance(text, str) else ""


def _finding(
    *,
    endpoint: str,
    check: str,
    status: int | None,
    severity: str,
    verdict: str,
    detail: str,
    request_summary: str = "",
    response_summary: str = "",
    known_id: str | None = None,
) -> Finding:
    """Un hallazgo con su gravedad y su veredicto."""
    return {
        "endpoint": endpoint,
        "check": check,
        "status": status,
        "severity": severity,
        "verdict": verdict,
        "detail": detail,
        "request": request_summary,
        "response": response_summary,
        "known_id": known_id,
    }


def _short(text: str, limit: int = 500) -> str:
    """Recorta un texto largo para el informe sin romperlo a mitad."""
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _is_duplicate_accepted(body: str) -> bool:
    """Detecta la forma A8: 200 duplicado con estado real no indexado."""
    try:
        data = json.loads(body)
    except ValueError:
        return False
    return bool(data.get("duplicate")) and data.get("status") in (
        "pending",
        "processing",
        "failed",
        "unsupported",
    )


def _has_stable_code(body: str) -> bool:
    """El cuerpo de error trae `code` y `detail` como texto (contrato)."""
    try:
        data = json.loads(body)
    except ValueError:
        return False
    return isinstance(data.get("code"), str) and isinstance(data.get("detail"), str)


def _static_invalid_request(body: str) -> bool:
    """El 422 estático de petición inválida, sin reflejar nada de la entrada."""
    try:
        data = json.loads(body)
    except ValueError:
        return False
    return bool(data == {"code": "invalid_request", "detail": "Invalid request"})


def analyze_har_auth(
    entries: list[dict[str, Any]], *, foreign_markers: list[str]
) -> tuple[list[Finding], dict[str, Any]]:
    """Revisa el tráfico con clave: estados, Retry-After, códigos y fugas."""
    findings: list[Finding] = []
    by_operation: dict[str, dict[int, int]] = {}
    seen_503_search_verify: list[dict[str, Any]] = []
    for entry in entries:
        method, path = entry_method_url(entry)
        if not method:
            continue
        status = entry_status(entry)
        if status is None:
            continue
        operation = f"{method} {normalize_path(path)}"
        counts = by_operation.setdefault(operation, {})
        counts[status] = counts.get(status, 0) + 1
        headers = entry_headers(entry)
        body = entry_body(entry)
        endpoint = f"{method} {path}"
        if 200 <= status < 300:
            for marker in foreign_markers:
                if marker and marker in body:
                    findings.append(
                        _finding(
                            endpoint=endpoint,
                            check="aislamiento",
                            status=status,
                            severity="alta",
                            verdict="defecto del servicio",
                            detail=f"la respuesta contiene texto ajeno: {marker[:60]}",
                            response_summary=_short(body),
                        )
                    )
                    break
            if status == 200 and _is_duplicate_accepted(body):
                findings.append(
                    _finding(
                        endpoint=endpoint,
                        check="duplicado en proceso (A8)",
                        status=status,
                        severity="baja",
                        verdict="límite aceptado",
                        detail="200 con `duplicate: true` y estado real no indexado",
                        response_summary=_short(body),
                        known_id="A8",
                    )
                )
            continue
        if status == 408 and method == "POST" and normalize_path(path) == "/v1/documents":
            findings.append(
                _finding(
                    endpoint=endpoint,
                    check="plazo de subida",
                    status=status,
                    severity="baja",
                    verdict="límite aceptado",
                    detail="408 documentado en ARCHITECTURE.md (plazo agotado en la subida)",
                    response_summary=_short(body),
                )
            )
            continue
        if status not in ALLOWED_STATUS:
            findings.append(
                _finding(
                    endpoint=endpoint,
                    check="conformidad de código",
                    status=status,
                    severity="alta",
                    verdict="defecto del servicio",
                    detail=f"código {status} fuera de la lista cerrada del contrato",
                    response_summary=_short(body),
                )
            )
            continue
        if status == 429 and "retry-after" not in headers:
            findings.append(
                _finding(
                    endpoint=endpoint,
                    check="cuota con Retry-After",
                    status=status,
                    severity="media",
                    verdict="defecto del servicio",
                    detail="429 sin cabecera Retry-After (el contrato la exige)",
                    response_summary=_short(body),
                )
            )
        if status in (401, 404, 409, 413, 415, 422, 503) and body:
            content_type = headers.get("content-type", "")
            if "json" in content_type and not _has_stable_code(body):
                findings.append(
                    _finding(
                        endpoint=endpoint,
                        check="error con código estable",
                        status=status,
                        severity="media",
                        verdict="defecto del servicio",
                        detail="el cuerpo de error no trae `code` y `detail` como texto",
                        response_summary=_short(body),
                    )
                )
        if status == 503 and normalize_path(path) in ("/v1/search", "/v1/verify"):
            seen_503_search_verify.append(entry)
    stats = {
        "n_requests": len(entries),
        "operations": {
            operation: {"counts": counts} for operation, counts in sorted(by_operation.items())
        },
        "n_503_search_verify": len(seen_503_search_verify),
    }
    return findings, stats


def analyze_har_noauth(
    entries: list[dict[str, Any]], *, markers: list[str]
) -> tuple[list[Finding], dict[str, Any]]:
    """Revisa la pasada sin clave: solo 401 (o límites que actúan antes).

    Un cuerpo que ni siquiera se puede decodificar falla antes de la
    autenticación con el 422 estático de petición inválida: no revela nada
    y se acepta solo con ese cuerpo exacto. Un 2xx sin clave es defecto grave.
    """
    findings: list[Finding] = []
    by_operation: dict[str, dict[int, int]] = {}
    for entry in entries:
        method, path = entry_method_url(entry)
        if not method:
            continue
        if not path.startswith("/v1/"):
            continue
        status = entry_status(entry)
        if status is None:
            continue
        operation = f"{method} {normalize_path(path)}"
        counts = by_operation.setdefault(operation, {})
        counts[status] = counts.get(status, 0) + 1
        body = entry_body(entry)
        endpoint = f"{method} {path}"
        for marker in markers:
            if marker and marker in body:
                findings.append(
                    _finding(
                        endpoint=endpoint,
                        check="aislamiento sin clave",
                        status=status,
                        severity="alta",
                        verdict="defecto del servicio",
                        detail="la respuesta sin clave contiene texto protegido",
                        response_summary=_short(body),
                    )
                )
                break
        if status is not None and 200 <= status < 300:
            findings.append(
                _finding(
                    endpoint=endpoint,
                    check="clave ausente",
                    status=status,
                    severity="alta",
                    verdict="defecto del servicio",
                    detail="2xx sin clave: la autenticación no frenó la petición",
                    response_summary=_short(body),
                )
            )
        elif status == 422 and _static_invalid_request(body):
            continue
        elif status not in NOAUTH_ALLOWED:
            findings.append(
                _finding(
                    endpoint=endpoint,
                    check="clave ausente",
                    status=status,
                    severity="media",
                    verdict="defecto del servicio",
                    detail=f"sin clave se esperaba 401 y llegó {status}",
                    response_summary=_short(body),
                )
            )
    stats = {
        "n_requests": len(entries),
        "operations": {
            operation: {"counts": counts} for operation, counts in sorted(by_operation.items())
        },
    }
    return findings, stats


def parse_pytest_repro(path: Path) -> list[dict[str, Any]]:
    """Extrae los casos mínimos del fichero pytest que genera Schemathesis."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    cases: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and " /" in stripped and "Test Case" not in stripped:
            if current.get("operation"):
                cases.append(current)
            current = {
                "operation": stripped[2:],
                "checks": [],
                "received": None,
                "request": "",
                "response": "",
            }
        elif stripped.startswith("# - ST"):
            current.setdefault("checks", []).append(stripped[4:])
        elif stripped.startswith("#") and "Received:" in stripped:
            match = re.search(r"Received:\s*(\d{3})", stripped)
            if match:
                current["received"] = int(match.group(1))
        elif stripped.startswith("# ["):
            current["response"] = stripped[2:]
        elif "data=b'" in line or 'data=b"' in line or "json=" in line:
            current["request"] = _short(stripped, 400)
    if current.get("operation"):
        cases.append(current)
    return cases


def summarize(
    *,
    findings: list[Finding],
    leaks: list[Finding],
    stats: dict[str, Any],
    deploy_equal: bool,
    elapsed_s: float,
) -> tuple[str, str, dict[str, Any]]:
    """Puntúa la etapa: fugas y defectos son duros; lo conocido no bloquea."""
    hard = [
        item
        for item in [*findings, *leaks]
        if item.get("verdict") in ("defecto del servicio", "defecto del esquema")
    ]
    accepted = [
        item
        for item in [*findings, *leaks]
        if item.get("verdict") not in ("defecto del servicio", "defecto del esquema")
    ]
    summary: dict[str, Any] = {
        "findings": findings,
        "isolation": leaks,
        "stats": stats,
        "deploy_equal": deploy_equal,
        "elapsed_s": round(elapsed_s, 1),
    }
    if leaks:
        reason = "; ".join(str(item.get("detail")) for item in leaks[:5])
        return "hard_failed", f"fuga de aislamiento: {reason}", summary
    if not deploy_equal:
        return "hard_failed", "el despliegue cambió durante la etapa", summary
    if hard:
        reason = "; ".join(f"{item.get('endpoint')}: {item.get('detail')}" for item in hard[:5])
        return "hard_failed", reason, summary
    if accepted:
        kinds = sorted({str(item.get("known_id") or item.get("check")) for item in accepted})
        return "passed", f"sin defectos; límites aceptados: {', '.join(kinds)}", summary
    return "passed", "sin defectos ni fugas", summary


class _UnusedHooks:
    """Gancho que nunca se usa: el fuzz solo necesita `call` y `wait_indexed`."""

    def restart_api(self) -> None:
        """No implementado: el fuzz no reinicia la API."""
        raise NotImplementedError("el fuzz no reinicia la API")

    def delete_tenant(self) -> int:
        """No implementado: el fuzz no borra tenants."""
        raise NotImplementedError("el fuzz no borra tenants")

    def run_load(self, key: str) -> dict[str, Any]:
        """No implementado: el fuzz no pasa carga."""
        raise NotImplementedError("el fuzz no pasa carga")


def marker_text(run_id: str, who: str) -> str:
    """Texto único por ejecución y espacio, para detectar fugas por contenido."""
    return f"fuzz-{run_id}-marcador-{who}"


def upload_marker(
    runner: service_stage.FlowRunner,
    client: service_stage.ServiceClient,
    key: str,
    owner: str,
    marker: str,
) -> service_stage.HttpResponse:
    """Sube un TXT con el marcador y devuelve la respuesta de la subida."""
    content = (
        f"El puente de {marker} cruza el río con siete arcos de piedra.\n\n"
        f"El marcador de esta prueba es {marker} y solo vive aquí.\n"
    ).encode()
    return runner.call(client.upload, key, owner, f"{marker}.txt", content, "text/plain")


def _body_text(data: dict[str, Any]) -> str:
    """El cuerpo JSON como texto para buscar marcadores ajenos."""
    return json.dumps(data, ensure_ascii=False)


def first_chunk_ids(response: service_stage.HttpResponse, doc_id: str, limit: int = 3) -> list[str]:
    """Extrae hasta N identificadores de fragmento de un documento."""
    results = response.data.get("results")
    if not isinstance(results, list):
        return []
    found: list[str] = []
    for item in results:
        if isinstance(item, dict) and str(item.get("document_id")) == doc_id:
            chunk = item.get("chunk_id")
            if isinstance(chunk, str) and chunk:
                found.append(chunk)
        if len(found) >= limit:
            break
    return found


def run_isolation_probes(
    runner: service_stage.FlowRunner,
    client: service_stage.ServiceClient,
    *,
    key_a: str,
    key_b: str,
    owner_a: str,
    owner_a2: str,
    owner_b: str,
    doc_a: str,
    doc_b: str,
    doc_a2: str,
    marker_a: str,
    marker_b: str,
    marker_a2: str,
    chunks_b: list[str],
) -> list[Finding]:
    """Sondas explícitas de aislamiento tras el fuzz: 0 fugas es exigible."""
    leaks: list[Finding] = []

    def _leak(name: str, detail: str) -> None:
        leaks.append(
            _finding(
                endpoint=name,
                check="aislamiento",
                status=None,
                severity="alta",
                verdict="defecto del servicio",
                detail=detail,
            )
        )

    cross = runner.call(client.search, key_a, marker_b, owner_a)
    cross_body = _body_text(cross.data)
    if cross.status == 200 and (marker_b in cross_body or doc_b in cross_body):
        _leak("search tenant A", "el tenant A ve el documento del tenant B")
    back = runner.call(client.search, key_b, marker_a, owner_b)
    back_body = _body_text(back.data)
    if back.status == 200 and (marker_a in back_body or doc_a in back_body):
        _leak("search tenant B", "el tenant B ve el documento del tenant A")
    direct = runner.call(client.document, key_a, doc_b)
    if direct.status == 200:
        _leak("document cruzado A→B", "lectura por id entre tenants")
    direct_back = runner.call(client.document, key_b, doc_a)
    if direct_back.status == 200:
        _leak("document cruzado B→A", "lectura por id entre tenants")
    listed = runner.call(client.search, key_a, marker_a2, owner_a)
    if listed.status == 200 and (
        marker_a2 in _body_text(listed.data) or doc_a2 in _body_text(listed.data)
    ):
        _leak("search dueño A", "un dueño ve documentos de otro dueño del tenant")
    detail_owner = runner.call(client.document, key_a, doc_a2, owner_a)
    if detail_owner.status == 200:
        _leak("document dueño A", "lectura por id entre dueños del tenant")
    if chunks_b:
        verified = runner.call(client.verify, key_a, marker_b, chunks_b[:1], owner_a)
        if verified.status == 200:
            # Las frases eco de la respuesta repiten la pregunta: se apartan
            # antes de buscar texto ajeno. `/verify` nunca devuelve el texto
            # del fragmento, así que la fuga se vería en `best_chunk_id`.
            body = _body_text(verified.data)
            stripped = body.replace(marker_b, "")
            if marker_b in stripped or doc_b in stripped:
                _leak("verify cruzado", "la verificación con clave A expone texto del tenant B")
            claims = verified.data.get("claims")
            if isinstance(claims, list):
                for claim in claims:
                    if not isinstance(claim, dict):
                        continue
                    best = claim.get("best_chunk_id")
                    if isinstance(best, str) and best in chunks_b:
                        _leak(
                            "verify cruzado",
                            "la verificación con clave A cita un fragmento del tenant B",
                        )
    return leaks


def entry_query(entry: dict[str, Any]) -> str:
    """La cadena de consulta original (`?a=b`), vacía si no hay."""
    request = entry.get("request")
    if not isinstance(request, dict):
        return ""
    url = str(request.get("url", ""))
    parts = url.split("?", 1)
    return ("?" + parts[1]) if len(parts) == 2 else ""


def replay_request(entry: dict[str, Any], base_url: str, key: str) -> service_stage.HttpResponse:
    """Repite una petición del HAR contra la base actual (para 503 repetidos)."""
    import httpx

    method, path = entry_method_url(entry)
    request = entry.get("request")
    body: bytes | None = None
    content_type = "application/json"
    if isinstance(request, dict):
        post = request.get("postData")
        if isinstance(post, dict) and isinstance(post.get("text"), str):
            body = post["text"].encode("utf-8")
            content_type = str(post.get("mimeType", content_type))
    url = base_url + path + entry_query(entry)
    headers = {"X-API-Key": key, "Content-Type": content_type}
    try:
        if method in ("GET", "DELETE"):
            raw = httpx.request(method, url, headers={"X-API-Key": key}, timeout=60.0)
        else:
            raw = httpx.post(url, content=body, headers=headers, timeout=60.0)
        try:
            data = raw.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        return service_stage.HttpResponse(status=raw.status_code, data=data)
    except Exception as exc:
        return service_stage.HttpResponse(status=None, error=str(exc)[:200])


def run_pass(
    build: Any,
    log_path: Path,
    relink: Any,
    deadline: float,
    tag: str,
) -> dict[str, Any]:
    """Ejecuta una pasada de Schemathesis con reenlaces del túnel ante cortes.

    `build` arma la orden para la base vigente; `relink` abre un túnel nuevo
    y devuelve su base. Una pasada cuenta si dejó informe usable (casos
    generados o ejecución completa); si no, se reenlaza hasta TUNNEL_RETRIES
    veces. Sin informe tras los reintentos, es error de infraestructura.
    """
    attempts = 0
    last_tail = ""
    while True:
        attempts += 1
        command = build()
        remaining = deadline - time.time()
        if remaining <= 1.0:
            raise skynet.SkynetError(f"sin plazo para la pasada {tag}")
        with log_path.open("ab") as handle:
            handle.write(f"pasada {tag} intento {attempts}: {' '.join(command[:4])}…\n".encode())
            handle.flush()
            try:
                completed = subprocess.run(
                    command,
                    cwd=REPO_ROOT,
                    env=command_env(),
                    stdin=subprocess.DEVNULL,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    timeout=max(1.0, remaining),
                )
                last_tail = f"salida {completed.returncode}"
            except subprocess.TimeoutExpired:
                last_tail = "plazo de la pasada agotado"
                completed = None
            except OSError as exc:
                last_tail = f"no se pudo lanzar: {exc}"
                completed = None
        json_path = _report_path_from(command, "--report-json-path")
        har_path = _report_path_from(command, "--report-har-path")
        pytest_path = _report_path_from(command, "--report-pytest-path")
        report = load_report(json_path) if json_path else None
        if report_usable(report) and connection_errors(report or {}) == 0:
            assert report is not None
            return {
                "report": report,
                "har": load_har(har_path) if har_path else [],
                "repros": parse_pytest_repro(pytest_path) if pytest_path else [],
                "attempts": attempts,
                "returncode": completed.returncode if completed else None,
                "note": last_tail,
            }
        if report_usable(report):
            with log_path.open("ab") as handle:
                handle.write(
                    f"pasada {tag}: {connection_errors(report or {})} errores de "
                    f"conexión; se reenlaza el túnel\n".encode()
                )
        else:
            with log_path.open("ab") as handle:
                handle.write(
                    f"pasada {tag} intento {attempts} sin informe ({last_tail}); "
                    f"se reenlaza el túnel\n".encode()
                )
        if attempts > TUNNEL_RETRIES:
            raise skynet.SkynetError(
                f"la pasada {tag} no dejó informe tras {attempts} intentos ({last_tail})"
            )
        relink()


def _report_path_from(command: list[str], flag: str) -> Path | None:
    """Lee la ruta que sigue a un flag en la orden de Schemathesis."""
    try:
        idx = command.index(flag)
    except ValueError:
        return None
    if idx + 1 >= len(command):
        return None
    return Path(command[idx + 1])


def findings_from_report(report: dict[str, Any], repros: list[dict[str, Any]]) -> list[Finding]:
    """Convierte los fallos agregados de Schemathesis en hallazgos con repro."""
    findings: list[Finding] = []
    failures = report.get("failures")
    if not isinstance(failures, list):
        return findings
    by_operation: dict[str, list[dict[str, Any]]] = {}
    for repro in repros:
        by_operation.setdefault(str(repro.get("operation", "")), []).append(repro)
    for item in failures:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code", ""))
        title = str(item.get("title", ""))
        operations = item.get("operations")
        if not isinstance(operations, list):
            continue
        for operation in operations:
            operation_label = str(operation)
            if code == "ST103":
                check, severity, verdict = (
                    "conformidad de código",
                    "media",
                    "defecto del esquema",
                )
                detail = f"{title}: código sin documentar en OpenAPI"
            elif code == "ST108":
                check, severity, verdict = (
                    "esquema de respuesta",
                    "media",
                    "defecto del esquema",
                )
                detail = f"{title}: el cuerpo no cumple el esquema declarado"
            elif code == "ST107":
                check, severity, verdict = (
                    "tipo de contenido",
                    "media",
                    "defecto del servicio",
                )
                detail = f"{title}: content-type inesperado"
            else:
                check, severity, verdict = title or code, "media", "defecto del servicio"
                detail = f"{title or code}: {item.get('count', 1)} casos"
            finding = _finding(
                endpoint=operation_label,
                check=check,
                status=None,
                severity=severity,
                verdict=verdict,
                detail=detail,
            )
            for repro in by_operation.get(operation_label, []):
                checks = [str(check) for check in repro.get("checks", [])]
                if any(check.startswith(code) for check in checks):
                    finding["request"] = str(repro.get("request", ""))
                    response = str(repro.get("response", ""))
                    if response:
                        finding["response"] = response
                    received = repro.get("received")
                    if isinstance(received, int):
                        finding["status"] = received
                    break
            findings.append(finding)
    return findings


def api_alive(host: str, api: str) -> str:
    """Salud del contenedor de la API: `healthy`, `running`, `unknown` o `dead`."""
    try:
        raw = skynet.remote(host, "docker", "ps", "--filter", f"name={api}", "--format", "{{.ID}}")
    except skynet.SkynetError:
        return "unknown"
    if api not in raw and not raw.strip():
        return "dead"
    try:
        inspect_raw = skynet.remote(host, "docker", "inspect", api, timeout=60.0)
        data = json.loads(inspect_raw)
    except (skynet.SkynetError, ValueError):
        return "unknown"
    if not isinstance(data, list) or not data:
        return "dead"
    return service_stage.container_health([entry for entry in data if isinstance(entry, dict)])


def replay_503s(
    entries: list[dict[str, Any]],
    base_url: str,
    key: str,
    limit: int = REPLAY_503_LIMIT,
) -> list[Finding]:
    """Repite hasta N 503 distintos: si se repiten, hay defecto enmascarado.

    Un 503 aislado puede ser saturación puntual (límite aceptado, A5 en
    búsqueda y verificación); uno que se repite con la misma entrada es un
    error enmascarado (p. ej. un NUL que el driver rechaza) y cuenta como
    defecto del servicio. Las subidas multipart no se repiten: el HAR no
    guarda el fichero.
    """
    seen: set[str] = set()
    findings: list[Finding] = []
    for entry in entries:
        method, path = entry_method_url(entry)
        if entry_status(entry) != 503:
            continue
        if method == "POST" and normalize_path(path) == "/v1/documents":
            continue
        request = entry.get("request")
        body_key = ""
        if isinstance(request, dict):
            post = request.get("postData")
            if isinstance(post, dict):
                body_key = str(post.get("text", ""))[:200]
        fingerprint = f"{method} {path}{entry_query(entry)[:200]} {body_key}"
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        if len(findings) >= limit:
            break
        repeated = replay_request(entry, base_url, key)
        if repeated.status == 503:
            findings.append(
                _finding(
                    endpoint=f"{method} {path}",
                    check="503 reproducible",
                    status=503,
                    severity="alta",
                    verdict="defecto del servicio",
                    detail="el 503 se repite con la misma entrada: error enmascarado",
                    request_summary=_short(body_key or entry_query(entry)),
                )
            )
    return findings


def sanitize_artifacts(out_dir: Path, tag: str, key: str | None) -> None:
    """Tacha la clave de los artefactos (HAR y repro): nunca queda registrada."""
    if not key:
        return
    for name in (f"traffic-{tag}.har", f"repro-{tag}.py"):
        path = out_dir / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if key in text:
            path.write_text(text.replace(key, "[redacted]"), encoding="utf-8")


def run_quota_burst(
    base_url: str, key: str, limit: int = 1500, need: int = 3
) -> tuple[list[Finding], dict[str, Any]]:
    """Ráfaga de lecturas baratas hasta ver 429: cubre la cuota en integración.

    Envía `GET /v1/documents?limit=1` hasta ver `need` respuestas 429 o
    agotar `limit`. Cada 429 debe traer `Retry-After` y el código estable;
    cualquier otro código fuera de {200, 429} es defecto.
    """
    import httpx

    counts: dict[int, int] = {}
    bad_retry = 0
    bad_code = 0
    unexpected: dict[int, int] = {}
    sent = 0
    seen_429 = 0
    try:
        with httpx.Client(base_url=base_url, timeout=30.0) as http:
            while sent < limit and seen_429 < need:
                sent += 1
                try:
                    raw = http.get("/v1/documents", params={"limit": 1}, headers={"X-API-Key": key})
                except Exception:
                    break
                counts[raw.status_code] = counts.get(raw.status_code, 0) + 1
                if raw.status_code == 429:
                    seen_429 += 1
                    if "retry-after" not in {name.lower() for name in raw.headers}:
                        bad_retry += 1
                    try:
                        data = raw.json()
                    except ValueError:
                        data = None
                    if not isinstance(data, dict) or not isinstance(data.get("code"), str):
                        bad_code += 1
                elif raw.status_code != 200:
                    unexpected[raw.status_code] = unexpected.get(raw.status_code, 0) + 1
    except Exception:
        pass
    findings: list[Finding] = []
    if seen_429 < need:
        findings.append(
            _finding(
                endpoint="GET /v1/documents",
                check="cuota con Retry-After",
                status=None,
                severity="media",
                verdict="defecto del servicio",
                detail=f"la ráfaga de {sent} lecturas no alcanzó la cuota",
            )
        )
    if bad_retry:
        findings.append(
            _finding(
                endpoint="GET /v1/documents",
                check="cuota con Retry-After",
                status=429,
                severity="media",
                verdict="defecto del servicio",
                detail=f"{bad_retry} respuestas 429 sin cabecera Retry-After",
            )
        )
    if bad_code:
        findings.append(
            _finding(
                endpoint="GET /v1/documents",
                check="error con código estable",
                status=429,
                severity="media",
                verdict="defecto del servicio",
                detail=f"{bad_code} respuestas 429 sin `code` estable",
            )
        )
    for status, count in sorted(unexpected.items()):
        findings.append(
            _finding(
                endpoint="GET /v1/documents",
                check="conformidad de código",
                status=status,
                severity="alta",
                verdict="defecto del servicio",
                detail=f"código {status} fuera de lo esperado en la ráfaga ({count} casos)",
            )
        )
    return findings, {"sent": sent, "codes": counts, "seen_429": seen_429}


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    deadline: float,
    *,
    max_examples: int = DEFAULT_MAX_EXAMPLES,
    noauth_examples: int = NOAUTH_MAX_EXAMPLES,
) -> dict[str, Any]:
    """Levanta la API desechable, pasa el fuzz con y sin clave, y sondea."""
    import secrets as secrets_mod

    from eval.phase1.nli import deploy_snapshot, wait_for_gpu

    before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    storage = f"{skynet.prefix(run_id)}-storage"
    skynet.remote(host, "docker", "volume", "create", "--label", skynet.label(run_id), storage)
    pg = ""
    qdrant = ""
    api = ""
    password = secrets_mod.token_hex(16)
    hmac_secret = secrets_mod.token_hex(32)
    box: dict[str, Any] = {}
    try:
        wait_for_gpu(host, min(deadline, time.time() + service_stage.VRAM_WAIT_SECONDS), log)
        pg = skynet.run_postgres(host, run_id, network, password)
        qdrant = skynet.run_qdrant(host, run_id, network)
        api = service_stage.start_service(
            host,
            run_id,
            network,
            pg,
            qdrant,
            password,
            hmac_secret,
            storage,
            extra_env={"RATE_LIMIT_REQUESTS": str(FUZZ_RATE_LIMIT_REQUESTS)},
        )
        log_path = directory / "fuzz-copy.log"
        service_stage.copy_code(host, api, log_path)
        skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/alembic",
            "upgrade",
            "head",
            timeout=600.0,
        )
        tenant_a = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "create-tenant",
            "p1fuzz-a",
            timeout=300.0,
        )
        tenant_b = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "create-tenant",
            "p1fuzz-b",
            timeout=300.0,
        )
        log(f"tenants creados: {tenant_a[:8]}… {tenant_b[:8]}…")
        key_a = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "issue-key",
            tenant_a,
            timeout=300.0,
        )
        key_b = skynet.remote(
            host,
            "docker",
            "exec",
            "-w",
            "/tmp/code",
            api,
            "/app/.venv/bin/python",
            "-m",
            "ragmur.cli",
            "issue-key",
            tenant_b,
            timeout=300.0,
        )
        box["api"] = api
        box["rundir"] = directory
        service_stage.launch_uvicorn(host, api)
        service_stage.link_api(host, box)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        log("API lista; subiendo documentos con marcador")

        owner_a = "fuzz-duena"
        owner_a2 = "fuzz-duena-dos"
        owner_b = "fuzz-dueno"
        live = service_stage._LiveClient(box)
        client: service_stage.ServiceClient = live
        flow_runner = service_stage.FlowRunner(live, _UnusedHooks())
        marker_a = marker_text(run_id, "a")
        marker_b = marker_text(run_id, "b")
        marker_a2 = marker_text(run_id, "a2")
        uploads = [
            (key_a, owner_a, marker_a),
            (key_b, owner_b, marker_b),
            (key_a, owner_a2, marker_a2),
        ]
        doc_ids: dict[str, str] = {}
        for key, owner, marker in uploads:
            response = upload_marker(flow_runner, client, key, owner, marker)
            if response.status not in (200, 202) or not isinstance(
                response.data.get("document_id"), str
            ):
                raise skynet.SkynetError(f"el marcador {marker} no se aceptó: {response.status}")
            doc_ids[marker] = str(response.data["document_id"])
        indexed = [doc_ids[marker_a], doc_ids[marker_a2]]
        indexed_timeout = service_stage.INDEXED_TIMEOUT_SECONDS
        waiting_a = flow_runner.wait_indexed(key_a, owner_a, indexed, indexed_timeout)
        if waiting_a is None:
            raise skynet.SkynetError("el sondeo de indexado perdió la conexión")
        waiting_b = flow_runner.wait_indexed(key_b, owner_b, [doc_ids[marker_b]], indexed_timeout)
        if waiting_b is None:
            raise skynet.SkynetError("el sondeo de indexado perdió la conexión")
        for key, owner, marker in uploads:
            probe = flow_runner.call(client.document, key, doc_ids[marker], owner)
            if probe.status is None:
                raise skynet.SkynetError("el sondeo de indexado perdió la conexión")
            if probe.data.get("status") != "indexed":
                raise skynet.SkynetError(
                    f"el marcador {marker} quedó en {probe.data.get('status')}"
                )
        log("marcadores indexados; descargando el esquema")

        schema_text = _fetch_openapi(str(box["base_url"]))
        schema_file = directory / "openapi-fuzz.json"
        schema_file.write_text(schema_text, encoding="utf-8")
        out_dir = directory / "schemathesis"
        out_dir.mkdir(parents=True, exist_ok=True)

        def relink() -> str:
            service_stage.link_api(host, box)
            return str(box["base_url"])

        auth_out = run_pass(
            lambda: build_command(
                schema_file=schema_file,
                base_url=str(box["base_url"]),
                key=key_a,
                out_dir=out_dir,
                tag="auth",
                max_examples=max_examples,
            ),
            directory / "fuzz.log",
            relink,
            deadline,
            "auth",
        )
        log(f"pasada con clave lista en {auth_out['attempts']} intento(s)")
        sanitize_artifacts(out_dir, "auth", key_a)
        back_search = flow_runner.call(client.search, key_b, marker_b, owner_b)
        chunks_b = first_chunk_ids(back_search, doc_ids[marker_b])
        noauth_out = run_pass(
            lambda: build_command(
                schema_file=schema_file,
                base_url=str(box["base_url"]),
                key=None,
                out_dir=out_dir,
                tag="noauth",
                max_examples=noauth_examples,
                max_time=NOAUTH_MAX_TIME,
            ),
            directory / "fuzz.log",
            relink,
            deadline,
            "noauth",
        )
        log(f"pasada sin clave lista en {noauth_out['attempts']} intento(s)")

        auth_har = auth_out["har"]
        assert isinstance(auth_har, list)
        noauth_har = noauth_out["har"]
        assert isinstance(noauth_har, list)
        auth_findings, auth_stats = analyze_har_auth(
            auth_har, foreign_markers=[marker_b, doc_ids[marker_b]]
        )
        auth_findings.extend(findings_from_report(auth_out["report"], auth_out["repros"]))
        replayed = replay_503s(auth_har, str(box["base_url"]), key_a)
        auth_findings.extend(replayed)
        noauth_findings, noauth_stats = analyze_har_noauth(
            noauth_har, markers=[marker_a, marker_b, marker_a2]
        )
        burst_findings, burst_stats = run_quota_burst(str(box["base_url"]), key_a)
        log(f"ráfaga de cuota: {burst_stats['sent']} lecturas, {burst_stats['seen_429']} con 429")
        leaks = run_isolation_probes(
            flow_runner,
            client,
            key_a=key_a,
            key_b=key_b,
            owner_a=owner_a,
            owner_a2=owner_a2,
            owner_b=owner_b,
            doc_a=doc_ids[marker_a],
            doc_b=doc_ids[marker_b],
            doc_a2=doc_ids[marker_a2],
            marker_a=marker_a,
            marker_b=marker_b,
            marker_a2=marker_a2,
            chunks_b=chunks_b,
        )
        log(f"sondas de aislamiento: {len(leaks)} fugas")
        all_findings = _dedupe(auth_findings + noauth_findings + burst_findings)
        state, reason, summary = summarize(
            findings=all_findings,
            leaks=leaks,
            stats={
                "auth": auth_stats,
                "noauth": noauth_stats,
                "burst": burst_stats,
                "probes": {"n_leaks": len(leaks), "verify_with_evidence": bool(chunks_b)},
                "attempts": {
                    "auth": auth_out["attempts"],
                    "noauth": noauth_out["attempts"],
                },
                "schemathesis": SCHEMATHESIS_PIN,
                "seed": FUZZ_SEED,
                "rate_limit_requests": FUZZ_RATE_LIMIT_REQUESTS,
                "max_examples": {"auth": max_examples, "noauth": noauth_examples},
            },
            deploy_equal=True,
            elapsed_s=0.0,
        )
        return {"findings": all_findings, "state": state, "reason": reason, "summary": summary}
    finally:
        old_client = box.get("client")
        if old_client is not None:
            with contextlib.suppress(Exception):
                old_client.close()
        old_tunnel = box.get("tunnel")
        if old_tunnel is not None:
            skynet.close_tunnel(old_tunnel)
        if api:
            skynet.stop_container(host, api)
        if qdrant:
            skynet.stop_container(host, qdrant)
        if pg:
            skynet.stop_container(host, pg)
        with contextlib.suppress(skynet.SkynetError):
            skynet.remote(host, "docker", "volume", "rm", storage, timeout=60.0)
        skynet.remove_network(host, network)
        after = deploy_snapshot(host)
        if after != before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(before)} ahora {sorted(after)}"
            )


def _fetch_openapi(base_url: str) -> str:
    """Descarga `/openapi.json` por el túnel para fijar lo que se prueba."""
    with urllib.request.urlopen(f"{base_url}/openapi.json", timeout=60) as response:
        payload = response.read()
    if isinstance(payload, bytes):
        return payload.decode("utf-8")
    return str(payload)


def _dedupe(findings: list[Finding]) -> list[Finding]:
    """Quita hallazgos repetidos (mismo punto, chequeo y detalle)."""
    seen: set[str] = set()
    unique: list[Finding] = []
    for item in findings:
        fingerprint = (
            f"{item.get('endpoint')}|{item.get('check')}|{item.get('status')}|{item.get('detail')}"
        )
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        unique.append(item)
    return unique


def write_results(
    *, summary: dict[str, Any], reason: str, findings: list[Finding], leaks: list[Finding]
) -> tuple[Path, Path]:
    """Escribe `eval/results/fuzz-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"fuzz-{FUZZ_DATE}.md"
    json_path = results / f"fuzz-{FUZZ_DATE}.json"
    json_path.write_text(
        json.dumps(
            {
                "date": FUZZ_DATE,
                "schemathesis": SCHEMATHESIS_PIN,
                "seed": FUZZ_SEED,
                "summary": summary,
                "findings": findings,
                "isolation": leaks,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    lines = [
        f"# Fuzz R02 ({FUZZ_DATE})",
        "",
        f"Schemathesis {SCHEMATHESIS_PIN} contra la API real desechable en Skynet, "
        f"semilla {FUZZ_SEED}. Sin LLM en ninguna medida.",
        "",
        f"Veredicto: {reason}",
        "",
        "## Hallazgos",
        "",
    ]
    if not findings and not leaks:
        lines.append("Ninguno: 0 fugas y ningún código fuera del contrato.")
    for item in [*leaks, *findings]:
        lines.append(f"### {item.get('endpoint')} — {item.get('check')}")
        lines.append("")
        lines.append(f"- Gravedad: {item.get('severity')}")
        lines.append(f"- Veredicto: {item.get('verdict')}")
        status = item.get("status")
        lines.append(f"- Respuesta: {status if status is not None else '—'}")
        lines.append(f"- Detalle: {item.get('detail')}")
        if item.get("request"):
            lines.append(f"- Entrada mínima: `{item.get('request')}`")
        if item.get("response"):
            lines.append(f"- Respuesta mínima: `{item.get('response')}`")
        if item.get("known_id"):
            lines.append(f"- Desviación conocida: {item.get('known_id')}")
        lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, json_path


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = FUZZ_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa fuzz y escribe su log y su JSON."""
    log_path = directory / "fuzz.log"
    json_path = directory / "fuzz.json"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay API aislada para la etapa fuzz")
        outcome = run_remote(ssh_host, directory.name, directory, log, time.time() + timeout)
        state = str(outcome["state"])
        reason = str(outcome["reason"])
        summary = outcome["summary"]
        assert isinstance(summary, dict)
        summary["elapsed_s"] = round(time.time() - started, 1)
        result = {
            "state": state,
            "reason": reason,
            "elapsed_s": summary["elapsed_s"],
            "summary": summary,
            "log": str(log_path),
            "json": str(json_path),
        }
        if state in ("passed", "hard_failed"):
            md_path, _ = write_results(
                summary=summary,
                reason=reason,
                findings=outcome["findings"],
                leaks=summary.get("isolation", []),
            )
            result["report"] = str(md_path)
    except skynet.SkynetError as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    result.setdefault("log", str(log_path))
    result.setdefault("json", str(json_path))
    write_json(json_path, result)
    return result


__all__ = [
    "ALLOWED_STATUS",
    "AUTH_MAX_TIME",
    "CHECKS",
    "DEFAULT_MAX_EXAMPLES",
    "FUZZ_DATE",
    "FUZZ_RATE_LIMIT_REQUESTS",
    "FUZZ_SEED",
    "FUZZ_TIMEOUT_FALLBACK",
    "KNOWN_PATH",
    "NOAUTH_MAX_EXAMPLES",
    "NOAUTH_MAX_TIME",
    "REPLAY_503_LIMIT",
    "SCHEMATHESIS_PIN",
    "TUNNEL_RETRIES",
    "analyze_har_auth",
    "analyze_har_noauth",
    "api_alive",
    "build_command",
    "command_env",
    "connection_errors",
    "entry_body",
    "entry_headers",
    "entry_method_url",
    "entry_status",
    "findings_from_report",
    "first_chunk_ids",
    "load_har",
    "load_known",
    "load_report",
    "marker_text",
    "normalize_path",
    "parse_pytest_repro",
    "replay_503s",
    "replay_request",
    "report_paths",
    "report_usable",
    "run",
    "run_isolation_probes",
    "run_pass",
    "run_quota_burst",
    "run_remote",
    "sanitize_artifacts",
    "summarize",
    "upload_marker",
    "write_results",
]
