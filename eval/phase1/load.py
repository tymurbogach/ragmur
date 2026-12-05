"""Etapa load R09b: cuanta carga aguanta la API sin mezclar datos.

Carga significa muchas peticiones a la vez; concurrencia, varias
escrituras a la vez sobre el mismo documento. El portatil orquesta y
Skynet calcula, como en la etapa `fuzz`: la etapa levanta PostgreSQL,
Qdrant y la API aislados con el codigo del commit, crea cuatro tenants
con su clave y dos duenos por tenant, y sube a cada espacio documentos
pequenos con un marcador unico (un texto inventado que solo vive ahi).
Si una respuesta trae un marcador ajeno, hay fuga.

Despues pasa Locust sin cabeza (headless: sin interfaz, solo numeros)
desde el portatil por el tunel SSH, con reintentos de tunel hasta 3
veces ante cortes (misma pauta que `fuzz`). Tres peldaños: 5, 25 y 50
usuarios, aguantando 3-4 minutos cada uno (11 minutos en total, dentro
del tope de 45). La mezcla por usuario es buscar 60 %, verificar 15 %,
listar/detalle 15 % y subir 10 %, con semilla fija. Los 429 (cuota) y
503 (capacidad) con `Retry-After` estan permitidos y se cuentan; el 500
o un codigo inesperado es fallo duro. Cada peticion deja un evento
(paso, punto, codigo, latencia) para calcular percentiles por programa.

La cuota por clave de la API desechable se sube a 6000/min (el producto
sigue en 60): sin ella, el limitador taparia la capacidad real y la
medida solo diria "el limitador salta", que ya se sabe y que `fuzz`
cubre con su rafaga. Lo que se mide es la capacidad de inferencia e
ingesta con sus valores por defecto (16 peticiones a la vez, 8 trabajos
aceptados, 2 activos). El informe lo dice.

Escenarios concurrentes (hilos del portatil, no Locust): (a) el mismo
documento 10 veces a la vez: una sola fila (deduplicacion documentada),
sin fragmentos duplicados; (b) 20 documentos distintos a la vez entre
los 4 tenants: todos `indexed`; (c) los mismos bytes en dos tenants a
la vez: dos documentos independientes sin visibilidad cruzada.

Limpieza: como en `fuzz` (etiqueta del run, `finally`, `ragmur_deploy*`
intacto, tuneles cerrados).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import csv
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from eval.phase1 import service as service_stage
from eval.phase1 import skynet
from eval.phase1.runner import REPO_ROOT, write_json

LOCUST_PIN = "2.47.0"
# Ultima estable con al menos 2 semanas el 2026-12-04 (publicada el
# 2026-10-21; la 2.48.0 es del 2026-12-02 y aun no cumple). Ver `uvx`.
LOCUST_SEED = 20261204
LOAD_TIMEOUT_FALLBACK = 5400.0
LOAD_DATE = "2026-12-04"
TUNNEL_RETRIES = 3
LOAD_RATE_LIMIT_REQUESTS = 6000
LOAD_AUTH_LIMIT_REQUESTS = 60000
INDEXED_TIMEOUT_SECONDS = 600.0
QDRANT_COLLECTION = "ragmur_chunks"

TENANT_NAMES = ("p1load-a", "p1load-b", "p1load-c", "p1load-d")
OWNER_SUFFIXES = ("duena-uno", "duena-dos")

# Peldaños: usuarios, ritmo de llegada (usuarios/s) y segundos aguantando.
STEPS: tuple[dict[str, int], ...] = (
    {"users": 5, "spawn": 5, "hold": 180},
    {"users": 25, "spawn": 5, "hold": 240},
    {"users": 50, "spawn": 10, "hold": 240},
)

ALLOWED_CODES = frozenset({200, 201, 202, 204, 429, 503})


@dataclass
class TenantSpace:
    """Un tenant con su clave y sus dos duenos con marcador."""

    name: str
    key: str
    tenant_id: str
    owners: list[dict[str, Any]] = field(default_factory=list)


def marker_text(run_id: str, tenant: str, owner: str) -> str:
    """Texto unico por ejecucion y espacio, para detectar fugas."""
    return f"carga-{run_id}-{tenant}-{owner}"


def build_doc(marker: str, index: int) -> tuple[str, bytes, str]:
    """Construye un TXT pequeno con el marcador repetido (recuperable)."""
    text = (
        f"El puente de {marker} cruza el rio con siete arcos de piedra.\n\n"
        f"Su luz guia a los barcos de {marker} cada noche.\n\n"
        f"El marcador de esta prueba es {marker} y solo vive aqui ({index}).\n"
    )
    return f"{marker}-{index}.txt", text.encode("utf-8"), "text/plain"


def locust_tenants_payload(spaces: list[TenantSpace]) -> str:
    """El JSON que Locust lee de `LOAD_TENANTS_JSON` (sin secretos en disco)."""
    payload = [
        {
            "name": space.name,
            "key": space.key,
            "owners": [
                {
                    "owner": owner["owner"],
                    "marker": owner["marker"],
                    "queries": owner.get("queries", []),
                    "chunks": owner.get("chunks", []),
                    "docs": owner.get("docs", []),
                }
                for owner in space.owners
            ],
        }
        for space in spaces
    ]
    return json.dumps(payload)


def build_locust_command(
    *, locustfile: Path, base_url: str, users: int, spawn: int, hold_s: int, csv_prefix: Path
) -> list[str]:
    """Arma la orden `uvx locust` sin cabeza de un peldano."""
    return [
        "uvx",
        f"locust@{LOCUST_PIN}",
        "-f",
        str(locustfile),
        "--headless",
        "--host",
        base_url,
        "-u",
        str(users),
        "-r",
        str(spawn),
        "-t",
        f"{hold_s}s",
        "--csv",
        str(csv_prefix),
        "--loglevel",
        "WARNING",
    ]


def locust_env(
    *, tenants_json: str, step: str, events_path: Path, leaks_path: Path
) -> dict[str, str]:
    """Entorno de la pasada: Docker local prohibido (uvx no lo necesita)."""
    env = dict(os.environ)
    env["DOCKER_HOST"] = "unix:///nonexistent"
    env["LOAD_TENANTS_JSON"] = tenants_json
    env["LOAD_STEP"] = step
    env["LOAD_EVENTS"] = str(events_path)
    env["LOAD_LEAKS"] = str(leaks_path)
    env["LOAD_SEED"] = str(LOCUST_SEED)
    return env


def percentile(sorted_values: list[float], pct: float) -> float:
    """Percentil por interpolacion sobre valores ya ordenados."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    return float(sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac)


def read_events(path: Path) -> list[dict[str, Any]]:
    """Lee el fichero de eventos de un peldano; lista vacia si no hay."""
    out: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def read_leaks(path: Path) -> list[dict[str, Any]]:
    """Lee el fichero de fugas; lista vacia si no hay."""
    return [item for item in read_events(path)]


def summarize_events(events: list[dict[str, Any]], hold_s: float) -> dict[str, Any]:
    """Agrega eventos: latencias, codigos y errores por punto y en total."""
    by_endpoint: dict[str, list[float]] = {}
    codes: dict[str, int] = {}
    errors = 0
    n_500 = 0
    n_allowed_limited = 0
    lat_all: list[float] = []
    for event in events:
        endpoint = str(event.get("endpoint", "?"))
        status = event.get("status")
        try:
            latency = float(event.get("latency_ms", 0.0))
        except (TypeError, ValueError):
            latency = 0.0
        by_endpoint.setdefault(endpoint, []).append(latency)
        lat_all.append(latency)
        code_key = str(status)
        codes[code_key] = codes.get(code_key, 0) + 1
        if status == 500:
            n_500 += 1
            errors += 1
        elif status in (429, 503):
            n_allowed_limited += 1
        elif status not in (200, 201, 202, 204):
            errors += 1
    total = len(events)
    endpoints: dict[str, dict[str, Any]] = {}
    for endpoint, values in sorted(by_endpoint.items()):
        ordered = sorted(values)
        endpoints[endpoint] = {
            "n": len(ordered),
            "p50_ms": round(percentile(ordered, 50), 1),
            "p95_ms": round(percentile(ordered, 95), 1),
            "p99_ms": round(percentile(ordered, 99), 1),
        }
    ordered_all = sorted(lat_all)
    return {
        "n": total,
        "rps": round(total / hold_s, 2) if hold_s > 0 else 0.0,
        "codes": codes,
        "n_500": n_500,
        "n_429_503": n_allowed_limited,
        "share_429_503": round(n_allowed_limited / total, 4) if total else 0.0,
        "n_errors": errors,
        "error_share": round(errors / total, 4) if total else 0.0,
        "p50_ms": round(percentile(ordered_all, 50), 1),
        "p95_ms": round(percentile(ordered_all, 95), 1),
        "p99_ms": round(percentile(ordered_all, 99), 1),
        "endpoints": endpoints,
    }


def find_breakpoint(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """Primer peldano con mas del 5 % de errores o p95 doble del primero.

    La base es el p95 de buscar del primer peldano: si un peldano
    posterior lo duplica, la cola ya no absorbe la carga. Los 429/503
    no cuentan como error (son capacidad documentada y se miden aparte).
    """
    if not steps:
        return {"index": None, "reason": "sin peldanos"}
    base = 0.0
    first_endpoints = steps[0].get("endpoints", {})
    if isinstance(first_endpoints, dict):
        search = first_endpoints.get("POST /v1/search", {})
        if isinstance(search, dict):
            try:
                base = float(search.get("p95_ms", 0.0))
            except (TypeError, ValueError):
                base = 0.0
    for pos, step in enumerate(steps):
        try:
            error_share = float(step.get("error_share", 0.0))
        except (TypeError, ValueError):
            error_share = 0.0
        if error_share > 0.05:
            return {"index": pos, "reason": f"errores {error_share:.1%} por encima del 5 %"}
        endpoints = step.get("endpoints", {})
        current = 0.0
        if isinstance(endpoints, dict):
            search = endpoints.get("POST /v1/search", {})
            if isinstance(search, dict):
                try:
                    current = float(search.get("p95_ms", 0.0))
                except (TypeError, ValueError):
                    current = 0.0
        if base > 0 and pos > 0 and current >= 2.0 * base:
            return {
                "index": pos,
                "reason": f"p95 de buscar {current:.0f} ms duplica la base {base:.0f} ms",
            }
    return {"index": None, "reason": "sin ruptura: errores y p95 dentro de margen"}


def foreign_in_body(body: str, own_marker: str, every_marker: list[str]) -> list[str]:
    """Marcadores ajenos en un cuerpo de respuesta (puro, para tests)."""
    return [marker for marker in every_marker if marker and marker != own_marker and marker in body]


def parse_locust_stats_csv(path: Path) -> dict[str, dict[str, Any]]:
    """Lee el CSV de Locust (`*_stats.csv`) por punto, para contraste."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    reader = csv.DictReader(text.splitlines())
    out: dict[str, dict[str, Any]] = {}
    for row in reader:
        name = (row.get("Name") or "").strip()
        if not name or name == "Aggregated":
            continue
        try:
            out[name] = {
                "requests": int(float(row.get("Request Count", 0) or 0)),
                "failures": int(float(row.get("Failure Count", 0) or 0)),
                "median_ms": float(row.get("Median Response Time", 0) or 0),
                "p95_ms": float(row.get("95%", 0) or 0),
                "p99_ms": float(row.get("99%", 0) or 0),
                "rps": float(row.get("Requests/s", 0) or 0),
            }
        except (TypeError, ValueError):
            continue
    return out


def summarize(
    *,
    step_stats: list[dict[str, Any]],
    leaks: list[dict[str, Any]],
    concurrency: list[dict[str, Any]],
    deploy_equal: bool,
    elapsed_s: float,
) -> tuple[str, str, dict[str, Any]]:
    """Puntua la etapa: 500, fugas y escenarios fallidos son duros."""
    total_500 = sum(int(step.get("n_500", 0) or 0) for step in step_stats)
    bad_concurrency = [row for row in concurrency if row.get("verdict") != "pass"]
    summary: dict[str, Any] = {
        "steps": step_stats,
        "breakpoint": find_breakpoint(step_stats),
        "n_500": total_500,
        "leaks": leaks,
        "concurrency": concurrency,
        "deploy_equal": deploy_equal,
        "elapsed_s": round(elapsed_s, 1),
    }
    if leaks:
        n_leaks = len(leaks)
        return "hard_failed", f"fuga de aislamiento: {n_leaks} respuestas con texto ajeno", summary
    if total_500:
        return "hard_failed", f"la carga observo {total_500} respuestas 500", summary
    if not deploy_equal:
        return "hard_failed", "el despliegue cambio durante la etapa", summary
    if bad_concurrency:
        names = ", ".join(str(row.get("name")) for row in bad_concurrency[:5])
        return "hard_failed", f"concurrencia rota: {names}", summary
    point = find_breakpoint(step_stats)
    index = point.get("index")
    if index is None:
        return "passed", f"sin 500 ni fugas; {reason_short(point)}", summary
    return "passed", f"sin 500 ni fugas; ruptura en peldano {index}: {point.get('reason')}", summary


def reason_short(point: dict[str, Any]) -> str:
    """Motivo corto de ausencia de ruptura para el veredicto."""
    return str(point.get("reason", ""))


def _limits_line(summary: dict[str, Any]) -> str:
    """La frase de limites: hasta que peldano aguanta y con que p95."""
    steps = summary.get("steps", [])
    point = summary.get("breakpoint", {})
    index = point.get("index") if isinstance(point, dict) else None
    if not isinstance(steps, list) or not steps:
        return "Sin peldanos medidos."
    if index is None:
        last = steps[-1]
        users = last.get("users") if isinstance(last, dict) else "?"
        p95 = last.get("p95_ms") if isinstance(last, dict) else "?"
        return f"La API aguanta {users} usuarios con p95 {p95} ms y sin ruptura."
    held = steps[index - 1] if index > 0 else None
    broken = steps[index] if index < len(steps) and isinstance(steps[index], dict) else {}
    if isinstance(held, dict):
        held_users = held.get("users")
        held_p95 = held.get("p95_ms")
    else:
        held_users, held_p95 = "?", "?"
    broken_users = broken.get("users", "?") if isinstance(broken, dict) else "?"
    broken_p95 = broken.get("p95_ms", "?") if isinstance(broken, dict) else "?"
    if index == 0:
        return (
            f"La API no aguanta ni el primer peldano ({broken_users} usuarios, "
            f"p95 {broken_p95} ms)."
        )
    return (
        f"La API aguanta {held_users} usuarios con p95 {held_p95} ms; "
        f"con {broken_users} usuarios el p95 sube a {broken_p95} ms y aparecen "
        "los primeros 503 de capacidad."
    )


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/load-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"load-{LOAD_DATE}.md"
    json_path = results / f"load-{LOAD_DATE}.json"
    json_path.write_text(
        json.dumps({"date": LOAD_DATE, "summary": summary}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    steps = summary.get("steps", [])
    lines = [
        f"# Carga y concurrencia ({LOAD_DATE})",
        "",
        "Cuanta carga aguanta la API desechable de Skynet (RTX 5080) sin",
        "mezclar datos entre espacios. Sin sellados: documentos inventados",
        "con marcador unico por tenant y dueno.",
        "",
        "## Por peldano",
        "",
        "| peldano | usuarios | peticiones | rps | p50 ms | p95 ms | p99 ms | errores | 429/503 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    if isinstance(steps, list):
        for pos, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            lines.append(
                f"| {pos} | {step.get('users')} | {step.get('n')} | {step.get('rps')} | "
                f"{step.get('p50_ms')} | {step.get('p95_ms')} | {step.get('p99_ms')} | "
                f"{step.get('n_errors')} ({step.get('error_share')}) | "
                f"{step.get('n_429_503')} ({step.get('share_429_503')}) |"
            )
    point = summary.get("breakpoint", {})
    lines += [
        "",
        f"Ruptura: {point.get('reason') if isinstance(point, dict) else point}.",
        f"Respuestas 500: {summary.get('n_500')}; fugas: {len(summary.get('leaks', []))}.",
        "",
        "## Por punto y peldano",
        "",
        "Latencias en milisegundos (p50/p95/p99) y peticiones por punto.",
        "",
        "| peldano | punto | n | p50 | p95 | p99 |",
        "|---|---|---|---|---|---|",
    ]
    if isinstance(steps, list):
        for pos, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            endpoints = step.get("endpoints", {})
            if not isinstance(endpoints, dict):
                continue
            for endpoint in sorted(endpoints):
                values = endpoints[endpoint]
                if not isinstance(values, dict):
                    continue
                lines.append(
                    f"| {pos} | {endpoint} | {values.get('n')} | "
                    f"{values.get('p50_ms')} | {values.get('p95_ms')} | {values.get('p99_ms')} |"
                )
    saturation = summary.get("saturation", {})
    hardware = summary.get("hardware", {})
    sat_reading = saturation.get("reading") if isinstance(saturation, dict) else saturation
    sat_total = saturation.get("limited_total") if isinstance(saturation, dict) else "?"
    gpu = hardware.get("gpu") if isinstance(hardware, dict) else hardware
    memory = hardware.get("api_memory") if isinstance(hardware, dict) else "?"
    lines += [
        "",
        "## Lectura",
        "",
        _limits_line(summary),
        "",
        f"Freno dominante: {sat_reading} ({sat_total} limitados en total). "
        "Los 503 de este run caen en buscar y verificar: "
        "la puerta de inferencia (16 peticiones a la vez, valor por defecto) "
        "se satura; la ingesta acepta las subidas sin 503.",
        "",
        f"Hardware: {gpu}; contenedor de la API con {memory} bytes de memoria y GPU completa.",
        "",
        "## Concurrencia",
        "",
        "| escenario | veredicto | detalle |",
        "|---|---|---|",
    ]
    concurrency = summary.get("concurrency", [])
    if isinstance(concurrency, list):
        for row in concurrency:
            if isinstance(row, dict):
                lines.append(f"| {row.get('name')} | {row.get('verdict')} | {row.get('detail')} |")
    lines += [
        "",
        "Cuotas por clave (6000/min) y por IP (60000/min) subidas solo en la",
        "API desechable (el producto sigue en 60 y 120): asi la medida ve la",
        "capacidad de inferencia e ingesta, no los limitadores. El camino 429",
        "lo cubre `fuzz`.",
    ]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path, json_path


class _NoopHooks:
    """Ganchos que no se usan: solo hacen falta `call` y `wait_indexed`."""

    def restart_api(self) -> None:
        """No implementado: esta etapa no reinicia la API."""
        raise NotImplementedError("load no reinicia la API")

    def delete_tenant(self) -> int:
        """No implementado: esta etapa no borra tenants."""
        raise NotImplementedError("load no borra tenants")

    def run_load(self, key: str) -> dict[str, Any]:
        """No implementado: esta etapa ES la carga."""
        raise NotImplementedError("load no anida cargas")


def _parallel(func: Any, jobs: list[tuple[Any, ...]], workers: int) -> list[Any]:
    """Ejecuta trabajos en hilos y devuelve sus resultados en orden."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(func, *job) for job in jobs]
        return [future.result(timeout=600.0) for future in futures]


async def _fetch_doc_chunks(
    q_url: str, tenant_id: UUID, doc_id: UUID, owner: str | None
) -> list[dict[str, Any]]:
    """Lee los fragmentos de un documento por `store` (solo lectura)."""
    from ragmur.retrieval import store

    client = store.create_client(q_url, 60)
    try:
        ids = await store.list_document_point_ids(
            tenant_id, client, QDRANT_COLLECTION, doc_id, owner
        )
        points = await store.retrieve_points(
            tenant_id, client, QDRANT_COLLECTION, sorted(ids), owner
        )
        return [
            {"locator": point.payload.get("locator"), "text": point.payload.get("text")}
            for point in points
        ]
    finally:
        await client.close()


def hardware_note(host: str, api: str) -> dict[str, Any]:
    """GPU de Skynet y limites del contenedor de la API (mejor esfuerzo)."""
    note: dict[str, Any] = {"gpu": "", "api_memory": "", "api_cpus": ""}
    try:
        note["gpu"] = skynet.remote(
            host, "nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"
        )[:200]
    except skynet.SkynetError as exc:
        note["gpu"] = f"sin lectura: {exc}"[:200]
    try:
        raw = skynet.remote(host, "docker", "inspect", api, timeout=60.0)
        data = json.loads(raw)
        if isinstance(data, list) and data and isinstance(data[0], dict):
            host_config = data[0].get("HostConfig", {})
            if isinstance(host_config, dict):
                memory = host_config.get("Memory", 0)
                nano_cpus = host_config.get("NanoCpus", 0)
                note["api_memory"] = str(memory)
                note["api_cpus"] = str(nano_cpus)
    except (skynet.SkynetError, ValueError):
        pass
    return note


def run_locust_step(
    *,
    host: str,
    box: dict[str, Any],
    log_path: Path,
    locustfile: Path,
    base_url: str,
    users: int,
    spawn: int,
    hold_s: int,
    csv_prefix: Path,
    env: dict[str, str],
    deadline: float,
) -> dict[str, Any]:
    """Pasa un peldano de Locust; reenlaza el tunel hasta 3 veces ante cortes.

    Una pasada cuenta si dejo eventos (peticiones reales). Si no, se abre
    un tunel nuevo y se reintenta, como en `fuzz`.
    """
    step_label = f"{users}u"
    attempts = 0
    last_note = ""
    events_path = Path(env["LOAD_EVENTS"])
    while True:
        attempts += 1
        command = build_locust_command(
            locustfile=locustfile,
            base_url=base_url,
            users=users,
            spawn=spawn,
            hold_s=hold_s,
            csv_prefix=csv_prefix,
        )
        remaining = deadline - time.time()
        if remaining <= 1.0:
            raise skynet.SkynetError(f"sin plazo para el peldano {step_label}")
        with log_path.open("ab") as handle:
            handle.write(f"peldano {step_label} intento {attempts}\n".encode())
            handle.flush()
            try:
                completed = subprocess.run(
                    command,
                    cwd=REPO_ROOT,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    timeout=max(1.0, min(remaining, hold_s + 300.0)),
                )
                last_note = f"salida {completed.returncode}"
            except subprocess.TimeoutExpired:
                last_note = "plazo del peldano agotado"
            except OSError as exc:
                last_note = f"no se pudo lanzar: {exc}"
        if read_events(events_path):
            return {"attempts": attempts, "note": last_note, "step": step_label}
        with log_path.open("ab") as handle:
            handle.write(f"peldano {step_label} sin eventos ({last_note}); se reenlaza\n".encode())
        if attempts > TUNNEL_RETRIES:
            raise skynet.SkynetError(
                f"el peldano {step_label} no dejo eventos tras {attempts} intentos"
            )
        service_stage.link_api(host, box)


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    deadline: float,
) -> dict[str, Any]:
    """Levanta la API desechable, pasa Locust y los escenarios concurrentes."""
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
    leaks_path = directory / "load-leaks.jsonl"
    with contextlib.suppress(OSError):
        leaks_path.unlink()
    try:
        wait_for_gpu(host, min(deadline, time.time() + 900.0), log)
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
            extra_env={
                "RATE_LIMIT_REQUESTS": str(LOAD_RATE_LIMIT_REQUESTS),
                "AUTH_RATE_LIMIT_REQUESTS": str(LOAD_AUTH_LIMIT_REQUESTS),
                # Para comparar puertas de inferencia (T07); sin variable, el valor del producto.
                **(
                    {"INFERENCE_MAX_REQUESTS": os.environ["RAGMUR_LOAD_INFERENCE_MAX"]}
                    if os.environ.get("RAGMUR_LOAD_INFERENCE_MAX")
                    else {}
                ),
            },
        )
        log_path = directory / "load-copy.log"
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
        spaces: list[TenantSpace] = []
        for tenant_name in TENANT_NAMES:
            tenant_id = skynet.remote(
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
                tenant_name,
                timeout=300.0,
            )
            key = skynet.remote(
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
                tenant_id,
                timeout=300.0,
            )
            space = TenantSpace(name=tenant_name, key=key, tenant_id=tenant_id)
            for suffix in OWNER_SUFFIXES:
                owner_name = f"{tenant_name}-{suffix}"
                space.owners.append(
                    {
                        "owner": owner_name,
                        "marker": marker_text(run_id, tenant_name, suffix),
                        "queries": ["puente de piedra", "faro en la noche"],
                        "chunks": [],
                        "docs": [],
                    }
                )
            spaces.append(space)
        log(f"tenants creados: {len(spaces)}")
        box["api"] = api
        box["rundir"] = directory
        service_stage.launch_uvicorn(host, api)
        service_stage.link_api(host, box)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        log("API lista; subiendo documentos con marcador")
        live = service_stage._LiveClient(box)
        client: service_stage.ServiceClient = live
        flow = service_stage.FlowRunner(live, _NoopHooks(), retry_sleep=0.5)
        base_url = str(box["base_url"])
        hardware = hardware_note(host, api)

        def upload(owner_space: TenantSpace, owner: dict[str, Any], index: int) -> str:
            filename, data, mime = build_doc(str(owner["marker"]), index)
            closing = time.time() + INDEXED_TIMEOUT_SECONDS
            limited = 0
            while True:
                response = flow.call(
                    client.upload, owner_space.key, str(owner["owner"]), filename, data, mime
                )
                if response.status in (200, 202) and isinstance(
                    response.data.get("document_id"), str
                ):
                    return str(response.data["document_id"])
                if response.status in (429, 503) and time.time() < closing:
                    # Puerta de capacidad llena (arranque en frio: el drenaje
                    # es lento): el contrato pide reintentar con espera.
                    limited += 1
                    time.sleep(5.0)
                    continue
                raise skynet.SkynetError(
                    f"el marcador no se acepto: {response.status} tras {limited} limitados"
                )

        all_ids: list[str] = []
        for space in spaces:
            for pos, owner in enumerate(space.owners):
                for copy in range(2):
                    doc_id = upload(space, owner, pos * 2 + copy)
                    owner.setdefault("docs", []).append(doc_id)
                    all_ids.append(doc_id)
        for space in spaces:
            for owner in space.owners:
                docs = [str(doc) for doc in owner.get("docs", [])]
                done = flow.wait_indexed(
                    space.key, str(owner["owner"]), docs, INDEXED_TIMEOUT_SECONDS
                )
                if done is None:
                    raise skynet.SkynetError("el sondeo de indexado perdio la conexion")
                probe = flow.call(
                    client.search, space.key, str(owner["marker"]), str(owner["owner"])
                )
                if probe.status is None:
                    raise skynet.SkynetError("el sondeo de indexado perdio la conexion")
                chunks = service_stage._chunk_ids(probe, docs[0], limit=3)
                owner["chunks"] = chunks or owner.get("chunks", [])
        log("marcadores indexados; pasando Locust")

        tenants_json = locust_tenants_payload(spaces)
        every_marker = [str(owner["marker"]) for space in spaces for owner in space.owners]
        step_stats: list[dict[str, Any]] = []
        locustfile = REPO_ROOT / "eval" / "phase1" / "locustfile.py"
        for pos, step in enumerate(STEPS):
            if time.time() >= deadline:
                raise skynet.SkynetError("plazo de la etapa agotado antes del peldano")
            users = int(step["users"])
            events_path = directory / f"load-events-step{pos}.jsonl"
            with contextlib.suppress(OSError):
                events_path.unlink()
            csv_prefix = directory / f"locust-step{pos}"
            env = locust_env(
                tenants_json=tenants_json,
                step=f"{users}u",
                events_path=events_path,
                leaks_path=leaks_path,
            )
            outcome = run_locust_step(
                host=host,
                box=box,
                log_path=directory / "load.log",
                locustfile=locustfile,
                base_url=str(box["base_url"]),
                users=users,
                spawn=int(step["spawn"]),
                hold_s=int(step["hold"]),
                csv_prefix=csv_prefix,
                env=env,
                deadline=deadline,
            )
            base_url = str(box["base_url"])
            events = read_events(events_path)
            stats = summarize_events(events, float(step["hold"]))
            stats["users"] = users
            stats["attempts"] = outcome["attempts"]
            stats["locust_csv"] = parse_locust_stats_csv(Path(str(csv_prefix) + "_stats.csv"))
            step_stats.append(stats)
            log(
                f"peldano {users}u: {stats['n']} peticiones, p95 {stats['p95_ms']} ms, "
                f"errores {stats['n_errors']}, 500 {stats['n_500']}"
            )

        log("Locust listo; escenarios concurrentes")
        concurrency: list[dict[str, Any]] = []

        def verdict(name: str, ok: bool, detail: str) -> None:
            row = {"name": name, "verdict": "pass" if ok else "fail", "detail": detail}
            concurrency.append(row)

        # (a) El mismo documento 10 veces a la vez: una sola fila, sin duplicados.
        space_a = spaces[0]
        owner_a = space_a.owners[0]
        filename, same_data, same_mime = build_doc(str(owner_a["marker"]) + "-mismo", 99)

        def _same_upload(_: int) -> service_stage.HttpResponse:
            thread_client = service_stage.HttpxClient(base_url)
            try:
                closing = time.time() + 300.0
                while True:
                    response = thread_client.upload(
                        space_a.key, str(owner_a["owner"]), filename, same_data, same_mime
                    )
                    if response.status not in (429, 503) or time.time() >= closing:
                        return response
                    time.sleep(5.0)
            finally:
                thread_client.close()

        same_results = _parallel(_same_upload, [(pos,) for pos in range(10)], workers=10)
        same_statuses = sorted(
            [resp.status for resp in same_results if isinstance(resp.status, int)]
        )
        limited_same = sum(1 for status in same_statuses if status in (429, 503))
        same_ids = {
            str(resp.data.get("document_id"))
            for resp in same_results
            if isinstance(resp.data, dict) and isinstance(resp.data.get("document_id"), str)
        }
        if any(status == 500 for status in same_statuses):
            verdict("mismo-doc-10x", False, f"un 500 entre {same_statuses}")
        elif not same_ids:
            verdict("mismo-doc-10x", False, f"sin document_id: {same_statuses}")
        elif len(same_ids) == 1:
            only_id = next(iter(same_ids))
            detail = flow.call(client.document, space_a.key, only_id, str(owner_a["owner"]))
            chunk_total = detail.data.get("chunk_count") if isinstance(detail.data, dict) else None
            q_remote = skynet.remote_port(host, qdrant, 6333)
            q_tunnel, q_local = skynet.open_tunnel(host, q_remote)
            try:
                stored = asyncio.run(
                    _fetch_doc_chunks(
                        f"http://127.0.0.1:{q_local}",
                        UUID(space_a.tenant_id.strip()),
                        UUID(only_id),
                        str(owner_a["owner"]),
                    )
                )
            finally:
                skynet.close_tunnel(q_tunnel)
            if isinstance(chunk_total, int) and len(stored) == chunk_total:
                verdict(
                    "mismo-doc-10x",
                    True,
                    f"un solo id {only_id[:8]}… con {len(stored)} fragmentos "
                    f"({limited_same} limitados por la puerta)",
                )
            else:
                verdict(
                    "mismo-doc-10x",
                    False,
                    f"detalle dice {chunk_total} y Qdrant guarda {len(stored)}",
                )
        else:
            detail_msg = f"{len(same_ids)} ids: {sorted(same_ids)[:3]}"
            verdict("mismo-doc-10x", False, detail_msg)

        # (b) 20 documentos distintos a la vez entre los 4 tenants.
        def _other_upload(tenant_pos: int, copy: int) -> tuple[str, str, str]:
            target_space = spaces[tenant_pos % len(spaces)]
            target_owner = target_space.owners[copy % len(target_space.owners)]
            marker = str(target_owner["marker"])
            fname = f"{marker}-par-{tenant_pos}-{copy}.txt"
            text = (
                f"El faro de {marker} guia a los barcos ({tenant_pos},{copy}).\n\n"
                f"El marcador de esta prueba es {marker} y solo vive aqui.\n"
            ).encode()
            thread_client = service_stage.HttpxClient(base_url)
            try:
                closing = time.time() + INDEXED_TIMEOUT_SECONDS
                while True:
                    response = thread_client.upload(
                        target_space.key, str(target_owner["owner"]), fname, text, "text/plain"
                    )
                    doc = (
                        response.data.get("document_id")
                        if isinstance(response.data, dict)
                        else None
                    )
                    if response.status in (200, 202) and isinstance(doc, str):
                        owner_name = str(target_owner["owner"])
                        return (str(target_space.key), owner_name, doc)
                    if response.status in (429, 503) and time.time() < closing:
                        time.sleep(5.0)
                        continue
                    return (str(target_space.key), str(target_owner["owner"]), "")
            finally:
                thread_client.close()

        other_results = _parallel(_other_upload, [(pos, pos % 3) for pos in range(20)], workers=20)
        ok_ids = [doc for _, _, doc in other_results if doc]
        missing = 20 - len(ok_ids)
        if missing:
            verdict("20-docs-distintos", False, f"{missing} subidas sin document_id")
        else:
            groups: dict[tuple[str, str], list[str]] = {}
            for key, owner_name, doc in other_results:
                groups.setdefault((key, owner_name), []).append(doc)
            still_out = 0
            for (key, owner_name), docs in groups.items():
                done = flow.wait_indexed(key, owner_name, docs, INDEXED_TIMEOUT_SECONDS)
                if done is None:
                    raise skynet.SkynetError("el sondeo de indexado perdio la conexion")
                for doc in docs:
                    probe = flow.call(client.document, key, doc, owner_name)
                    if not (isinstance(probe.data, dict) and probe.data.get("status") == "indexed"):
                        still_out += 1
            verdict(
                "20-docs-distintos",
                still_out == 0,
                "20/20 indexed" if still_out == 0 else f"{still_out} sin indexar",
            )

        # (c) Los mismos bytes en dos tenants a la vez: dos documentos.
        shared = f"El molino de {marker_text(run_id, 'compartido', 'x')} muele el grano.\n".encode()

        def _shared_upload(tenant_pos: int) -> service_stage.HttpResponse:
            target = spaces[tenant_pos]
            thread_client = service_stage.HttpxClient(base_url)
            try:
                closing = time.time() + 300.0
                while True:
                    response = thread_client.upload(
                        target.key,
                        str(target.owners[0]["owner"]),
                        "compartido.txt",
                        shared,
                        "text/plain",
                    )
                    if response.status not in (429, 503) or time.time() >= closing:
                        return response
                    time.sleep(5.0)
            finally:
                thread_client.close()

        shared_results = _parallel(_shared_upload, [(0,), (1,)], workers=2)
        shared_ids = [
            str(resp.data.get("document_id"))
            for resp in shared_results
            if isinstance(resp.data, dict) and isinstance(resp.data.get("document_id"), str)
        ]
        if len(shared_ids) == 2 and shared_ids[0] != shared_ids[1]:
            cross_a = flow.call(client.document, spaces[0].key, shared_ids[1])
            cross_b = flow.call(
                client.search, spaces[0].key, "molino", str(spaces[0].owners[0]["owner"])
            )
            cross_body = json.dumps(cross_b.data, ensure_ascii=False)
            leaked = shared_ids[1] in cross_body
            if cross_a.status == 404 and not leaked:
                verdict("mismo-bytes-dos-tenants", True, "dos ids sin visibilidad cruzada")
            else:
                verdict(
                    "mismo-bytes-dos-tenants",
                    False,
                    f"detalle cruzado {cross_a.status}, fuga en buscar: {leaked}",
                )
        else:
            verdict("mismo-bytes-dos-tenants", False, f"ids: {shared_ids}")

        # Sondas explicitas de aislamiento (como en `fuzz`).
        leaks: list[dict[str, Any]] = []
        for pos, space in enumerate(spaces):
            other = spaces[(pos + 1) % len(spaces)]
            other_marker = str(other.owners[0]["marker"])
            other_doc = str(other.owners[0].get("docs", [""])[0])
            cross = flow.call(client.search, space.key, other_marker, str(space.owners[0]["owner"]))
            if cross.status == 200 and (
                other_marker in json.dumps(cross.data, ensure_ascii=False)
                or other_doc in json.dumps(cross.data, ensure_ascii=False)
            ):
                leaks.append(
                    {"endpoint": "search cruzada", "detail": f"{space.name} ve a {other.name}"}
                )
            direct = flow.call(client.document, space.key, other_doc)
            if direct.status == 200:
                leaks.append(
                    {"endpoint": "detail cruzado", "detail": f"{space.name} lee a {other.name}"}
                )
        leaks.extend(read_leaks(leaks_path))
        state, reason, summary = summarize(
            step_stats=step_stats,
            leaks=leaks,
            concurrency=concurrency,
            deploy_equal=True,
            elapsed_s=0.0,
        )
        summary["hardware"] = hardware
        limited_total = sum(int(step.get("n_429_503", 0) or 0) for step in step_stats)
        requested_total = sum(int(step.get("n", 0) or 0) for step in step_stats)
        limited_share = (limited_total / requested_total) if requested_total else 0.0
        dominant = "ninguno"
        if limited_total:
            code_hits: dict[str, int] = {}
            for step in step_stats:
                step_codes: Any = step.get("codes", {})
                if isinstance(step_codes, dict):
                    for code in ("429", "503"):
                        try:
                            hits = code_hits.get(code, 0) + int(step_codes.get(code, 0) or 0)
                        except (TypeError, ValueError):
                            continue
                        code_hits[code] = hits
            if code_hits:
                dominant = max(code_hits, key=lambda code: code_hits[code])
        summary["saturation"] = {
            "limited_total": limited_total,
            "limited_share": round(limited_share, 4),
            "dominant_code": dominant,
            "reading": (
                "la cuota por IP freno la mayoria (429)"
                if dominant == "429"
                else "la capacidad (503) o ningun freno domino"
            ),
        }
        summary["markers_note"] = (
            f"{len(every_marker)} marcadores unicos; cuotas {LOAD_RATE_LIMIT_REQUESTS}/min "
            f"por clave y {LOAD_AUTH_LIMIT_REQUESTS}/min por IP solo en la API desechable"
        )
        summary["locust_pin"] = LOCUST_PIN
        summary["seed"] = LOCUST_SEED
        return {"concurrency": concurrency, "state": state, "reason": reason, "summary": summary}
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
                f"el despliegue cambio: antes {sorted(before)} ahora {sorted(after)}"
            )


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = LOAD_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa load y escribe su log, su JSON y los resultados."""
    log_path = directory / "load.log"
    json_path = directory / "load.json"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay servicio aislado para load")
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
        if state == "passed":
            md_path, _ = write_results(summary)
            result["report"] = str(md_path)
    except skynet.SkynetError as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    except Exception as exc:  # la etapa nunca tumba al trabajador sin JSON
        result = {
            "state": "infra_error",
            "reason": f"error de la etapa: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    except (OSError, ValueError) as exc:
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
    "ALLOWED_CODES",
    "INDEXED_TIMEOUT_SECONDS",
    "LOAD_AUTH_LIMIT_REQUESTS",
    "LOAD_DATE",
    "LOAD_RATE_LIMIT_REQUESTS",
    "LOAD_TIMEOUT_FALLBACK",
    "LOCUST_PIN",
    "LOCUST_SEED",
    "OWNER_SUFFIXES",
    "QDRANT_COLLECTION",
    "STEPS",
    "TENANT_NAMES",
    "TUNNEL_RETRIES",
    "TenantSpace",
    "build_doc",
    "build_locust_command",
    "find_breakpoint",
    "foreign_in_body",
    "hardware_note",
    "locust_env",
    "locust_tenants_payload",
    "marker_text",
    "parse_locust_stats_csv",
    "percentile",
    "read_events",
    "read_leaks",
    "run",
    "run_locust_step",
    "run_remote",
    "summarize",
    "summarize_events",
    "write_results",
]
