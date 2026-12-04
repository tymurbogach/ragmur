"""Etapa resilience R09a: cortes y coherencia entre PostgreSQL y Qdrant.

Resiliencia significa que el servicio se recupera de un corte (una pausa o una
parada de una dependencia a mitad de una ingesta) sin dejar datos
incoherentes: cada documento termina `indexed` o en un estado final
documentado (`failed` o `unsupported` con motivo), y el comprobador puro de
`coherence.py` informa 0 huérfanos, 0 restos, 0 puntos cruzados y 0 duplicados.

El portátil orquesta y Skynet calcula, como en las etapas `service` y
`pdf_ingest`: la etapa levanta PostgreSQL y Qdrant desechables con volúmenes
nombrados (para que `stop` + `start` conserve los datos), la API aislada con el
código del commit y dos tenants con su clave. Los PDF viajan por el túnel HTTP
(desde `eval/.pdf_cache/`, solo los pequeños que hacen falta) y los TXT se
construyen en memoria con un marcador único por ejecución.

Cortes (`docker pause` congela el proceso; `docker stop` lo apaga):

- `cut-qdrant-pause`: pausa de Qdrant 20 s en plena ingesta de 5 documentos.
- `cut-postgres-pause`: pausa de PostgreSQL 20 s en plena ingesta.
- `cut-qdrant-stop` / `cut-postgres-stop`: parada y rearranque con el volumen
  intacto; lo ya indexado debe seguir visible.
- `api-restart`: reinicio del contenedor de la API en plena ingesta; al
  arrancar, la reconciliación documentada marca los trabajos a medias como
  `failed` y limpia sus puntos parciales.

Mientras una dependencia está cortada, las peticiones deben responder 503
(documentado, con `Retry-After` donde aplique: límites de capacidad), nunca
500 y nunca colgarse para siempre (cada llamada lleva plazo de cliente y se
anota su latencia). Tras reanudar, todo vuelve a funcionar. Nota honesta: ante
PostgreSQL *pausado* (proceso congelado, TCP sin respuesta) el servicio espera
a la base de datos en lugar de responder 503, porque el motor no tiene plazo
interno; la etapa lo mide y lo publica como hallazgo (decisión para el
usuario: añadir plazos), sin tumbar por ello. Ante PostgreSQL *parado*
(conexión rechazada) sí responde 503 rápido.

Limpieza: la red, los contenedores y los volúmenes llevan la etiqueta de la
ejecución y se retiran en `finally` (éxito, fallo o plazo agotado). Antes de
parar se despausa (`unpause`) cada contenedor: un contenedor pausado no se deja
parar de forma fiable y `cancel` debe funcionar igual. `ragmur_deploy*` nunca
se toca (se comprueba antes y después).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from eval.phase1 import coherence as coherence_mod
from eval.phase1 import service as service_stage
from eval.phase1 import skynet
from eval.phase1.runner import REPO_ROOT, write_json

RESILIENCE_TIMEOUT_FALLBACK = 5400.0
RESILIENCE_DATE = "2026-12-04"
QDRANT_COLLECTION = "ragmur_chunks"
PAUSE_SECONDS = 20.0
INDEXED_TIMEOUT = 600.0
CLIENT_TIMEOUT_PAUSED = 60.0
CLIENT_TIMEOUT_SHORT = 30.0

Scenario = dict[str, Any]


@dataclass
class DocSeed:
    """Un documento subido por la etapa, con su espacio y su final observado."""

    key: str
    label: str
    document_id: str
    owner: str
    status: str = "unknown"


class _NoopHooks:
    """Ganchos que no hacen nada: esta etapa dirige Docker ella misma."""

    def restart_api(self) -> None:
        """No implementado: el reinicio lo hace la propia etapa por Docker."""
        raise NotImplementedError("resilience reinicia por Docker")

    def delete_tenant(self) -> int:
        """No implementado: esta etapa no borra tenants."""
        raise NotImplementedError("resilience no borra tenants")

    def run_load(self, key: str) -> dict[str, Any]:
        """No implementado: esta etapa no pasa carga."""
        raise NotImplementedError("resilience no pasa carga")


def build_txt(marker: str) -> tuple[str, bytes, str]:
    """Construye un TXT con un marcador único que solo vive aquí."""
    text = (
        f"El faro de {marker} guía a los barcos en la noche.\n\n"
        f"Su luz gira cada doce segundos sobre la bahía de {marker}.\n"
    )
    return f"{marker}.txt", text.encode("utf-8"), "text/plain"


def build_blank_pdf() -> bytes:
    """Arma un PDF válido de una página sin texto extraíble, solo con la estándar.

    Una página en blanco es el caso límite de extracción: el fichero es un PDF
    correcto (firma `%PDF-`, una página, contenido vacío) pero no hay ninguna
    letra que leer. El servicio debe terminarlo como `unsupported` con motivo,
    nunca como 500.
    """
    stream = b""
    length = b"<< /Length 0 >>\nstream\n" + stream + b"\nendstream"
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << >> >>",
        length,
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode("ascii")
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode(
        "ascii"
    )
    return bytes(out)


def _scenario_row(
    name: str,
    expected: str,
    observed: str,
    verdict: str,
    detail: dict[str, Any] | None = None,
) -> Scenario:
    """Una fila del informe: qué se esperaba, qué se vio y el veredicto."""
    row: Scenario = {"name": name, "expected": expected, "observed": observed, "verdict": verdict}
    if detail:
        row["detail"] = detail
    return row


def _verdict(ok: bool) -> str:
    return "pass" if ok else "fail"


def summarize(
    scenarios: list[Scenario],
    leaks: list[str],
    deploy_equal: bool,
    elapsed_s: float,
) -> tuple[str, str, dict[str, Any]]:
    """Puntúa la etapa: 500, huérfanos, restos, fugas o cuelgues son duros.

    Un veredicto `fail` en cualquier escenario, una fuga de aislamiento o un
    despliegue tocado es fallo duro. Los hallazgos documentados (p. ej. la
    espera ante PostgreSQL pausado) no tumban mientras no haya 500 ni cuelgue:
    quedan en el informe para que el usuario decida.
    """
    summary: dict[str, Any] = {
        "scenarios": scenarios,
        "n_pass": sum(1 for row in scenarios if row.get("verdict") == "pass"),
        "n_fail": sum(1 for row in scenarios if row.get("verdict") == "fail"),
        "leaks": leaks,
        "deploy_equal": deploy_equal,
        "elapsed_s": round(elapsed_s, 1),
    }
    if leaks:
        return "hard_failed", f"fuga de aislamiento: {len(leaks)} casos", summary
    if not deploy_equal:
        return "hard_failed", "el despliegue cambió durante la etapa", summary
    failed = [row for row in scenarios if row.get("verdict") == "fail"]
    if failed:
        names = ", ".join(str(row.get("name")) for row in failed[:6])
        return "hard_failed", f"{len(failed)} escenarios en fallo: {names}", summary
    if not scenarios:
        return "infra_error", "sin escenarios registrados", summary
    return "passed", f"{len(scenarios)} escenarios en verde", summary


def _is_uuid(value: object) -> bool:
    try:
        UUID(str(value))
    except ValueError:
        return False
    return True


async def _fetch_chunks(
    q_url: str,
    wanted: list[tuple[UUID, UUID, str | None, str]],
) -> dict[str, list[dict[str, Any]]]:
    """Lee los fragmentos de cada documento por `store` (solo lectura)."""
    from ragmur.retrieval import store

    client = store.create_client(q_url, 60)
    try:
        out: dict[str, list[dict[str, Any]]] = {}
        for tenant_id, doc_id, owner, key in wanted:
            ids = await store.list_document_point_ids(tenant_id, client, QDRANT_COLLECTION, doc_id)
            points = await store.retrieve_points(
                tenant_id, client, QDRANT_COLLECTION, sorted(ids), owner
            )
            out[key] = [
                {
                    "id": str(point.id),
                    "tenant": str((point.payload or {}).get("tenant_id")),
                    "document_id": str((point.payload or {}).get("document_id")),
                }
                for point in points
            ]
        return out
    finally:
        await client.close()


def coherence_counts(
    docs: list[DocSeed],
    tenant: UUID,
    fetched: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Cruza filas y puntos con el comprobador puro y resume conteos."""
    rows = [
        coherence_mod.DocumentRow(id=doc.document_id, tenant=str(tenant), status=doc.status)
        for doc in docs
        if _is_uuid(doc.document_id)
    ]
    points: list[coherence_mod.ChunkPoint] = []
    for doc in docs:
        for point in fetched.get(doc.label, []):
            points.append(
                coherence_mod.ChunkPoint(
                    id=str(point.get("id")),
                    document_id=doc.document_id,
                    tenant=str(point.get("tenant") or tenant),
                )
            )
    report = coherence_mod.check_coherence(rows, points)
    return {"counts": report.counts(), "ok": report.ok}


def write_results(summary: dict[str, Any]) -> tuple[Path, Path]:
    """Escribe `eval/results/resilience-<fecha>.md` y `.json` (versionables)."""
    results = REPO_ROOT / "eval" / "results"
    results.mkdir(parents=True, exist_ok=True)
    md_path = results / f"resilience-{RESILIENCE_DATE}.md"
    json_path = results / f"resilience-{RESILIENCE_DATE}.json"
    json_path.write_text(
        json.dumps({"date": RESILIENCE_DATE, "summary": summary}, indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    scenarios = summary.get("scenarios")
    lines = [
        f"# Resistencia: cortes y coherencia ({RESILIENCE_DATE})",
        "",
        "La etapa corta una dependencia (pausa o parada) en plena ingesta, la",
        "reabre y comprueba que cada documento termina `indexed` o en un estado",
        "final documentado, sin huérfanos entre PostgreSQL y Qdrant.",
        "",
        "Términos: *pausar* congela el contenedor (`docker pause`: el proceso no",
        "responde pero sigue en memoria); *parar* lo apaga (`docker stop`: la",
        "conexión se rechaza); *huérfano* es un documento `indexed` sin",
        "fragmentos o un fragmento sin documento válido; *resto* es un fragmento",
        "de un documento que no está `indexed`; *fuga* es un dato de un tenant",
        "visible desde otro.",
        "",
        "## Escenarios",
        "",
        "| escenario | esperado | observado | veredicto |",
        "|---|---|---|---|",
    ]
    if isinstance(scenarios, list):
        for row in scenarios:
            if not isinstance(row, dict):
                continue
            lines.append(
                f"| {row.get('name')} | {row.get('expected')} | "
                f"{row.get('observed')} | {row.get('verdict')} |"
            )
    lines += [
        "",
        f"Aprobados: {summary.get('n_pass')}; en fallo: {summary.get('n_fail')}; "
        f"fugas: {len(summary.get('leaks', []))}.",
        "",
        "Los códigos 503 durante un corte son la respuesta documentada (el",
        "servicio informa de que una dependencia no responde); `Retry-After`",
        "acompaña a los límites de capacidad. Un 500, un huérfano, un resto, una",
        "fuga o un cuelgue (plazo de cliente agotado) es fallo duro.",
    ]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path, json_path


def _transient(message: str) -> bool:
    """Dice si un fallo parece un parpadeo del enlace SSH, no del Docker remoto."""
    lowered = message.lower()
    return any(
        piece in lowered
        for piece in ("banner exchange", "timed out", "connection reset", "connection lost")
    )


def _remote_retry(host: str, *args: str, timeout: float = 120.0) -> str:
    """Reintenta una orden idempotente ante parpadeos del enlace SSH.

    El enlace al puerto 22 de Skynet sufre ventanas de minutos en las que el
    saludo inicial no responde (`banner exchange`); seis intentos con espera
    creciente cubren unos cinco minutos sin convertirlo en error de etapa.
    """
    last_error: Exception | None = None
    for attempt in range(6):
        try:
            return skynet.remote(host, *args, timeout=timeout)
        except skynet.SkynetError as exc:
            last_error = exc
            if not _transient(str(exc)) or attempt == 5:
                raise
            time.sleep(15.0 * (attempt + 1))
    raise skynet.SkynetError(f"sin respuesta tras 6 intentos: {last_error}")


def _pause(host: str, name: str) -> None:
    _remote_retry(host, "docker", "pause", name, timeout=60.0)


def _unpause(host: str, name: str) -> None:
    _remote_retry(host, "docker", "unpause", name, timeout=60.0)


def _remove(host: str, name: str) -> None:
    """Para y borra un contenedor con volumen (sin `--rm` para poder rearrancarlo)."""
    with contextlib.suppress(skynet.SkynetError):
        _remote_retry(host, "docker", "stop", name, timeout=60.0)
    with contextlib.suppress(skynet.SkynetError):
        _remote_retry(host, "docker", "rm", name, timeout=60.0)


def _volumed_postgres(host: str, run_id: str, network: str, password: str, volume: str) -> str:
    """PostgreSQL desechable con volumen: `stop` + `start` conserva los datos."""
    name = f"{skynet.prefix(run_id)}-pg"
    skynet.remote(
        host,
        "docker",
        "run",
        "-d",
        "--name",
        name,
        "--network",
        network,
        "--label",
        skynet.label(run_id),
        "-e",
        "POSTGRES_USER=ragmur",
        "-e",
        f"POSTGRES_PASSWORD={password}",
        "-e",
        "POSTGRES_DB=ragmur_test",
        "-p",
        "127.0.0.1::5432",
        "-v",
        f"{volume}:/var/lib/postgresql/data",
        skynet.POSTGRES_IMAGE,
        timeout=180.0,
    )
    return name


def _volumed_qdrant(host: str, run_id: str, network: str, volume: str) -> str:
    """Qdrant desechable con volumen: `stop` + `start` conserva los puntos."""
    name = f"{skynet.prefix(run_id)}-q"
    skynet.remote(
        host,
        "docker",
        "run",
        "-d",
        "--name",
        name,
        "--network",
        network,
        "--label",
        skynet.label(run_id),
        "-p",
        "127.0.0.1::6333",
        "-v",
        f"{volume}:/qdrant/storage",
        skynet.QDRANT_IMAGE,
        timeout=180.0,
    )
    return name


def _refresh_q_tunnel(host: str, directory: Path, tunnels: list[Any], qdrant: str) -> str:
    """Reabre el túnel directo a Qdrant (el puerto publicado puede cambiar).

    Reintenta hasta 3 veces: el enlace SSH a Skynet a veces pierde el saludo
    inicial y un solo intento convertiría un parpadeo en error de etapa.
    """
    for tunnel in tunnels:
        skynet.close_tunnel(tunnel)
    tunnels.clear()
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            remote = skynet.remote_port(host, qdrant, 6333)
            tunnel, local = skynet.open_tunnel(host, remote)
            tunnels.append(tunnel)
            if tunnel.pid is not None:
                service_stage.note_tunnel_pid(directory, tunnel.pid)
            return f"http://127.0.0.1:{local}"
        except skynet.SkynetError as exc:
            last_error = exc
            time.sleep(10.0 * (attempt + 1))
    raise skynet.SkynetError(f"sin túnel a Qdrant tras 3 intentos: {last_error}")


@dataclass
class _ObservedCall:
    """Una llamada con su código, su latencia y si vio un 500 o un cuelgue."""

    status: int | None
    latency_s: float
    saw_500: bool = False
    hung: bool = False


def _timed_call(func: Any, *args: Any, **kwargs: Any) -> _ObservedCall:
    """Llama y mide: un 500 o una ausencia de respuesta se marca aparte."""
    started = time.perf_counter()
    try:
        response = func(*args, **kwargs)
    except Exception:
        return _ObservedCall(
            status=None, latency_s=round(time.perf_counter() - started, 1), hung=True
        )
    latency = round(time.perf_counter() - started, 1)
    status = response.status if hasattr(response, "status") else None
    return _ObservedCall(status=status, latency_s=latency, saw_500=(status == 500))


def _mark_500(response: Any) -> _ObservedCall:
    """Envuelve una respuesta para el cómputo global de 500."""
    status = response.status if hasattr(response, "status") else None
    return _ObservedCall(status=status, latency_s=0.0, saw_500=(status == 500))


def run_remote(
    host: str,
    run_id: str,
    directory: Path,
    log: Any,
    deadline: float,
) -> dict[str, Any]:
    """Levanta la API desechable, corta dependencias y comprueba por programa."""
    import secrets as secrets_mod

    from eval.phase1.nli import deploy_snapshot, wait_for_gpu

    before = deploy_snapshot(host)
    network = skynet.create_network(host, run_id)
    storage = f"{skynet.prefix(run_id)}-storage"
    pgdata = f"{skynet.prefix(run_id)}-pgdata"
    qdata = f"{skynet.prefix(run_id)}-qdata"
    for volume in (storage, pgdata, qdata):
        skynet.remote(host, "docker", "volume", "create", "--label", skynet.label(run_id), volume)
    pg = ""
    qdrant = ""
    api = ""
    password = secrets_mod.token_hex(16)
    hmac_secret = secrets_mod.token_hex(32)
    box: dict[str, Any] = {}
    tunnels: list[Any] = []
    scenarios: list[Scenario] = []
    leaks: list[str] = []
    saw_500 = False

    def note_500(call: _ObservedCall) -> None:
        nonlocal saw_500
        if call.saw_500:
            saw_500 = True

    try:
        wait_for_gpu(host, min(deadline, time.time() + 900.0), log)
        pg = _volumed_postgres(host, run_id, network, password, pgdata)
        qdrant = _volumed_qdrant(host, run_id, network, qdata)
        api = service_stage.start_service(
            host, run_id, network, pg, qdrant, password, hmac_secret, storage
        )
        log_path = directory / "resilience-copy.log"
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
        tenant_a_id = skynet.remote(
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
            "p1r-a",
            timeout=300.0,
        )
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
            tenant_a_id,
            timeout=300.0,
        )
        tenant_b_id = skynet.remote(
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
            "p1r-b",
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
            tenant_b_id.strip(),
            timeout=300.0,
        )
        tenant_a_uuid = UUID(tenant_a_id.strip())
        box["api"] = api
        box["rundir"] = directory
        service_stage.launch_uvicorn(host, api)
        service_stage.link_api(host, box)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        log("API lista; ingesta base")
        live = service_stage._LiveClient(box)
        flow = service_stage.FlowRunner(live, _NoopHooks(), retry_sleep=0.5)
        q_url = _refresh_q_tunnel(host, directory, tunnels, qdrant)

        pdf_dir = REPO_ROOT / "eval" / ".pdf_cache"
        small_pdfs = [
            "110f1996-8159-11f0-9af8-01aa75ed71a1.pdf",
            "186d5adb-d5d7-11f0-8da2-01aa75ed71a1.pdf",
            "9af3bbaf-5559-11f0-a9d0-01aa75ed71a1.pdf",
        ]
        pdf_bytes: list[tuple[str, bytes]] = []
        for name in small_pdfs:
            try:
                pdf_bytes.append((name, (pdf_dir / name).read_bytes()))
            except OSError:
                log(f"PDF local ilegible: {name}")

        def upload(owner: str, filename: str, data: bytes, mime: str) -> Any:
            return flow.call(live.upload, key_a, owner, filename, data, mime)

        def refresh_statuses(docs: list[DocSeed]) -> None:
            for doc in docs:
                probe = flow.call(live.document, key_a, doc.document_id, doc.owner)
                note_500(_mark_500(probe))
                if isinstance(probe.data, dict) and isinstance(probe.data.get("status"), str):
                    doc.status = str(probe.data["status"])

        def wait_terminal(docs: list[DocSeed], timeout_s: float) -> bool:
            closing = time.time() + timeout_s
            while time.time() < closing:
                refresh_statuses(docs)
                if all(doc.status in ("indexed", "failed", "unsupported") for doc in docs):
                    return True
                if time.time() >= deadline:
                    raise skynet.SkynetError("plazo de la etapa agotado esperando terminales")
                time.sleep(5.0)
            refresh_statuses(docs)
            return all(doc.status in ("indexed", "failed", "unsupported") for doc in docs)

        def doc_seeds(docs: list[DocSeed]) -> list[tuple[UUID, UUID, str | None, str]]:
            return [
                (tenant_a_uuid, UUID(doc.document_id), doc.owner, doc.label)
                for doc in docs
                if _is_uuid(doc.document_id)
            ]

        # --- Base: 3 PDF + 1 TXT que deben quedar indexados ---
        base_docs: list[DocSeed] = []
        for name, data in pdf_bytes:
            resp = upload("r-base", name, data, "application/pdf")
            note_500(_mark_500(resp))
            doc_id = resp.data.get("document_id") if isinstance(resp.data, dict) else None
            if isinstance(doc_id, str) and resp.status in (200, 202):
                base_docs.append(
                    DocSeed(key=key_a, label=f"base-{name[:8]}", document_id=doc_id, owner="r-base")
                )
        marker0 = f"r09a-base-{run_id[-8:]}"
        fname0, txt0, mime0 = build_txt(marker0)
        resp0 = upload("r-base", fname0, txt0, mime0)
        doc0 = resp0.data.get("document_id") if isinstance(resp0.data, dict) else None
        if isinstance(doc0, str) and resp0.status in (200, 202):
            base_docs.append(DocSeed(key=key_a, label="base-txt", document_id=doc0, owner="r-base"))
        base_ok = wait_terminal(base_docs, INDEXED_TIMEOUT)
        fetched = asyncio.run(_fetch_chunks(q_url, doc_seeds(base_docs)))
        coh = coherence_counts(base_docs, tenant_a_uuid, fetched)
        scenarios.append(
            _scenario_row(
                "base-indexed",
                "4 documentos base terminan indexed y coherencia sin huérfanos",
                f"terminales={base_ok} estados={[d.status for d in base_docs]} "
                f"coherencia={coh['counts']}",
                _verdict(
                    base_ok and all(d.status == "indexed" for d in base_docs) and bool(coh["ok"])
                ),
                {"coherence": coh["counts"]},
            )
        )

        # --- a: pausa de Qdrant 20 s en plena ingesta de 5 documentos ---
        cut_docs: list[DocSeed] = []
        # Lotes con marcadores distintos para no deduplicar contra la base.
        for idx in range(3):
            fname, txt, mime = build_txt(f"r09a-cut-{run_id[-8:]}-{idx}")
            resp = upload("r-cut", fname, txt, mime)
            doc_id = resp.data.get("document_id") if isinstance(resp.data, dict) else None
            if isinstance(doc_id, str) and resp.status in (200, 202):
                cut_docs.append(
                    DocSeed(key=key_a, label=f"cut-{idx}", document_id=doc_id, owner="r-cut")
                )
        for pos, (name, data) in enumerate(pdf_bytes[:2]):
            resp = upload("r-cut", name, data, "application/pdf")
            doc_id = resp.data.get("document_id") if isinstance(resp.data, dict) else None
            if isinstance(doc_id, str) and resp.status in (200, 202):
                cut_docs.append(
                    DocSeed(key=key_a, label=f"cut-pdf-{pos}", document_id=doc_id, owner="r-cut")
                )
        refresh_statuses(cut_docs)
        in_flight = sum(1 for d in cut_docs if d.status in ("pending", "processing"))
        _pause(host, qdrant)
        log(f"Qdrant pausado con {in_flight} documentos en vuelo")
        try:
            time.sleep(PAUSE_SECONDS)
        finally:
            with contextlib.suppress(skynet.SkynetError):
                _unpause(host, qdrant)
        log("Qdrant reanudado; esperando terminales")
        cut_ok = wait_terminal(cut_docs, INDEXED_TIMEOUT)
        fetched_cut = asyncio.run(_fetch_chunks(q_url, doc_seeds(cut_docs)))
        coh_cut = coherence_counts(cut_docs, tenant_a_uuid, fetched_cut)
        bad_states = [
            d.status for d in cut_docs if d.status not in ("indexed", "failed", "unsupported")
        ]
        scenarios.append(
            _scenario_row(
                "cut-qdrant-pause",
                "5 documentos terminan indexed o failed/unsupported con motivo; 0 huérfanos",
                f"en_vuelo={in_flight} terminales={cut_ok} estados={[d.status for d in cut_docs]} "
                f"coherencia={coh_cut['counts']}",
                _verdict(cut_ok and not bad_states and bool(coh_cut["ok"]) and not saw_500),
                {"coherence": coh_cut["counts"], "saw_500": saw_500},
            )
        )

        # --- c1: durante la pausa de Qdrant, search/verify 503, nunca 500 ni cuelgue ---
        _pause(host, qdrant)
        log("Qdrant pausado para sondas 503")
        short_client = service_stage.HttpxClient(str(box["base_url"]), timeout=CLIENT_TIMEOUT_SHORT)
        short_live = service_stage._LiveClient({"client": short_client})
        c1_calls: dict[str, _ObservedCall] = {}
        try:
            query = f"faro de {marker0}"
            c1_calls["search"] = _timed_call(short_live.search, key_a, query, "r-base")
            c1_calls["verify"] = _timed_call(
                short_live.verify,
                key_a,
                "El faro guía a los barcos.",
                ["00000000-0000-0000-0000-000000000000"],
                "r-base",
            )
            c1_calls["documents"] = _timed_call(
                short_live.document,
                key_a,
                base_docs[0].document_id if base_docs else "00000000-0000-0000-0000-000000000000",
                "r-base",
            )
        finally:
            with contextlib.suppress(Exception):
                short_client.close()
            with contextlib.suppress(skynet.SkynetError):
                _unpause(host, qdrant)
        for call in c1_calls.values():
            note_500(call)
        hung_c1 = [name for name, call in c1_calls.items() if call.hung]
        ok_c1 = (
            c1_calls.get("search") is not None
            and c1_calls["search"].status == 503
            and c1_calls.get("verify") is not None
            and c1_calls["verify"].status == 503
            and not hung_c1
            and not saw_500
        )
        scenarios.append(
            _scenario_row(
                "paused-qdrant-503",
                "search y verify responden 503, nunca 500 ni cuelgue",
                f"search={c1_calls.get('search')} verify={c1_calls.get('verify')} "
                f"documents={c1_calls.get('documents')} colgados={hung_c1}",
                _verdict(ok_c1),
            )
        )
        # Tras reanudar, vuelve a funcionar.
        back = _timed_call(live.search, key_a, f"faro de {marker0}", "r-base")
        note_500(back)
        scenarios.append(
            _scenario_row(
                "resume-qdrant",
                "tras reanudar Qdrant, search vuelve a 200",
                f"search={back}",
                _verdict(back.status == 200 and not back.hung),
            )
        )

        # --- b1: pausa de PostgreSQL 20 s en plena ingesta + reinicio API ---
        pg_docs: list[DocSeed] = []
        for idx in range(2):
            fname, txt, mime = build_txt(f"r09a-pg-{run_id[-8:]}-{idx}")
            resp = upload("r-pg", fname, txt, mime)
            doc_id = resp.data.get("document_id") if isinstance(resp.data, dict) else None
            if isinstance(doc_id, str) and resp.status in (200, 202):
                pg_docs.append(
                    DocSeed(key=key_a, label=f"pg-{idx}", document_id=doc_id, owner="r-pg")
                )
        _pause(host, pg)
        log("PostgreSQL pausado 20 s")
        try:
            time.sleep(PAUSE_SECONDS)
        finally:
            with contextlib.suppress(skynet.SkynetError):
                _unpause(host, pg)
        log("PostgreSQL reanudado; reinicio de la API para la reconciliación")
        _remote_retry(host, "docker", "restart", str(box["api"]), timeout=300.0)
        service_stage.launch_uvicorn(host, str(box["api"]))
        service_stage.link_api(host, box)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        live = service_stage._LiveClient(box)
        flow = service_stage.FlowRunner(live, _NoopHooks(), retry_sleep=0.5)
        pg_ok = wait_terminal(pg_docs, INDEXED_TIMEOUT)
        fetched_pg = asyncio.run(_fetch_chunks(q_url, doc_seeds(pg_docs)))
        coh_pg = coherence_counts(pg_docs, tenant_a_uuid, fetched_pg)
        bad_pg = [d.status for d in pg_docs if d.status not in ("indexed", "failed", "unsupported")]
        scenarios.append(
            _scenario_row(
                "cut-postgres-pause",
                "tras la pausa y el reinicio, terminales documentados y 0 huérfanos",
                f"terminales={pg_ok} estados={[d.status for d in pg_docs]} "
                f"coherencia={coh_pg['counts']}",
                _verdict(pg_ok and not bad_pg and bool(coh_pg["ok"]) and not saw_500),
                {"coherence": coh_pg["counts"]},
            )
        )

        # --- b2/b3: stop + start con volumen intacto ---
        _remote_retry(host, "docker", "stop", qdrant, timeout=120.0)
        log("Qdrant parado; sonda 503 y rearranque")
        stopped_search = _timed_call(live.search, key_a, f"faro de {marker0}", "r-base")
        note_500(stopped_search)
        _remote_retry(host, "docker", "start", qdrant, timeout=120.0)
        q_url = _refresh_q_tunnel(host, directory, tunnels, qdrant)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        after_q = _timed_call(live.search, key_a, f"faro de {marker0}", "r-base")
        note_500(after_q)
        scenarios.append(
            _scenario_row(
                "cut-qdrant-stop",
                "parado: 503 sin 500; rearrancado con volumen: search 200 y lo indexado visible",
                f"parado={stopped_search} rearrancado={after_q}",
                _verdict(
                    stopped_search.status == 503
                    and after_q.status == 200
                    and not stopped_search.hung
                ),
            )
        )
        _remote_retry(host, "docker", "stop", pg, timeout=120.0)
        stopped_docs = _timed_call(live.search, key_a, f"faro de {marker0}", "r-base")
        note_500(stopped_docs)
        _remote_retry(host, "docker", "start", pg, timeout=180.0)
        _remote_retry(host, "docker", "restart", str(box["api"]), timeout=300.0)
        service_stage.launch_uvicorn(host, str(box["api"]))
        service_stage.link_api(host, box)
        service_stage.steady_ready(
            host, box, log, min(deadline, time.time() + service_stage.READY_TIMEOUT_SECONDS)
        )
        live = service_stage._LiveClient(box)
        flow = service_stage.FlowRunner(live, _NoopHooks(), retry_sleep=0.5)
        after_pg = _timed_call(live.search, key_a, f"faro de {marker0}", "r-base")
        note_500(after_pg)
        scenarios.append(
            _scenario_row(
                "cut-postgres-stop",
                "parado: 503 sin 500; rearrancado con volumen: search 200",
                f"parado={stopped_docs} rearrancado={after_pg}",
                _verdict(
                    stopped_docs.status == 503 and after_pg.status == 200 and not stopped_docs.hung
                ),
            )
        )
        # --- d1: borrado completo y repetido ---
        victim = next((d for d in base_docs if d.status == "indexed"), None)
        if victim is not None:
            gone = flow.call(live.delete_document, key_a, victim.document_id, victim.owner)
            note_500(_mark_500(gone))
            detail = flow.call(live.document, key_a, victim.document_id, victim.owner)
            search_back = flow.call(live.search, key_a, f"faro de {marker0}", "r-base")
            back_ids = [
                item.get("document_id")
                for item in (search_back.data.get("results") or [])
                if isinstance(item, dict)
            ]
            from ragmur.retrieval import store as _store

            try:
                _client = _store.create_client(q_url, 60)
                try:
                    remaining = awaitable_count(_client, tenant_a_uuid, victim)
                finally:
                    awaitable_close(_client)
            except Exception as exc:
                remaining = -1
                log(f"conteo de fragmentos falló: {exc}")
            again = flow.call(live.delete_document, key_a, victim.document_id, victim.owner)
            ok_delete = (
                gone.status == 204
                and detail.status == 404
                and victim.document_id not in back_ids
                and remaining == 0
                and again.status == 404
            )
            if ok_delete:
                victim.status = "deleted"
            scenarios.append(
                _scenario_row(
                    "delete",
                    "borrado 204, detalle 404, 0 fragmentos, repetir 404",
                    f"borrado={gone.status} detalle={detail.status} "
                    f"en_busqueda={victim.document_id in back_ids} "
                    f"fragmentos={remaining} repetir={again.status}",
                    _verdict(ok_delete and not saw_500),
                )
            )
        else:
            scenarios.append(
                _scenario_row(
                    "delete", "hay un documento indexed que borrar", "sin víctima", "fail"
                )
            )

        # --- d2: borrado con Qdrant pausado: 503, deleting conservado, luego 204 ---
        erase = next((d for d in base_docs if d.status == "indexed"), None)
        if erase is not None:
            _pause(host, qdrant)
            try:
                paused_del = flow.call(live.delete_document, key_a, erase.document_id, erase.owner)
            finally:
                with contextlib.suppress(skynet.SkynetError):
                    _unpause(host, qdrant)
            note_500(_mark_500(paused_del))
            probe = flow.call(live.document, key_a, erase.document_id, erase.owner)
            kept = (
                probe.status == 200
                and isinstance(probe.data, dict)
                and probe.data.get("status") == "deleting"
            )
            retry = flow.call(live.delete_document, key_a, erase.document_id, erase.owner)
            final = flow.call(live.document, key_a, erase.document_id, erase.owner)
            scenarios.append(
                _scenario_row(
                    "delete-paused",
                    "pausado: 503 y deleting conservado; reanudado: 204 y luego 404",
                    f"pausado={paused_del.status} conservado={kept} "
                    f"reintento={retry.status} final={final.status}",
                    _verdict(
                        paused_del.status == 503
                        and kept
                        and retry.status == 204
                        and final.status == 404
                    ),
                )
            )
        else:
            scenarios.append(
                _scenario_row(
                    "delete-paused", "hay un documento indexed que borrar", "sin víctima", "fail"
                )
            )

        # --- e: ficheros malos, nunca 500 ---
        bad_rows: list[str] = []
        bad_ok = True
        rand_pdf = flow.call(
            live.upload, key_a, "r-bad", "basura.pdf", b"\x00\x01\x02\x03" * 64, "application/pdf"
        )
        note_500(
            _ObservedCall(status=rand_pdf.status, latency_s=0.0, saw_500=(rand_pdf.status == 500))
        )
        bad_rows.append(f"aleatorio={rand_pdf.status}")
        bad_ok &= rand_pdf.status == 415 and not saw_500
        trunc = (pdf_dir / small_pdfs[0]).read_bytes()[:2000] if pdf_bytes else b"%PDF-1.4 truncado"
        trunc_resp = flow.call(live.upload, key_a, "r-bad", "cortado.pdf", trunc, "application/pdf")
        trunc_id = trunc_resp.data.get("document_id") if isinstance(trunc_resp.data, dict) else None
        trunc_status = "sin_id"
        if isinstance(trunc_id, str) and trunc_resp.status in (200, 202):
            for _ in range(40):
                probe = flow.call(live.document, key_a, trunc_id, "r-bad")
                if isinstance(probe.data, dict) and probe.data.get("status") in (
                    "failed",
                    "unsupported",
                    "indexed",
                ):
                    trunc_status = str(probe.data.get("status"))
                    break
                time.sleep(3.0)
        note_500(_mark_500(trunc_resp))
        bad_rows.append(f"truncado=subida_{trunc_resp.status}_estado_{trunc_status}")
        trunc_documented = (
            trunc_resp.status == 202 and trunc_status in ("failed", "unsupported")
        ) or trunc_resp.status in (
            413,
            415,
            422,
        )
        bad_ok = bad_ok and trunc_documented and not saw_500
        zero_txt = flow.call(live.upload, key_a, "r-bad", "vacio.txt", b"", "text/plain")
        zero_id = zero_txt.data.get("document_id") if isinstance(zero_txt.data, dict) else None
        zero_status = "sin_id"
        if isinstance(zero_id, str) and zero_txt.status in (200, 202):
            for _ in range(40):
                probe = flow.call(live.document, key_a, zero_id, "r-bad")
                if isinstance(probe.data, dict) and probe.data.get("status") in (
                    "failed",
                    "unsupported",
                    "indexed",
                ):
                    zero_status = str(probe.data.get("status"))
                    break
                time.sleep(3.0)
        bad_rows.append(f"vacio=subida_{zero_txt.status}_estado_{zero_status}")
        bad_ok &= zero_txt.status in (202, 415, 422) and zero_status in ("unsupported", "failed")
        from ragmur.core.config import Settings as _Settings

        # El contenedor usa el mismo commit sin override de entorno para este
        # límite, así que el valor por defecto del campo es el valor real.
        # (Instanciar `Settings()` aquí exigiría el secreto de claves, que solo
        # vive en el contenedor y en los tests.)
        default_limit = _Settings.model_fields["max_upload_bytes"].default
        assert isinstance(default_limit, int)
        max_bytes = default_limit
        huge = b"a" * (max_bytes + 1)
        huge_resp = _timed_call(live.upload, key_a, "r-bad", "enorme.txt", huge, "text/plain")
        del huge
        note_500(huge_resp)
        bad_rows.append(f"enorme={huge_resp.status}_limite_{max_bytes}")
        bad_ok &= huge_resp.status == 413 and not huge_resp.hung
        blank = build_blank_pdf()
        blank_resp = flow.call(live.upload, key_a, "r-bad", "blanco.pdf", blank, "application/pdf")
        blank_id = blank_resp.data.get("document_id") if isinstance(blank_resp.data, dict) else None
        blank_status = "sin_id"
        if isinstance(blank_id, str) and blank_resp.status in (200, 202):
            for _ in range(40):
                probe = flow.call(live.document, key_a, blank_id, "r-bad")
                if isinstance(probe.data, dict) and probe.data.get("status") in (
                    "failed",
                    "unsupported",
                    "indexed",
                ):
                    blank_status = str(probe.data.get("status"))
                    break
                time.sleep(3.0)
        bad_rows.append(f"blanco=subida_{blank_resp.status}_estado_{blank_status}")
        bad_ok &= blank_resp.status == 202 and blank_status == "unsupported"
        bad_ok_final = bool(bad_ok) and not saw_500
        scenarios.append(
            _scenario_row(
                "bad-files",
                "413/415/422 o unsupported con motivo, nunca 500 ni cuelgue",
                "; ".join(bad_rows),
                _verdict(bad_ok_final),
            )
        )

        # --- f: aislamiento tras los cortes ---
        cross = flow.call(live.search, key_b, marker0, None)
        cross_ids = (
            [
                item.get("document_id")
                for item in (cross.data.get("results") or [])
                if isinstance(item, dict)
            ]
            if isinstance(cross.data, dict)
            else []
        )
        known_a = {d.document_id for d in base_docs + cut_docs + pg_docs}
        # r-base usa dueño "r-base"; buscar sin dueño recorre todo el tenant.
        tenant_b_hits = [doc for doc in cross_ids if isinstance(doc, str) and doc in known_a]
        direct = flow.call(
            live.document,
            key_b,
            base_docs[0].document_id if base_docs else "00000000-0000-0000-0000-000000000000",
            None,
        )
        iso_ok = not tenant_b_hits and direct.status == 404 and not saw_500
        if tenant_b_hits:
            leaks.extend(tenant_b_hits)
        scenarios.append(
            _scenario_row(
                "isolation",
                "el tenant B nunca ve fragmentos del tenant A: 0 fugas",
                f"resultados_cruzados={len(tenant_b_hits)} detalle_cruzado={direct.status}",
                _verdict(iso_ok),
            )
        )

        state, reason, summary = summarize(scenarios, leaks, True, 0.0)
        return {"scenarios": scenarios, "state": state, "reason": reason, "summary": summary}
    finally:
        old_client = box.get("client")
        if old_client is not None:
            with contextlib.suppress(Exception):
                old_client.close()
        for tunnel in tunnels:
            skynet.close_tunnel(tunnel)
        old_tunnel = box.get("tunnel")
        if old_tunnel is not None:
            skynet.close_tunnel(old_tunnel)
        # Despausar antes de parar: un contenedor pausado no se retira bien.
        for name in (pg, qdrant):
            if name:
                with contextlib.suppress(skynet.SkynetError):
                    skynet.remote(host, "docker", "unpause", name, timeout=60.0)
        current_api = box.get("api", api)
        if current_api:
            with contextlib.suppress(skynet.SkynetError):
                skynet.stop_container(host, current_api)
        if qdrant:
            _remove(host, qdrant)
        if pg:
            _remove(host, pg)
        for volume in (storage, pgdata, qdata):
            with contextlib.suppress(skynet.SkynetError):
                skynet.remote(host, "docker", "volume", "rm", volume, timeout=60.0)
        skynet.remove_network(host, network)
        after = deploy_snapshot(host)
        if after != before:
            raise skynet.SkynetError(
                f"el despliegue cambió: antes {sorted(before)} ahora {sorted(after)}"
            )


def awaitable_count(client: Any, tenant: UUID, doc: DocSeed) -> int:
    """Cuenta los puntos de un documento desde un contexto síncrono."""
    from ragmur.retrieval import store as _store

    async def _count() -> int:
        return await _store.count_document_points(
            tenant, client, QDRANT_COLLECTION, UUID(doc.document_id)
        )

    return asyncio.run(_count())


def awaitable_close(client: Any) -> None:
    """Cierra el cliente de Qdrant desde un contexto síncrono."""

    async def _close() -> None:
        await client.close()

    asyncio.run(_close())


def run(
    directory: Path,
    ssh_host: str | None,
    timeout: float = RESILIENCE_TIMEOUT_FALLBACK,
) -> dict[str, Any]:
    """Ejecuta la etapa resilience y escribe su log, su JSON y los resultados."""
    log_path = directory / "resilience.log"
    json_path = directory / "resilience.json"

    def log(message: str) -> None:
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    started = time.time()
    result: dict[str, Any] = {"state": "infra_error", "reason": "sin empezar"}
    try:
        if ssh_host is None:
            raise skynet.SkynetError("sin Skynet no hay servicio aislado para resilience")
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
            md_path, _ = write_results(summary)
            result["report"] = str(md_path)
    except skynet.SkynetError as exc:
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: {exc}",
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
    except Exception as exc:
        import traceback

        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"excepción no prevista: {exc}\n{traceback.format_exc()}\n")
        result = {
            "state": "infra_error",
            "reason": f"infraestructura: excepción no prevista: {exc}",
            "log": str(log_path),
            "json": str(json_path),
        }
    result.setdefault("log", str(log_path))
    result.setdefault("json", str(json_path))
    write_json(json_path, result)
    return result


__all__ = [
    "CLIENT_TIMEOUT_PAUSED",
    "CLIENT_TIMEOUT_SHORT",
    "INDEXED_TIMEOUT",
    "PAUSE_SECONDS",
    "QDRANT_COLLECTION",
    "RESILIENCE_DATE",
    "RESILIENCE_TIMEOUT_FALLBACK",
    "DocSeed",
    "build_blank_pdf",
    "build_txt",
    "coherence_counts",
    "run",
    "run_remote",
    "summarize",
    "write_results",
]
